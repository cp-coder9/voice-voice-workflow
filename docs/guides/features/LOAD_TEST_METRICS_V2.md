# Feature: Load Test Metrics v2 (State-of-the-Art Benchmarking)

**Status**: ✅ Phase 2 Complete  
**Version**: 1.9.2  
**Pattern**: Server-Side Prometheus Metrics (Source of Truth)  
**Effort**: 5-7 days (expanded with quality/UX metrics)  
**Priority**: 🔴 High

---

## ✅ Phase 1 Complete (v1.8.0)

Phase 1 shipped in v1.8.0 with event-based timing model:

- **Event-based timing model** with absolute timestamps
- **`TRANSCRIPT_FINAL` gRPC event** from server for accurate ASR timing
- **`data_quality` validation** - detects and reports negative latencies
- **Component latencies** - e2e, asr, llm_ttft, llm_total, tts breakdown

## ✅ Phase 2 Complete (v1.9.2)

### Gateway Changes ✅ COMPLETE

The Gateway has complete queue/compute instrumentation:

| Component | Status | Description |
|-----------|--------|-------------|
| Semaphores | ✅ Done | `ASR_MAX_CONCURRENT`, `LLM_MAX_CONCURRENT`, `TTS_MAX_CONCURRENT` |
| Queue Histograms | ✅ Done | `voice_gateway_*_queue_wait_seconds` in Prometheus |
| Per-Request Timing | ✅ Done | Queue timing in `END_OF_TURN` event message |
| ServiceMonitors | ✅ Done | Gateway, LLM NIM, ASR/TTS NIMs all scraped |

### Load Test Changes ✅ COMPLETE

The load test now **queries Prometheus** for server-side metrics (source of truth):

| Task | Status | Description |
|------|--------|-------------|
| `prometheus_metrics.py` | ✅ Done | Query Prometheus API for histograms |
| Update `runner.py` | ✅ Done | Query at test end, pass to collector |
| Update `collector.py` | ✅ Done | Use Prometheus data for main report |
| Raw data file | ✅ Done | `--save-raw` flag saves client timestamps for debugging |
| CLI integration | ✅ Done | `--prometheus-url` and `--no-prometheus` flags |

### Why Prometheus-Based?

```
PROBLEM: Client-side timing can produce negative latencies

  Client timestamps:
    processing_event = time.time()   ← when CLIENT receives event
    first_llm_token = time.time()    ← when CLIENT receives token
    llm_ttft = first_llm_token - processing_event  ← CAN BE NEGATIVE!

SOLUTION: Query server-side histograms from Prometheus

  Server records:
    METRICS.llm_ttft.observe(0.045)  ← actual server timing
    → Scraped by Prometheus every 30s
    → Query: histogram_quantile(0.95, voice_gateway_llm_ttft_seconds_bucket)
    → Result: 89ms P95 ← ALWAYS POSITIVE, ACCURATE
```

### Target Report Structure (v2.0)

```json
{
  "timing_model": {
    "version": "v1.9.2",
    "type": "prometheus_server_side",
    "description": "All latencies from Gateway Prometheus histograms",
    "data_quality": "guaranteed_positive"
  },
  "latency": {
    "e2e": {"p50_ms": 1180, "p95_ms": 2140, "p99_ms": 2870},
    "llm_ttft": {"p50_ms": 44, "p95_ms": 89, "p99_ms": 142},
    "tts": {"p50_ms": 120, "p95_ms": 180, "p99_ms": 224}
  },
  "queue_wait": {
    "llm": {"p50_ms": 20, "p95_ms": 150},
    "tts": {"p50_ms": 10, "p95_ms": 50}
  },
  "gpu": {
    "utilization_mean": 72,
    "utilization_max": 95
  }
}
```

> 📋 **Implementation Details**: See [Phase 2 Queue/Compute Separation](./PHASE2_QUEUE_COMPUTE_SEPARATION.md)

> 📊 **Full Analysis**: See [Measurement Problems Analysis](../MEASUREMENT_PROBLEMS_ANALYSIS.md) for the complete 15-problem breakdown with industry references.

---

## Overview

Overhaul the load testing framework to capture state-of-the-art voice agent metrics aligned with NVIDIA Riva, NIM benchmarking standards, and industry leaders (ElevenLabs, Deepgram, Sierra AI). Fixes critical measurement bugs and enables proper bottleneck diagnosis.

### The Problem (Current State)

Current measurement system has fundamental flaws:

1. **Negative latency values** (`e2e.min: -8.41s`, `llm_ttft.min: -9.74s`) — timing model assumes sequential flow but pipeline is streaming
2. **Queue time conflated with compute** — can't distinguish "waiting in queue" from "actual processing"
3. **Missing industry-standard metrics** — no TTFT, ITL, RTFX, intermediate/final latency separation
4. **No audio normalization** — can't compare results across different audio lengths
5. **Only min/max/avg** — missing P50/P90/P95/P99 percentiles for SLA tracking

### Evidence from Load Testing

```
Bug: "50 users, 6.2x ASR latency increase"
Reality: Mostly queue wait time, NOT ASR compute slowdown

Current JSON output:
{
  "e2e": {"min": -8.41, "max": 5.32, "mean": 1.24}  // Negative = broken timing
}
```

### The Solution

Implement streaming-aware instrumentation with proper timestamp capture, queue/compute separation, and industry-standard metrics.

---

## Industry Standards Reference

### NVIDIA Voice Agent Performance (SOL Breakdown)

From the NVIDIA presentation, total voice-to-voice latency of **993ms** breaks down as:

