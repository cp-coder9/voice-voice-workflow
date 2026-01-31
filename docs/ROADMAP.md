# Project Roadmap

> **Last Updated**: 2026-01-30  
> **Current Version**: 1.9.2 (Load Test Metrics v2 - Phase 2 Complete)

## Overview

Voice-to-Voice is production-ready with full NIM stack (ASR + LLM + TTS), **conversation memory**, **filler audio acknowledgment**, **barge-in support**, **phrase-level TTS**, and **load test metrics v2 (Prometheus-based)**. Current focus: **telephony interface and production hardening**.

**Status**: See [STATUS.md](STATUS.md) for what's working today.  
**History**: See [CHANGELOG.md](../CHANGELOG.md) for version history.

---

## 🔥 Now (Active Development)

What we're working on right now.

| Feature | Priority | Effort | Detail |
|---------|----------|--------|--------|
| Telephony Interface | 🔴 High | 2-3 days | [→](guides/features/TELEPHONY_INTERFACE.md) |
| Adaptive Response Length | 🟠 High | 0.5 day | [→](guides/features/ADAPTIVE_RESPONSE_LENGTH.md) |

### Why This Next?

**Telephony Interface** - Add phone-based testing alongside existing mic client. Uses open-source stack (FreeSWITCH + Linphone) for realistic telephony simulation on laptop without cellular network.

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
- [x] ~~Load Test Metrics v2 (Phase 1)~~ - ✅ **Done (v1.8.0)** - Event-based timing, negative latency detection
- [x] ~~Load Test Metrics v2 (Phase 2)~~ - ✅ **Done (v1.9.1)** - Prometheus-based metrics, queue/compute separation ([detail](guides/features/PHASE2_QUEUE_COMPUTE_SEPARATION.md))
- [ ] **Grafana Dashboard v2** 🎨 - Polish the "dull" dashboard with advanced visualizations ([detail](#grafana-dashboard-v2-improvements))
- [ ] **Load Test Metrics v2 (Phase 3)** - Token metrics: TTFT, ITL, tokens/sec ([detail](guides/features/LOAD_TEST_METRICS_V2.md#phase-3-token-metrics-p1))
- [ ] **Load Test Metrics v2 (Phase 4)** - Audio normalization: RTFX, latency per second audio ([detail](guides/features/LOAD_TEST_METRICS_V2.md#phase-4-audio-normalization-p1))
- [ ] **Load Test Metrics v2 (Phase 5)** - Percentile distribution: P50/P90/P95/P99 ([detail](guides/features/LOAD_TEST_METRICS_V2.md#phase-5-percentile-distribution-p1))
- [ ] **Load Test Metrics v2 (Phase 6)** - Advanced metrics: first-sentence latency, time-series ([detail](guides/features/LOAD_TEST_METRICS_V2.md#phase-6-advanced-metrics-p2))
- [ ] **Load Test Metrics v2 (Phase 7)** - Quality metrics: WER, MOS estimation ([detail](guides/features/LOAD_TEST_METRICS_V2.md#phase-7-quality-metrics-p1--new))
- [ ] **Load Test Metrics v2 (Phase 8)** - UX latency targets: TTFW, barge-in response ([detail](guides/features/LOAD_TEST_METRICS_V2.md#phase-8-ux-latency-targets-p1--new))
- [ ] **Load Test Metrics v2 (Phase 9)** - Conversation-level metrics: turn completion, barge-in stress ([detail](guides/features/LOAD_TEST_METRICS_V2.md#phase-9-conversation-level-metrics-p2--new))
- [ ] Endurance testing (4-8 hour runs) - Ready with Load Test Metrics v2
- [ ] Component isolation tests - ASR, LLM, TTS benchmarked separately
- [ ] Failure injection (chaos engineering)
- [ ] **HPA scaling behavior tests** - Validate error rates during scale-up/down events
- [ ] **Barge-in "Mute & Collect" tests** - Validate full sentence capture, zombie voice prevention, hand-off gap elimination
- [ ] GPU metrics correlation - Link latency to GPU utilization/memory (available via Prometheus DCGM)
- [ ] Time-series analysis - Latency over ramp-up for HPA tuning

---

## ✅ Done (Recent)

Completed in last 30 days. Full history in [CHANGELOG.md](../CHANGELOG.md).

| Version | Date | Highlights |
|---------|------|------------|
| **1.9.1** | 2026-01-30 | Load Test Metrics v2 Phase 2 Complete: Prometheus-based metrics, queue/compute separation, GPU metrics ([Feature](guides/features/PHASE2_QUEUE_COMPUTE_SEPARATION.md)) |
| 1.9.0 | 2026-01-30 | Load Test Metrics v2 Phase 2 Gateway: Semaphores, queue histograms, ServiceMonitors |
| 1.8.0 | 2026-01-29 | Load Test Metrics v2 Phase 1: Event-based timing, negative latency detection, `TRANSCRIPT_FINAL` event |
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

### ✅ Load Test Measurement System — Fixed (v1.9.1)

**Discovered**: 2026-01-29 during analysis of exp1_baseline_heavy_v2.json  
**Status**: ✅ Complete

#### Problem (Fixed)

The load test measurement system had fundamental flaws that are now resolved:

| Bug | Status | Solution |
|-----|--------|----------|
| **Negative latencies** | ✅ Fixed | Query Prometheus (server-side) instead of client timestamps |
| **Queue ≠ Compute** | ✅ Fixed | Queue histograms in Gateway, queried via Prometheus |
| **Missing metrics** | ✅ Fixed | GPU metrics from DCGM exporter via Prometheus |
| **No percentiles** | ✅ Fixed | Server-side histograms provide accurate percentiles |

#### Solution Implemented (v1.9.1)

- `prometheus_metrics.py` - Query Prometheus API for server-side histograms
- Server-side metrics are source of truth (never negative)
- Client-side data saved for debugging (`--save-raw`)
- GPU metrics from DCGM exporter
- CLI flags: `--prometheus-url`, `--no-prometheus`

📋 **[Implementation Details](guides/features/PHASE2_QUEUE_COMPUTE_SEPARATION.md)**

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

## 🎨 Grafana Dashboard v2 Improvements {#grafana-dashboard-v2-improvements}

**Problem**: Current dashboard is functional but "dull" — shows metrics but lacks visualization patterns that make bottleneck diagnosis intuitive.

**Effort**: 0.5-1 day | **Priority**: 🟢 Medium

### What's Missing

| Gap | Current | Target |
|-----|---------|--------|
| **Latency Waterfall** | Separate panels per component | Stacked bar showing ASR→LLM→TTS breakdown like NVIDIA's 993ms SOL |
| **Heatmaps** | Time-series lines only | Latency distribution heatmap (spot bimodal patterns, tail latencies) |
| **SLO Burn-down** | No SLO tracking | Red/yellow/green panels with "budget remaining" for P95 < 2s |
| **Test Run Annotations** | Manual correlation | Auto-annotate load test start/end from Prometheus |
| **UX Score Panel** | No aggregate metric | Single 0-100 score: TTFW + turn latency + barge-in response |
| **Queue vs Compute Split** | Combined latency only | Side-by-side: queue wait vs actual compute per component |
| **Comparison View** | No baselines | "vs last test" or "vs baseline" delta visualization |

### Quick Wins (Copy-Paste Ready)

**1. Latency Heatmap** — Spot bimodal distributions instantly:
```promql
sum(rate(voice_gateway_e2e_latency_seconds_bucket[5m])) by (le)
```
- Panel type: Heatmap
- Shows: Hot spots at specific latency buckets under load

**2. Component Waterfall** — Where's the bottleneck?
- Panel type: Bar gauge (horizontal, stacked)
- Queries: P50 of `asr_latency`, `llm_ttft`, `tts_latency`
- Visual: Stacked bar totaling E2E latency

**3. SLO Status Panel**:
```promql
(histogram_quantile(0.95, sum(rate(voice_gateway_e2e_latency_seconds_bucket[5m])) by (le)) < 2) * 100
```
- Panel type: Stat with color thresholds
- Green: P95 < 2s, Yellow: 2-3s, Red: >3s

**4. Load Test Annotations**:
```promql
changes(voice_gateway_requests_total[5m]) > 10
```
- Use Grafana annotations API to mark test windows

### Reference Dashboards

- [Grafana E2E Latency Heatmap Example](https://grafana.com/grafana/dashboards/14321)
- [SLO Dashboard Pattern](https://grafana.com/blog/2020/02/20/how-to-use-grafana-slos/)
- [NVIDIA Riva Dashboard](https://docs.nvidia.com/deeplearning/riva/user-guide/docs/monitoring.html)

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
| Load Test Metrics v2 (Phase 1) | ✅ Done (v1.8.0) | [LOAD_TEST_METRICS_V2.md](guides/features/LOAD_TEST_METRICS_V2.md) |
| **Load Test Metrics v2 (Phase 2)** | ✅ Done (v1.9.1) | [PHASE2_QUEUE_COMPUTE_SEPARATION.md](guides/features/PHASE2_QUEUE_COMPUTE_SEPARATION.md) |
| Telephony Interface | 🚧 In Progress | [TELEPHONY_INTERFACE.md](guides/features/TELEPHONY_INTERFACE.md) |
| Adaptive Length | 📋 Planned | [ADAPTIVE_RESPONSE_LENGTH.md](guides/features/ADAPTIVE_RESPONSE_LENGTH.md) |
| Voice Prosody | 📋 Planned | [VOICE_PROSODY_WARMTH.md](guides/features/VOICE_PROSODY_WARMTH.md) |
| Conversational Repairs | 📋 Planned | [CONVERSATIONAL_REPAIRS.md](guides/features/CONVERSATIONAL_REPAIRS.md) |
| Thread Pool Analysis | ✅ Done | [THREAD_POOL_STARVATION_ANALYSIS.md](guides/features/THREAD_POOL_STARVATION_ANALYSIS.md) |
| **Grafana Dashboard v2** | 📋 Planned | [→ Details](#grafana-dashboard-v2-improvements) |

---

## Decision Records

Architecture decisions documented in `docs/decisions/`:

- [ADR-001: NIM Migration](decisions/ADR-001-nim-migration.md) - Why we moved from Riva SDK to NIMs
- [ADR-002: GPU Partitioning](decisions/ADR-002-gpu-partitioning.md) - MIG strategy for GPU efficiency
- [ADR-003: Conversation Memory](decisions/ADR-003-conversation-memory.md) - Redis session store for multi-turn context

---

## Versioning Policy

We follow [Semantic Versioning](https://semver.org/) with a **conservative release cadence**. Don't bump versions unnecessarily.

### Version Rules

| Change Type | Version Bump | Examples |
|-------------|--------------|----------|
| **Breaking changes** | MAJOR (X.0.0) | API changes, protocol changes, removed features |
| **New features** | MINOR (0.X.0) | New endpoints, new metrics, new CLI flags |
| **Bug fixes, docs, refactors** | PATCH (0.0.X) | Bug fixes, doc updates, internal refactors |

### When to Bump

✅ **DO bump version when:**
- Shipping a new feature to production
- Fixing a bug that affects users
- Making breaking changes (rare, requires MAJOR)

❌ **DON'T bump version for:**
- Documentation-only changes
- Internal refactoring (no user-visible changes)
- Adding tests
- Code cleanup
- Multiple related changes in same sprint (batch into one release)

### Release Checklist

1. Batch related changes into single release when possible
2. Update CHANGELOG.md with all changes
3. Update version in docs (ROADMAP.md, STATUS.md)
4. Tag commit: `git tag -a v1.9.2 -m "ASR compute latency from Riva"`

> **Think like a production company**: Users don't care about internal iterations. 
> Version bumps should represent meaningful, shippable increments.

---

## How to Contribute

1. Check **Now** section for active work
2. Pick from **Next** if Now is clear
3. Read the feature detail page before starting
4. Update this roadmap when starting/completing work

