# Project Roadmap

## Completed Phases

### Phase 1: Architecture & Design ✅

- [x] Define High-Level Architecture
- [x] Define API Interfaces (Protobuf definitions)

### Phase 2: Core Components ✅

- [x] Gateway Skeleton (gRPC server)
- [x] ASR Integration (NIM client)
- [x] LLM Integration (NIM/OpenAI client)
- [x] TTS Integration (NIM client)
- [x] End-to-End Logic (pipeline wired)

### Phase 3: Kubernetes Deployment ✅

- [x] NIM Operator Setup
- [x] Deploy LLM NIM (`meta/llama-3.1-8b-instruct`)
- [x] Deploy ASR NIM (Parakeet 1.1B Multilingual)
- [x] Deploy TTS NIM (Magpie TTS Multilingual)
- [x] Containerize Gateway (`docker.io/sagdesai/voice-gateway`)
- [x] Gateway Helm Chart
- [x] E2E Test Verified

### Phase 3.7: NIM Migration ✅ (2026-01-04)

**Goal**: Migrate from Riva SDK to full NIM stack for simpler deployment and better models.

- [x] Deploy ASR NIM (Parakeet 1.1B - 25 languages)
- [x] Deploy TTS NIM (Magpie Multilingual)
- [x] Update gateway to use separate ASR/TTS endpoints
- [x] Remove old Riva SDK deployment
- [x] Update documentation

**Benefits**:
- Faster deployment (5-10 min vs 20-40 min)
- Better models (Parakeet 1.1B vs 600M)
- Multilingual support (25 languages)
- Independent scaling (ASR/TTS decoupled)

See [NIM Migration Plan](guides/NIM_MIGRATION_PLAN.md) for details.

### Phase 3.5: Production Hardening ✅ (2025-12-24)

- [x] Resource Management (CPU/Memory requests & limits)
- [x] Health Probes (liveness & readiness)
- [x] ConfigMap (runtime-tunable parameters)
- [x] Pod Disruption Budget

### Phase 3.6: Security & Reliability ✅ (2025-12-24)

- [x] Graceful Shutdown (SIGTERM handling)
- [x] Non-root Container (UID 1000)
- [x] Security Context (read-only FS, drop capabilities)
- [x] Secret Management (Helm templates + existing secrets)
- [x] Voice-optimized System Prompt (no markdown for TTS)

---

## Current Phase

### Phase 4: Optimization & Scalability 🚧

- [x] Latency Tuning (measured E2E, baseline established)
- [ ] Ingress (expose gRPC externally with HTTP/2)
- [x] Load Testing Framework
- 🚧 **Horizontal Pod Autoscaling (Custom Metrics)** - In Progress

---

## Phase 4.5: HPA with Custom Metrics (Prometheus Adapter) ✅

**Goal**: Implement Kubernetes-native HPA using custom NIM metrics for proactive autoscaling.

**Design Document**: See [HPA Design Analysis](guides/HPA_DESIGN_ANALYSIS.md) for full implementation details.

**Approach**: Prometheus Adapter + K8s HPA with custom metrics
- **LLM scaling**: `num_requests_waiting` (queue depth) + GPU utilization
- **Gateway scaling**: `voice_gateway_active_streams` + CPU fallback
- Method validated in [k8s-gpu-monitoring-lab](../../k8s-gpu-monitoring-lab/) notebooks

