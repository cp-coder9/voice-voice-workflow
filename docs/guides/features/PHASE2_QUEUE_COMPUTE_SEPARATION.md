# Phase 2: Queue vs Compute Separation

**Status**: ✅ Complete (v1.9.2)  
**Related**: [Load Test Metrics v2](./LOAD_TEST_METRICS_V2.md) | [Measurement Problems Analysis](../MEASUREMENT_PROBLEMS_ANALYSIS.md)  
**Date**: 2026-01-30

---

## v1.9.2 Update: ASR Compute Latency from Riva

Added **true ASR compute latency** using NVIDIA's `audio_processed` field from Riva responses.

### What Changed

| Metric | Source | What It Measures |
|--------|--------|------------------|
| `voice_gateway_asr_latency_seconds` | Gateway timer | Total time (queue + compute) |
| `voice_gateway_asr_compute_latency_seconds` | **Riva NIM** | **True compute only** |

### How It Works

Based on [NVIDIA voice-agent-examples](https://github.com/NVIDIA/voice-agent-examples) pattern:

```python
# Riva response includes audio_processed field (seconds of audio NIM has processed)
# We track cumulative audio sent and compute the difference

audio_duration_counter += len(chunk) / (2 * 1) / sample_rate  # Track audio sent
compute_latency = audio_duration_counter - result.audio_processed  # NIM compute time
```

### Expected Results

| Load | ASR Total (queue+compute) | ASR Compute (NIM only) |
|------|--------------------------|------------------------|
| Baseline | ~0.5-1s | **~50-100ms** |
| Heavy | ~4-8s | **~50-150ms** (should stay stable!) |

The ASR compute should remain stable under load - only queue time increases.

---

## Problem Statement

Current latency measurements bundle **queue wait time** and **compute time** together:

```python
# Current measurement (worker.py)
result.asr_latency = timestamps.final_transcript_event - timestamps.first_audio_sent
#                  = queue_wait + compute + endpointing (ALL MIXED!)
```

### Why This Matters

Under 50 concurrent users, if ASR NIM processes ~2.5 req/sec:
- **Expected queue wait**: ~4-8 seconds per request
- **Actual ASR compute**: ~50-150ms
- **Observed "6.2x ASR latency increase"**: Mostly queue time!

Without separating queue from compute, we **cannot diagnose**:
- Is the NIM overloaded? (queue growing)
- Is the model slower? (compute increasing)  
- Do we need more replicas? (queue-bound)
- Do we need faster GPUs? (compute-bound)

---

## Solution: Query Prometheus (Server-Side Source of Truth)

After brainstorming multiple approaches, the recommended solution is to **query Prometheus directly** for server-side metrics. The Gateway already records accurate timing metrics that are scraped by Prometheus.

### Why Prometheus-Based Approach?

| Aspect | Client-Side Timing | Prometheus Query |
|--------|-------------------|------------------|
| **Negative latencies** | ❌ Possible (network jitter) | ✅ **Impossible** (server timestamps) |
| **Accuracy** | Network + clock skew | Server-measured, authoritative |
| **Already exists** | Need new code | ✅ Gateway already instrumented |
| **GPU metrics** | ❌ Can't access | ✅ DCGM available in same Prometheus |
| **Dashboard consistency** | Different from Grafana | ✅ Same numbers everywhere |

### Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                    PROMETHEUS ARCHITECTURE                       │
│                                                                 │
│  Gateway (Server) - Already instrumented!                       │
│  ┌─────────────────────────────────────────────────────────────┐│
│  │ METRICS.llm_ttft.observe(0.045)      ← server-side timing  ││
│  │ METRICS.e2e_latency.observe(1.2)     ← server-side timing  ││
│  │ METRICS.llm_queue_wait.observe(0.05) ← queue wait time     ││
│  └─────────────────────────────────────────────────────────────┘│
│               │                                                 │
│               ▼ ServiceMonitor scrapes every 30s                │
│  ┌─────────────────────────────────────────────────────────────┐│
│  │  PROMETHEUS                                                  ││
│  │  voice_gateway_llm_ttft_seconds_bucket{le="0.1"} = 1683     ││
│  │  voice_gateway_llm_ttft_seconds_bucket{le="0.5"} = 3890     ││
│  │  voice_gateway_e2e_latency_seconds_bucket{...}              ││
│  │  voice_gateway_llm_queue_wait_seconds_bucket{...}           ││
│  └─────────────────────────────────────────────────────────────┘│
│               │                                                 │
│               ▼ Query at test end                               │
│  ┌─────────────────────────────────────────────────────────────┐│
│  │  load_test.py                                                ││
│  │                                                              ││
│  │  prometheus_metrics = PrometheusMetrics(url)                 ││
│  │  report["latency"] = prometheus_metrics.get_percentiles()   ││
│  │  report["gpu"] = prometheus_metrics.get_gpu_metrics()       ││
│  └─────────────────────────────────────────────────────────────┘│
└─────────────────────────────────────────────────────────────────┘
```

---

## What's Already Implemented

### Gateway Changes ✅ COMPLETE

The Gateway already has all the instrumentation needed:

**1. Queue Wait Histograms** (`metrics.py`):
```python
# Already recording queue wait time
voice_gateway_asr_queue_wait_seconds
voice_gateway_llm_queue_wait_seconds
voice_gateway_tts_queue_wait_seconds
```

**2. Component Latency Histograms** (`metrics.py`):
```python
# Already recording server-side latencies
voice_gateway_e2e_latency_seconds
voice_gateway_asr_latency_seconds
voice_gateway_llm_ttft_seconds
voice_gateway_llm_total_seconds
voice_gateway_tts_latency_seconds
```

**3. Semaphores for Backpressure** (`main.py`):
```python
# Already implemented with configurable limits
self.asr_semaphore = asyncio.Semaphore(ASR_MAX_CONCURRENT)
self.llm_semaphore = asyncio.Semaphore(LLM_MAX_CONCURRENT)
self.tts_semaphore = asyncio.Semaphore(TTS_MAX_CONCURRENT)
```

**4. Per-Request Queue Timing** (`main.py`):
```python
# Queue timing sent via END_OF_TURN event message
timing_message = f"llm_queue_ms={queue_timing['llm_queue_ms']:.1f},..."
```

### ServiceMonitors ✅ COMPLETE

All components are being scraped by Prometheus:

| Component | ServiceMonitor | Metrics Path |
|-----------|---------------|--------------|
| Gateway | `voice-gateway-servicemonitor.yaml` | `/metrics` |
| LLM NIM | `nim-servicemonitor.yaml` | `/v1/metrics` |
| ASR/TTS NIMs | `asr-tts-servicemonitor.yaml` | `/v1/metrics` |

### Available Prometheus Metrics

```promql
# Gateway metrics (source of truth for latencies)
voice_gateway_e2e_latency_seconds_bucket
voice_gateway_asr_latency_seconds_bucket
voice_gateway_llm_ttft_seconds_bucket
voice_gateway_llm_total_seconds_bucket
voice_gateway_tts_latency_seconds_bucket

# Gateway queue metrics (source of truth for queue wait)
voice_gateway_asr_queue_wait_seconds_bucket
voice_gateway_llm_queue_wait_seconds_bucket
voice_gateway_tts_queue_wait_seconds_bucket

# NIM metrics (compute internals)
num_requests_waiting              # NIM internal queue depth
num_requests_running              # Active compute
time_to_first_token_seconds       # LLM TTFT (NIM internal)
request_duration_seconds          # NIM compute time

# GPU metrics (from DCGM exporter)
DCGM_FI_DEV_GPU_UTIL              # GPU utilization %
DCGM_FI_DEV_MEM_COPY_UTIL         # Memory utilization %
```

---

## What's Been Implemented

### Load Test Changes ✅ COMPLETE

**1. `prometheus_metrics.py`** (CREATED):

```python
"""Query Prometheus for server-side metrics."""

import aiohttp
from typing import Dict, Any

class PrometheusMetrics:
    """
    Query Prometheus for authoritative server-side metrics.
    
    Replaces client-side timing calculations with accurate
    server-measured histograms.
    """
    
    def __init__(self, prometheus_url: str = "http://localhost:9090"):
        self.url = prometheus_url
    
    async def get_histogram_percentile(
        self, 
        metric_name: str, 
        percentile: float,
        time_range: str = "5m"
    ) -> float:
        """
        Query Prometheus for histogram percentile.
        
        Example:
            p95 = await metrics.get_histogram_percentile(
                "voice_gateway_llm_ttft_seconds", 0.95
            )
        """
        query = f'histogram_quantile({percentile}, rate({metric_name}_bucket[{time_range}]))'
        return await self._query(query)
    
    async def get_latency_report(self, time_range: str = "5m") -> Dict[str, Any]:
        """Get all latency percentiles for report."""
        metrics = {}
        
        for metric in [
            "voice_gateway_e2e_latency_seconds",
            "voice_gateway_asr_latency_seconds", 
            "voice_gateway_llm_ttft_seconds",
            "voice_gateway_llm_total_seconds",
            "voice_gateway_tts_latency_seconds",
        ]:
            metrics[metric] = {
                "p50": await self.get_histogram_percentile(metric, 0.50, time_range),
                "p95": await self.get_histogram_percentile(metric, 0.95, time_range),
                "p99": await self.get_histogram_percentile(metric, 0.99, time_range),
            }
        
        return metrics
    
    async def get_queue_metrics(self, time_range: str = "5m") -> Dict[str, Any]:
        """Get queue wait time percentiles."""
        metrics = {}
        
        for component in ["asr", "llm", "tts"]:
            metric = f"voice_gateway_{component}_queue_wait_seconds"
            metrics[component] = {
                "p50": await self.get_histogram_percentile(metric, 0.50, time_range),
                "p95": await self.get_histogram_percentile(metric, 0.95, time_range),
                "p99": await self.get_histogram_percentile(metric, 0.99, time_range),
            }
        
        return metrics
    
    async def get_gpu_metrics(self) -> Dict[str, Any]:
        """Get GPU utilization from DCGM exporter."""
        return {
            "gpu_util_mean": await self._query('avg(DCGM_FI_DEV_GPU_UTIL)'),
            "gpu_util_max": await self._query('max(DCGM_FI_DEV_GPU_UTIL)'),
            "mem_util_mean": await self._query('avg(DCGM_FI_DEV_MEM_COPY_UTIL)'),
        }
    
    async def _query(self, promql: str) -> float:
        """Execute PromQL query."""
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{self.url}/api/v1/query",
                params={"query": promql}
            ) as resp:
                data = await resp.json()
                if data["status"] == "success" and data["data"]["result"]:
                    return float(data["data"]["result"][0]["value"][1])
                return 0.0
