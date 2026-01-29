# Voice Agent Measurement Problems Analysis

> **Last Updated**: 2026-01-29  
> **Related Feature**: [Load Test Metrics v2](features/LOAD_TEST_METRICS_V2.md)  
> **Status**: Analysis Complete, Implementation Planned

---

## Executive Summary

Our current load testing measurement system has **18 identified problems** ranging from critical bugs (negative latencies) to missing industry-standard metrics. This document provides the complete analysis cross-referenced against NVIDIA Riva, NIM benchmarking standards, and industry leaders (ElevenLabs, Deepgram, Sierra AI).

**Key Finding**: The "6.2x ASR latency increase under load" is likely **90% queue wait time, 10% actual compute slowdown**. Without proper metrics separation, we cannot diagnose bottlenecks.

**New Findings (January 2026)**: Added 3 additional problems (16-18) for missing quality metrics (WER/MOS), UX latency targets (TTFW), and conversation-level metrics based on state-of-the-art voice-to-voice evaluation frameworks.

---

## Priority Matrix (Complete)

### 🔴 Critical (P0) — Data Invalid, Must Fix First

| # | Problem | Impact | Industry Source | Fix Effort | Status |
|---|---------|--------|-----------------|------------|--------|
| 1 | **Sequential timing model broken** | Negative latencies (`e2e.min: -8.41s`) make data invalid | NVIDIA PDF, Riva | Medium | 📋 Planned |
| 2 | **Queue vs compute conflated** | Can't diagnose "6.2x ASR latency" (mostly queue wait) | NIM Benchmarking | Medium | 📋 Planned |
| 3 | **E2E anchor points wrong** | Not comparable to industry (transcript→audio vs audio→audio) | Sierra AI, voiceaiandvoiceagents.com | Low | 📋 Planned |

### 🟠 High Priority (P1) — Missing Core Metrics

| # | Problem | Impact | Industry Source | Fix Effort | Status |
|---|---------|--------|-----------------|------------|--------|
| 4 | **No TTFT/ITL token metrics** | Missing LLM characterization | NIM Benchmarking | Low | 📋 Planned |
| 5 | **No first-sentence latency** | Missing UX-critical metric | NVIDIA PDF | Medium | 📋 Planned |
| 6 | **No TTS TTFB separation** | Can't optimize TTS pipeline | Riva TTS docs | Low | 📋 Planned |
| 7 | **No RTFX throughput metric** | Can't compare to real-time baseline | Riva docs | Low | 📋 Planned |
| 8 | **No audio duration normalization** | Results not comparable across tests | Riva docs | Low | 📋 Planned |
| 9 | **No intermediate vs final ASR** | Can't evaluate speculative processing | Riva ASR docs | Medium | 📋 Planned |
| 10 | **No percentile distribution** | Min/max meaningless for SLAs | All sources | Low | 📋 Planned |

### 🟡 Medium Priority (P2) — Context & Correlation

| # | Problem | Impact | Industry Source | Fix Effort | Status |
|---|---------|--------|-----------------|------------|--------|
| 11 | **No GPU/resource metrics** | Missing resource correlation | NIM | Medium | 📋 Planned |
| 12 | **No speculative processing metrics** | Can't evaluate optimization | NVIDIA PDF | Medium | 📋 Planned |
| 13 | **No time-series data** | Can't see degradation patterns, HPA events | Standard practice | Medium | 📋 Planned |
| 14 | **No barge-in metrics in load test** | Feature (v1.6.0) not validated | Internal | Low | 📋 Planned |
| 15 | **No phrase-level TTS metrics** | Feature (v1.7.0) not validated | Internal | Low | 📋 Planned |

### 🔵 Quality & UX Gaps (P1-P2) — State-of-the-Art (NEW)

| # | Problem | Impact | Industry Source | Fix Effort | Status |
|---|---------|--------|-----------------|------------|--------|
| 16 | **No quality metrics (WER/MOS)** | Can't detect ASR/TTS degradation under load | Hamming AI, ITU-T P.808 | Medium | 📋 Planned |
| 17 | **No UX latency targets (TTFW)** | Can't verify <400ms TTFW, <200ms barge-in | Sierra AI, Google | Low | 📋 Planned |
| 18 | **No conversation-level metrics** | Missing turn completion, error recovery rates | 4-Layer QA Framework | Medium | 📋 Planned |

