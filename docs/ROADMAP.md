# Project Roadmap

> **Last Updated**: 2026-01-29  
> **Current Version**: 1.8.0 (Load Test Metrics v2 - Phase 1)

## Overview

Voice-to-Voice is production-ready with full NIM stack (ASR + LLM + TTS), **conversation memory**, **filler audio acknowledgment**, **barge-in support**, **phrase-level TTS**, and **load test metrics v2 (Phase 1)**. Current focus: **accurate latency measurement and natural conversation improvements**.

**Status**: See [STATUS.md](STATUS.md) for what's working today.  
**History**: See [CHANGELOG.md](../CHANGELOG.md) for version history.

---

## 🔥 Now (Active Development)

What we're working on right now.

| Feature | Priority | Effort | Detail |
|---------|----------|--------|--------|
| **Load Test Metrics v2 (Phase 2)** | 🔴 Critical | 2-3 days | [→](guides/features/LOAD_TEST_METRICS_V2.md) |
| Telephony Interface | 🔴 High | 2-3 days | [→](guides/features/TELEPHONY_INTERFACE.md) |
| Adaptive Response Length | 🟠 High | 0.5 day | [→](guides/features/ADAPTIVE_RESPONSE_LENGTH.md) |

### Why This Next?

**Load Test Metrics v2 Phase 2** - Continue fixing measurement system. Phase 1 (v1.8.0) added:
- ✅ Event-based timing model with `TRANSCRIPT_FINAL` server event
- ✅ Negative latency detection (`data_quality` section)
- ✅ Component latency breakdown (e2e, asr, llm_ttft, tts)

Phase 2 will fix the **root cause** of negative latencies:
- Server-side timestamps to eliminate clock skew
- Queue vs compute separation
- Pure TTS TTFB metric

📊 **[Full Problem Analysis](guides/MEASUREMENT_PROBLEMS_ANALYSIS.md)** — 15 identified problems with Priority Matrix  
🔧 **[Implementation Plan](guides/features/LOAD_TEST_METRICS_V2.md)** — Phase-by-phase fix with target JSON schema

**Telephony Interface** - Add phone-based testing alongside existing mic client. Uses open-source stack (FreeSWITCH + Linphone) for realistic telephony simulation on laptop without cellular network. Both interfaces coexist, connecting to the same Voice Gateway.

**Adaptive Response Length** - Match response verbosity to query complexity. Simple questions get brief answers.

---

## 📅 Next (This Month)

Prioritized backlog. Will pick up after "Now" items complete.

### Natural Conversation

| Feature | Priority | Effort | Detail |
|---------|----------|--------|--------|
| Conversational Repairs | 🟢 Quick | 0.5 day | [→](guides/features/CONVERSATIONAL_REPAIRS.md) |

### Latency Optimization

| Feature | Priority | Effort | Detail |
|---------|----------|--------|--------|
| ~~Pipeline Decoupling~~ | ✅ Done | - | Implemented via Producer-Consumer in v1.5.0 |
| ~~Phrase-level TTS~~ | ✅ Done | - | Implemented via Smart Heuristic Buffering in v1.7.0 |

---

## 🔮 Later (Future)

Ideas and direction. Not committed, order may change.

### Voice Quality
- [ ] Voice Prosody & Warmth ([detail](guides/features/VOICE_PROSODY_WARMTH.md))
- [ ] Echo Cancellation (speaker mode support)
- [ ] Full-Duplex Architecture (listen while speaking)