**Architecture**:
```
┌─────────────────────────────────────────────────────────────────────────┐
│                     Custom Metrics Autoscaling                           │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│  ┌─────────────┐     ┌─────────────┐     ┌──────────────────┐           │
│  │ DCGM/NIM    │────▶│ Prometheus  │────▶│ Prometheus       │           │
│  │ Metrics     │ (1) │             │ (2) │ Adapter          │           │
│  └─────────────┘     └─────────────┘     └────────┬─────────┘           │
│                                                    │                     │
│  Key Metrics:                                      │ (3) Register        │
│  • num_requests_waiting (queue depth!)             ▼                     │
│  • num_requests_running                   ┌──────────────────┐           │
│  • voice_gateway_active_streams           │ Custom Metrics   │           │
│  • gpu_cache_usage_perc                   │ API              │           │
│                                           └────────┬─────────┘           │
│                                                    │ (4) Query           │
│         ┌──────────────────────────────────────────┤                     │
│         │                                          │                     │
│         ▼                                          ▼                     │
│    ┌─────────┐                              ┌─────────────┐              │
│    │  HPA    │   Scale on active_streams    │    HPA      │              │
│    │ Gateway │   + CPU fallback             │   LLM NIM   │              │
│    │  1-5    │                              │    1-2      │              │
│    └────┬────┘                              └──────┬──────┘              │
│         │                                          │                     │
│         ▼                                          ▼                     │
│    ┌─────────┐                              ┌─────────────┐              │
│    │ Gateway │─────────────────────────────▶│  LLM NIM    │              │
│    │  pods   │                              │  GPU 0 + 2  │              │
│    └─────────┘                              └─────────────┘              │
└─────────────────────────────────────────────────────────────────────────┘
```

**Infrastructure**: 
- 2 nodes (1 master, 1 worker)
- 3x NVIDIA A100 80GB GPUs on worker node
- GPU 0: LLM NIM, GPU 1: ASR NIM, GPU 2: TTS NIM

**Scaling Metrics**:
| Component | Primary Metric | Threshold | Why |
|-----------|---------------|-----------|-----|
| LLM NIM | `num_requests_waiting` | > 0 | Proactive - scales BEFORE latency degrades |
| LLM NIM | `nim:gpu_utilization:avg` | > 70% | Secondary - catches sustained load |
| Gateway | `voice_gateway_active_streams` | > 10/pod | Direct load indicator |
| Gateway | CPU utilization | > 70% | Fallback metric |

**Expected Capacity**:
| Configuration | LLM Pods | Throughput | Max Users (P95<2s) |
|---------------|----------|------------|---------------------|
| Current | 1 | ~11 req/s | 50 |
| Scaled | 2 | ~22 req/s | 100+ |

#### Phase 4.5.1: Observability Setup ✅
- [x] Create ServiceMonitor for NIM (`k8s/observability/nim-servicemonitor.yaml`)
- [x] Create PrometheusRules for recording rules (`k8s/observability/prometheus-rules.yaml`)
- [x] Verify recording rules in Prometheus UI (`nim:requests_waiting:total`, etc.)

#### Phase 4.5.2: Prometheus Adapter ✅
- [x] Install Prometheus Adapter via Helm
- [x] Configure adapter rules (`k8s/observability/prometheus-adapter-values.yaml`)
- [x] Verify custom metrics API: `kubectl get --raw /apis/custom.metrics.k8s.io/v1beta1`
- [x] Test metrics: `dcgm_gpu_utilization`, `num_requests_waiting`, `voice_gateway_active_streams`

#### Phase 4.5.3: LLM Autoscaling ✅
- [x] Create HPA (`k8s/autoscaling/nim-hpa.yaml`)
- [x] Scaling triggers:
  - Primary: `dcgm_gpu_utilization > 50%` (GPU utilization)
  - Secondary: `num_requests_waiting > 1` (queue building)
- [x] Replica bounds: min=1, max=2 (GPU availability)
- [x] Scale-down stabilization: 300s (5 min)
- [x] Load test with 50+ users to trigger scaling
- [x] Verify GPU 2 allocation for second replica

#### Phase 4.5.4: Gateway Autoscaling ✅
- [x] Create HPA (`k8s/autoscaling/gateway-hpa.yaml`)
- [x] Scaling triggers:
  - Primary: `voice_gateway_active_streams > 10` per pod
  - Fallback: `cpu > 70%`
- [x] Replica bounds: min=1, max=5
- [x] Load test to verify scaling behavior