---

## Detailed Problem Descriptions

### Problem 1: Sequential Timing Model Broken (🔴 Critical)

#### Evidence

```json
{
  "e2e": {"min": -8.41, "max": 5.32},
  "llm_ttft": {"min": -9.74, "max": 2.10}
}
```

Negative latencies are mathematically impossible and indicate a fundamental measurement bug.

#### Root Cause

Current code in `worker.py` assumes sequential flow:

```python
# Current (broken) approach
result.llm_ttft = first_llm_token_time - final_transcript_time
# Goes NEGATIVE when LLM starts before ASR finalizes!
```

But the actual pipeline streams aggressively:

```
Reality:
ASR streaming ──────────────────────►
         LLM starts on partial ─────────────►
                    TTS starts on partial ────────►
```

#### Industry Standard (NVIDIA Riva)

NVIDIA Riva explicitly measures:
- `intermediate_latency`: Time to partial transcript (`is_final=false`)
- `final_latency`: Time to complete transcript (`is_final=true`)

These can overlap with downstream components without causing negative values.

#### Fix

Use **event-based timestamps** with absolute times, then compute deltas:

```python
@dataclass
class RequestTimestamps:
    asr_final_transcript: float
    llm_request_sent: float
    llm_first_token: float
    
def compute_llm_ttft(ts: RequestTimestamps) -> float:
    # Always measure from when LLM request was actually sent
    return ts.llm_first_token - ts.llm_request_sent  # Never negative
```

---

### Problem 2: Queue vs Compute Conflated (🔴 Critical)

#### Evidence

User observation:
> "50 users waiting ~4 seconds in queue before starting"
> "6.2x ASR latency increase under load"

But we can't verify this because current measurement:

```python
asr_latency = final_transcript_time - start_time
            = queue_wait + compute + endpointing  # All mixed!
```

#### Root Cause

The "6.2x ASR latency increase" is mostly requests **sitting in queue**, not ASR actually being slower.

At 50 concurrent users:
- If ASR NIM can process ~2.5 requests/second
- And 50 users are all sending requests
- Each request waits ~4 seconds in queue before even starting

#### Industry Standard (NVIDIA NIM)

NVIDIA NIM Benchmarking explicitly defines:

```
TTFT = queue_time + prefill_time + first_token_generation
```

Each component is measured and reported separately.

#### Fix

Instrument queue boundaries:

```python
async def process_asr(audio_stream):
    queue_enter_time = time.time()
    
    async with asr_semaphore:  # Wait for GPU slot
        queue_exit_time = time.time()
        
        compute_start = time.time()
        result = await asr_client.transcribe(audio_stream)
        compute_end = time.time()
    
    return {
        "queue_wait_ms": (queue_exit_time - queue_enter_time) * 1000,
        "compute_ms": (compute_end - compute_start) * 1000
    }
```

---

### Problem 3: E2E Anchor Points Wrong (🔴 Critical)

#### Current Definition

From `metrics.py`:
```python
'End-to-end latency from final ASR transcript to first TTS audio chunk'
```

#### Industry Standard Definition

**NVIDIA PDF (SOL breakdown)**:
```
E2E = macOS mic input → macOS speaker output = 993ms
```

**Sierra AI / voiceaiandvoiceagents.com**:
```
TTFA (Time to First Audio) = End of user speech (VAD) → First meaningful TTS audio
```

#### Key Differences

| Anchor Point | Your E2E | Industry E2E |
|--------------|----------|--------------|
| **Start** | `final_transcript` | End of user audio (VAD silence) |
| **End** | `first_audio_time` | First **meaningful** audio (not filler) |
| **Scope** | Ignores client latency | Includes network + jitter buffer |

#### What You're Missing

From NVIDIA PDF, these are NOT in your measurement:
- VAD/endpointing latency: **240-320ms**
- Network round-trip: **40ms jitter buffer + 10ms transit** (each way)
- Client-side audio buffer: **15-40ms**

#### Fix

Measure from actual end of user audio:

```python
e2e_audio_to_audio = tts_first_audio - asr_last_audio_chunk
```

---

### Problem 4: No TTFT/ITL Token Metrics (🟠 High)