| Stage | Time (ms) | Category |
|-------|-----------|----------|
| macOS mic input | 40 | Client |
| opus encoding | 21 | Client |
| network stacks + transit | 10 | Network |
| packet handling | 2 | Framework |
| jitter buffer | 40 | Framework |
| opus decoding | 1 | Framework |
| **transcription + endpointing** | **300** | **ASR** |
| **LLM TTFB** | **350** | **LLM** |
| sentence aggregation | 20 | Framework |
| **TTS TTFB** | **120** | **TTS** |
| opus encoding | 21 | Client |
| packet handling | 2 | Framework |
| network stacks + transit | 10 | Network |
| jitter buffer | 40 | Framework |
| opus decoding | 1 | Framework |
| macOS speaker output | 15 | Client |

**Key insight**: We must measure ASR (300ms), LLM (350ms), and TTS (120ms) **separately** with queue vs compute breakdown.

### NVIDIA NIM LLM Benchmarking Metrics

| Metric | Definition | Why It Matters |
|--------|------------|----------------|
| **TTFT** | Time to First Token = queue + prefill + first_token | User-perceived "thinking" time |
| **ITL** | Inter-Token Latency = avg time between consecutive tokens | Streaming smoothness for TTS |
| **Generation Time** | First token → last token | Total LLM processing |
| **Tokens/Second** | Output tokens / generation time | Throughput under load |

### NVIDIA Riva ASR Metrics

| Metric | Definition | Why It Matters |
|--------|------------|----------------|
| **Intermediate Latency** | Time to partial transcript (`is_final=false`) | Enables speculative processing |
| **Final Latency** | Time to complete transcript (`is_final=true`) | When ASR is truly "done" |
| **RTFX** | Real-Time Factor = audio_duration / compute_time | Throughput (RTFX > 1 = faster than real-time) |

### Sierra AI Voice Agent Metrics

| Metric | Definition | Why It Matters |
|--------|------------|----------------|
| **TTFA** | Time to First Audio (end of speech → first meaningful audio) | Primary UX metric |
| **VAD Latency** | End of speech detection time | Affects conversational feel |
| **Turn-taking Gap** | Silence between user stops and agent starts | "Naturalness" indicator |

---

## Phase 1: Fix Timing Model (P0)

### Problem: Sequential Assumption vs Streaming Reality

Current code assumes:
```
ASR complete (T1) → LLM starts (T2) → TTS starts (T3)
LLM_TTFT = T2 - T1  // Can go negative when T2 < T1!
```

Reality with speculative processing:
```
ASR streaming ──────────────────────►
         LLM starts on partial ─────────────►
                    TTS starts on partial ────────►
```

### Solution: Event-Based Timestamps

Capture absolute timestamps for each event, then compute deltas correctly:

```python
@dataclass
class RequestTimestamps:
    """Absolute timestamps for all pipeline events."""
    
    # Request lifecycle
    request_start: float          # When request entered gateway
    request_end: float            # When response complete
    
    # ASR events
    asr_first_audio_chunk: float  # First audio chunk received
    asr_last_audio_chunk: float   # Last audio chunk (user stopped speaking)
    asr_first_intermediate: float # First partial transcript
    asr_final_transcript: float   # Final transcript (is_final=true)
    
    # LLM events
    llm_request_sent: float       # When LLM request submitted
    llm_first_token: float        # First token received (TTFT end)
    llm_last_token: float         # Last token received
    
    # TTS events
    tts_first_request: float      # First TTS synthesis request
    tts_first_audio: float        # First audio chunk generated (TTFB)
    tts_last_audio: float         # Last audio chunk
    
    # Client events (if measurable)
    client_audio_playback: float  # When client started playing audio
```

### Computed Latencies (Always Positive)

```python
def compute_latencies(ts: RequestTimestamps) -> dict:
    return {
        # E2E (industry standard definition)
        "e2e_audio_to_audio": ts.tts_first_audio - ts.asr_last_audio_chunk,
        
        # ASR breakdown
        "asr_streaming_duration": ts.asr_last_audio_chunk - ts.asr_first_audio_chunk,
        "asr_endpointing": ts.asr_final_transcript - ts.asr_last_audio_chunk,
        "asr_total": ts.asr_final_transcript - ts.asr_first_audio_chunk,
        
        # LLM breakdown  
        "llm_queue_wait": ts.llm_first_token - ts.llm_request_sent - prefill_time,
        "llm_ttft": ts.llm_first_token - ts.llm_request_sent,
        "llm_generation": ts.llm_last_token - ts.llm_first_token,
        "llm_total": ts.llm_last_token - ts.llm_request_sent,
        
        # TTS breakdown
        "tts_ttfb": ts.tts_first_audio - ts.tts_first_request,
        "tts_total": ts.tts_last_audio - ts.tts_first_request,
        
        # Pipeline overlap (for speculative processing)
        "asr_llm_overlap": max(0, ts.asr_final_transcript - ts.llm_request_sent),
        "llm_tts_overlap": max(0, ts.llm_last_token - ts.tts_first_request),
    }
```

---

## Phase 2: Queue vs Compute Separation (P0) — Prometheus-Based

### Problem: Can't Diagnose "6.2x ASR Latency Increase"

Current measurement bundles everything:
```
asr_latency = final_transcript_time - start_time
            = queue_wait + compute + endpointing (all mixed!)
```

### Solution: Query Prometheus Server-Side Metrics ⭐ RECOMMENDED

The Gateway already records all necessary metrics to Prometheus. The load test should **query Prometheus** instead of calculating from client timestamps.

**Available Prometheus Metrics:**
```promql
# Latency histograms (server-side, accurate)
voice_gateway_e2e_latency_seconds_bucket
voice_gateway_asr_latency_seconds_bucket
voice_gateway_llm_ttft_seconds_bucket
voice_gateway_tts_latency_seconds_bucket

# Queue wait histograms (from Gateway semaphores)
voice_gateway_asr_queue_wait_seconds_bucket
voice_gateway_llm_queue_wait_seconds_bucket
voice_gateway_tts_queue_wait_seconds_bucket

# GPU metrics (from DCGM exporter)
DCGM_FI_DEV_GPU_UTIL
```

