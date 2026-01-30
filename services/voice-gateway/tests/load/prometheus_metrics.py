"""
Prometheus Metrics Client - Query server-side metrics for load test reports.

v2.0.0: Dual Perspective Metrics (Gateway + NIM)

This module queries Prometheus for BOTH perspectives:
1. Gateway View - How long calls take from Gateway's perspective
2. NIM View - True compute time inside NIMs (source of truth for compute)

Architecture:
    ┌─────────────────┐         ┌─────────────────┐
    │  Voice Gateway  │ ──────► │      NIMs       │
    │  :8080/metrics  │         │  :8000/v1/metrics
    └────────┬────────┘         └────────┬────────┘
             │                           │
             ▼                           ▼
    ┌─────────────────────────────────────────────┐
    │              Prometheus                      │
    │  (ServiceMonitors scrape both endpoints)    │
    └─────────────────────────────────────────────┘
             │
             ▼
    ┌─────────────────────────────────────────────┐
    │           This Module Queries               │
    │  • Gateway metrics (voice_gateway_*)        │
    │  • NIM metrics (time_to_first_token_*, etc) │
    │  • Recording rules (nim:*)                  │
    │  • GPU metrics (DCGM_*)                     │
    └─────────────────────────────────────────────┘

Usage:
    metrics = PrometheusMetrics(prometheus_url="http://localhost:9090")
    
    # Get complete dual-perspective report
    report = await metrics.get_dual_perspective_report(time_range="5m")
    
    # Report structure:
    # {
    #   "gateway_view": {...},  # From Gateway's perspective
    #   "nim_view": {...},      # From NIM's internal metrics
    #   "comparison": {...},    # Side-by-side comparison
    #   "gpu": {...},           # GPU utilization
    # }
"""

import asyncio
import aiohttp
import logging
from dataclasses import dataclass
from typing import Dict, Any, Optional, List
from datetime import datetime

logger = logging.getLogger(__name__)