#### Missing Metrics

| Metric | Definition | Current Status |
|--------|------------|----------------|
| **TTFT** | Time to First Token = queue + prefill + first_token | ❌ Broken (negative) |
| **ITL** | Inter-Token Latency = avg time between consecutive tokens | ❌ Not measured |
| **Generation Time** | First token → last token | ❌ Not measured |
| **Tokens/Second** | Output tokens / generation time | ❌ Not measured |

#### Why ITL Matters for Voice

From NVIDIA PDF, at 160 streams:
- TTFT barely changes: 44ms → 50ms (1.1x)
- But **total throughput collapses** (audio breaks observed)

This is because ITL degrades under load even when TTFT stays stable. If ITL > 100ms, TTS audio will **stutter** because it can't buffer fast enough.

#### Fix

Track token timestamps during streaming:

```python
async def stream_llm(prompt: str):
    token_times = []
    
    async for chunk in llm_client.chat(prompt):
        token_times.append(time.time())
        yield chunk
    
    # Calculate ITL
    if len(token_times) > 1:
        itls = [token_times[i+1] - token_times[i] for i in range(len(token_times)-1)]
        metrics.itl_avg = statistics.mean(itls) * 1000
        metrics.itl_p99 = sorted(itls)[int(len(itls) * 0.99)] * 1000
```

---

### Problem 5: No First-Sentence Latency (🟠 High)

#### Evidence from NVIDIA PDF

| Metric | 1 Stream | 160 Streams | Degradation |
|--------|----------|-------------|-------------|
| LLM TTFT | 44ms | 50ms | 1.1x |
| **LLM 1st Sentence** | **190ms** | **224ms** | 1.2x |
| ASR Compute | 53ms | 155ms | 2.9x |

#### Why This Matters

Users perceive **first complete sentence**, not first token:
- A 50ms TTFT means nothing if first sentence takes 224ms
- Your filler audio feature (v1.5.0) triggers based on this timing
- UX research shows users wait for semantic content, not raw audio

#### Current Gap

You measure:
- `llm_ttft`: Time to first token (but broken)
- `tts_latency`: First audio chunk

You don't measure:
- Time to first **complete sentence** in audio

#### Fix

```python
def compute_first_sentence_latency(ts: RequestTimestamps, llm_output: str) -> float:
    # Find first sentence boundary
    first_sentence_end = find_sentence_boundary(llm_output)
    
    # Time when TTS has audio ready for first sentence
    tokens_for_first_sentence = count_tokens(llm_output[:first_sentence_end])
    estimated_tts_ready = ts.llm_first_token + (tokens_for_first_sentence * avg_itl) + tts_ttfb
    
    return estimated_tts_ready - ts.asr_last_audio_chunk
```

---

### Problem 6: No TTS TTFB Separation (🟠 High)

#### Current Measurement

```python
result.tts_latency = first_audio_time - first_llm_token_time
```

This conflates:
- TTS queue time
- TTS synthesis TTFB (time to first audio byte)
- Network delivery time

#### Industry Standard (NVIDIA Riva TTS)

```json
{
  "tts_ttfb_ms": 120,      // First audio chunk generated
  "tts_total_ms": 1800,    // Full synthesis complete
  "tts_rtfx": 8.5          // Real-time factor
}
```

#### From NVIDIA PDF

TTS TTFB varies by load:
- 1 stream: 144ms
- 160 streams: 171ms

This is a **critical bottleneck indicator** that we're not tracking.

---

### Problem 7: No RTFX Throughput Metric (🟠 High)

#### Definition

```
RTFX = audio_duration_seconds / computation_time_seconds
```

- RTFX > 1 = faster than real-time (good)
- RTFX = 1 = exactly real-time (marginal)
- RTFX < 1 = slower than real-time (bad, will cause underruns)

#### Industry Benchmarks (NVIDIA Riva)

| Component | Typical RTFX |
|-----------|-------------|
| ASR Parakeet 1.1B | 30-100x |
| TTS Magpie | 10-150x |

#### Why This Matters

Without RTFX, you can't answer:
- "Is my ASR fast enough for real-time?"
- "How much headroom do I have before audio underruns?"
- "Which component is the throughput bottleneck?"

---

### Problem 8: No Audio Duration Normalization (🟠 High)

