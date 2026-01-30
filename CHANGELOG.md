# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Version Bump Checklist

When releasing a new version, update **all 4 locations**:

1. `helm/voice-workflow/Chart.yaml` → `version` + `appVersion`
2. `helm/voice-workflow/values.yaml` → `gateway.image` tag
3. `services/voice-gateway/pyproject.toml` → `version`
4. `CHANGELOG.md` → Add release entry below

## [Unreleased]

### Current GPU Configuration
- GPU 0: ASR NIM (13.8 GB / 80 GB)
- GPU 1: TTS NIM (9.6 GB / 80 GB)
- GPU 2: LLM NIM - Qwen 2.5 7B (~20 GB / 80 GB)

---

## [1.9.2] - 2026-01-30

**ASR Compute Latency from Riva** - Add true ASR compute time metric using NVIDIA's `audio_processed` field.

### Added
- **ASR Compute Latency Metric** ([Feature Doc](docs/guides/features/PHASE2_QUEUE_COMPUTE_SEPARATION.md#v192-update-asr-compute-latency-from-riva))
  - New histogram: `voice_gateway_asr_compute_latency_seconds`
  - Source: Riva NIM's `audio_processed` response field
  - Measures **true NIM compute time**, excluding queue wait
  - Based on [NVIDIA voice-agent-examples](https://github.com/NVIDIA/voice-agent-examples) pattern

### How It Works
```python
# Track cumulative audio sent to Riva
audio_duration_counter += len(chunk) / (2 * 1) / sample_rate

# Riva response includes audio_processed (seconds of audio NIM has processed)
compute_latency = audio_duration_counter - result.audio_processed
```

### Why This Matters

| Load | ASR Total (queue+compute) | ASR Compute (NIM only) |
|------|--------------------------|------------------------|
| Baseline | ~0.5-1s | **~50-100ms** |
| Heavy (50 users) | ~4-8s | **~50-150ms** (stable!) |

Now we can **diagnose bottlenecks**:
- If ASR total increases but compute stays flat → Queue-bound (need more replicas)
- If ASR compute increases → Model-bound (need faster GPU or optimization)

### Changed
- **ASR Client** (`clients/asr.py`): Track `audio_duration_counter` and extract `audio_processed` from Riva response
- **Metrics** (`metrics.py`): Added `asr_compute_latency` histogram with NIM-appropriate buckets (25ms-2s)

---

## [1.9.1] - 2026-01-30

**Load Test Metrics v2 (Phase 2 - Load Test)** - Query Prometheus for server-side metrics instead of client timestamps.

### Added
- **Prometheus Metrics Client** (`tests/load/prometheus_metrics.py`)
  - Query Prometheus API for histogram percentiles
  - Get latency metrics: e2e, asr, llm_ttft, llm_total, tts
  - Get queue wait metrics: asr_queue, llm_queue, tts_queue
  - Get GPU metrics from DCGM exporter
  - Automatic time range calculation based on test duration

- **CLI Flags**
  - `--prometheus-url` - Prometheus server URL (default: `http://localhost:9090`)
  - `--no-prometheus` - Disable Prometheus queries (use client-side only)
  - `--save-raw` - Save raw client-side data for debugging

### Changed
- **Runner** (`tests/load/runner.py`): Query Prometheus at test end, pass metrics to collector
- **Collector** (`tests/load/collector.py`): Use Prometheus data for main report, client data in `client_observed` section
- **Report Structure**: New `timing_model.type: "prometheus_server_side"` indicates server-sourced metrics

### Why This Matters

```
PROBLEM: Client-side timing produced negative latencies (impossible!)

  llm_ttft = first_token_time - processing_event_time
           = network_delayed_token - network_delayed_event
           = NEGATIVE (if event arrived late)

SOLUTION: Query server-side histograms from Prometheus

  Server records: METRICS.llm_ttft.observe(0.045)  ← actual timing
  Load test queries: histogram_quantile(0.95, voice_gateway_llm_ttft_seconds_bucket)
  Result: 89ms P95 ← ALWAYS POSITIVE, ACCURATE
```

### Report Structure (v2)
```json
{
  "timing_model": {
    "version": "v1.9.2",
    "type": "prometheus_server_side",
    "data_quality": "guaranteed_positive"
  },
  "latency": {
    "e2e": {"p50_ms": 1180, "p95_ms": 2140},
    "llm_ttft": {"p50_ms": 44, "p95_ms": 89}
  },
  "queue_wait": {
    "llm": {"p50_ms": 20, "p95_ms": 150}
  },
  "gpu": {
    "utilization_mean": 72,
    "utilization_max": 95
  }
}
```

---

## [1.9.0] - 2026-01-30

**Load Test Metrics v2 (Phase 2 - Gateway)** - Add queue/compute separation with semaphores and Prometheus histograms.

### Added
- **Concurrency Semaphores** (`main.py`)
  - `ASR_MAX_CONCURRENT` (default: 8) - Limit concurrent ASR requests
  - `LLM_MAX_CONCURRENT` (default: 16) - Limit concurrent LLM requests  
  - `TTS_MAX_CONCURRENT` (default: 8) - Limit concurrent TTS requests
  - Provides backpressure and enables queue time measurement

- **Queue Wait Histograms** (`metrics.py`)
  - `voice_gateway_asr_queue_wait_seconds` - Time waiting for ASR semaphore
  - `voice_gateway_llm_queue_wait_seconds` - Time waiting for LLM semaphore
  - `voice_gateway_tts_queue_wait_seconds` - Time waiting for TTS semaphore
  - Buckets optimized for queue times: 1ms to 30s

- **Per-Request Queue Timing**
  - Queue timing included in `END_OF_TURN` event message
  - Format: `llm_queue_ms=50.1,tts_queue_ms=10.2,asr_queue_ms=5.0`
  - Enables per-request debugging

- **ServiceMonitors for Prometheus**
  - `k8s/observability/voice-gateway-servicemonitor.yaml` - Gateway metrics
  - `k8s/observability/asr-tts-servicemonitor.yaml` - ASR/TTS NIM metrics
  - All components now scraped by Prometheus

### Configuration
```yaml
config:
  queueTiming:
    enabled: true           # Master switch
    asrMaxConcurrent: "8"   # ASR semaphore limit
    llmMaxConcurrent: "16"  # LLM semaphore limit
    ttsMaxConcurrent: "8"   # TTS semaphore limit
```

### Why Queue/Compute Separation?

Without separation, a "6.2x ASR latency increase" under load could mean:
- ❓ ASR NIM is overloaded (queue growing)
- ❓ ASR model is slower (compute increasing)
- ❓ Need more replicas (queue-bound)
- ❓ Need faster GPU (compute-bound)

With separation:
- ✅ Queue wait: 4-8s (semaphore contention)
- ✅ Compute: 50-150ms (stable - NIM is fine!)
- ✅ Diagnosis: Queue-bound → scale horizontally

---

## [1.8.0] - 2026-01-29

**Load Test Metrics v2 (Phase 1)** - Fix broken measurement system with event-based timing model.

### Added
- **Event-Based Timing Model** ([Feature Doc](docs/guides/features/LOAD_TEST_METRICS_V2.md))
  - `TRANSCRIPT_FINAL` gRPC event type for accurate ASR timing
  - Server emits event when final transcript is confirmed
  - Eliminates client-side timing guesswork

- **Data Quality Validation**
  - `data_quality` section in JSON output
  - `negative_latencies_total` - count of invalid measurements
  - `negative_latencies_by_type` - breakdown by metric (asr, llm_ttft, tts)
  - `data_valid` - boolean flag for overall data integrity

- **Timing Model Metadata**
  - `timing_model` section documents metric definitions
  - `version`, `type`, `description` fields
  - `anchor_points` - explains what each latency measures

- **Component Latency Breakdown**
  - `e2e` - End-to-end: last_audio_sent → first_audio_received
  - `asr` - ASR latency: first_audio_sent → final_transcript_event
  - `llm_ttft` - LLM time-to-first-token: processing_event → first_llm_token
  - `llm_total` - Full LLM generation time
  - `tts` - TTS latency: first_llm_token → first_audio_received

### Changed
- **Proto Definition**: Added `TRANSCRIPT_FINAL = 7` to `EventType` enum
- **Gateway Pipeline**: Emit `TRANSCRIPT_FINAL` event after confirmed ASR transcript
- **Load Test Worker**: Capture absolute timestamps for all pipeline events
- **Load Test Collector**: Generate `timing_model` and `data_quality` sections

### Why This Matters

Previous load tests produced **invalid data**:
```json
// BEFORE (v1.7.0) - Broken timing
{"e2e": {"min": -8.41}, "llm_ttft": {"min": -9.74}}  // Negative = impossible!
```

Now we **detect** these issues:
```json
// AFTER (v1.8.0) - Data quality validation
{
  "data_quality": {
    "negative_latencies_total": 3,
    "negative_latencies_by_type": {"tts": 1, "llm_ttft": 2},
    "data_valid": false  // Flag warns about issues
  }
}
```

### Phase 2 Preview
- Server-side timestamps to **fix** negative latencies (not just detect)
- Queue vs compute separation
- Pure TTS TTFB metric

---

## [1.7.0] - 2026-01-11

**Phrase-Level TTS** - Reduce time-to-first-audio by ~200-300ms using Smart Heuristic Buffering.

### Added
- **Phrase-Level TTS** ([Feature Doc](docs/guides/features/PHRASE_LEVEL_TTS.md))
  - Smart Heuristic Buffering: Split at phrase boundaries, not just sentences
  - Strong delimiters (`.?!।\n`): Always trigger TTS immediately
  - Weak delimiters (`,;:`): Trigger only if buffer ≥ 5 words
  - Abbreviation detection: "Dr.", "Mr.", etc. don't trigger false splits
  - Number preservation: "3.5" and "1,000" stay together
  - Configurable thresholds via Helm values

- **New Metrics**
  - `voice_gateway_tts_phrase_length_words` - Words per TTS phrase (by trigger type)
  - `voice_gateway_tts_phrase_length_chars` - Characters per TTS phrase (by trigger type)
  - `voice_gateway_tts_phrase_trigger_total` - Triggers by type (strong/weak/flush)
  - `voice_gateway_tts_phrases_per_turn` - Phrases generated per conversation turn

### Changed
- **Gateway Pipeline**: Refactored `audio_producer()` with smart heuristic buffering
  - Hierarchical delimiter checking (strong → weak → flush)
  - Abbreviation and number context detection
  - Minimum word threshold for weak delimiter splits

### Configuration
```yaml
config:
  tts:
    phraseLevelEnabled: "true"
    strongDelimiters: ".?!।\n"
    weakDelimiters: ",;:"
    minWordsForWeakSplit: "5"
    abbreviations: "Mr.,Ms.,Dr.,St.,No.,vs.,e.g.,i.e.,U.S.,U.K."
```

### How It Works
```
LLM: "The weather today is sunny, with temperatures around 72 degrees."
                               ^                                      ^
                      Weak split (6 words)              Strong split (sentence end)
                               │                                      │
                               ▼                                      ▼
                         TTS #1 (~200ms earlier)                 TTS #2
```

### The "Prosody Reset" Problem (Mitigated)
- TTS models generate declining pitch curves toward sentence end
- Naive splitting creates choppy, robotic audio
- Smart buffering requires minimum phrase length (5 words) before weak splits
- Abbreviations and numbers are preserved to avoid false splits

### Performance Impact
| Scenario | Before | After | Improvement |
|----------|--------|-------|-------------|
| Medium response | ~800ms | ~500-600ms | **~200ms** |
| Long response | ~1200ms | ~700-900ms | **~300-500ms** |

### Tuning Guide
- `minWordsForWeakSplit: 3` → More splits, better latency, may sound choppy
- `minWordsForWeakSplit: 5` → **Recommended** balance
- `minWordsForWeakSplit: 7+` → Fewer splits, smoother audio, less latency gain

---

## [1.6.0] - 2026-01-10

**Barge-In Support** - Interrupt assistant mid-response using Hot-Cut pattern with adaptive VAD.

### Added
- **Barge-In Support** ([Feature Doc](docs/guides/features/BARGE_IN_SUPPORT.md))
  - Hot-Cut architecture: Client-side control for instant feedback
  - Adaptive VAD: Ignores background noise (fans) and transients (door slams)
  - Pre-roll buffer: ~500ms circular buffer ensures no words are lost
  - Session persistence: Partial responses saved with `[interrupted]` suffix
  - New proto message: `BargeInMessage` with `pre_roll_audio` field
  - New event type: `INTERRUPTED` for clean state transitions

- **New Metrics**
  - `voice_gateway_barge_in_total` - Total barge-in events
  - `voice_gateway_barge_in_latency_seconds` - Detection-to-ack latency
  - `voice_gateway_barge_in_preroll_bytes` - Pre-roll buffer sizes

### Changed
- **Gateway Pipeline**: Added barge-in event handling in consumer loop
  - Checks for barge-in with highest priority (before audio processing)
  - Cancels producer task and drains audio queue on interrupt
  - Injects pre-roll audio into ASR input queue
- **Proto**: Extended `ClientMessage` with `barge_in` field
- **Proto**: Added `INTERRUPTED = 6` to `EventType` enum

### Configuration
```yaml
config:
  bargeIn:
    enabled: true    # Master switch
```

### Client Implementation (Reference)
```python
# Adaptive VAD that ignores noise
noise_floor = (noise_floor * 0.95) + (rms * 0.05)
threshold = noise_floor + 800

# Trigger on sustained speech (~100ms)
if rms > threshold:
    speech_frames += 1
    if speech_frames >= 5:
        trigger_barge_in()
```

### How It Works
```
User speaks during TTS → Client VAD detects → Mute speaker (instant)
                                            → Send BargeInMessage with pre-roll
                                            → Server cancels LLM/TTS
                                            → Server injects pre-roll to ASR
                                            → Server sends INTERRUPTED → LISTENING
                                            → ASR processes new speech
```

### Limitations
- Works best with headphones (echo cancellation not implemented)
- ~100-200ms detection latency (acceptable for natural conversation)

---

## [1.5.0] - 2026-01-09

**Filler Audio** - Audio acknowledgment for slow responses using First-Chunk Timeout pattern.

### Added
- **Filler Audio** ([Feature Doc](docs/guides/features/FILLER_AUDIO_ACKNOWLEDGMENT.md))
  - First-Chunk Timeout pattern (Producer-Consumer architecture)
  - Voice Clone Cache: Pre-generates fillers at startup using same TTS voice
  - Configurable timeout (default: 600ms)
  - Three default phrases: "Hmm...", "Let me think...", "One moment..."
  - Zero false positives: Only sends filler when response is actually slow

- **New Metrics**
  - `voice_gateway_filler_sent_total` - Fillers sent (by phrase)
  - `voice_gateway_filler_skipped_total` - Fillers skipped (by reason)
  - `voice_gateway_filler_cache_size_bytes` - Cache memory usage

- **Grafana Dashboard: Filler Audio Section**
  - Filler Rate/min, Filler Sent Total, Cache Size
  - Filler Rate % (% of requests needing filler)
  - Filler by Phrase time series

- **Dashboard Variable: `llm_pod_pattern`**
  - Configurable LLM pod name pattern (qwen, llama, mistral)
  - Change models from dashboard dropdown without editing JSON

- **TTS Sync Helper** (`synthesize_sync()`)
  - Synchronous TTS synthesis for startup filler generation
  - ~600ms startup overhead for 3 phrases

### Changed
- **Gateway Pipeline**: Refactored to Producer-Consumer pattern
  - Audio generation runs in background task
  - Main loop consumes from queue with timeout

- **NIM ServiceMonitor**: Flexible LLM model selector
  - Uses `matchExpressions` to exclude ASR/TTS, match any LLM
  - No changes needed when switching LLM models

### Documentation
- Added "Changing LLM Models" section to OBSERVABILITY.md
- Added GPU metrics troubleshooting guide
- Updated LOAD_TEST_RESULTS.md with v1.5.0 filler audio benchmarks
  - Enables timeout-based filler injection
- **Helm Values**: Added `config.filler` section
- **ConfigMap**: Added `FILLER_ENABLED`, `FILLER_PHRASES`, `FILLER_SILENCE_TIMEOUT_MS`

### How It Works
```
ASR Final → Start Producer + Start 600ms Timer
                │                    │
                ▼                    ▼
        LLM → TTS → Queue      Timer waiting...
                │                    │
                └──── RACE ──────────┘
                        │
        If audio wins → Send audio (no filler)
        If timer wins → Send filler, then audio
```

### Configuration
```yaml
config:
  filler:
    enabled: true
    phrases: "Hmm...,Let me think...,One moment..."
    silenceTimeoutMs: "600"
```

---

## [1.4.0] - 2026-01-07

**Conversation Memory** - Multi-turn context with Redis session store.

### Added
- **Conversation Memory** ([ADR-003](docs/decisions/ADR-003-conversation-memory.md))
  - Redis-based centralized session store
  - 5-turn sliding window history
  - Per-turn read/write for crash resilience
  - Fail-open error handling (never drop a call for DB error)
  - Namespaced Redis keys (`voice:session:{id}`)
- **Session Module** (`services/voice-gateway/src/session.py`)
  - `ConversationState` dataclass
  - `RedisSessionStore` with async Redis client
  - `InMemorySessionStore` for testing
- **Redis Deployment** (`k8s/infra/redis.yaml`)
  - Alpine-based Redis 7
  - 200MB max memory with LRU eviction
  - Health probes and security context
- **LLM History Support** (`generate_response_with_history()`)
  - Accepts full conversation history
  - Maintains system prompt + history + current message

### Changed
- **Gateway**: Now maintains conversation context across turns
- **Deployment Scripts**: `deploy_standard.sh` and `deploy_mig.sh` now deploy Redis automatically
- **Helm Values**: Added `config.session` configuration section
- **ConfigMap**: Added `REDIS_URI`, `SESSION_TIMEOUT_SECONDS`, `SESSION_MAX_TURNS`

### Architecture Decisions
- Hybrid session ID (client preferred, server fallback)
- Per-turn read/write timing for crash resilience
- Fixed 5-turn window (no tokenizer overhead)
- Fail-open on Redis failure

### Example
```
User: "What's the capital of France?"
AI: "The capital of France is Paris."
User: "What about Germany?"
AI: "The capital of Germany is Berlin."  ✅ Context preserved!
```

---

## [1.3.0] - 2026-01-06

**Natural Conversation System Prompt** - Redesigned system prompt for more natural voice conversations.

### Changed
- **System Prompt**: Complete rewrite for conversational voice experience
  - Changed from "concise voice assistant" to "friendly voice companion"
  - Removed forced follow-up questions that felt robotic
  - Added casual conversation handling (greetings, thanks, chitchat)
  - Added context awareness section (prep for conversation memory)
  - Added misunderstanding/repair handling
  - Reduced prompt tokens ~30% (faster TTFT, lower cost)

### Key Improvements
| Before | After |
|--------|-------|
| "ALWAYS end with follow-up question" | Natural endings, questions only when appropriate |
| Q&A focused only | Handles greetings, thanks, corrections |
| Formal instruction format | Conversational guidance |
| ~400 tokens | ~280 tokens |

### Prompt Highlights
```
You are a friendly voice companion...
- Match the user's energy: casual question → casual answer
- Don't always ask "anything else?" - only when natural
- For greetings, just greet back warmly
- Use natural fillers occasionally: "Well...", "So...", "Actually..."
```

### Notes
- No code changes required (ConfigMap only)
- See [CONVERSATIONAL_SYSTEM_PROMPT.md](docs/guides/features/CONVERSATIONAL_SYSTEM_PROMPT.md) for design rationale

---

## [1.2.0] - 2026-01-06

**LLM Model Swap** - Replace Llama 3.1 8B with Qwen 2.5 7B Instruct.

### Changed
- **LLM NIM**: Swapped from Llama 3.1 8B to Qwen 2.5 7B Instruct
  - Image: `nvcr.io/nim/qwen/qwen-2.5-7b-instruct:latest`
  - Model: `qwen/qwen-2.5-7b-instruct`
  - Service: `qwen-2-5-7b-instruct:8000`
- Updated NIMService manifest (`k8s/infra/nim-llm.yaml`)
- Updated Helm values with new model name and service URL
- Updated all documentation to reflect new LLM

### Notes
- Tested and verified working in production
- No breaking changes to API or gateway

---

## [1.1.1] - 2026-01-05

Fix PV/PVC deployment and add MIG support documentation.

### Added
- MIG deployment option (`scripts/deploy_mig.sh`)
- Standard deployment script (`scripts/deploy_standard.sh`)
- MIG setup guide (`docs/guides/MIG_SETUP.md`)
- MIG-specific NIM manifests (`asr-nim-mig.yaml`, `tts-nim-mig.yaml`)

### Fixed
- PV/PVC deployment issues for local storage

---

## [1.1.0] - 2026-01-04

Observability and documentation cleanup release.

### Fixed
- **Grafana Dashboard**: Updated queries from Triton/Riva to ASR/TTS NIMs
  - GPU utilization now tracks `asr-nim` and `tts-nim` pods
  - GPU memory and temperature panels updated
  - Panel titles reflect NIM architecture
- **OBSERVABILITY.md**: Fixed stale PV references

### Verified
- Heavy load test: 100% success rate, 3.13 req/s @ 50 users

---

## [1.0.0] - 2026-01-04

**Full NIM Migration** - Production-ready voice-to-voice pipeline with NVIDIA NIMs.

### Added
- **NIM Migration Complete**: Migrated from Riva SDK to full NIM stack
  - See [ADR-001: NIM Migration](docs/decisions/ADR-001-nim-migration.md)
  - See [NIM Migration Plan](docs/guides/NIM_MIGRATION_PLAN.md)
- ASR NIM deployment (`k8s/infra/asr-nim.yaml`) - Parakeet 1.1B Multilingual
- TTS NIM deployment (`k8s/infra/tts-nim.yaml`) - Magpie TTS Multilingual
- Deployment scripts (`scripts/deploy_asr_nim.sh`, `scripts/deploy_tts_nim.sh`)
- Separate `ASR_URI` and `TTS_URI` configuration for independent endpoints
- Storage manifests for NIM cache (`k8s/infra/00-namespace-pvc.yaml`)
- Gateway README (`services/voice-gateway/README.md`)

### Changed
- **Gateway**: Now uses full NIM stack (no Riva SDK dependency)
  - `ASR_URI`: `asr-nim:50051` (Parakeet 1.1B - 25 languages)
  - `TTS_URI`: `tts-nim:50051` (Magpie Multilingual)
- Gateway image versioned as `v1.0.0` for NIM architecture
- Updated all 16 documentation files to reflect NIM architecture
- ConfigMap updated with service endpoint configuration

### Removed
- **Old Riva SDK deployment**:
  - Deleted `scripts/deploy_riva.sh`
  - Deleted `k8s/infra/riva-values.yaml`
  - Deleted `helm/riva-api/` Helm chart (17 files)
- Removed all stale Riva/Triton references from codebase

### Breaking Changes
- `RIVA_URI` environment variable deprecated → Use `ASR_URI` and `TTS_URI`
- Old Riva deployment scripts no longer work

---

## [0.6.0] - 2025-12-31

LLM parameter optimization release.

### Changed
- **max_tokens**: Reduced from 2048 to 512
  - Baseline analysis showed P99 completion = 98 tokens
  - 512 provides 5x headroom, reduces wasted token budget
  - No latency degradation observed in load tests
  
- **temperature**: Reduced from 0.6 to 0.3
  - More focused, consistent responses for voice use case
  - ⚠️ Accuracy testing not in place - deployed based on expected behavior
  - Can revert if quality issues reported

### Added
- NIM token metrics integration in Grafana dashboard
- Token usage recording rules in Prometheus
- Experiment documentation framework

### Notes
- KV cache memory benefits could not be quantified (GPU memory abundant)
- Response quality/accuracy testing not implemented

---

## [0.5.1] - 2025-12-30

Initial tagged release. Production baseline with full E2E voice-to-voice pipeline.

### Features
- **ASR**: NVIDIA Riva Parakeet (16kHz, en-US)
- **LLM**: NVIDIA NIM Llama 3.1 8B with voice-optimized prompts
- **TTS**: Riva FastPitch + HiFiGAN
- **Gateway**: Python + gRPC + asyncio orchestrator

### Production Hardening
- Resource limits (CPU/Memory requests & limits)
- Health probes (liveness & readiness)
- Graceful shutdown (SIGTERM handling, 10s grace period)
- Non-root container (UID 1000)
- Security context (read-only FS, drop capabilities)
- Secret management via Helm templates
- Pod Disruption Budget

### Observability
- Prometheus metrics (ASR/LLM/TTS latency histograms)
- DCGM GPU metrics integration
- Custom Grafana Voice Gateway dashboard
- Token Usage & Optimization dashboard panels

### Autoscaling
- HPA with Custom Metrics via Prometheus Adapter
- LLM scaling on `dcgm_gpu_utilization` and `num_requests_waiting`
- Gateway scaling on `voice_gateway_active_streams`

### Load Testing
- Custom async framework (asyncio + gRPC)
- Breakpoint tested: 100 users, 5,679 requests, 100% success
- Benchmark: P50=3.3s, P95=4.0s, 11 req/s throughput

---

[Unreleased]: https://github.com/SDcodehub/voice-voice-workflow/compare/v1.9.2...HEAD
[1.9.2]: https://github.com/SDcodehub/voice-voice-workflow/compare/v1.9.1...v1.9.2
[1.9.1]: https://github.com/SDcodehub/voice-voice-workflow/compare/v1.9.0...v1.9.1
[1.9.0]: https://github.com/SDcodehub/voice-voice-workflow/compare/v1.8.0...v1.9.0
[1.8.0]: https://github.com/SDcodehub/voice-voice-workflow/compare/v1.7.0...v1.8.0
[1.7.0]: https://github.com/SDcodehub/voice-voice-workflow/compare/v1.6.0...v1.7.0
[1.6.0]: https://github.com/SDcodehub/voice-voice-workflow/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/SDcodehub/voice-voice-workflow/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/SDcodehub/voice-voice-workflow/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/SDcodehub/voice-voice-workflow/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/SDcodehub/voice-voice-workflow/compare/v1.1.1...v1.2.0
[1.1.1]: https://github.com/SDcodehub/voice-voice-workflow/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/SDcodehub/voice-voice-workflow/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/SDcodehub/voice-voice-workflow/compare/v0.6.0...v1.0.0
[0.6.0]: https://github.com/SDcodehub/voice-voice-workflow/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/SDcodehub/voice-voice-workflow/releases/tag/v0.5.1