@dataclass
class PercentileStats:
    """Percentile statistics for a metric."""
    p50: float
    p90: float
    p95: float
    p99: float
    count: Optional[float] = None
    sum: Optional[float] = None
    
    @property
    def mean(self) -> Optional[float]:
        """Calculate mean from sum and count if available."""
        if self.count and self.sum and self.count > 0:
            return self.sum / self.count
        return None
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary (values in milliseconds)."""
        result = {
            "p50_ms": round(self.p50 * 1000, 1) if self.p50 else 0,
            "p90_ms": round(self.p90 * 1000, 1) if self.p90 else 0,
            "p95_ms": round(self.p95 * 1000, 1) if self.p95 else 0,
            "p99_ms": round(self.p99 * 1000, 1) if self.p99 else 0,
        }
        if self.mean is not None:
            result["mean_ms"] = round(self.mean * 1000, 1)
        if self.count is not None:
            result["count"] = int(self.count)
        return result


class PrometheusMetrics:
    """
    Query Prometheus for dual-perspective metrics (Gateway + NIM).
    
    This provides the complete picture:
    - Gateway View: How long operations take from Gateway's perspective
    - NIM View: True compute time inside NIMs (excludes network)
    - Comparison: Side-by-side to understand overhead
    """
    
    # =========================================================================
    # GATEWAY METRICS (from voice-gateway-monitor ServiceMonitor)
    # These measure time from Gateway's perspective (includes network to NIM)
    # =========================================================================
    GATEWAY_LATENCY_METRICS = [
        ("e2e", "voice_gateway_e2e_latency_seconds", "End of user audio → First agent audio"),
        ("asr_total", "voice_gateway_asr_latency_seconds", "First audio → Final transcript (includes queue)"),
        ("asr_compute", "voice_gateway_asr_compute_latency_seconds", "ASR NIM compute only (from Riva field)"),
        ("llm_ttft", "voice_gateway_llm_ttft_seconds", "PROCESSING → First LLM token"),
        ("llm_total", "voice_gateway_llm_total_seconds", "Full LLM generation time"),
        ("tts_latency", "voice_gateway_tts_latency_seconds", "TTS synthesis time to first audio"),
    ]
    
    GATEWAY_QUEUE_METRICS = [
        ("asr_queue", "voice_gateway_asr_queue_wait_seconds", "ASR semaphore wait"),
        ("llm_queue", "voice_gateway_llm_queue_wait_seconds", "LLM semaphore wait"),
        ("tts_queue", "voice_gateway_tts_queue_wait_seconds", "TTS semaphore wait"),
    ]
    
    # =========================================================================
    # NIM METRICS (from nim-llm-monitor ServiceMonitor)
    # These are the TRUE compute times from inside the NIM
    # =========================================================================
    NIM_LLM_LATENCY_METRICS = [
        # Latency (histograms) - values in seconds
        ("ttft", "time_to_first_token_seconds", "NIM internal TTFT (true compute)"),
    ]
    
    NIM_LLM_TOKEN_METRICS = [
        # Token counts (histograms) - values are token counts, not time
        ("completion_tokens", "request_generation_tokens", "Completion tokens per request"),
        ("prompt_tokens", "request_prompt_tokens", "Prompt tokens per request"),
    ]
    
    NIM_LLM_GAUGES = [
        # Queue/capacity (instant gauges)
        ("queue_depth", "num_requests_waiting", "Requests waiting in NIM queue"),
        ("active_requests", "num_requests_running", "Requests currently processing"),
        ("gpu_cache_pct", "gpu_cache_usage_perc", "KV cache utilization %"),
    ]
    
    NIM_LLM_COUNTERS = [
        # Totals (counters)
        ("generation_tokens_total", "generation_tokens_total", "Total completion tokens"),
        ("prompt_tokens_total", "prompt_tokens_total", "Total prompt tokens"),
    ]
    
    # Pre-computed recording rules (for efficiency)
    NIM_RECORDING_RULES = [
        ("nim_ttft_p95_ms", "nim:ttft_p95_ms", "Pre-computed TTFT P95"),
        ("nim_completion_p50", "nim:completion_tokens:p50", "Pre-computed completion tokens P50"),
        ("nim_completion_p99", "nim:completion_tokens:p99", "Pre-computed completion tokens P99"),
        ("nim_prompt_p50", "nim:prompt_tokens:p50", "Pre-computed prompt tokens P50"),
        ("nim_tokens_per_sec", "nim:tokens_per_second:rate", "Token throughput"),
        ("nim_queue_depth", "nim:requests_waiting:total", "Pre-computed queue depth"),
    ]
    
    # =========================================================================
    # GPU METRICS (from DCGM exporter)
    # =========================================================================
    GPU_METRICS = [
        ("gpu_util", "DCGM_FI_DEV_GPU_UTIL", "GPU compute utilization %"),
        ("mem_util", "DCGM_FI_DEV_MEM_COPY_UTIL", "GPU memory bandwidth utilization %"),
        ("sm_clock", "DCGM_FI_DEV_SM_CLOCK", "SM clock speed (MHz)"),
        ("mem_clock", "DCGM_FI_DEV_MEM_CLOCK", "Memory clock speed (MHz)"),
        ("gpu_temp", "DCGM_FI_DEV_GPU_TEMP", "GPU temperature (°C)"),
        ("power_usage", "DCGM_FI_DEV_POWER_USAGE", "Power usage (W)"),
    ]
    
    def __init__(
        self,
        prometheus_url: str = "http://localhost:9090",
        timeout: float = 10.0,
    ):
        """
        Initialize Prometheus metrics client.
        
        Args:
            prometheus_url: Base URL of Prometheus server.
            timeout: Request timeout in seconds
        """
        self.url = prometheus_url.rstrip('/')
        self.timeout = timeout
        self._session: Optional[aiohttp.ClientSession] = None
        
        logger.info(f"PrometheusMetrics initialized with URL: {self.url}")
    
    async def _ensure_session(self) -> aiohttp.ClientSession:
        """Get or create aiohttp session."""
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=self.timeout)
            )
        return self._session
    
    async def close(self):
        """Close the aiohttp session."""
        if self._session and not self._session.closed:
            await self._session.close()
    
    async def _query(self, promql: str) -> Optional[float]:
        """Execute a PromQL instant query."""
        try:
            session = await self._ensure_session()
            async with session.get(
                f"{self.url}/api/v1/query",
                params={"query": promql}
            ) as resp:
                if resp.status != 200:
                    logger.warning(f"Prometheus query failed: HTTP {resp.status}")
                    return None
                
                data = await resp.json()
                
                if data.get("status") != "success":
                    logger.warning(f"Prometheus query error: {data.get('error', 'unknown')}")
                    return None
                
                results = data.get("data", {}).get("result", [])
                if not results:
                    return None
                
                value_str = results[0].get("value", [None, None])[1]
                if value_str is None or value_str == "NaN":
                    return None
                
                return float(value_str)
        
        except asyncio.TimeoutError:
            logger.warning(f"Prometheus query timeout: {promql[:60]}...")
            return None
        except aiohttp.ClientError as e:
            logger.warning(f"Prometheus query failed: {e}")
            return None
        except (ValueError, KeyError, IndexError) as e:
            logger.warning(f"Failed to parse Prometheus response: {e}")
            return None
    
    async def get_histogram_percentile(
        self,
        metric_name: str,
        percentile: float,
        time_range: str = "5m",
    ) -> Optional[float]:
        """Query Prometheus for histogram percentile."""
        query = f'histogram_quantile({percentile}, sum by (le) (rate({metric_name}_bucket[{time_range}])))'
        return await self._query(query)
    
    async def get_histogram_stats(
        self,
        metric_name: str,
        time_range: str = "5m",
    ) -> Optional[PercentileStats]:
        """Get all percentile stats for a histogram."""
        results = await asyncio.gather(
            self.get_histogram_percentile(metric_name, 0.50, time_range),
            self.get_histogram_percentile(metric_name, 0.90, time_range),
            self.get_histogram_percentile(metric_name, 0.95, time_range),
            self.get_histogram_percentile(metric_name, 0.99, time_range),
            self._query(f'sum(rate({metric_name}_count[{time_range}]))'),
            self._query(f'sum(rate({metric_name}_sum[{time_range}]))'),
        )
        
        p50, p90, p95, p99, count, total = results
        
        if p50 is not None:
            return PercentileStats(
                p50=p50,
                p90=p90 or 0,
                p95=p95 or 0,
                p99=p99 or 0,
                count=count,
                sum=total,
            )
        
        return None
    
    # =========================================================================
    # GATEWAY VIEW - Metrics from Gateway's perspective
    # =========================================================================
    async def get_gateway_latency(self, time_range: str = "5m") -> Dict[str, Any]:
        """
        Get latency metrics from Gateway's perspective.
        
        These include network latency to NIMs.
        """
        report = {
            "source": "voice_gateway",
            "perspective": "gateway",
            "description": "Time measured by Gateway (includes network to NIMs)",
            "time_range": time_range,
        }
        
        # Query all latency metrics in parallel
        tasks = []
        for name, metric, desc in self.GATEWAY_LATENCY_METRICS:
            tasks.append((name, metric, desc, self.get_histogram_stats(metric, time_range)))
        
        results = await asyncio.gather(*[t[3] for t in tasks])
        
        for (name, metric, desc, _), stats in zip(tasks, results):
            if stats:
                data = stats.to_dict()
                data["metric"] = metric
                data["description"] = desc
                report[name] = data
        
        return report
    
    async def get_gateway_queue(self, time_range: str = "5m") -> Dict[str, Any]:
        """
        Get queue wait metrics from Gateway semaphores.
        """
        report = {
            "source": "gateway_semaphores",
            "perspective": "gateway",
            "description": "Time waiting for NIM slot (Gateway semaphore)",
            "time_range": time_range,
        }
        
        tasks = []
        for name, metric, desc in self.GATEWAY_QUEUE_METRICS:
            tasks.append((name, metric, desc, self.get_histogram_stats(metric, time_range)))
        
        results = await asyncio.gather(*[t[3] for t in tasks])
        
        for (name, metric, desc, _), stats in zip(tasks, results):
            if stats:
                data = stats.to_dict()
                data["metric"] = metric
                data["description"] = desc
                report[name] = data
        
        return report
    
    # =========================================================================
    # NIM VIEW - Metrics from NIM's internal perspective
    # =========================================================================
    async def get_nim_llm_metrics(self, time_range: str = "5m") -> Dict[str, Any]:
        """
        Get LLM NIM internal metrics.
        
        These are the TRUE compute times from inside the NIM.
        """
        report = {
            "source": "nim_llm_internal",
            "perspective": "nim",
            "description": "True compute time inside LLM NIM (excludes network)",
            "time_range": time_range,
        }
        
        # Latency histogram metrics (TTFT) - values in seconds, convert to ms
        tasks = []
        for name, metric, desc in self.NIM_LLM_LATENCY_METRICS:
            tasks.append((name, metric, desc, self.get_histogram_stats(metric, time_range)))
        
        results = await asyncio.gather(*[t[3] for t in tasks])
        
        for (name, metric, desc, _), stats in zip(tasks, results):
            if stats:
                data = stats.to_dict()
                data["metric"] = metric
                data["description"] = desc
                report[name] = data
        
        # Token histogram metrics - values are token counts, NOT time
        for name, metric, desc in self.NIM_LLM_TOKEN_METRICS:
            stats = await self.get_histogram_stats(metric, time_range)
            if stats:
                # Convert from "ms" format back to raw values (divide by 1000)
                report[name] = {
                    "p50": round(stats.p50, 1) if stats.p50 else 0,
                    "p90": round(stats.p90, 1) if stats.p90 else 0,
                    "p95": round(stats.p95, 1) if stats.p95 else 0,
                    "p99": round(stats.p99, 1) if stats.p99 else 0,
                    "mean": round(stats.mean, 1) if stats.mean else None,
                    "metric": metric,
                    "description": desc,
                }
        
        # Gauge metrics (queue depth, active requests)
        for name, metric, desc in self.NIM_LLM_GAUGES:
            value = await self._query(f'avg({metric})')
            max_val = await self._query(f'max({metric})')
            if value is not None or max_val is not None:
                report[name] = {
                    "mean": round(value, 2) if value else None,
                    "max": round(max_val, 2) if max_val else None,
                    "metric": metric,
                    "description": desc,
                }
        
        # Counter metrics (total tokens)
        for name, metric, desc in self.NIM_LLM_COUNTERS:
            rate = await self._query(f'sum(rate({metric}[{time_range}]))')
            total = await self._query(f'sum({metric})')
            if rate is not None or total is not None:
                report[name] = {
                    "rate_per_sec": round(rate, 2) if rate else None,
                    "total": int(total) if total else None,
                    "metric": metric,
                    "description": desc,
                }
        
        # Pre-computed recording rules (fast queries)
        for name, metric, desc in self.NIM_RECORDING_RULES:
            value = await self._query(metric)
            if value is not None:
                report[name] = {
                    "value": round(value, 2),
                    "metric": metric,
                    "description": desc,
                }
        
        return report
    
    # =========================================================================
    # GPU METRICS
    # =========================================================================
    async def get_gpu_metrics(self) -> Dict[str, Any]:
        """Get GPU utilization from DCGM exporter."""
        report = {
            "source": "dcgm_exporter",
            "description": "GPU metrics from NVIDIA DCGM",
        }
        
        for name, metric, desc in self.GPU_METRICS:
            avg = await self._query(f'avg({metric})')
            max_val = await self._query(f'max({metric})')
            
            if avg is not None or max_val is not None:
                report[name] = {
                    "mean": round(avg, 1) if avg else None,
                    "max": round(max_val, 1) if max_val else None,
                    "metric": metric,
                    "description": desc,
                }
        
        return report
    
    # =========================================================================
    # DUAL PERSPECTIVE REPORT - The main output
    # =========================================================================
    async def get_dual_perspective_report(self, time_range: str = "5m") -> Dict[str, Any]:
        """
        Get complete dual-perspective metrics report.
        
        This is the main method that provides both Gateway and NIM views
        for comprehensive understanding of where time is spent.
        
        Returns:
            {
                "metadata": {...},
                "gateway_view": {
                    "latency": {...},
                    "queue_wait": {...},
                },
                "nim_view": {
                    "llm": {...},
                },
                "gpu": {...},
                "comparison": {...},  # Side-by-side comparison
            }
        """
        # Query all sections in parallel
        gateway_latency, gateway_queue, nim_llm, gpu = await asyncio.gather(
            self.get_gateway_latency(time_range),
            self.get_gateway_queue(time_range),
            self.get_nim_llm_metrics(time_range),
            self.get_gpu_metrics(),
        )
        
        # Build comparison section
        comparison = self._build_comparison(gateway_latency, nim_llm)
        
        return {
            "metadata": {
                "version": "v2.0.0",
                "timestamp": datetime.now().isoformat(),
                "time_range": time_range,
                "description": "Dual-perspective metrics: Gateway view + NIM internal view",
            },
            "gateway_view": {
                "description": "Metrics from Gateway's perspective (includes network latency to NIMs)",
                "latency": gateway_latency,
                "queue_wait": gateway_queue,
            },
            "nim_view": {
                "description": "Metrics from inside NIMs (true compute time, excludes network)",
                "llm": nim_llm,
                # ASR/TTS NIM metrics would go here if available
            },
            "gpu": gpu,
            "comparison": comparison,
        }
    
    def _build_comparison(
        self,
        gateway: Dict[str, Any],
        nim_llm: Dict[str, Any],
    ) -> Dict[str, Any]:
        """
        Build side-by-side comparison of Gateway vs NIM metrics.
        
        This helps understand the overhead (network, queue, etc.)
        """
        comparison = {
            "description": "Side-by-side comparison to understand overhead",
            "metrics": [],
        }
        
        # LLM TTFT comparison
        gw_ttft = gateway.get("llm_ttft", {})
        nim_ttft = nim_llm.get("ttft", {})
        
        if gw_ttft and nim_ttft:
            gw_mean = gw_ttft.get("mean_ms", 0)
            nim_mean = nim_ttft.get("mean_ms", 0)
            overhead = gw_mean - nim_mean if gw_mean and nim_mean else None
            
            comparison["metrics"].append({
                "name": "LLM TTFT",
                "gateway_view": {
                    "mean_ms": gw_mean,
                    "p95_ms": gw_ttft.get("p95_ms", 0),
                    "source": "voice_gateway_llm_ttft_seconds",
                },
                "nim_view": {
                    "mean_ms": nim_mean,
                    "p95_ms": nim_ttft.get("p95_ms", 0),
                    "source": "time_to_first_token_seconds",
                },
                "overhead_ms": round(overhead, 1) if overhead else None,
                "insight": "Difference is network latency + Gateway processing",
            })
        
        # Token metrics (NIM only)
        completion = nim_llm.get("completion_tokens", {})
        prompt = nim_llm.get("prompt_tokens", {})
        
        if completion:
            comparison["metrics"].append({
                "name": "Completion Tokens",
                "gateway_view": None,
                "nim_view": {
                    "mean": completion.get("mean_ms", 0) / 1000 if completion.get("mean_ms") else None,  # Convert back to tokens
                    "p95": completion.get("p95_ms", 0) / 1000 if completion.get("p95_ms") else None,
                    "source": "request_generation_tokens",
                },
                "insight": "Only NIM has accurate token counts",
            })
        
        # Queue comparison
        gw_queue = gateway.get("llm_queue", {}) if "llm_queue" in gateway else {}
        nim_queue = nim_llm.get("queue_depth", {})
        
        comparison["metrics"].append({
            "name": "LLM Queue",
            "gateway_view": {
                "mean_ms": gw_queue.get("mean_ms", 0) if gw_queue else None,
                "source": "voice_gateway_llm_queue_wait_seconds",
                "type": "semaphore_wait_time",
            },
            "nim_view": {
                "mean_depth": nim_queue.get("mean") if nim_queue else None,
                "source": "num_requests_waiting",
                "type": "queue_depth_count",
            },
            "insight": "Gateway measures wait time, NIM measures queue depth",
        })
        
        return comparison
    
    async def check_connection(self) -> bool:
        """Check if Prometheus is reachable."""
        try:
            result = await self._query('up')
            return result is not None
        except Exception:
            return False


# =============================================================================
# Convenience functions
# =============================================================================

async def get_metrics_report(
    prometheus_url: str = "http://localhost:9090",
    time_range: str = "5m",
) -> Dict[str, Any]:
    """
    Convenience function to get complete metrics report.
    
    Args:
        prometheus_url: Prometheus server URL
        time_range: Time range for metrics (e.g., "5m", "10m")
    
    Returns:
        Complete dual-perspective metrics report
    """
    metrics = PrometheusMetrics(prometheus_url=prometheus_url)
    try:
        return await metrics.get_dual_perspective_report(time_range)
    finally:
        await metrics.close()


async def test_prometheus_metrics():
    """Test function to verify Prometheus connectivity and metrics."""
    metrics = PrometheusMetrics(prometheus_url="http://localhost:9090")
    
    try:
        print("Testing Prometheus connection...")
        connected = await metrics.check_connection()
        if not connected:
            print("❌ Cannot connect to Prometheus at localhost:9090")
            print("   Try: kubectl port-forward -n prometheus svc/prometheus-operated 9090:9090")
            return
        
        print("✅ Connected to Prometheus")
        
        print("\n" + "=" * 60)
        print("GATEWAY VIEW (from voice-gateway-monitor)")
        print("=" * 60)
        
        gateway = await metrics.get_gateway_latency(time_range="5m")
        for key, val in gateway.items():
            if isinstance(val, dict) and "mean_ms" in val:
                print(f"  {key}: {val.get('mean_ms', 'N/A')}ms (mean)")
        
        print("\n" + "=" * 60)
        print("NIM VIEW (from nim-llm-monitor)")
        print("=" * 60)
        
        nim = await metrics.get_nim_llm_metrics(time_range="5m")
        for key, val in nim.items():
            if isinstance(val, dict):
                if "mean_ms" in val:
                    print(f"  {key}: {val.get('mean_ms', 'N/A')}ms (mean)")
                elif "mean" in val:
                    print(f"  {key}: {val.get('mean', 'N/A')} (mean)")
                elif "value" in val:
                    print(f"  {key}: {val.get('value', 'N/A')}")
        
        print("\n" + "=" * 60)
        print("GPU METRICS (from DCGM)")
        print("=" * 60)
        
        gpu = await metrics.get_gpu_metrics()
        for key, val in gpu.items():
            if isinstance(val, dict) and "mean" in val:
                print(f"  {key}: {val.get('mean', 'N/A')} (mean)")
        
    finally:
        await metrics.close()


if __name__ == "__main__":
    asyncio.run(test_prometheus_metrics())