**Query Example:**
```promql
# Get P95 LLM TTFT during test
histogram_quantile(0.95, rate(voice_gateway_llm_ttft_seconds_bucket[5m]))
```

### Implementation

```python
# tests/load/prometheus_metrics.py (NEW)
class PrometheusMetrics:
    async def get_latency_report(self) -> dict:
        return {
            "e2e": {
                "p50": await self._query_percentile("voice_gateway_e2e_latency_seconds", 0.50),
                "p95": await self._query_percentile("voice_gateway_e2e_latency_seconds", 0.95),
            },
            "llm_ttft": {
                "p50": await self._query_percentile("voice_gateway_llm_ttft_seconds", 0.50),
                "p95": await self._query_percentile("voice_gateway_llm_ttft_seconds", 0.95),
            },
            # ... etc
        }
```

### Report Structure

```json
{
  "latency": {
    "e2e": {"p50_ms": 1180, "p95_ms": 2140, "source": "prometheus"},
    "llm_ttft": {"p50_ms": 44, "p95_ms": 89, "source": "prometheus"},
    "tts": {"p50_ms": 120, "p95_ms": 180, "source": "prometheus"}
  },
  "queue_wait": {
    "llm": {"p50_ms": 20, "p95_ms": 150, "source": "prometheus"},
    "tts": {"p50_ms": 10, "p95_ms": 50, "source": "prometheus"}
  }
}
```

> 📋 **Full Details**: See [Phase 2 Implementation](./PHASE2_QUEUE_COMPUTE_SEPARATION.md)

---

## Phase 3: Token Metrics (P1)

### Missing Metrics

| Metric | Current | Target |
|--------|---------|--------|
| Input tokens | ❌ Not measured | ✅ Per-request prompt tokens |
| Output tokens | ❌ Not measured | ✅ Per-request completion tokens |
| TTFT | ❌ Broken (negative values) | ✅ Accurate queue + prefill + first token |
| ITL | ❌ Not measured | ✅ Inter-token latency |
| Tokens/sec | ❌ Not measured | ✅ Generation throughput |

### Implementation

```python
@dataclass
class LLMMetrics:
    input_tokens: int
    output_tokens: int
    ttft_ms: float           # Time to first token
    itl_ms: float            # Inter-token latency (average)
    generation_time_ms: float
    tokens_per_second: float
    
    @property
    def itl_ms(self) -> float:
        if self.output_tokens <= 1:
            return 0
        return self.generation_time_ms / (self.output_tokens - 1)
    
    @property
    def tokens_per_second(self) -> float:
        if self.generation_time_ms == 0:
            return 0
        return self.output_tokens / (self.generation_time_ms / 1000)
```

### Capture from LLM Stream

```python
async def stream_llm(prompt: str) -> AsyncGenerator[str, None]:
    token_times = []
    first_token_time = None
    
    async for chunk in llm_client.chat(prompt):
        current_time = time.time()
        
        if first_token_time is None:
            first_token_time = current_time
            metrics.llm_ttft = first_token_time - request_sent_time
        
        token_times.append(current_time)
        yield chunk
    
    # Calculate ITL from token timestamps
    if len(token_times) > 1:
        itls = [token_times[i+1] - token_times[i] for i in range(len(token_times)-1)]
        metrics.itl_avg = statistics.mean(itls) * 1000  # Convert to ms
        metrics.itl_p99 = sorted(itls)[int(len(itls) * 0.99)] * 1000
```

---

## Phase 4: Audio Normalization (P1)

### Problem: Can't Compare Results

Without audio duration:
- Is 1.2s E2E latency good? (For 1s audio? For 10s audio?)
- How does latency scale with input length?
- What's the per-second overhead?

### Solution: Track Audio Duration

```python
@dataclass
class AudioMetrics:
    input_duration_ms: float      # User audio length
    output_duration_ms: float     # TTS audio length
    input_transcript_words: int   # Words transcribed
    output_text_words: int        # Words synthesized
    
    @property
    def asr_rtfx(self) -> float:
        """Real-time factor for ASR (higher = faster)"""
        return self.input_duration_ms / self.asr_compute_ms
    
    @property
    def tts_rtfx(self) -> float:
        """Real-time factor for TTS (higher = faster)"""
        return self.output_duration_ms / self.tts_compute_ms
    
    @property
    def latency_per_second_audio(self) -> float:
        """E2E latency normalized by input audio length"""
        return self.e2e_ms / (self.input_duration_ms / 1000)
```

### Report Structure

```json
{
  "audio_metrics": {
    "input_duration_ms": {"p50": 2800, "p95": 5200},
    "output_duration_ms": {"p50": 3200, "p95": 8400},
    "asr_rtfx": 45.2,
    "tts_rtfx": 12.8,
    "latency_per_second_audio_ms": 375
  }
}
```

---

## Phase 5: Percentile Distribution (P1)

### Problem: Min/Max/Avg Hide Reality

Current output:
```json
{"min": 0.52, "max": 5.32, "mean": 1.24}
```

This hides:
- What latency do 95% of users experience?
- What latency do the worst 1% experience?
- Is the distribution skewed or bimodal?

### Solution: Full Percentile Reporting

```python
def compute_percentiles(values: List[float]) -> dict:
    sorted_vals = sorted(values)
    n = len(sorted_vals)
    
    return {
        "count": n,
        "min": sorted_vals[0],
        "max": sorted_vals[-1],
        "mean": statistics.mean(sorted_vals),
        "stddev": statistics.stdev(sorted_vals) if n > 1 else 0,
        "p50": sorted_vals[int(n * 0.50)],
        "p90": sorted_vals[int(n * 0.90)],
        "p95": sorted_vals[int(n * 0.95)],
        "p99": sorted_vals[int(n * 0.99)],
    }
```

### All Metrics Get Percentiles