#### Current Output

```json
{"audio_file": "test1.wav"}
```

#### Questions We Can't Answer

- Is 1.2s E2E latency good? (For 1s audio? For 10s audio?)
- How does latency scale with input length?
- What's the per-second overhead?

#### Fix

```json
{
  "input_audio": {
    "duration_ms": 3200,
    "transcript_words": 12
  },
  "normalized_latency": {
    "ms_per_second_of_audio": 375,
    "ms_per_word_transcribed": 100
  }
}
```

---

### Problem 9: No Intermediate vs Final ASR (🟠 High)

#### NVIDIA Riva Distinction

| ASR Event | Measurement |
|-----------|-------------|
| `intermediate_latency` | Time to partial transcript (`is_final=false`) |
| `final_latency` | Time to complete transcript (`is_final=true`) |

#### Why This Matters

From NVIDIA PDF (Speculative Speech Processing):
- Without speculative: **1200ms**
- With speculative (uses intermediate): **900ms** (25% faster!)

If you implement speculative processing, you need to measure:
- How often intermediate differs from final (accuracy)
- Latency savings from using intermediate
- Wasted compute on wrong predictions

---

### Problem 10: No Percentile Distribution (🟠 High)

#### Current Output

```json
{"min": 0.52, "max": 5.32, "mean": 1.24}
```

#### Problems

| Stat | Issue |
|------|-------|
| `min` | Single outlier, not actionable |
| `max` | Single outlier, not actionable |
| `mean` | Skewed by outliers, hides distribution |

#### Industry Standard

```json
{
  "p50": 1.18,   // Median (typical experience)
  "p90": 1.89,   // 90th percentile
  "p95": 2.14,   // SLA threshold often set here
  "p99": 2.87    // Worst 1% experience
}
```

#### Why This Matters

- **P99 reveals tail latency** — the worst experiences that cause user complaints
- **P95 vs P50 gap** — shows consistency (small gap = predictable)
- **SLA tracking** — "99% of requests < 2s" requires percentiles

---

### Problem 11: No GPU/Resource Metrics (🟡 Medium)

#### Missing Correlation

Current output has no resource data:

```json
{
  "latency": {...},
  // No GPU data!
}
```

#### What We Need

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

#### Why This Matters

Can't diagnose if latency is from:
- **GPU saturation** (compute bound) → need more GPUs
- **Queue buildup** (request bound) → need better batching
- **Memory pressure** (KV cache) → need smaller context or more VRAM

---

### Problem 12: No Speculative Processing Metrics (🟡 Medium)

#### From NVIDIA PDF

```
Without speculative: 1200ms
With speculative: 900ms (25% improvement)
```

#### If/When Implemented, Need

```json
{
  "speculative_processing": {
    "enabled": true,
    "speculation_hit_rate": 0.85,
    "wasted_compute_ms": 45,
    "net_latency_saved_ms": 300
  }
}
```

---

### Problem 13: No Time-Series Data (🟡 Medium)

#### Current Output

Single aggregate snapshot — can't see changes over time.

#### What We Need

```json
{
  "time_series": {
    "interval_seconds": 10,
    "data": [
      {"t": "00:00", "users": 5, "e2e_p50": 420, "errors": 0},
      {"t": "00:30", "users": 25, "e2e_p50": 780, "errors": 0},
      {"t": "01:00", "users": 50, "e2e_p50": 1240, "errors": 3}
    ]
  }
}
```

#### Why This Matters

Reveals:
- **HPA scaling events** — latency spikes when pods are warming up
- **Cold start impact** — first requests vs steady state
- **Gradual degradation** — memory leaks, connection exhaustion
- **Ramp-up behavior** — how system handles load increase

---

### Problem 14: No Barge-In Metrics in Load Test (🟡 Medium)

#### Feature Exists (v1.6.0)

You have Prometheus metrics:
```python
self.barge_in_count = Counter(...)
self.barge_in_latency = Histogram(...)
self.barge_in_preroll_bytes = Histogram(...)
```

#### Load Test Gap

Load test doesn't:
- Exercise barge-in scenarios
- Capture barge-in metrics in JSON output
- Validate Hot-Cut pattern under load

---

### Problem 15: No Phrase-Level TTS Metrics (🟡 Medium)