### Scale & Performance  
- [ ] **LLM Cold Start Optimization** 🔥 - Reduce 6-minute warm-up time ([Issue](#known-issues))
- [ ] Pod Readiness Gate for LLM - Prevent traffic to pods still loading models
- [ ] MIG GPU Partitioning ([ADR-002](decisions/ADR-002-gpu-partitioning.md))
- [ ] gRPC Compression
- [ ] Circuit Breaker

### Production Hardening
- [ ] TLS for gRPC
- [ ] API Authentication  
- [ ] Multi-language (Hindi)
- [ ] OpenTelemetry Tracing
- [ ] Alerting (PagerDuty/Slack)

### Testing & Observability
- [x] ~~Load Test Metrics v2 (Phase 1)~~ - ✅ **Done (v1.8.0)** - Event-based timing, negative latency detection ([detail](guides/features/LOAD_TEST_METRICS_V2.md))
- [ ] Load Test Metrics v2 (Phase 2+) - 🚧 **In Progress** - Server-side timestamps, queue/compute separation
- [ ] Endurance testing (4-8 hour runs) - Requires Load Test Metrics v2
- [ ] Component isolation tests - ASR, LLM, TTS benchmarked separately
- [ ] Failure injection (chaos engineering)
- [ ] **HPA scaling behavior tests** - Validate error rates during scale-up/down events
- [ ] **Barge-in "Mute & Collect" tests** - Validate full sentence capture, zombie voice prevention, hand-off gap elimination
- [ ] GPU metrics correlation - Link latency to GPU utilization/memory
- [ ] Time-series analysis - Latency over ramp-up for HPA tuning

---

## ✅ Done (Recent)

Completed in last 30 days. Full history in [CHANGELOG.md](../CHANGELOG.md).

| Version | Date | Highlights |
|---------|------|------------|
| **1.8.0** | 2026-01-29 | Load Test Metrics v2 Phase 1: Event-based timing, negative latency detection, `TRANSCRIPT_FINAL` event ([Feature](guides/features/LOAD_TEST_METRICS_V2.md)) |
| 1.7.0 | 2026-01-11 | Phrase-level TTS with Smart Heuristic Buffering ([Feature](guides/features/PHRASE_LEVEL_TTS.md)) |
| 1.6.0 | 2026-01-10 | Barge-in support with Hot-Cut pattern ([Feature](guides/features/BARGE_IN_SUPPORT.md)) |
| 1.5.0 | 2026-01-09 | Filler audio with First-Chunk Timeout pattern ([Feature](guides/features/FILLER_AUDIO_ACKNOWLEDGMENT.md)) |
| 1.4.0 | 2026-01-07 | Conversation memory with Redis session store ([ADR-003](decisions/ADR-003-conversation-memory.md)) |
| 1.3.0 | 2026-01-06 | Natural conversation system prompt |
| 1.2.0 | 2026-01-06 | Swap LLM to Qwen 2.5 7B |
| 1.1.1 | 2026-01-05 | Fix PV/PVC, MIG support |
| 1.0.0 | 2026-01-04 | Full NIM stack (Parakeet 1.1B ASR + Magpie TTS) |

---

## ⚠️ Known Issues & Technical Debt {#known-issues}

Issues discovered during testing that need future attention.

### 🔥 Load Test Measurement System Broken (CRITICAL)

**Discovered**: 2026-01-29 during analysis of exp1_baseline_heavy_v2.json  
**Impact**: All load test metrics are unreliable; can't diagnose performance issues

#### Problem

The current load test measurement system has fundamental flaws:

| Bug | Evidence | Root Cause |
|-----|----------|------------|
| **Negative latencies** | `e2e.min: -8.41s`, `llm_ttft.min: -9.74s` | Sequential timing model vs streaming pipeline |
| **Queue ≠ Compute** | "6.2x ASR latency" is mostly queue wait | All latency lumped together |
| **Missing metrics** | No TTFT, ITL, RTFX, token counts | Not aligned with industry standards |
| **No percentiles** | Only min/max/avg | Can't track P95/P99 for SLAs |

#### Why It Matters

Without accurate metrics:
- Can't identify bottlenecks (is it ASR, LLM, or TTS?)
- Can't compare against NVIDIA benchmarks
- Can't set or validate SLAs
- Research experiments are invalid

#### Solution

📊 **[Full Problem Analysis](guides/MEASUREMENT_PROBLEMS_ANALYSIS.md)** — Complete 15-problem breakdown with industry references  
🔧 **[Load Test Metrics v2](guides/features/LOAD_TEST_METRICS_V2.md)** — Implementation plan including:
- Event-based timestamps (never negative)
- Queue vs compute separation
- NVIDIA-standard metrics (TTFT, ITL, RTFX)
- Full percentile distribution

---

### 🔥 LLM Cold Start / Warm-up Time (HIGH PRIORITY)

**Discovered**: 2026-01-11 during v1.7.0 load testing  
**Impact**: Increased error rate (95.4% vs 99.5%) under sustained heavy load

#### Problem

When HPA scales LLM from 1→2 replicas, the new pod takes **~6 minutes** to become ready:

```
17m: LLM HPA scaled 1→2 replicas (GPU util above target)
11m: "Waiting for deployment rollout: 1 of 2 updated replicas are available"
```

During this warm-up period:
- New pod is loading the 7B model into GPU memory
- Kubernetes may route requests to the not-fully-ready pod
- Requests timeout → `DEADLINE_EXCEEDED` errors (31 errors in heavy test)

#### Evidence from Load Test

| Metric | v1.6.0 (no HPA scale) | v1.7.0 (HPA scaled) |
|--------|----------------------|---------------------|
| Success Rate | 98.4% | **95.4%** |
| DEADLINE_EXCEEDED | 11 | **31** |
| LLM Replicas | 1 (stable) | 1→2 (scaled) |

#### Proposed Solutions

1. **Pod Readiness Gate** (Recommended)
   - Configure `readinessProbe` to check model loading status
   - LLM NIM exposes `/health` endpoint - verify it returns healthy only after model is loaded
   - Kubernetes won't route traffic until probe passes

2. **Pre-warming / Warm Pool**
   - Keep a "standby" LLM pod at minimum resources
   - Scale horizontally from warm pool instead of cold start
   - Tradeoff: Higher baseline cost

3. **Graceful Degradation**
   - During scale-up, queue requests instead of routing to new pod
   - Return "please wait" audio if queue is full
   - Tradeoff: Adds complexity

4. **Model Optimization**
   - Use smaller model (3B vs 7B) for faster loading
   - Quantization (INT8/INT4) reduces memory footprint
   - Tradeoff: May affect response quality

#### Next Steps

- [ ] Investigate LLM NIM readiness probe behavior
- [ ] Test if `/health` endpoint waits for model load
- [ ] Consider HPA `behavior.scaleUp.stabilizationWindowSeconds` increase
- [ ] Evaluate warm pool cost vs error rate tradeoff

---

## Feature Detail Pages

All features have detailed implementation specs in `docs/guides/features/`:

| Feature | Status | Page |
|---------|--------|------|
| System Prompt | ✅ Done (v1.3.0) | [CONVERSATIONAL_SYSTEM_PROMPT.md](guides/features/CONVERSATIONAL_SYSTEM_PROMPT.md) |
| Conversation Memory | ✅ Done (v1.4.0) | [CONVERSATION_MEMORY.md](guides/features/CONVERSATION_MEMORY.md) |
| Filler Audio | ✅ Done (v1.5.0) | [FILLER_AUDIO_ACKNOWLEDGMENT.md](guides/features/FILLER_AUDIO_ACKNOWLEDGMENT.md) |
| Barge-In | ✅ Done (v1.6.0) | [BARGE_IN_SUPPORT.md](guides/features/BARGE_IN_SUPPORT.md) |
| Phrase-Level TTS | ✅ Done (v1.7.0) | [PHRASE_LEVEL_TTS.md](guides/features/PHRASE_LEVEL_TTS.md) |
| **Load Test Metrics v2 (Phase 1)** | ✅ Done (v1.8.0) | [LOAD_TEST_METRICS_V2.md](guides/features/LOAD_TEST_METRICS_V2.md) |
| Load Test Metrics v2 (Phase 2+) | 🚧 In Progress | [LOAD_TEST_METRICS_V2.md](guides/features/LOAD_TEST_METRICS_V2.md) |
| Telephony Interface | 🚧 In Progress | [TELEPHONY_INTERFACE.md](guides/features/TELEPHONY_INTERFACE.md) |
| Adaptive Length | 📋 Planned | [ADAPTIVE_RESPONSE_LENGTH.md](guides/features/ADAPTIVE_RESPONSE_LENGTH.md) |
| Voice Prosody | 📋 Planned | [VOICE_PROSODY_WARMTH.md](guides/features/VOICE_PROSODY_WARMTH.md) |
| Conversational Repairs | 📋 Planned | [CONVERSATIONAL_REPAIRS.md](guides/features/CONVERSATIONAL_REPAIRS.md) |
| Thread Pool Analysis | ✅ Done | [THREAD_POOL_STARVATION_ANALYSIS.md](guides/features/THREAD_POOL_STARVATION_ANALYSIS.md) |

---

## Decision Records

Architecture decisions documented in `docs/decisions/`:

- [ADR-001: NIM Migration](decisions/ADR-001-nim-migration.md) - Why we moved from Riva SDK to NIMs
- [ADR-002: GPU Partitioning](decisions/ADR-002-gpu-partitioning.md) - MIG strategy for GPU efficiency
- [ADR-003: Conversation Memory](decisions/ADR-003-conversation-memory.md) - Redis session store for multi-turn context

---

## How to Contribute

1. Check **Now** section for active work
2. Pick from **Next** if Now is clear
3. Read the feature detail page before starting
4. Update this roadmap when starting/completing work