```json
{
  "e2e": {"p50": 1180, "p90": 1890, "p95": 2140, "p99": 2870},
  "asr_compute": {"p50": 53, "p90": 85, "p95": 105, "p99": 155},
  "llm_ttft": {"p50": 44, "p90": 72, "p95": 89, "p99": 142},
  "tts_ttfb": {"p50": 120, "p90": 165, "p95": 180, "p99": 224}
}
```

---

## Phase 6: Advanced Metrics (P2)

### First-Sentence Latency

From NVIDIA PDF: TTFT (44-50ms) vs First Sentence (190-224ms)

> **Note**: See also Phase 7-9 below for additional state-of-the-art metrics including Quality Metrics (WER/MOS), UX Latency Targets, and Conversation-Level Metrics.

```python
def compute_first_sentence_latency(ts: RequestTimestamps, llm_output: str) -> float:
    """Time from end of user speech to first complete sentence synthesized."""
    # Find first sentence boundary in LLM output
    first_sentence_end = find_sentence_boundary(llm_output)
    
    # Compute when TTS would have audio ready for first sentence
    first_sentence_audio_time = estimate_tts_time(llm_output[:first_sentence_end])
    
    return first_sentence_audio_time - ts.asr_last_audio_chunk
```

### Intermediate vs Final ASR

```python
@dataclass  
class ASRMetrics:
    intermediate_latency_ms: float  # Time to first partial (is_final=false)
    final_latency_ms: float         # Time to complete (is_final=true)
    intermediate_accuracy: float    # How much intermediate differed from final
```

### GPU Resource Correlation

```json
{
  "resource_utilization": {
    "asr_gpu_util_%": {"mean": 45, "max": 78},
    "llm_gpu_util_%": {"mean": 72, "max": 95},
    "tts_gpu_util_%": {"mean": 38, "max": 62},
    "llm_kv_cache_%": {"mean": 12, "max": 34}
  }
}
```

### Time-Series Data

```json
{
  "time_series": {
    "interval_seconds": 10,
    "data": [
      {"t": "00:00", "users": 5, "e2e_p50": 420, "rps": 0.8, "errors": 0},
      {"t": "00:30", "users": 25, "e2e_p50": 780, "rps": 1.6, "errors": 0},
      {"t": "01:00", "users": 50, "e2e_p50": 1240, "rps": 2.1, "errors": 3}
    ]
  }
}
```

---

## Phase 7: Quality Metrics (P1) — NEW

> **Industry Standard**: Quality metrics are essential for production voice systems. Leaders like ElevenLabs, Deepgram, and Google measure TTS quality (MOS) and ASR accuracy (WER) continuously.

### Problem: No Quality Degradation Detection

Current metrics only measure latency. Under heavy load:
- ASR accuracy may degrade (missed words, wrong transcriptions)
- TTS quality may degrade (robotic artifacts, prosody resets)
- No way to detect these problems without human listening

### Word Error Rate (WER) for ASR

| Metric | Industry Target | Description |
|--------|-----------------|-------------|
| **WER** | <5% clean, <10% noisy | (Substitutions + Insertions + Deletions) / Total Words |
| **CER** | <2% | Character Error Rate for fine-grained analysis |
| **SER** | <10% | Sentence Error Rate (any error in sentence) |

```python
@dataclass
class ASRQualityMetrics:
    """ASR quality metrics comparing transcript to reference."""
    
    word_error_rate: float      # WER = (S + I + D) / N
    character_error_rate: float # CER for fine-grained analysis
    sentence_error_rate: float  # % of sentences with any error
    
    # Breakdown
    substitutions: int          # Wrong words
    insertions: int             # Extra words
    deletions: int              # Missing words
    total_words: int            # Reference word count
    
    @classmethod
    def from_transcripts(cls, reference: str, hypothesis: str) -> "ASRQualityMetrics":
        """Calculate WER between reference and ASR output."""
        import jiwer  # pip install jiwer
        
        measures = jiwer.compute_measures(reference, hypothesis)
        
        return cls(
            word_error_rate=measures['wer'],
            character_error_rate=jiwer.cer(reference, hypothesis),
            sentence_error_rate=1.0 if measures['wer'] > 0 else 0.0,
            substitutions=measures['substitutions'],
            insertions=measures['insertions'],
            deletions=measures['deletions'],
            total_words=len(reference.split()),
        )
```

### Mean Opinion Score (MOS) for TTS

| Score | Quality Level | Description |
|-------|---------------|-------------|
| **5** | Excellent | Indistinguishable from human |
| **4** | Good | Minor imperfections, clearly understandable |
| **3** | Fair | Noticeable issues but acceptable |
| **2** | Poor | Difficult to understand |
| **1** | Bad | Unintelligible |

**Industry Target**: MOS > 4.0 for production TTS

```python
@dataclass
class TTSQualityMetrics:
    """TTS quality metrics (automated estimation)."""
    
    # Automated MOS estimation (using NISQA or similar)
    mos_estimate: float         # 1-5 scale
    mos_confidence: float       # Confidence in estimate
    
    # Artifact detection
    audio_artifacts_detected: int   # Clicks, pops, glitches
    silence_gaps_detected: int      # Unnatural pauses
    prosody_resets_detected: int    # Phrase boundary issues
    
    # Audio characteristics
    signal_to_noise_ratio_db: float
    speech_rate_wpm: float          # Words per minute
    
    @classmethod
    def from_audio(cls, audio_bytes: bytes, sample_rate: int = 16000) -> "TTSQualityMetrics":
        """Analyze TTS audio quality (requires NISQA or similar model)."""
        # Note: Full implementation requires NISQA model
        # https://github.com/gabrielmittag/NISQA
        
        import numpy as np
        import soundfile as sf
        from io import BytesIO
        
        # Load audio
        audio, sr = sf.read(BytesIO(audio_bytes))
        
        # Basic artifact detection (simplified)
        artifacts = detect_audio_artifacts(audio, sr)
        
        return cls(
            mos_estimate=4.0,  # Placeholder - use NISQA for real estimate
            mos_confidence=0.8,
            audio_artifacts_detected=artifacts['clicks'],
            silence_gaps_detected=artifacts['gaps'],
            prosody_resets_detected=artifacts['resets'],
            signal_to_noise_ratio_db=calculate_snr(audio),
            speech_rate_wpm=calculate_speech_rate(audio, sr),
        )
```