#### Phase 4.5.5: Validation & Documentation ✅
- [x] Tune thresholds based on load test results
- [x] Add Grafana dashboard panels for autoscaling
- [x] Automated setup script (`scripts/setup_autoscaling.sh`)
- [x] Document scaling behavior in HPA_DESIGN_ANALYSIS.md

---

## Phase 4.6: LLM Parameter Optimization ✅ (2025-12-31)

**Goal**: Right-size LLM parameters for voice use case.

#### Changes Made

| Parameter | Before | After | Rationale |
|-----------|--------|-------|-----------|
| `max_tokens` | 2048 | 512 | P99 completion = 98 tokens; 512 provides 5x headroom |
| `temperature` | 0.6 | 0.3 | More focused, consistent responses for voice |

#### What Was Tested
- [x] Latency impact (load tests: light/medium/heavy)
- [x] Throughput unchanged (~11 req/s)
- [x] No response truncation (100% success)
- [x] Token counts stable (P99 = 98 tokens)

#### What Was NOT Tested
- [ ] ⚠️ Response accuracy/quality (no testing framework)
- [ ] ⚠️ User satisfaction
- [ ] ⚠️ Hallucination rate
- [ ] KV cache memory savings (not measurable with abundant GPU memory)

#### Documentation
- See [EXPERIMENTS.md](EXPERIMENTS.md) for detailed results
- See [CHANGELOG.md](../CHANGELOG.md) for v0.6.0 release notes

---

## Phase 4.7: System Scalability & Optimization 🚧 (Planned)

**Goal**: E2E P95 < 2s at 50 users, graceful degradation at higher loads.

**Validated Performance** (2025-01-04, extreme stress test):
| Users | E2E P50 | E2E P95 | Throughput | Success |
|-------|---------|---------|------------|---------|
| 50 | 1,311ms | 1,836ms | 11.1 req/s | 100% ✅ |
| 150 | 5,712ms | 6,704ms | 10.96 req/s | 100% ✅ |

**Critical Finding**: Throughput is **GPU-bound at ~11 req/s** (unchanged 50→150 users).

**Latency scales with queue depth**:
| Component | 50 users | 150 users | Δ |
|-----------|----------|-----------|---|
| **LLM TTFT** | 489ms | 2,655ms | 5.4x |
| LLM Total | 1,335ms | 5,864ms | 4.4x |
| ASR | 1,057ms | 3,236ms | 3.1x |
| TTS | 778ms | 3,006ms | 3.9x |

---

### Tier 1: Latency Reduction (Target: E2E P50 < 1s @ 50 users)

#### 1. Pipeline Decoupling 🔴 Critical
- **Problem**: TTS blocks LLM (778ms→3,006ms wasted per sentence)
- **Current Flow**: LLM generates sentence → wait for TTS → send audio → next sentence
- **Fix**: `asyncio.Queue` producer-consumer pattern
- **Target Flow**: LLM streams to queue → TTS consumes from queue concurrently
- **Implementation**:
  ```python
  # Producer (LLM side)
  tts_queue = asyncio.Queue()
  
  async for chunk in llm_stream:
      sentence_buffer += chunk
      if is_sentence_end(chunk):
          await tts_queue.put(sentence_buffer)
          sentence_buffer = ""
  await tts_queue.put(None)  # Sentinel
  
  # Consumer (TTS side) - runs concurrently
  async def tts_consumer():
      while True:
          text = await tts_queue.get()
          if text is None:
              break
          async for audio in tts_client.synthesize(text):
              yield audio
  
  # Run both concurrently
  asyncio.create_task(llm_producer())
  async for audio in tts_consumer():
      yield ServerMessage(audio_chunk=audio)
  ```
- **Key Insight**: While TTS synthesizes sentence N, LLM can generate sentence N+1
- **Gain**: ~400ms at 50 users, ~800ms at 150 users
- **Effort**: 2-3 days
- **Files to Modify**: `services/voice-gateway/src/main.py` (StreamAudio method)