#### Feature Exists (v1.7.0)

You have Prometheus metrics:
```python
self.tts_phrase_length_words = Histogram(...)
self.tts_phrase_trigger = Counter(...)
self.tts_phrases_per_turn = Histogram(...)
```

#### Load Test Gap

Load test doesn't capture:
- Phrases per turn distribution
- First phrase latency vs subsequent phrases
- Trigger type breakdown (strong/weak/flush)

---

### Problem 16: No Quality Metrics (WER/MOS) (🔵 P1) — NEW

#### Evidence from Industry Standards

**4-Layer QA Framework** (Hamming AI, validated on 1M+ production calls):
- Infrastructure metrics alone are insufficient
- "Great ASR accuracy doesn't guarantee proper intent understanding"
- Must track quality degradation under load

**Industry Benchmarks:**

| Metric | Target | Description |
|--------|--------|-------------|
| **WER** | <5% clean, <10% noisy | Word Error Rate for ASR |
| **MOS** | >4.0 | Mean Opinion Score for TTS (1-5 scale) |
| **SER** | <10% | Sentence Error Rate |

#### Current Gap

We measure latency but not quality:
- No way to detect ASR accuracy degradation under load
- No way to detect TTS quality degradation (artifacts, robotic sound)
- Can have fast but wrong responses

#### Why This Matters

Under heavy load:
- ASR NIM may produce worse transcripts (more errors)
- TTS NIM may produce audio artifacts (clicks, unnatural pauses)
- Current metrics would show "good latency" but users experience quality issues

#### Fix

```python
@dataclass
class QualityMetrics:
    # ASR quality
    word_error_rate: float      # WER = (S + I + D) / N
    character_error_rate: float # CER for fine-grained analysis
    
    # TTS quality (automated estimation)
    mos_estimate: float         # 1-5 scale using NISQA
    audio_artifacts_count: int  # Detected glitches
```

**Implementation**: Use `jiwer` library for WER, `NISQA` model for MOS estimation.

---

### Problem 17: No UX Latency Targets (TTFW) (🔵 P1) — NEW

#### Evidence from Industry Standards

**Sierra AI / Google Voice UX**:

| Metric | Target | User Perception |
|--------|--------|-----------------|
| **TTFW** | <400ms | "Instant" response feeling |
| **Turn Latency P95** | <2s | Natural conversation flow |
| **Barge-In Response** | <200ms | Agent feels interruptible |

#### Current Gap

We measure Time to First Audio (TTFA) but not Time to First Word (TTFW):
- TTFA includes silence, filler audio ("Hmm...")
- TTFW is what users actually perceive
- No target thresholds to validate against

#### Why This Matters

User experience research shows:
- Users perceive first **meaningful word**, not first audio byte
- 400ms TTFW is the threshold for "instant" feeling
- 200ms barge-in response is the threshold for "interruptible" feeling

#### Fix

```python
@dataclass
class UXLatencyTargets:
    ttfw_ms: float              # Time to First Word (not first audio)
    ttfw_target_met: bool       # < 400ms
    barge_in_response_ms: float # Time to stop playback
    barge_in_target_met: bool   # < 200ms
    overall_ux_score: float     # 0-100 composite score
```

---

### Problem 18: No Conversation-Level Metrics (🔵 P2) — NEW

#### Evidence from Industry Standards

**4-Layer QA Framework** measures:
1. Infrastructure (latency) ✅ We have this
2. Agent Execution (accuracy) ❌ Partially missing
3. User Reaction (satisfaction) ❌ Missing
4. Business Outcome (completion) ❌ Missing

#### Current Gap

We measure turn-level latency but not conversation-level success:
- Turn completion rate (did we respond?)
- Empty response rate (silent failures)
- Error recovery time (resilience)
- Barge-in success under load (v1.6.0 untested)

#### Why This Matters

A system can have:
- Good P50 latency but high error rate
- Fast responses but frequent empty responses
- Working barge-in at baseline but failing under load

Without conversation-level metrics, we can't detect these issues.

#### Fix

```python
@dataclass
class ConversationMetrics:
    turn_completion_rate: float     # % turns with valid response
    empty_response_rate: float      # % turns with no audio
    error_recovery_time_ms: float   # Time to recover after error
    barge_in_success_rate: float    # % interrupts properly handled
```