### Quality Metrics Report Structure

```json
{
  "quality_metrics": {
    "asr": {
      "wer": {"mean": 0.032, "p95": 0.089},
      "cer": {"mean": 0.018, "p95": 0.052},
      "ser": 0.15,
      "degradation_under_load": {
        "baseline_wer": 0.028,
        "heavy_load_wer": 0.045,
        "degradation_pct": 60.7
      }
    },
    "tts": {
      "mos_estimate": {"mean": 4.2, "min": 3.1},
      "artifacts_per_turn": {"mean": 0.1, "max": 2},
      "prosody_reset_rate": 0.05,
      "degradation_under_load": {
        "baseline_mos": 4.3,
        "heavy_load_mos": 4.1,
        "degradation_pct": 4.7
      }
    }
  }
}
```

---

## Phase 8: UX Latency Targets (P1) — NEW

> **Industry Standard**: Voice UX research shows users have specific latency expectations. These targets are based on human conversation dynamics and industry benchmarks from Sierra AI, Google, and Amazon Alexa.

### Critical UX Latency Thresholds

| Metric | Target | User Perception |
|--------|--------|-----------------|
| **TTFW (Time to First Word)** | <400ms | "Instant" response feeling |
| **Turn Latency P95** | <2000ms | Natural conversation flow |
| **Barge-In Response** | <200ms | Agent feels "interruptible" |
| **Filler Trigger** | 600ms | Cover for slow responses |
| **End-of-Turn Detection** | <300ms | Natural turn-taking |

### TTFW (Time to First Word)

**Definition**: Time from end of user speech (VAD silence) to first **intelligible word** of agent response.

```python
@dataclass
class UXLatencyMetrics:
    """UX-critical latency metrics with industry targets."""
    
    # Time to First Word (not just first audio chunk)
    ttfw_ms: float              # Target: <400ms
    ttfw_target_met: bool       # ttfw_ms < 400
    
    # Full turn latency (end of speech → end of response)
    turn_latency_ms: float
    turn_latency_p95_target_met: bool  # p95 < 2000ms
    
    # Barge-in responsiveness
    barge_in_response_ms: float  # Target: <200ms
    barge_in_target_met: bool
    
    # End-of-turn detection
    vad_latency_ms: float        # Target: <300ms
    
    @property
    def ux_score(self) -> float:
        """Overall UX score (0-100) based on latency targets."""
        score = 0
        if self.ttfw_target_met:
            score += 40
        if self.turn_latency_p95_target_met:
            score += 30
        if self.barge_in_target_met:
            score += 20
        if self.vad_latency_ms < 300:
            score += 10
        return score
```

### TTFW vs TTFA Distinction

| Metric | Definition | What It Measures |
|--------|------------|------------------|
| **TTFA** | Time to First Audio | First audio byte (may be silence/filler) |
| **TTFW** | Time to First Word | First intelligible speech content |

**Why TTFW matters more**: Users perceive the first meaningful word, not the first audio byte. Filler audio ("Hmm...", "Let me think...") improves perceived latency but TTFW measures actual content delivery.

```python
def calculate_ttfw(timestamps: RequestTimestamps, tts_output: bytes) -> float:
    """
    Calculate Time to First Word.
    
    TTFW = time when first word's audio completes playback
         = tts_first_audio + first_word_duration
    """
    # Estimate first word duration from TTS audio
    first_word_duration_ms = estimate_first_word_duration(tts_output)
    
    ttfw = (timestamps.tts_first_audio - timestamps.asr_last_audio_chunk) * 1000
    ttfw += first_word_duration_ms  # Add time for word to be heard
    
    return ttfw
```

### UX Targets Report Structure

```json
{
  "ux_latency_targets": {
    "ttfw_ms": {
      "p50": 380,
      "p95": 520,
      "target": 400,
      "target_met_pct": 72.5
    },
    "turn_latency_ms": {
      "p50": 1450,
      "p95": 1920,
      "target": 2000,
      "target_met_pct": 96.2
    },
    "barge_in_response_ms": {
      "p50": 145,
      "p95": 210,
      "target": 200,
      "target_met_pct": 89.3
    },
    "vad_latency_ms": {
      "p50": 240,
      "p95": 310,
      "target": 300,
      "target_met_pct": 91.0
    },
    "overall_ux_score": 82.5
  }
}
```

---

## Phase 9: Conversation-Level Metrics (P2) — NEW

> **Industry Standard**: Production voice systems track conversation-level success, not just turn-level latency. This aligns with the 4-Layer QA Framework used by industry leaders.

### Problem: Missing Business-Relevant Metrics

Current metrics focus on infrastructure. Missing:
- Did the conversation complete successfully?
- Did barge-in work correctly under load?
- How often did we send empty responses?
- What's the recovery time after errors?

### Conversation Success Metrics

```python
@dataclass
class ConversationMetrics:
    """Conversation-level success metrics."""
    
    # Turn completion
    turn_completion_rate: float     # % turns with valid audio response
    empty_response_rate: float      # % turns with no audio
    truncated_response_rate: float  # % turns cut off by timeout
    
    # Barge-in success (validates v1.6.0 feature under load)
    barge_in_attempts: int
    barge_in_success_rate: float    # % properly handled interrupts
    barge_in_audio_stopped_in_time: float  # % stopped within 200ms
    
    # Error recovery
    error_rate: float
    mean_recovery_time_ms: float    # Time to recover after error
    consecutive_error_rate: float   # % of errors followed by another error
    
    # Filler audio effectiveness (validates v1.5.0 feature)
    filler_trigger_rate: float      # % turns that triggered filler
    filler_prevented_timeout: float # % of filler turns that got real response
```

