"""
Results Collector - Aggregates metrics from load test workers.

Provides real-time statistics, percentile calculations, and report generation.

v1.8.0: Event-based timing model
- Added RequestTimestamps for absolute timestamp tracking
- Latencies computed from correct anchor points (always positive)
- Enhanced report structure with timing breakdown

v2.0.0: Dual Perspective Metrics
- Gateway View: How long calls take from Gateway's perspective
- NIM View: True compute time inside NIMs (source of truth)
- Side-by-side comparison to understand overhead
"""

import time
import json
import statistics
import logging
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Optional, Any
from collections import defaultdict
from datetime import datetime
import threading

logger = logging.getLogger(__name__)


@dataclass
class RequestTimestamps:
    """
    Absolute timestamps for all pipeline events (v1.8.0).
    
    Using absolute timestamps ensures latency calculations are always positive.
    Each field represents when that event was observed by the client.
    
    Timing flow:
        request_start
        └─► first_audio_sent ─► last_audio_sent (user audio streaming)
            └─► first_transcript_chunk (ASR interim)
                └─► final_transcript_event (TRANSCRIPT_FINAL from server)
                    └─► processing_event (PROCESSING from server)
                        └─► first_llm_token ─► last_llm_token (LLM streaming)
                            └─► speaking_event (SPEAKING from server)
                                └─► first_audio_received ─► last_audio_received (TTS)
                                    └─► request_end
    """
    
    # Request lifecycle
    request_start: float = 0.0
    request_end: float = 0.0
    
    # Audio sending (client-side, simulating user speech)
    first_audio_sent: float = 0.0      # First audio chunk sent to server
    last_audio_sent: float = 0.0       # Last audio chunk sent (end of "user speech")
    
    # ASR events (from server responses)
    first_transcript_chunk: float = 0.0   # First interim transcript received
    final_transcript_event: float = 0.0   # TRANSCRIPT_FINAL event (definitive ASR done)
    
    # LLM events
    processing_event: float = 0.0      # PROCESSING event from server (LLM started)
    first_llm_token: float = 0.0       # First LLM response token received
    last_llm_token: float = 0.0        # Last LLM response token received
    
    # TTS events
    speaking_event: float = 0.0        # SPEAKING event from server (TTS started)
    first_audio_received: float = 0.0  # First TTS audio chunk received
    last_audio_received: float = 0.0   # Last TTS audio chunk received
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization (only non-zero values)."""
        return {k: v for k, v in asdict(self).items() if v != 0.0}
    
    def compute_latencies(self) -> Dict[str, Optional[float]]:
        """
        Compute all latencies from absolute timestamps.
        
        All values are guaranteed to be positive or None.
        Uses correct anchor points per industry standards.
        """
        def safe_delta(end: float, start: float) -> Optional[float]:
            """Compute delta only if both timestamps are set."""
            if end > 0 and start > 0:
                delta = end - start
                return delta if delta >= 0 else None  # Extra safety
            return None
        
        return {
            # ASR metrics
            "asr_streaming_duration": safe_delta(self.last_audio_sent, self.first_audio_sent),
            "asr_total": safe_delta(self.final_transcript_event, self.first_audio_sent),
            "asr_processing": safe_delta(self.final_transcript_event, self.last_audio_sent),
            
            # LLM metrics
            "llm_ttft": safe_delta(self.first_llm_token, self.processing_event),
            "llm_generation": safe_delta(self.last_llm_token, self.first_llm_token),
            "llm_total": safe_delta(self.last_llm_token, self.processing_event),
            
            # TTS metrics
            "tts_ttfb": safe_delta(self.first_audio_received, self.first_llm_token),
            "tts_total": safe_delta(self.last_audio_received, self.first_audio_received),
            
            # E2E metrics (industry standard definitions)
            "e2e_audio_to_audio": safe_delta(self.first_audio_received, self.last_audio_sent),
            "e2e_transcript_to_audio": safe_delta(self.first_audio_received, self.final_transcript_event),
            
            # Total request duration
            "total_duration": safe_delta(self.request_end, self.request_start),
        }


@dataclass
class RequestResult:
    """
    Result of a single voice request.
    
    v1.8.0: Added timestamps field for event-based timing model.
    Legacy latency fields are kept for backward compatibility.
    """
    
    # Identification
    worker_id: int
    request_id: int
    audio_file: str
    
    # Timing (all in seconds)
    start_time: float
    end_time: float
    
    # v1.8.0: Absolute timestamps for all events
    timestamps: Optional[RequestTimestamps] = None
    
    # Component latencies (seconds, None if not captured)
    # These are computed from timestamps for backward compatibility
    asr_latency: Optional[float] = None
    llm_ttft: Optional[float] = None
    llm_total: Optional[float] = None
    tts_latency: Optional[float] = None
    e2e_latency: Optional[float] = None
    
    # Results
    status: str = "success"  # success, error, timeout
    error_message: Optional[str] = None
    transcript: Optional[str] = None
    response_text: Optional[str] = None
    
    @property
    def total_duration(self) -> float:
        """Total request duration in seconds."""
        return self.end_time - self.start_time
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        data = asdict(self)
        # Convert timestamps to dict if present
        if self.timestamps:
            data['timestamps'] = self.timestamps.to_dict()
        return data


@dataclass
class AggregateStats:
    """Aggregated statistics for a metric."""
    count: int = 0
    min: float = 0.0
    max: float = 0.0
    mean: float = 0.0
    median: float = 0.0
    p90: float = 0.0
    p95: float = 0.0
    p99: float = 0.0
    stddev: float = 0.0
    
    @classmethod
    def from_values(cls, values: List[float]) -> "AggregateStats":
        """Calculate statistics from a list of values."""
        if not values:
            return cls()
        
        sorted_values = sorted(values)
        n = len(values)
        
        return cls(
            count=n,
            min=sorted_values[0],
            max=sorted_values[-1],
            mean=statistics.mean(values),
            median=statistics.median(values),
            p90=sorted_values[int(n * 0.90)] if n > 1 else sorted_values[0],
            p95=sorted_values[int(n * 0.95)] if n > 1 else sorted_values[0],
            p99=sorted_values[int(n * 0.99)] if n > 1 else sorted_values[0],
            stddev=statistics.stdev(values) if n > 1 else 0.0,
        )


class ResultsCollector:
    """
    Thread-safe collector for load test results.
    
    Usage:
        collector = ResultsCollector()
        
        # Workers submit results
        collector.add_result(result)
        
        # Get live stats
        stats = collector.get_live_stats()
        
        # Generate final report
        report = collector.generate_report()
    """
    
    def __init__(self):
        self._results: List[RequestResult] = []
        self._lock = threading.Lock()
        self._start_time: Optional[float] = None
        self._end_time: Optional[float] = None
        
        # Live counters (for real-time stats without locking full list)
        self._success_count = 0
        self._error_count = 0
        self._timeout_count = 0
    
    def start(self):
        """Mark the start of the load test."""
        self._start_time = time.time()
    
    def stop(self):
        """Mark the end of the load test."""
        self._end_time = time.time()
    
    def add_result(self, result: RequestResult):
        """Add a request result (thread-safe)."""
        with self._lock:
            self._results.append(result)
            
            if result.status == "success":
                self._success_count += 1
            elif result.status == "error":
                self._error_count += 1
            elif result.status == "timeout":
                self._timeout_count += 1
    
    def get_live_stats(self) -> Dict[str, Any]:
        """
        Get current statistics for live display.
        Returns lightweight stats without full aggregation.
        """
        with self._lock:
            total = len(self._results)
            if total == 0:
                return {
                    "total_requests": 0,
                    "success_rate": 0.0,
                    "avg_latency": 0.0,
                }
            
            # Get last N results for recent latency
            recent = self._results[-min(100, total):]
            recent_latencies = [
                r.e2e_latency for r in recent 
                if r.e2e_latency is not None and r.status == "success"
            ]
            
            elapsed = time.time() - (self._start_time or time.time())
            
            return {
                "total_requests": total,
                "success_count": self._success_count,
                "error_count": self._error_count,
                "timeout_count": self._timeout_count,
                "success_rate": self._success_count / total if total > 0 else 0.0,
                "elapsed_seconds": elapsed,
                "requests_per_second": total / elapsed if elapsed > 0 else 0.0,
                "avg_e2e_latency": (
                    statistics.mean(recent_latencies) 
                    if recent_latencies else 0.0
                ),
            }
    
    def generate_report(
        self,
        config: Optional[Dict] = None,
        prometheus_metrics: Optional[Dict] = None,
    ) -> Dict[str, Any]:
        """
        Generate comprehensive load test report.
        
        v1.8.0: Enhanced with timing model metadata and data quality validation.
        v2.0.0: Added dual-perspective Prometheus metrics (Gateway + NIM view).
        
        Args:
            config: Optional test configuration to include in report.
            prometheus_metrics: Optional dual-perspective metrics from Prometheus.
        
        Returns:
            Complete report as dictionary.
        """
        with self._lock:
            results = self._results.copy()
        
        if not results:
            return {
                "status": "no_data",
                "message": "No results collected",
            }
        
        # Separate by status
        success_results = [r for r in results if r.status == "success"]
        error_results = [r for r in results if r.status == "error"]
        timeout_results = [r for r in results if r.status == "timeout"]
        
        # Calculate duration
        total_duration = (self._end_time or time.time()) - (self._start_time or 0)
        
        # v1.8.0: Data quality validation - check for negative latencies
        negative_latency_count = 0
        negative_latency_types = defaultdict(int)
        for r in success_results:
            for name, val in [
                ('asr', r.asr_latency),
                ('llm_ttft', r.llm_ttft),
                ('llm_total', r.llm_total),
                ('tts', r.tts_latency),
                ('e2e', r.e2e_latency),
            ]:
                if val is not None and val < 0:
                    negative_latency_count += 1
                    negative_latency_types[name] += 1
        
        report = {
            # v1.8.0: Timing model metadata
            "timing_model": {
                "version": "v1.8.0",
                "type": "event_based",
                "description": "Uses absolute timestamps with server TRANSCRIPT_FINAL event",
                "anchor_points": {
                    "e2e": "last_audio_sent → first_audio_received",
                    "asr": "first_audio_sent → final_transcript_event",
                    "llm_ttft": "processing_event → first_llm_token",
                    "tts": "first_llm_token → first_audio_received",
                },
            },
            "summary": {
                "timestamp": datetime.now().isoformat(),
                "total_duration_seconds": total_duration,
                "total_requests": len(results),
                "successful_requests": len(success_results),
                "failed_requests": len(error_results),
                "timeout_requests": len(timeout_results),
                "success_rate": len(success_results) / len(results) if results else 0,
                "requests_per_second": len(results) / total_duration if total_duration > 0 else 0,
            },
            # v1.8.0: Data quality section
            "data_quality": {
                "negative_latencies_total": negative_latency_count,
                "negative_latencies_by_type": dict(negative_latency_types),
                "data_valid": negative_latency_count == 0,
            },
            "latency": {},
            "errors": [],
        }
        
        # Helper to filter positive values only (extra safety)
        def positive_values(values: List[Optional[float]]) -> List[float]:
            return [v for v in values if v is not None and v >= 0]
        
        # Latency statistics (only from successful requests, only positive values)
        if success_results:
            # E2E Latency (industry standard: end of user audio to first agent audio)
            e2e_values = positive_values([r.e2e_latency for r in success_results])
            if e2e_values:
                report["latency"]["e2e"] = asdict(AggregateStats.from_values(e2e_values))
                report["latency"]["e2e"]["description"] = "End of user audio → first TTS audio"
            
            # ASR Latency
            asr_values = positive_values([r.asr_latency for r in success_results])
            if asr_values:
                report["latency"]["asr"] = asdict(AggregateStats.from_values(asr_values))
                report["latency"]["asr"]["description"] = "First audio sent → final transcript"
            
            # LLM TTFT
            llm_ttft_values = positive_values([r.llm_ttft for r in success_results])
            if llm_ttft_values:
                report["latency"]["llm_ttft"] = asdict(AggregateStats.from_values(llm_ttft_values))
                report["latency"]["llm_ttft"]["description"] = "PROCESSING event → first LLM token"
            
            # LLM Total (generation time)
            llm_total_values = positive_values([r.llm_total for r in success_results])
            if llm_total_values:
                report["latency"]["llm_total"] = asdict(AggregateStats.from_values(llm_total_values))
                report["latency"]["llm_total"]["description"] = "First LLM token → last LLM token"
            
            # TTS Latency (TTFB)
            tts_values = positive_values([r.tts_latency for r in success_results])
            if tts_values:
                report["latency"]["tts"] = asdict(AggregateStats.from_values(tts_values))
                report["latency"]["tts"]["description"] = "First LLM token → first TTS audio"
            
            # Total Duration
            duration_values = positive_values([r.total_duration for r in success_results])
            if duration_values:
                report["latency"]["total_duration"] = asdict(AggregateStats.from_values(duration_values))
        
        # Error summary
        if error_results:
            error_messages = defaultdict(int)
            for r in error_results:
                msg = r.error_message or "Unknown error"
                error_messages[msg] += 1
            
            report["errors"] = [
                {"message": msg, "count": count}
                for msg, count in sorted(error_messages.items(), key=lambda x: -x[1])
            ]
        
        # Include config if provided
        if config:
            report["config"] = config
        
        # v2.0.0: Add dual-perspective Prometheus metrics
        if prometheus_metrics:
            report["server_metrics"] = prometheus_metrics
        
        return report
    
    def save_report(
        self,
        filepath: str,
        config: Optional[Dict] = None,
        prometheus_metrics: Optional[Dict] = None,
    ):
        """Save report to JSON file."""
        report = self.generate_report(config, prometheus_metrics)
        
        with open(filepath, 'w') as f:
            json.dump(report, f, indent=2)
        
        logger.info(f"Report saved to {filepath}")
    
    def save_raw_results(self, filepath: str):
        """Save raw results to JSON for detailed analysis."""
        with self._lock:
            data = [r.to_dict() for r in self._results]
        
        with open(filepath, 'w') as f:
            json.dump(data, f, indent=2)
        
        logger.info(f"Raw results saved to {filepath}")
    
    def print_summary(self, prometheus_metrics: Optional[Dict] = None):
        """
        Print a human-readable summary to console.
        
        v2.0.0: Enhanced with dual-perspective metrics (Gateway + NIM view).
        """
        report = self.generate_report(prometheus_metrics=prometheus_metrics)
        
        print("\n" + "=" * 80)
        print("LOAD TEST RESULTS (v2.0.0 Dual Perspective)")
        print("=" * 80)
        
        # Data quality check
        data_quality = report.get("data_quality", {})
        if data_quality.get("data_valid"):
            print("\n✅ Data Quality: VALID (no negative latencies)")
        else:
            neg_count = data_quality.get("negative_latencies_total", 0)
            neg_types = data_quality.get("negative_latencies_by_type", {})
            print(f"\n⚠️  Data Quality: {neg_count} negative latencies detected")
            for lat_type, count in neg_types.items():
                print(f"    - {lat_type}: {count}")
        
        summary = report.get("summary", {})
        print(f"\n📊 Summary:")
        print(f"  Duration:        {summary.get('total_duration_seconds', 0):.2f}s")
        print(f"  Total Requests:  {summary.get('total_requests', 0)}")
        print(f"  Successful:      {summary.get('successful_requests', 0)}")
        print(f"  Failed:          {summary.get('failed_requests', 0)}")
        print(f"  Success Rate:    {summary.get('success_rate', 0) * 100:.1f}%")
        print(f"  Throughput:      {summary.get('requests_per_second', 0):.2f} req/s")
        
        # Client-observed latency
        latency = report.get("latency", {})
        
        print(f"\n" + "-" * 80)
        print("CLIENT-OBSERVED METRICS (from load test client)")
        print("-" * 80)
        
        # E2E Latency (most important)
        if "e2e" in latency:
            e2e = latency["e2e"]
            print(f"\n⏱️  E2E Latency (end of user audio → first agent audio):")
            print(f"  P50:  {e2e.get('median', 0) * 1000:.0f}ms")
            print(f"  P95:  {e2e.get('p95', 0) * 1000:.0f}ms")
            print(f"  P99:  {e2e.get('p99', 0) * 1000:.0f}ms")
            print(f"  Max:  {e2e.get('max', 0) * 1000:.0f}ms")
        
        # Component breakdown
        print(f"\n📈 Component Breakdown (P50 / P95 / P99):")
        
        if "asr" in latency:
            asr = latency["asr"]
            print(f"  ASR:      {asr.get('median', 0) * 1000:6.0f}ms / {asr.get('p95', 0) * 1000:6.0f}ms / {asr.get('p99', 0) * 1000:6.0f}ms")
        
        if "llm_ttft" in latency:
            ttft = latency["llm_ttft"]
            print(f"  LLM TTFT: {ttft.get('median', 0) * 1000:6.0f}ms / {ttft.get('p95', 0) * 1000:6.0f}ms / {ttft.get('p99', 0) * 1000:6.0f}ms")
        
        if "llm_total" in latency:
            llm = latency["llm_total"]
            print(f"  LLM Gen:  {llm.get('median', 0) * 1000:6.0f}ms / {llm.get('p95', 0) * 1000:6.0f}ms / {llm.get('p99', 0) * 1000:6.0f}ms")
        
        if "tts" in latency:
            tts = latency["tts"]
            print(f"  TTS TTFB: {tts.get('median', 0) * 1000:6.0f}ms / {tts.get('p95', 0) * 1000:6.0f}ms / {tts.get('p99', 0) * 1000:6.0f}ms")
        
        # Server-side metrics (dual perspective)
        server_metrics = report.get("server_metrics", {})
        if server_metrics:
            self._print_server_metrics(server_metrics)
        
        if report.get("errors"):
            print(f"\n❌ Top Errors:")
            for err in report["errors"][:5]:
                print(f"  [{err['count']}x] {err['message'][:60]}")
        
        print("\n" + "=" * 80)
    
    def _print_server_metrics(self, server_metrics: Dict[str, Any]):
        """Print dual-perspective server metrics."""
        
        # Gateway View
        gateway = server_metrics.get("gateway_view", {})
        if gateway:
            print(f"\n" + "-" * 80)
            print("GATEWAY VIEW (from Prometheus - includes network to NIMs)")
            print("-" * 80)
            
            gw_latency = gateway.get("latency", {})
            if gw_latency:
                print(f"\n📊 Gateway Latency (P50 / P95 / Mean):")
                for key in ["e2e", "asr_total", "asr_compute", "llm_ttft", "llm_total", "tts_latency"]:
                    if key in gw_latency and isinstance(gw_latency[key], dict):
                        m = gw_latency[key]
                        p50 = m.get("p50_ms", 0)
                        p95 = m.get("p95_ms", 0)
                        mean = m.get("mean_ms", 0)
                        print(f"  {key:12s}: {p50:6.0f}ms / {p95:6.0f}ms / {mean:6.0f}ms")
            
            gw_queue = gateway.get("queue_wait", {})
            if gw_queue:
                print(f"\n⏳ Gateway Queue Wait (P50 / P95 / Mean):")
                for key in ["asr_queue", "llm_queue", "tts_queue"]:
                    if key in gw_queue and isinstance(gw_queue[key], dict):
                        m = gw_queue[key]
                        p50 = m.get("p50_ms", 0)
                        p95 = m.get("p95_ms", 0)
                        mean = m.get("mean_ms", 0)
                        print(f"  {key:12s}: {p50:6.0f}ms / {p95:6.0f}ms / {mean:6.0f}ms")
        
        # NIM View
        nim = server_metrics.get("nim_view", {})
        if nim:
            print(f"\n" + "-" * 80)
            print("NIM VIEW (from Prometheus - true compute time inside NIMs)")
            print("-" * 80)
            
            llm_nim = nim.get("llm", {})
            if llm_nim:
                print(f"\n🚀 LLM NIM Internal Metrics:")
                
                # TTFT
                if "ttft" in llm_nim and isinstance(llm_nim["ttft"], dict):
                    ttft = llm_nim["ttft"]
                    print(f"  TTFT (true):    P50={ttft.get('p50_ms', 0):.0f}ms  P95={ttft.get('p95_ms', 0):.0f}ms  Mean={ttft.get('mean_ms', 0):.0f}ms")
                
                # Tokens (raw counts, not time)
                if "completion_tokens" in llm_nim and isinstance(llm_nim["completion_tokens"], dict):
                    ct = llm_nim["completion_tokens"]
                    p50 = ct.get('p50', ct.get('p50_ms', 0) / 1000 if ct.get('p50_ms') else 0)
                    p95 = ct.get('p95', ct.get('p95_ms', 0) / 1000 if ct.get('p95_ms') else 0)
                    mean = ct.get('mean', ct.get('mean_ms', 0) / 1000 if ct.get('mean_ms') else 0)
                    print(f"  Completion Tok: P50={p50:.0f}  P95={p95:.0f}  Mean={mean:.0f}")
                
                if "prompt_tokens" in llm_nim and isinstance(llm_nim["prompt_tokens"], dict):
                    pt = llm_nim["prompt_tokens"]
                    p50 = pt.get('p50', pt.get('p50_ms', 0) / 1000 if pt.get('p50_ms') else 0)
                    p95 = pt.get('p95', pt.get('p95_ms', 0) / 1000 if pt.get('p95_ms') else 0)
                    mean = pt.get('mean', pt.get('mean_ms', 0) / 1000 if pt.get('mean_ms') else 0)
                    print(f"  Prompt Tokens:  P50={p50:.0f}  P95={p95:.0f}  Mean={mean:.0f}")
                
                # Queue depth
                if "queue_depth" in llm_nim and isinstance(llm_nim["queue_depth"], dict):
                    qd = llm_nim["queue_depth"]
                    mean_val = qd.get('mean') or 0
                    max_val = qd.get('max') or 0
                    print(f"  Queue Depth:    Mean={mean_val:.1f}  Max={max_val:.0f}")
                
                # Active requests
                if "active_requests" in llm_nim and isinstance(llm_nim["active_requests"], dict):
                    ar = llm_nim["active_requests"]
                    mean_val = ar.get('mean') or 0
                    max_val = ar.get('max') or 0
                    print(f"  Active Reqs:    Mean={mean_val:.1f}  Max={max_val:.0f}")
                
                # GPU cache
                if "gpu_cache_pct" in llm_nim and isinstance(llm_nim["gpu_cache_pct"], dict):
                    gc = llm_nim["gpu_cache_pct"]
                    mean_val = gc.get('mean') or 0
                    max_val = gc.get('max') or 0
                    print(f"  GPU Cache:      Mean={mean_val:.1f}%  Max={max_val:.0f}%")
        
        # Comparison
        comparison = server_metrics.get("comparison", {})
        if comparison and comparison.get("metrics"):
            print(f"\n" + "-" * 80)
            print("COMPARISON: Gateway vs NIM (understanding overhead)")
            print("-" * 80)
            
            for metric in comparison.get("metrics", []):
                name = metric.get("name", "Unknown")
                gw = metric.get("gateway_view", {})
                nim_v = metric.get("nim_view", {})
                overhead = metric.get("overhead_ms")
                
                print(f"\n  {name}:")
                if gw:
                    print(f"    Gateway:  {gw.get('mean_ms', gw.get('mean_depth', 'N/A'))} ({gw.get('source', '')})")
                if nim_v:
                    print(f"    NIM:      {nim_v.get('mean_ms', nim_v.get('mean_depth', 'N/A'))} ({nim_v.get('source', '')})")
                if overhead is not None:
                    print(f"    Overhead: {overhead}ms (network + Gateway processing)")
                if metric.get("insight"):
                    print(f"    Insight:  {metric['insight']}")
        
        # GPU metrics
        gpu = server_metrics.get("gpu", {})
        if gpu:
            print(f"\n" + "-" * 80)
            print("GPU METRICS (from DCGM)")
            print("-" * 80)
            
            print(f"\n🖥️  GPU Utilization:")
            for key in ["gpu_util", "mem_util", "gpu_temp", "power_usage"]:
                if key in gpu and isinstance(gpu[key], dict):
                    m = gpu[key]
                    mean = m.get("mean") or 0
                    max_val = m.get("max") or 0
                    unit = "%" if "util" in key else ("°C" if "temp" in key else "W")
                    print(f"  {key:12s}: Mean={mean:.1f}{unit}  Max={max_val:.1f}{unit}")