---

## Industry Standards Reference

### NVIDIA Voice Agent Performance (Your PDF)

| Stage | Time (ms) |
|-------|-----------|
| macOS mic input | 40 |
| opus encoding | 21 |
| network stacks + transit | 10 |
| packet handling | 2 |
| jitter buffer | 40 |
| opus decoding | 1 |
| **transcription + endpointing** | **300** |
| **LLM TTFB** | **350** |
| sentence aggregation | 20 |
| **TTS TTFB** | **120** |
| opus encoding | 21 |
| packet handling | 2 |
| network stacks + transit | 10 |
| jitter buffer | 40 |
| opus decoding | 1 |
| macOS speaker output | 15 |
| **Total** | **993** |

### NVIDIA NIM LLM Benchmarking

| Metric | Definition |
|--------|------------|
| **TTFT** | Time to First Token = queue + prefill + first_token |
| **ITL** | Inter-Token Latency = avg time between consecutive tokens |
| **Generation Time** | First token → last token |
| **Tokens/Second** | Output tokens / generation time |

Source: [NVIDIA NIM Benchmarking Metrics](https://docs.nvidia.com/nim/benchmarking/llm/latest/metrics.html)

### NVIDIA Riva ASR/TTS

| Metric | Definition |
|--------|------------|
| **Intermediate Latency** | Time to partial transcript (`is_final=false`) |
| **Final Latency** | Time to complete transcript (`is_final=true`) |
| **RTFX** | Real-Time Factor = audio_duration / compute_time |

Source: [NVIDIA Riva ASR Performance](https://docs.nvidia.com/deeplearning/riva/user-guide/docs/asr/asr-performance.html)

### Sierra AI Voice Agent

| Metric | Definition |
|--------|------------|
| **TTFA** | Time to First Audio (end of speech → first meaningful audio) |
| **VAD Latency** | End of speech detection time |
| **Turn-taking Gap** | Silence between user stops and agent starts |

Source: [Sierra AI Voice Latency Blog](https://sierra.ai/blog/voice-latency)

### Quality Metrics Standards (NEW)

| Standard | Metric | Target | Source |
|----------|--------|--------|--------|
| **ITU-T P.808** | MOS | >4.0 | Subjective speech quality evaluation |
| **Hamming AI** | WER | <5% clean | 4-Layer QA Framework |
| **Google Voice UX** | TTFW | <400ms | Conversation design guidelines |
| **Amazon Alexa** | Barge-in | <200ms | Voice design best practices |

### 4-Layer QA Framework (Hamming AI)

| Layer | Metrics | Our Coverage |
|-------|---------|--------------|
| **Infrastructure** | Latency, audio quality, TTS naturalness | ✅ Partial |
| **Agent Execution** | ASR accuracy (WER), intent detection | 🟡 Need WER |
| **User Reaction** | Satisfaction, engagement | ❌ Missing |
| **Business Outcome** | Task completion, error recovery | 🟡 Need turn completion |

Source: [Hamming AI Voice QA Framework](https://hamming.ai/resources/guide-to-ai-voice-agents-quality-assurance)

**Key Insight**: "Tracking 30-50 basic metrics isn't sufficient—you can have great ASR accuracy yet still misunderstand user intent or fail on naturalness."

---

## Implementation Roadmap

See **[Load Test Metrics v2](features/LOAD_TEST_METRICS_V2.md)** for the full implementation plan with:

- Phase 1: Fix Timing Model (Days 1-2)
- Phase 2: Queue vs Compute Separation (Days 2-3)
- Phase 3: Token Metrics (Day 3)
- Phase 4: Audio Normalization (Days 3-4)
- Phase 5: Percentile Distribution (Day 4)
- Phase 6: Advanced Metrics (Day 5)

---

## Related Documents

- [Load Test Metrics v2 Feature Spec](features/LOAD_TEST_METRICS_V2.md) — Implementation plan
- [Load Testing Guide](LOAD_TESTING.md) — Current load testing documentation
- [Observability Guide](OBSERVABILITY.md) — Prometheus/Grafana setup
- [Experiments Log](../EXPERIMENTS.md) — Baseline measurements
- [ROADMAP](../ROADMAP.md) — Project roadmap with this work prioritized