```

**2. Updated `runner.py`**:
- ✅ Query Prometheus at test end for final metrics
- ✅ Pass metrics to collector via `set_prometheus_metrics()`
- ✅ Fallback to NIM scraper if Prometheus unavailable

**3. Updated `collector.py`**:
- ✅ Use Prometheus data for main report latency sections
- ✅ Client-side data moved to `client_observed` section for debugging
- ✅ Print summary shows data source (Prometheus vs Client-side)

---

## Report Structure

### Main Report (Prometheus-sourced)

```json
{
  "timing_model": {
    "version": "v1.9.2",
    "type": "prometheus_server_side",
    "description": "All latencies from Gateway Prometheus histograms (authoritative)",
    "data_quality": "guaranteed_positive"
  },
  
  "latency": {
    "e2e": {
      "p50_ms": 1180,
      "p95_ms": 2140,
      "p99_ms": 2870,
      "source": "voice_gateway_e2e_latency_seconds"
    },
    "llm_ttft": {
      "p50_ms": 44,
      "p95_ms": 89,
      "p99_ms": 142,
      "source": "voice_gateway_llm_ttft_seconds"
    },
    "tts": {
      "p50_ms": 120,
      "p95_ms": 180,
      "p99_ms": 224,
      "source": "voice_gateway_tts_latency_seconds"
    }
  },
  
  "queue_wait": {
    "llm": {"p50_ms": 20, "p95_ms": 150, "p99_ms": 340},
    "tts": {"p50_ms": 10, "p95_ms": 50, "p99_ms": 90},
    "source": "voice_gateway_*_queue_wait_seconds"
  },
  
  "gpu_utilization": {
    "mean_pct": 72,
    "max_pct": 95,
    "source": "DCGM_FI_DEV_GPU_UTIL"
  }
}
```

### Raw Results File (Client-observed, for debugging)

```json
[
  {
    "request_id": 1,
    "timestamps": {
      "request_start": 1706540400.123,
      "first_llm_token": 1706540400.567,
      "...": "..."
    },
    "client_computed": {
      "e2e_latency": 1.23,
      "llm_ttft": 0.044,
      "note": "Client-side, may have network jitter"
    },
    "server_reported": {
      "llm_queue_ms": 50,
      "tts_queue_ms": 10,
      "source": "END_OF_TURN event"
    }
  }
]
```

---

## Implementation Checklist

### Gateway (Server-Side) ✅ COMPLETE

- [x] Add semaphores for ASR/LLM/TTS concurrency control
- [x] Add queue wait histograms to Prometheus
- [x] Record queue timing in END_OF_TURN event
- [x] ServiceMonitor for Gateway metrics
- [x] ServiceMonitor for ASR/TTS NIMs

### Load Test (Client-Side) ✅ COMPLETE

- [x] Create `prometheus_metrics.py` - Prometheus query client
- [x] Update `runner.py` - Query Prometheus at test end
- [x] Update `collector.py` - Use Prometheus data for main report
- [x] Keep `worker.py` raw data - Save to separate file for debugging (`--save-raw`)
- [x] Add GPU metrics - Query DCGM from Prometheus

---

## Benefits of This Approach

1. **Negative latencies impossible** - Server measures its own timing
2. **Already instrumented** - No new Gateway code needed
3. **Dashboard consistency** - Same numbers in Grafana and load test
4. **GPU metrics included** - DCGM already in Prometheus
5. **Simpler code** - Remove client-side timing complexity
6. **NIM metrics available** - Can include NIM internals too

---

## Deprecated: Previous Approaches

The following approaches were considered but superseded by the Prometheus query approach:

- ~~**Option A**: Gateway Semaphore + Client Timing~~ - Still has client-side jitter
- ~~**Option B**: Direct NIM Scraping~~ - Redundant, NIM already in Prometheus  
- ~~**Option C**: Server Event Enrichment~~ - Overcomplicated
- ~~**Option D**: Trailing Metadata~~ - gRPC complexity, still client timing
- ~~**Option E**: Hybrid Approach~~ - Unnecessary complexity
- ~~**Option F**: NIM Scraper~~ - Never implemented, redundant

The `nim_scraper.py` file was planned but never created. It's no longer needed since NIM metrics flow through existing Prometheus ServiceMonitors.

---

## Files Summary

| File | Status | Purpose |
|------|--------|---------|
| `services/voice-gateway/src/metrics.py` | ✅ Done | Queue + latency histograms |
| `services/voice-gateway/src/main.py` | ✅ Done | Semaphores + queue timing |
| `k8s/observability/voice-gateway-servicemonitor.yaml` | ✅ Done | Gateway → Prometheus |
| `k8s/observability/asr-tts-servicemonitor.yaml` | ✅ Done | NIMs → Prometheus |
| `tests/load/prometheus_metrics.py` | ✅ Done | Query Prometheus API |
| `tests/load/runner.py` | ✅ Done | Integrate Prometheus query |
| `tests/load/collector.py` | ✅ Done | Format Prometheus data |
| `tests/load/load_test.py` | ✅ Done | CLI with `--prometheus-url` |

---

## Related

- [Load Test Metrics v2](./LOAD_TEST_METRICS_V2.md) - Full metrics plan
- [Observability Guide](../OBSERVABILITY.md) - Prometheus/Grafana setup
- [Measurement Problems Analysis](../MEASUREMENT_PROBLEMS_ANALYSIS.md) - Why we need this