### Barge-In Load Test Scenario

Your v1.6.0 barge-in feature has Prometheus metrics but isn't tested under load. Add a scenario:

```python
class TestScenario(Enum):
    # ... existing scenarios ...
    BARGE_IN_STRESS = "barge_in_stress"

SCENARIO_CONFIGS = {
    # ... existing configs ...
    TestScenario.BARGE_IN_STRESS: {
        "max_users": 30,
        "ramp_up_time": 30,
        "hold_time": 180,
        "think_time": 0.5,
        "barge_in_probability": 0.3,  # 30% of turns include interrupt
        "barge_in_timing": "mid_response",  # When to interrupt
    }
}
```

```python
async def _make_request_with_barge_in(self):
    """Make a request that may include a barge-in interrupt."""
    # ... start normal request flow ...
    
    if random.random() < self.config.barge_in_probability:
        # Wait for TTS to start
        await asyncio.sleep(0.5)
        
        # Send barge-in signal
        barge_in_start = time.time()
        await self._send_barge_in(pre_roll_audio=self._record_pre_roll())
        
        # Measure response time
        barge_in_ack_time = await self._wait_for_barge_in_ack()
        
        result.barge_in_response_ms = (barge_in_ack_time - barge_in_start) * 1000
        result.barge_in_success = result.barge_in_response_ms < 200
```

### Conversation Metrics Report Structure

```json
{
  "conversation_metrics": {
    "turn_completion": {
      "total_turns": 889,
      "completed_turns": 882,
      "completion_rate": 0.992,
      "empty_response_rate": 0.003,
      "truncated_response_rate": 0.005
    },
    "barge_in": {
      "total_attempts": 45,
      "successful_interrupts": 42,
      "success_rate": 0.933,
      "response_time_ms": {"p50": 145, "p95": 210},
      "audio_stopped_in_time_rate": 0.893
    },
    "error_recovery": {
      "total_errors": 7,
      "error_rate": 0.008,
      "mean_recovery_time_ms": 1250,
      "consecutive_error_rate": 0.14
    },
    "filler_audio": {
      "trigger_count": 42,
      "trigger_rate": 0.047,
      "prevented_timeout_rate": 0.95
    }
  }
}
```

---

## Target JSON Schema

Complete state-of-the-art output format:

```json
{
  "metadata": {
    "test_id": "exp1_heavy_v2",
    "timestamp": "2026-01-29T14:30:00Z",
    "version": "1.8.0",
    "duration_seconds": 373.6,
    "concurrent_users": 50,
    "total_requests": 889,
    "git_commit": "abc123f"
  },

  "timing_model": {
    "pipeline_mode": "streaming",
    "speculative_processing": false,
    "asr_to_llm_trigger": "final_transcript"
  },

  "summary": {
    "total_requests": 889,
    "successful_requests": 886,
    "failed_requests": 3,
    "success_rate": 0.9966,
    "throughput_rps": 2.38
  },

  "e2e_latency": {
    "description": "End of user audio (VAD) → First TTS audio chunk",
    "unit": "ms",
    "p50": 1180, "p90": 1890, "p95": 2140, "p99": 2870
  },

  "first_sentence_latency": {
    "description": "End of user audio → First complete spoken sentence",
    "unit": "ms",
    "p50": 1450, "p90": 2100, "p95": 2310, "p99": 3120
  },

  "component_breakdown": {
    "asr": {
      "queue_wait_ms": {"p50": 120, "p95": 890, "p99": 1420},
      "compute_ms": {"p50": 53, "p95": 85, "p99": 155},
      "endpointing_ms": {"p50": 240, "p95": 320, "p99": 410},
      "intermediate_latency_ms": {"p50": 45, "p95": 120},
      "final_latency_ms": {"p50": 125, "p95": 280},
      "total_ms": {"p50": 413, "p95": 1295, "p99": 1985},
      "rtfx": 45.2
    },
    "llm": {
      "queue_wait_ms": {"p50": 20, "p95": 150, "p99": 340},
      "ttft_ms": {"p50": 44, "p95": 89, "p99": 142},
      "itl_ms": {"p50": 28, "p95": 65, "p99": 98},
      "first_sentence_ms": {"p50": 190, "p95": 280, "p99": 420},
      "generation_total_ms": {"p50": 1820, "p95": 4210, "p99": 6870},
      "tokens_per_second": 42.3
    },
    "tts": {
      "queue_wait_ms": {"p50": 10, "p95": 50, "p99": 90},
      "ttfb_ms": {"p50": 120, "p95": 180, "p99": 224},
      "total_ms": {"p50": 890, "p95": 1210, "p99": 1540},
      "rtfx": 12.8,
      "phrases_per_turn": {"p50": 3, "p95": 7}
    },
    "framework": {
      "jitter_buffer_ms": 40,
      "packet_handling_ms": 2,
      "network_transit_ms": 10
    }
  },

  "token_metrics": {
    "input_tokens": {"p50": 350, "p95": 485, "p99": 612},
    "output_tokens": {"p50": 35, "p95": 92, "p99": 142},
    "tokens_per_second": 42.3
  },

  "audio_metrics": {
    "input_duration_ms": {"p50": 2800, "p95": 5200},
    "output_duration_ms": {"p50": 3200, "p95": 8400},
    "input_words": {"p50": 12, "p95": 28},
    "output_words": {"p50": 35, "p95": 92},
    "latency_per_second_audio_ms": 375
  },

  "resource_utilization": {
    "asr_gpu_util_%": {"mean": 45, "max": 78},
    "llm_gpu_util_%": {"mean": 72, "max": 95},
    "tts_gpu_util_%": {"mean": 38, "max": 62},
    "llm_kv_cache_%": {"mean": 12, "max": 34}
  },

  "scaling_correlation": [
    {"streams": 1, "e2e_p50": 520, "e2e_p95": 680, "queue_p50": 5},
    {"streams": 32, "e2e_p50": 890, "e2e_p95": 1240, "queue_p50": 85},
    {"streams": 128, "e2e_p50": 1410, "e2e_p95": 2180, "queue_p50": 420}
  ],

  "time_series": [
    {"t": "00:00", "users": 5, "e2e_p50": 420, "rps": 0.8, "errors": 0},
    {"t": "01:00", "users": 50, "e2e_p50": 1180, "rps": 2.3, "errors": 3}
  ],

  "quality_indicators": {
    "filler_audio_sent": 42,
    "truncated_responses": 0,
    "barge_in_events": 0,
    "empty_responses": 0
  },

  "quality_metrics": {
    "asr": {
      "wer": {"mean": 0.032, "p95": 0.089},
      "cer": {"mean": 0.018, "p95": 0.052},
      "ser": 0.15,
      "degradation_under_load": {
        "baseline_wer": 0.028,
        "heavy_load_wer": 0.045,
        "degradation_pct": 60.7
      }
    },
    "tts": {
      "mos_estimate": {"mean": 4.2, "min": 3.1},
      "artifacts_per_turn": {"mean": 0.1, "max": 2},
      "prosody_reset_rate": 0.05
    }
  },

  "ux_latency_targets": {
    "ttfw_ms": {
      "p50": 380, "p95": 520,
      "target": 400, "target_met_pct": 72.5
    },
    "turn_latency_ms": {
      "p50": 1450, "p95": 1920,
      "target": 2000, "target_met_pct": 96.2
    },
    "barge_in_response_ms": {
      "p50": 145, "p95": 210,
      "target": 200, "target_met_pct": 89.3
    },
    "overall_ux_score": 82.5
  },

  "conversation_metrics": {
    "turn_completion": {
      "completion_rate": 0.992,
      "empty_response_rate": 0.003,
      "truncated_response_rate": 0.005
    },
    "barge_in": {
      "success_rate": 0.933,
      "response_time_ms": {"p50": 145, "p95": 210},
      "audio_stopped_in_time_rate": 0.893
    },
    "error_recovery": {
      "error_rate": 0.008,
      "mean_recovery_time_ms": 1250,
      "consecutive_error_rate": 0.14
    }
  },

  "errors": [
    {"type": "DEADLINE_EXCEEDED", "count": 3, "likely_cause": "LLM HPA cold start"}
  ]
}
```