#### 2. Phrase-level TTS 🟠 High
- **Problem**: Full sentence synthesis delays first audio
- **Current**: Split only at `.?!।` (sentence boundaries)
- **Fix**: Split at commas, colons, semicolons, conjunctions
- **Implementation**:
  ```python
  # Current (sentence-level)
  SENTENCE_ENDS = ['.', '?', '!', '।', '\n']
  
  # Improved (phrase-level)
  PHRASE_ENDS = ['.', '?', '!', '।', '\n', ',', ':', ';', ' - ']
  MIN_PHRASE_LENGTH = 20  # Avoid tiny chunks
  
  def should_speak(buffer, chunk):
      if len(buffer) < MIN_PHRASE_LENGTH:
          return False
      return any(p in chunk for p in PHRASE_ENDS)
  ```
- **Tradeoff**: More TTS calls vs faster time-to-first-audio
- **Optimization**: Batch short phrases if queue is empty
- **Gain**: ~200ms time-to-first-audio improvement
- **Effort**: 1 day
- **Files to Modify**: `services/voice-gateway/src/main.py` (sentence splitting logic)

---

### Tier 2: Stability & Efficiency

#### 3. gRPC Compression 🟢 Quick Win
- **Problem**: 3.2MB/s @ 100 users uncompressed
- **Fix**: `grpc.compression.Gzip`
- **Gain**: 30-50% bandwidth reduction
- **Effort**: 0.5 day

#### 4. Circuit Breaker 🟡 Medium
- **Problem**: No fault isolation (100% success hides risk)
- **Fix**: Circuit breaker for Riva/NIM
- **Gain**: Prevents cascade failures
- **Effort**: 1 day

#### 5. Interim ASR Processing 🟡 Medium
- **Problem**: Waits for `is_final=True`
- **Fix**: Early high-confidence interim to LLM
- **Gain**: ~300ms (lower ROI at high load due to queue)
- **Effort**: 2 days

---

### Tier 3: Future / Capacity Planning

| Item | Description | Impact |
|------|-------------|--------|
| **MIG Partitioning** | Consolidate ASR+TTS to 1 GPU, free GPU for LLM scaling | Throughput |
| **Additional GPU** | Only way to break 11 req/s ceiling | Throughput |
| Smaller LLM (8B→3B) | Faster inference, lower quality | Latency |
| Full-duplex | Barge-in support | UX |

**GPU Optimization via MIG**: See [ADR-002: GPU Partitioning](decisions/ADR-002-gpu-partitioning.md) for detailed analysis.

Current GPU waste:
```
ASR NIM: 9.6 GB / 80 GB = 12% utilization ❌
TTS NIM: 13.4 GB / 80 GB = 17% utilization ❌
Together: 23 GB - could fit on 1 GPU with MIG 3g.40gb instances
```

---

### Tier 4: Voice UX Improvements 📋

**Goal**: Make voice-to-voice feel natural and conversational, not robotic.

**Reference**: See [Voice UX Best Practices](guides/VOICE_UX_BEST_PRACTICES.md) for design principles.

#### 6. Client-Side VAD Feedback 🟢 Quick Win
- **Problem**: Users don't know if their speech is being captured
- **Current**: No visual feedback while speaking, only after ASR result
- **Fix**: Implement Voice Activity Detection (VAD) in client to show real-time speaking indicator
- **Implementation**:
  ```python
  # Simple energy-based VAD
  def is_speech(audio_chunk, threshold=500):
      rms = audioop.rms(audio_chunk, 2)
      return rms > threshold
  
  # Show feedback
  if is_speech(chunk):
      show_speaking_animation()  # 🎤 ███████
  ```
