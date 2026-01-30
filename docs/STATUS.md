# Project Status

> **Last Updated**: 2026-01-30  
> **Current Version**: 1.9.2  
> **Versioning**: [Policy](ROADMAP.md#versioning-policy) — Conservative releases, don't bump unnecessarily

Quick reference for what's deployed, what's working, and known limitations.

---

## System Overview

```
┌─────────┐     ┌─────────────────┐     ┌──────────────┐     ┌─────────────────┐     ┌─────────────┐
│  User   │────►│    ASR NIM      │────►│   LLM NIM    │────►│    TTS NIM      │────►│    User     │
│ (Voice) │     │ Parakeet 1.1B   │     │ Qwen 2.5 7B  │     │ Magpie TTS      │     │  (Speaker)  │
└─────────┘     └─────────────────┘     └──────────────┘     └─────────────────┘     └─────────────┘
                        ▲                       │                     ▲
                        └───────────────────────┴─────────────────────┘
                                    Voice Gateway (Orchestrator)
                                              │
                                              ▼
                                    ┌─────────────────┐
                                    │     Redis       │
                                    │ (Session Store) │
                                    └─────────────────┘
```

---

## Working Components ✅

| Component | Status | Details |
|-----------|--------|---------|
| **ASR NIM** | ✅ Working | Parakeet 1.1B RNNT, 25 languages |
| **LLM NIM** | ✅ Working | Qwen 2.5 7B Instruct |
| **TTS NIM** | ✅ Working | Magpie TTS Multilingual |
| **Gateway** | ✅ Working | Python async gRPC with conversation memory |
| **Redis** | ✅ Working | Session store for conversation context (v1.4.0) |
| **K8s Deployment** | ✅ Working | Helm chart, NIM Operator |
| **Mac Client** | ✅ Working | PyAudio test clients (v1, v2, minimal) |

---

## Infrastructure

### Services & Endpoints

| Service | Internal Endpoint | GPU |
|---------|-------------------|-----|
| ASR NIM | `asr-nim:50051` | GPU 1 (A100) |
| TTS NIM | `tts-nim:50051` | GPU 2 (A100) |
| LLM NIM | `qwen-2-5-7b-instruct:8000` | GPU 0 (A100) |
| Gateway | `voice-gateway-gateway:50051` | None |
| Redis | `redis:6379` | None |

### GPU Allocation

```
GPU 0: LLM NIM (Qwen 2.5 7B)    - ~20GB VRAM
GPU 1: ASR NIM (Parakeet 1.1B)  - ~10GB VRAM  
GPU 2: TTS NIM (Magpie)         - ~13GB VRAM
```

### Autoscaling (HPA)

| Component | Min | Max | Trigger |
|-----------|-----|-----|---------|
| Gateway | 1 | 5 | `active_streams > 10` or CPU > 70% |
| LLM NIM | 1 | 2 | `gpu_utilization > 50%` or `requests_waiting > 1` |

---

## Production Features ✅

| Feature | Status | Details |
|---------|--------|---------|
| Resource Limits | ✅ | 50m/500m CPU, 128Mi/512Mi memory |
| Health Probes | ✅ | TCP socket liveness/readiness |
| Graceful Shutdown | ✅ | 10s grace period, SIGTERM handling |
| ConfigMap | ✅ | Runtime tunable (temp, prompt, max_tokens) |
| Pod Disruption Budget | ✅ | Blocks voluntary disruptions |
| Secrets | ✅ | Helm template + existing secret ref |
| Security Context | ✅ | Non-root (UID 1000), read-only FS, drop caps |
| Conversation Memory | ✅ | Redis session store, 5-turn window (v1.4.0) |
| Filler Audio | ✅ | First-Chunk Timeout pattern, 600ms default (v1.5.0) |
| Barge-In Support | ✅ | Hot-Cut pattern with adaptive VAD (v1.6.0) |
| Phrase-Level TTS | ✅ | Smart Heuristic Buffering, ~200ms latency gain (v1.7.0) |
| Queue Timing | ✅ | Semaphores + Prometheus histograms (v1.9.0) |

---

## Performance Benchmarks

Tested 2026-01-04 with load testing framework.

### Latency by Load

| Users | E2E P50 | E2E P95 | Throughput | Success |
|-------|---------|---------|------------|---------|
| 50 | 1,311ms | 1,836ms | 11.1 req/s | 100% ✅ |
| 100 | 3,300ms | 4,000ms | 11.0 req/s | 100% ✅ |
| 150 | 5,712ms | 6,704ms | 10.96 req/s | 100% ✅ |

### Component Latency (50 users)

| Component | P50 | P95 |
|-----------|-----|-----|
| ASR | 1,057ms | - |
| LLM TTFT | 489ms | - |
| LLM Total | 1,335ms | - |
| TTS | 778ms | - |

### Key Finding

**Throughput is GPU-bound at ~11 req/s** regardless of user count. Latency increases with queue depth, but throughput stays constant.

---

## Known Issues

### Issue 1: Echo/Feedback Loop (Speaker Mode)

**Problem**: Mic picks up TTS output when using speakers, creating infinite loop.

**Workaround**: Use headphones.

**Future Fix**: WebRTC AEC or platform-native echo cancellation.

### ~~Issue 2: No Barge-In Support~~ ✅ FIXED in v1.6.0

**Fixed**: Hot-Cut barge-in implemented with adaptive VAD and pre-roll buffer. See [Barge-In Support](guides/features/BARGE_IN_SUPPORT.md).

Users can now speak "Wait, stop..." to interrupt long responses:
- Speaker mutes instantly (~50ms local feedback)
- Pre-roll audio buffer ensures no words are lost
- Adaptive VAD ignores background noise (fans) and transients (door slams)

**Limitation**: Works best with headphones (echo issue with speakers).

### Issue 3: Half-Duplex Architecture

**Problem**: System can't listen while speaking.

**Impact**: Less natural conversation flow.

**Future Fix**: Full-duplex with state machine (long-term).

### ~~Issue 4: No Audio Acknowledgment~~ ✅ FIXED in v1.5.0

**Fixed**: Filler audio implemented with First-Chunk Timeout pattern. See [Filler Audio](guides/features/FILLER_AUDIO_ACKNOWLEDGMENT.md).

Users now hear "Hmm...", "Let me think..." if response takes > 600ms.

### ~~Issue: Stateless Conversations~~ ✅ FIXED in v1.4.0

**Fixed**: Conversation memory implemented with Redis session store. See [ADR-003](decisions/ADR-003-conversation-memory.md).

---

## Observability

### Metrics (Prometheus)

| Metric | Type | Description |
|--------|------|-------------|
| `voice_gateway_asr_latency_seconds` | Histogram | ASR processing time |
| `voice_gateway_llm_ttft_seconds` | Histogram | LLM time to first token |
| `voice_gateway_llm_total_seconds` | Histogram | LLM total generation |
| `voice_gateway_tts_latency_seconds` | Histogram | TTS synthesis time |
| `voice_gateway_e2e_latency_seconds` | Histogram | End-to-end latency |
| `voice_gateway_asr_queue_wait_seconds` | Histogram | ASR queue wait time (v1.9.0) |
| `voice_gateway_llm_queue_wait_seconds` | Histogram | LLM queue wait time (v1.9.0) |
| `voice_gateway_tts_queue_wait_seconds` | Histogram | TTS queue wait time (v1.9.0) |
| `voice_gateway_active_streams` | Gauge | Concurrent streams |
| `voice_gateway_requests_total` | Counter | Request count by status |
| `voice_gateway_filler_sent_total` | Counter | Filler audio sent (by phrase) |
| `voice_gateway_filler_skipped_total` | Counter | Filler skipped (by reason) |

### Dashboards (Grafana)

- **Voice Gateway Dashboard** (custom) with sections:
  - 🎯 HPA Scaling Overview
  - 🖥️ GPU Usage (3 GPUs: LLM, ASR, TTS)
  - ⏱️ Latency & Performance
  - 🎙️ Filler Audio (latency masking stats)
  - 🪙 Token Usage & Optimization

- **Dashboard Variable**: `llm_pod_pattern` - Change LLM model from dropdown

### Ports

| Service | Port | Purpose |
|---------|------|---------|
| Gateway gRPC | 50051 | Main API |
| Gateway Metrics | 8080 | Prometheus scrape |

---

## Client Usage

> ⚠️ **Note**: These test clients are for **development and testing only**. The visual feedback (💭 Thinking... animations) does NOT represent production UX. In production, users need **audio acknowledgment** (filler sounds) since they won't be watching a terminal. See [Filler Audio](guides/features/FILLER_AUDIO_ACKNOWLEDGMENT.md).

```bash
# Development/Debug (shows everything)
uv run test_mic_client.py

# Testing (clean turn-based)
uv run test_mic_client_v2.py

# Demo mode (audio-only, animated states)
uv run test_mic_client_minimal.py
```

---

## Configuration

Key environment variables (via ConfigMap):

| Variable | Default | Description |
|----------|---------|-------------|
| `LLM_TEMPERATURE` | 0.3 | Response randomness |
| `LLM_MAX_TOKENS` | 512 | Max response length |
| `LLM_SYSTEM_PROMPT` | (voice-optimized) | System instructions |
| `ASR_URI` | `asr-nim:50051` | ASR endpoint |
| `TTS_URI` | `tts-nim:50051` | TTS endpoint |
| `LLM_SERVICE_URL` | `http://...:8000/v1` | LLM endpoint |
| `REDIS_URI` | `redis://redis:6379` | Session store endpoint |
| `SESSION_TIMEOUT_SECONDS` | 300 | Session TTL (5 min) |
| `SESSION_MAX_TURNS` | 5 | Conversation history window |
| `FILLER_ENABLED` | true | Enable filler audio |
| `FILLER_PHRASES` | "Hmm...,..." | Filler phrases (comma-separated) |
| `FILLER_SILENCE_TIMEOUT_MS` | 600 | Timeout before sending filler |
| `TTS_PHRASE_LEVEL_ENABLED` | true | Enable phrase-level TTS (v1.7.0) |
| `TTS_STRONG_DELIMITERS` | ".?!।\n" | Always trigger TTS |
| `TTS_WEAK_DELIMITERS` | ",;:" | Conditional TTS triggers |
| `TTS_MIN_WORDS_FOR_WEAK_SPLIT` | 5 | Min words before weak split |
| `QUEUE_TIMING_ENABLED` | true | Enable queue timing (v1.9.0) |
| `ASR_MAX_CONCURRENT` | 8 | ASR semaphore limit |
| `LLM_MAX_CONCURRENT` | 16 | LLM semaphore limit |
| `TTS_MAX_CONCURRENT` | 8 | TTS semaphore limit |

---

## Documentation Index

| Document | Description |
|----------|-------------|
| [ROADMAP.md](ROADMAP.md) | What's next |
| [CHANGELOG.md](../CHANGELOG.md) | Version history |
| [DEPLOYMENT.md](guides/DEPLOYMENT.md) | K8s deployment guide |
| [CLIENT_SETUP.md](guides/CLIENT_SETUP.md) | Client configuration |
| [LOAD_TESTING.md](guides/LOAD_TESTING.md) | Load test framework |
| [LOAD_TEST_METRICS_V2.md](guides/features/LOAD_TEST_METRICS_V2.md) | Metrics improvement plan |
| [PHASE2_QUEUE_COMPUTE_SEPARATION.md](guides/features/PHASE2_QUEUE_COMPUTE_SEPARATION.md) | Queue/compute timing |
| [HPA_DESIGN_ANALYSIS.md](guides/HPA_DESIGN_ANALYSIS.md) | Autoscaling design |
| [VOICE_UX_BEST_PRACTICES.md](guides/VOICE_UX_BEST_PRACTICES.md) | UX guidelines |

