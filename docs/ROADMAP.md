# Project Roadmap

## Completed Phases

### Phase 1: Architecture & Design ✅

- [x] Define High-Level Architecture
- [x] Define API Interfaces (Protobuf definitions)

### Phase 2: Core Components ✅

- [x] Gateway Skeleton (gRPC server)
- [x] ASR Integration (Riva client)
- [x] LLM Integration (NIM/OpenAI client)
- [x] TTS Integration (Riva client)
- [x] End-to-End Logic (pipeline wired)

### Phase 3: Kubernetes Deployment ✅

- [x] NIM Operator Setup
- [x] Deploy LLM NIM (`meta/llama-3.1-8b-instruct`)
- [x] Deploy Riva (Parakeet ASR + FastPitch TTS)
- [x] Containerize Gateway (`docker.io/sagdesai/voice-gateway`)
- [x] Gateway Helm Chart
- [x] E2E Test Verified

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

## Phase 4.5: HPA with Custom Metrics (Prometheus Adapter) 🚧

**Goal**: Implement Kubernetes-native HPA using custom NIM metrics for proactive autoscaling.

**Approach Decision**: See [HPA Design Analysis](guides/HPA_DESIGN_ANALYSIS.md) for detailed comparison of options.

**Selected: Prometheus Adapter + K8s HPA** (Option B)
- Uses native K8s HPA with custom metrics from Prometheus Adapter
- Best scaling signal: `num_requests_waiting` (queue depth) - proactive scaling
- No operator conflicts - works alongside NIM Operator
- Industry standard approach for custom metric autoscaling

**Architecture**:
```
                        Prometheus
                            │
                   metrics: num_requests_waiting,
                           num_requests_running,
                           request_latency
                            │
                            ▼
                 ┌─────────────────────┐
                 │  Prometheus Adapter │
                 │  (Custom Metrics    │
                 │   API Server)       │
                 └──────────┬──────────┘
                            │
         ┌──────────────────┼──────────────────┐
         │                  │                  │
         ▼                  ▼                  ▼
    ┌─────────┐       ┌─────────┐       ┌─────────┐
    │  HPA    │       │  HPA    │       │  HPA    │
    │Gateway  │       │  LLM    │       │ (Riva)  │
    │ 1-5     │       │  1-2    │       │ fixed   │
    └────┬────┘       └────┬────┘       └─────────┘
         │                 │
         ▼                 ▼
    ┌─────────┐       ┌─────────┐
    │ Gateway │──────▶│ LLM NIM │
    │  pods   │       │GPU 0 + 2│
    └─────────┘       └─────────┘
```

**Infrastructure**: 
- 2 nodes (1 master, 1 worker)
- 3x NVIDIA A100 80GB GPUs on worker node
- GPU 0: LLM primary, GPU 1: Riva ASR/TTS, GPU 2: LLM replica (available)

**Best Scaling Metric for LLM (from NIM Application Metrics)**:
| Metric | Description | Why It's Best |
|--------|-------------|---------------|
| `num_requests_waiting` | Queue depth | **BEST!** Proactive, scales BEFORE latency degrades |
| `num_requests_running` | Active requests | Direct load indicator |
| `time_to_first_token_seconds` | TTFT histogram | User experience metric |

**Expected Capacity**:
| Configuration | LLM Pods | Throughput | Max Users (P95<2s) |
|---------------|----------|------------|---------------------|
| Current | 1 | ~11 req/s | 50 |
| Scaled | 2 | ~22 req/s | 100+ |

#### Phase 4.5.1: Prometheus Adapter Setup ⬜
- [ ] Install Prometheus Adapter via Helm
- [ ] Configure custom metrics rules for NIM metrics
- [ ] Verify custom metrics API (`kubectl get --raw /apis/custom.metrics.k8s.io/v1beta1`)
- [ ] Test metric availability (`num_requests_waiting`, `num_requests_running`)

#### Phase 4.5.2: LLM Autoscaling (Primary Target) ⬜
- [ ] Create HPA for LLM deployment targeting `num_requests_waiting`
- [ ] Configure scaling triggers:
  - Scale up: `num_requests_waiting > 5` (proactive - scales before latency degrades)
  - Scale down: `num_requests_waiting < 1` AND sustained low load
- [ ] Set replica bounds: min=1, max=2 (limited by GPU count)
- [ ] Configure long scale-down stabilization (LLM startup ~3-5 min)
- [ ] Load test with 50+ users to verify scaling behavior
- [ ] Verify GPU 2 allocation for second replica

#### Phase 4.5.3: Gateway Autoscaling ⬜
- [ ] Create HPA for Gateway deployment targeting `active_streams` or CPU
- [ ] Configure scaling triggers:
  - Scale up: `cpu > 70%` OR `active_streams > 30`
  - Scale down: `cpu < 40%` AND sustained low load
- [ ] Set replica bounds: min=1, max=5
- [ ] Load test to verify scaling behavior

#### Phase 4.5.4: Fine-tuning & Documentation ⬜
- [ ] Tune scaling thresholds based on load test results
- [ ] Add Grafana dashboard panels for autoscaling metrics
- [ ] Document scaling behavior and thresholds
- [ ] Create runbook for scaling issues
- [ ] Update Helm chart with HPA resources

---

## Completed Phase

### Phase 5: Observability ✅ (2025-12-25)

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
| ASR Streaming | ✅ Working | Riva Parakeet, 16kHz, en-US |
| LLM Generation | ✅ Working | Llama 3.1 8B via NIM |
| TTS Streaming | ✅ Working | FastPitch + HiFiGAN |
| Gateway | ✅ Working | Python async gRPC |
| K8s Deployment | ✅ Working | Helm chart, all best practices |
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
| **HPA with Custom Metrics** | 🔴 Critical | In progress - enables 2x throughput |
| Echo Cancellation | High | Required for speaker mode |
| Barge-in | High | Required for natural UX |
| Load Test Expansion | Medium | Endurance, component isolation (breakpoint done ✅) |
| OpenTelemetry Tracing | Medium | Distributed tracing |
| TLS | Medium | Security for external access |
| Multi-language | Low | Hindi models available |
| Alerting | Low | PagerDuty/Slack |

---

## Version History

| Version | Date | Highlights |
|---------|------|------------|
| 0.1.0 | 2025-12-23 | Initial E2E working |
| 0.2.0 | 2025-12-24 | Production hardening, security |
| 0.3.0 | 2025-12-25 | Observability (Prometheus, Grafana, DCGM) |
| 0.4.0 | 2025-12-25 | Load testing framework, benchmarks |
| 0.4.5 | 2025-12-29 | Breakpoint & GPU saturation testing |
| 0.5.0 | TBD | HPA with Custom Metrics (Prometheus Adapter) |
| 0.6.0 | TBD | Testing expansion (endurance, isolation) |
| 1.0.0 | TBD | Production release |