- **Libraries**: `webrtcvad` (Google's VAD) or simple RMS energy detection
- **Gain**: Immediate user confidence that mic is working
- **Effort**: 0.5 day

#### 7. Barge-In Support 🟠 High
- **Problem**: Users cannot interrupt assistant during long responses
- **Current**: Must wait for full TTS playback before speaking again
- **Fix**: Detect user speech during TTS, cancel playback, process new input
- **Implementation**:
  1. Add `CANCEL_TTS` message type to proto
  2. Client runs VAD during audio playback
  3. On speech detection → stop playback, send cancel signal
  4. Gateway cancels TTS stream, transitions to LISTENING
- **Proto Change**:
  ```protobuf
  message ClientMessage {
    oneof content {
      VoiceConfig config = 1;
      bytes audio_chunk = 2;
      string text_input = 3;
      bool cancel_tts = 4;  // NEW: Interrupt signal
    }
  }
  ```
- **Gain**: Natural conversation flow, users can correct/interrupt
- **Effort**: 2-3 days
- **See Also**: Issue 2 below for detailed tech solution

#### 8. Conversation Context/Memory 🟡 Medium
- **Problem**: Each turn is stateless, no memory of previous exchanges
- **Current**: LLM receives single user message per turn
- **Fix**: Maintain conversation history in gateway, send context to LLM
- **Implementation**:
  ```python
  class ConversationState:
      history: List[Dict] = []  # [{"role": "user", "content": "..."}, ...]
      max_turns: int = 5  # Sliding window
  
  # Send to LLM with history
  messages = system_prompt + conversation.history[-max_turns:] + [user_message]
  ```
- **Considerations**: Token budget, context window limits
- **Gain**: Coherent multi-turn conversations
- **Effort**: 1-2 days

#### 9. Improved Client Implementations ✅ Complete
- **Problem**: Original client shows verbose debug output (ASR spam, word-by-word LLM)
- **Fix**: Created new client implementations
- **Files**:
  - `test_mic_client_v2.py` - Clean turn-based display, final transcripts only
  - `test_mic_client_minimal.py` - Audio-first with animated state indicators
- **Usage**:
  ```bash
  uv run test_mic_client_v2.py           # Normal mode
  uv run test_mic_client_v2.py --minimal # Minimal text
  uv run test_mic_client_minimal.py      # Pure audio experience
  ```

---

### Deprioritized (Validated Low Priority)

| Item | Reason | Evidence |
|------|--------|----------|
| **Thread Pool** | HPA mitigates | 150 users, 5 pods, 100% success |
| **Riva Channel Pool** | Single channel works | 150 users, no connection errors |

See [Thread Pool Analysis](guides/features/THREAD_POOL_STARVATION_ANALYSIS.md) | [Load Test Results](guides/LOAD_TEST_RESULTS.md#7-extreme-stress-test-150-users--new-2025-01-04)

---

## Completed Phase

### Phase 5: Observability ✅ (2025-12-25, updated 2025-12-30)

- [x] Prometheus Metrics
  - ASR latency histogram (`voice_gateway_asr_latency_seconds`)
  - LLM time-to-first-token (`voice_gateway_llm_ttft_seconds`)
  - LLM total generation time (`voice_gateway_llm_total_seconds`)
  - TTS synthesis time (`voice_gateway_tts_latency_seconds`)
  - E2E latency (`voice_gateway_e2e_latency_seconds`)
  - Request counts, error rates, active streams
- [x] DCGM GPU Metrics Integration
  - GPU utilization, memory, temperature, power
  - Pre-built dashboard (ID: 12239)
- [x] Grafana Dashboards
  - Custom Voice Gateway dashboard
  - Latency breakdown panels (ASR/LLM/TTS)
  - Load Testing section (users, throughput, latency distribution)
  - **Token Usage & Optimization section** (added 2025-12-30)
    - Completion tokens distribution (P50/P95/P99 vs max_tokens)
    - Prompt tokens per request
    - Token throughput (tokens/sec)
    - KV Cache usage correlation
    - max_tokens utilization percentage
- [x] Token Optimization Recording Rules
  - `nim:tokens_per_second:rate` - Token throughput
  - `nim:completion_tokens:p50/p99` - For tuning max_tokens
  - `nim:prompt_tokens:p50` - System prompt optimization
  - `nim:max_tokens_utilization:percent` - Right-sizing indicator
- [x] Load Testing Framework
  - Custom Python async framework (asyncio + gRPC)
  - Predefined scenarios (baseline, light, medium, heavy, spike, endurance)
  - Results collector with percentile calculations
  - JSON report generation
  - Audio pool management (WAV files)
  - **Benchmark**: 50 users, 4,096 requests, 100% success, P50=1.3s
- [ ] OpenTelemetry Tracing (future)
  - Span tracking across ASR→LLM→TTS
  - Distributed trace context
- [ ] Alerting (future)
  - PagerDuty/Slack integration

### Phase 6: Testing Expansion 📋 (Partially Complete)

**Goal**: Extend load testing to validate production SLAs and find system limits.

#### Breakpoint & Saturation Testing ✅
- [x] **Breakpoint scenario** (100 users, 5,679 requests, 100% success) ✅
- [x] **GPU saturation testing** (saturates at ~11 req/s, GPU-bound) ✅
- [ ] **Connection pool exhaustion** (max concurrent gRPC streams)

#### Extended Endurance Testing
- [ ] **4-hour endurance test** (25 users, catch memory leaks)
- [ ] **8-hour overnight test** (detect slow resource exhaustion)
- [ ] **Memory leak monitoring** (track gateway/Riva/NIM memory over time)

#### Variable Audio Testing
- [ ] **Ultra-short audio** (0.5-1s: "Yes", "No")
- [ ] **Long audio** (20-30s+: complex questions)
- [ ] **Mixed audio pool** (realistic traffic distribution)

#### Component Isolation Testing
- [ ] **ASR-only load test** (direct Riva stress test)
- [ ] **LLM-only load test** (direct NIM stress test)
- [ ] **TTS-only load test** (direct Riva TTS stress test)
- [ ] **Gateway mock test** (gateway scalability with mocked backends)

#### Multi-Language Load Testing
- [ ] **Concurrent language testing** (en-US + hi-IN simultaneous)
- [ ] **Language-specific benchmarks** (per-language latency baselines)

#### Failure Injection Testing
- [ ] **Network latency injection** (simulate degraded network)
- [ ] **Service timeout simulation** (test graceful degradation)
- [ ] **Partial failure testing** (one backend down, others up)

---

### Phase 7: Production Readiness 📋

- [ ] TLS for gRPC
- [ ] API Authentication
- [ ] Multi-language (Hindi ASR/TTS)
- [ ] CI/CD Pipelines
- [ ] Disaster Recovery

---

## Known Issues & Future Improvements

### Issue 1: Echo/Feedback Loop (Speaker Mode)

**Problem**: When using speakers (not headphones), the microphone picks up TTS output, causing ASR to process the assistant's own voice, creating an infinite loop.

**Impact**: Users must use headphones for testing.

**Solutions** (Future):
| Solution | Complexity | Description |
|----------|------------|-------------|
| Headphones | None | Physical isolation (current workaround) |
| Mic mute during TTS | Low | Simple but prevents interruption |
| Platform AEC | Medium | Use iOS/Android/WebRTC echo cancellation |
| Riva reference signal | Medium | Send TTS audio as reference to ASR |

**Tech Solution**: Integrate WebRTC AudioProcessing or platform-native AEC (AVAudioSession on iOS, AudioManager on Android). Mobile platforms handle this automatically in voice/communication mode.

### Issue 2: No Barge-in/Interruption Support

**Problem**: Users cannot interrupt the assistant while TTS is speaking. The system completes the full turn (ASR→LLM→TTS) before listening again.

**Impact**: Poor UX for long responses; users must wait.

**Solutions** (Future):
| Solution | Complexity | Description |
|----------|------------|-------------|
| Client-side interrupt | Low | Detect voice during TTS, send cancel signal |
| Full-duplex streaming | High | Separate input/output streams, always listening |
| VAD during TTS | Medium | Server-side voice activity detection |

**Tech Solution**: Add `CANCEL_TTS` message to proto, implement client-side VAD to detect user speech during playback, gateway cancels TTS stream on interrupt signal.

### Issue 3: Half-Duplex Architecture

**Problem**: Current architecture is request-response (half-duplex). For natural conversation, need full-duplex where system can listen while speaking.

**Impact**: Less natural conversation flow.

**Solution** (Future): Implement state machine in gateway:
```
IDLE → LISTENING → PROCESSING → SPEAKING → (interrupt?) → LISTENING
```

**Tech Solution**: Refactor gateway to maintain conversation state, process incoming audio even during TTS output, use AEC to filter speaker audio.

---

## What We Have Today

### Working Components ✅

| Component | Status | Notes |
|-----------|--------|-------|
| ASR NIM | ✅ Working | Parakeet 1.1B, 25 languages |
| LLM NIM | ✅ Working | Llama 3.1 8B |
| TTS NIM | ✅ Working | Magpie TTS Multilingual |
| Gateway | ✅ Working | Python async gRPC |
| K8s Deployment | ✅ Working | Helm chart, NIM Operator |
| Security | ✅ Working | Non-root, read-only FS, secrets |
| Mac Client | ✅ Working | PyAudio test client |

### Production Features ✅

| Feature | Status | Details |
|---------|--------|---------|
| Resource Limits | ✅ | 50m/500m CPU, 128Mi/512Mi memory |
| Health Probes | ✅ | TCP socket liveness/readiness |
| Graceful Shutdown | ✅ | 10s grace period, SIGTERM handling |
| ConfigMap | ✅ | Runtime tunable (temp, prompt, etc.) |
| PDB | ✅ | Blocks voluntary disruptions |
| Secrets | ✅ | Helm template + existing secret ref |

### Not Yet Implemented ❌

| Feature | Priority | Notes |
|---------|----------|-------|
| Pipeline Decoupling | 🔴 Critical | Async queue for LLM→TTS overlap (~400ms gain) |
| Phrase-level TTS | 🟠 High | Split at commas for faster first audio (~200ms) |
| Barge-in | 🟠 High | Let users interrupt assistant (requires proto change) |
| Echo Cancellation | High | Required for speaker mode |
| Client VAD Feedback | 🟢 Quick | Show when user is speaking (0.5 day) |
| Conversation Memory | 🟡 Medium | Multi-turn context (1-2 days) |
| Load Test Expansion | Medium | Endurance, component isolation (breakpoint done ✅) |
| OpenTelemetry Tracing | Medium | Distributed tracing |
| TLS | Medium | Security for external access |
| Multi-language | Low | Hindi models available |
| Alerting | Low | PagerDuty/Slack |
| Thread Pool Expansion | Low | Mitigated by HPA - see [analysis](guides/features/THREAD_POOL_STARVATION_ANALYSIS.md) |

---

## Version History

| Version | Date | Highlights |
|---------|------|------------|
| 0.1.0 | 2025-12-23 | Initial E2E working |
| 0.2.0 | 2025-12-24 | Production hardening, security |
| 0.3.0 | 2025-12-25 | Observability (Prometheus, Grafana, DCGM) |
| 0.4.0 | 2025-12-25 | Load testing framework, benchmarks |
| 0.4.5 | 2025-12-29 | Breakpoint & GPU saturation testing |
| 0.5.0 | 2025-12-30 | HPA with Custom Metrics (Prometheus Adapter) |
| 0.5.1 | 2025-12-30 | Token Usage & Optimization dashboard |
| 0.6.0 | 2025-12-31 | LLM parameter optimization |
| **1.0.0** | **2026-01-04** | **Full NIM stack (Parakeet 1.1B + Magpie TTS)** |