---

## Implementation Checklist

### Phase 1: Fix Timing Model (Days 1-2) ✅ COMPLETE (v1.8.0)
- [x] Create `RequestTimestamps` dataclass with all event timestamps
- [x] Instrument `worker.py` to capture streaming events
- [x] Compute latencies from absolute timestamps (detects negatives)
- [x] Track ASR via server `TRANSCRIPT_FINAL` event
- [x] Add `timing_model` metadata to JSON output
- [x] Add `data_quality` validation section

### Phase 2: Queue vs Compute — Gateway ✅ COMPLETE (v1.9.0)
- [x] Add semaphores for ASR/LLM/TTS concurrency control
- [x] Add queue wait histograms to Prometheus (`voice_gateway_*_queue_wait_seconds`)
- [x] Add queue timing to END_OF_TURN event (per-request debugging)
- [x] ServiceMonitor for Gateway metrics
- [x] ServiceMonitor for ASR/TTS NIMs

### Phase 2: Queue vs Compute — Load Test ✅ COMPLETE (v1.9.1)
- [x] Create `prometheus_metrics.py` - Query Prometheus API
- [x] Update `runner.py` - Query Prometheus at test end
- [x] Update `collector.py` - Use Prometheus data for main report latencies
- [x] Save raw client data to separate file (`--save-raw` flag)
- [x] Add GPU metrics from DCGM exporter

### Phase 3: Token Metrics (Day 3)
- [ ] Capture token timestamps during LLM streaming
- [ ] Calculate ITL (inter-token latency)
- [ ] Count input/output tokens per request

### Phase 4: Audio Normalization (Day 3-4)
- [ ] Track audio file duration in `AudioPool`
- [ ] Calculate RTFX for ASR and TTS
- [ ] Normalize latency by audio duration

### Phase 5: Percentile Distribution (Day 4)
- [ ] Refactor `AggregateStats` to include P50/P90/P95/P99
- [ ] Update JSON output format
- [ ] Update `print_summary()` for console output

### Phase 6: Advanced Metrics (Day 5)
- [ ] First-sentence latency calculation
- [ ] GPU metrics collection (optional)
- [ ] Time-series data capture
- [ ] Scaling correlation tables

### Phase 7: Quality Metrics (Days 5-6) — NEW
- [ ] Integrate `jiwer` library for WER calculation
- [ ] Create reference transcripts for test audio files
- [ ] Implement `ASRQualityMetrics` dataclass
- [ ] Add WER tracking to `RequestResult`
- [ ] (Optional) Integrate NISQA for automated MOS estimation
- [ ] Track quality degradation under load (baseline vs heavy)

### Phase 8: UX Latency Targets (Day 6) — NEW
- [ ] Implement TTFW calculation (first word, not first audio)
- [ ] Add UX target thresholds to config
- [ ] Calculate `target_met_pct` for each metric
- [ ] Implement `ux_score` aggregate metric
- [ ] Add UX targets to `print_summary()` output

### Phase 9: Conversation-Level Metrics (Days 6-7) — NEW
- [ ] Track turn completion/empty response rates
- [ ] Create `barge_in_stress` test scenario
- [ ] Implement barge-in during load test requests
- [ ] Track barge-in response time and success rate
- [ ] Track error recovery time and consecutive errors
- [ ] Track filler audio effectiveness

---

## Files to Modify

### Phase 2 (Queue/Compute) — ✅ Complete

| File | Status | Changes |
|------|--------|---------|
| `services/voice-gateway/src/main.py` | ✅ Done | Semaphores + queue timing |
| `services/voice-gateway/src/metrics.py` | ✅ Done | Queue wait histograms |
| `k8s/observability/asr-tts-servicemonitor.yaml` | ✅ Done | ASR/TTS NIM scraping |
| `tests/load/prometheus_metrics.py` | ✅ Done | Query Prometheus API |
| `tests/load/runner.py` | ✅ Done | Integrate Prometheus queries |
| `tests/load/collector.py` | ✅ Done | Use Prometheus for main report |
| `tests/load/load_test.py` | ✅ Done | CLI with `--prometheus-url` |

### Future Phases

| File | Phase | Changes |
|------|-------|---------|
| `tests/load/worker.py` | Phase 1 ✅ | Event-based timestamps |
| `tests/load/quality.py` | Phase 7 | ASR quality (WER) metrics |
| `tests/load/ux_metrics.py` | Phase 8 | UX latency targets |
| `tests/load/conversation.py` | Phase 9 | Conversation-level metrics |
| `docs/guides/LOAD_TESTING.md` | All | Update documentation |

---

## Testing Plan

### Validate Timing Model Fix
```bash
# Run baseline - verify no negative values
uv run python load_test.py --scenario baseline --output baseline_v2.json
jq '.component_breakdown | .. | numbers | select(. < 0)' baseline_v2.json
# Should return empty (no negative values)
```

### Validate Queue Separation
```bash
# Run heavy load - verify queue time vs compute time
uv run python load_test.py --scenario heavy --output heavy_v2.json
jq '.component_breakdown.asr.queue_wait_ms.p50' heavy_v2.json  # Should be ~seconds
jq '.component_breakdown.asr.compute_ms.p50' heavy_v2.json    # Should be ~50ms
```

### Validate Percentiles
```bash
# Verify P99 > P95 > P90 > P50
jq '.e2e_latency | .p99 > .p95 and .p95 > .p90 and .p90 > .p50' heavy_v2.json
# Should return true
```

### Validate Quality Metrics (Phase 7)
```bash
# Verify WER is calculated and within acceptable range
jq '.quality_metrics.asr.wer.mean < 0.1' heavy_v2.json  # WER < 10%
# Should return true

# Verify no quality degradation under load
jq '.quality_metrics.asr.degradation_under_load.degradation_pct < 100' heavy_v2.json
# Should return true (less than 2x degradation)
```

### Validate UX Targets (Phase 8)
```bash
# Verify TTFW target is being tracked
jq '.ux_latency_targets.ttfw_ms.target_met_pct > 50' heavy_v2.json
# Should return true (>50% meeting 400ms target)

# Verify barge-in response time
jq '.ux_latency_targets.barge_in_response_ms.p95 < 300' heavy_v2.json
# Should return true (P95 < 300ms, ideally < 200ms)
```

### Validate Conversation Metrics (Phase 9)
```bash
# Verify turn completion rate
jq '.conversation_metrics.turn_completion.completion_rate > 0.95' heavy_v2.json
# Should return true (>95% completion)

# Verify barge-in success under load
jq '.conversation_metrics.barge_in.success_rate > 0.80' heavy_v2.json
# Should return true (>80% barge-in success)
```

---

## References

### Latency & Performance
- **NVIDIA Voice Agent Performance** — SOL breakdown, speculative processing benchmarks
- **[NVIDIA NIM LLM Benchmarking](https://docs.nvidia.com/nim/benchmarking/llm/latest/metrics.html)** — TTFT, ITL, generation time definitions
- **[NVIDIA Riva ASR Performance](https://docs.nvidia.com/deeplearning/riva/user-guide/docs/asr/asr-performance.html)** — Intermediate vs final latency, RTFX
- **[NVIDIA Riva TTS Performance](https://docs.nvidia.com/nim/riva/tts/latest/performance.html)** — TTS TTFB, RTFX
- **[Sierra AI Voice Latency](https://sierra.ai/blog/voice-latency)** — TTFA, VAD impact
- **[voiceaiandvoiceagents.com](https://voiceaiandvoiceagents.com/)** — Industry latency breakdown

### Quality Metrics (NEW)
- **[jiwer - Word Error Rate](https://github.com/jitsi/jiwer)** — Python library for WER/CER calculation
- **[NISQA - MOS Estimation](https://github.com/gabrielmittag/NISQA)** — Non-Intrusive Speech Quality Assessment
- **[ITU-T P.808](https://www.itu.int/rec/T-REC-P.808)** — Subjective evaluation of speech quality (MOS standard)
- **[Hamming AI Voice QA Framework](https://hamming.ai/resources/guide-to-ai-voice-agents-quality-assurance)** — 4-Layer QA Framework

### UX & Conversation Metrics (NEW)
- **[Google Voice UX Guidelines](https://developers.google.com/assistant/conversational/design)** — Conversation design best practices
- **[Amazon Alexa Voice Design Guide](https://developer.amazon.com/en-US/docs/alexa/alexa-design/get-started.html)** — Turn-taking and latency expectations
- **[PrecallAI Voice Evaluation Metrics](https://precallai.com/voice-ai-evaluation-metrics)** — Industry KPIs and benchmarks

---

## Related

- [Load Testing Guide](../LOAD_TESTING.md) — Current load testing documentation
- [Observability Guide](../OBSERVABILITY.md) — Prometheus/Grafana setup
- [Experiments Log](../../EXPERIMENTS.md) — Baseline measurements

