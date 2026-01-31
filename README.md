# Voice-to-Voice Workflow

A scalable, low-latency Voice-to-Voice AI pipeline using NVIDIA NIMs on Kubernetes.

[![Status](https://img.shields.io/badge/status-production-brightgreen)]()
[![Version](https://img.shields.io/badge/version-1.9.2-blue)]()
[![K8s](https://img.shields.io/badge/kubernetes-ready-blue)]()

## Overview

Real-time voice conversation system where users speak naturally and receive spoken AI responses. Built on NVIDIA Inference Microservices (NIMs) for optimal performance and scalability.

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

### Key Features

| Feature | Version | Description |
|---------|---------|-------------|
| **Full NIM Stack** | v1.0.0 | Parakeet 1.1B ASR + Magpie TTS + Qwen 2.5 7B LLM |
| **Conversation Memory** | v1.4.0 | Multi-turn context with Redis session store |
| **Filler Audio** | v1.5.0 | "Hmm...", "Let me think..." when response is slow (>600ms) |
| **Barge-In Support** | v1.6.0 | Interrupt assistant mid-response with adaptive VAD |
| **Phrase-Level TTS** | v1.7.0 | Faster first-audio via smart phrase splitting (~200ms faster) |
| **Load Test Metrics v2** | v1.8.0+ | Prometheus-based metrics, queue/compute separation |

**Infrastructure:**
- **Multilingual**: 25 languages supported (ASR + TTS)
- **Real-time Streaming**: gRPC bidirectional streaming for minimal latency
- **Independent Scaling**: ASR, TTS, LLM scale independently via HPA
- **Observability**: Prometheus metrics, Grafana dashboards, GPU monitoring
- **Production Ready**: Health probes, resource limits, PDB, graceful shutdown

### Tech Stack

| Component | Technology | Model |
|-----------|------------|-------|
| ASR | NVIDIA NIM | Parakeet 1.1B RNNT Multilingual |
| LLM | NVIDIA NIM | Qwen 2.5 7B Instruct |
| TTS | NVIDIA NIM | Magpie TTS Multilingual |
| Gateway | Python + gRPC + asyncio | - |
| Orchestration | Kubernetes + NIM Operator | - |

## Quick Start

### Prerequisites

- Kubernetes cluster with NVIDIA GPU (A100 recommended)
- NIM Operator installed
- Helm v3.x
- NGC API Key (`export NGC_API_KEY='nvapi-...'`)

### Deploy

```bash
# 1. Deploy storage and namespace
kubectl apply -f k8s/infra/00-namespace-pvc.yaml

# 2. Deploy Redis (session store)
kubectl apply -f k8s/infra/redis.yaml

# 3. Deploy NIMs (ASR, TTS, LLM)
./scripts/deploy_asr_nim.sh
./scripts/deploy_tts_nim.sh
kubectl apply -f k8s/infra/nim-llm.yaml

# 4. Deploy gateway
./scripts/build_gateway.sh
./scripts/deploy_gateway.sh

# 5. Verify all pods running
kubectl get pods -n voice-workflow
```

### Test

```bash
# On server (headnode)
kubectl port-forward -n voice-workflow svc/voice-gateway-gateway 50051:50051 --address 0.0.0.0

# On client (Mac)
ssh -L 50051:localhost:50051 user@server
cd voice-client && uv run test_mic_client.py
```

## Architecture

### Services

| Service | Endpoint | GPU |
|---------|----------|-----|
| ASR NIM | `asr-nim:50051` | 1x A100 |
| TTS NIM | `tts-nim:50051` | 1x A100 |
| LLM NIM | `qwen-2-5-7b-instruct:8000` | 1x A100 |
| Gateway | `voice-gateway-gateway:50051` | None |
| Redis | `redis:6379` | None |

### GPU Allocation

```
GPU 0: ASR NIM (Parakeet 1.1B) - ~14GB VRAM
GPU 1: TTS NIM (Magpie) - ~10GB VRAM
GPU 2: LLM NIM (Qwen 2.5 7B) - ~20GB VRAM
```

> **Note**: Each NIM requires a dedicated GPU. A100 80GB recommended for production.

## Documentation

### Quick Links

| Document | Description |
|----------|-------------|
| [**Roadmap**](docs/ROADMAP.md) | What's next (Now / Next / Later) |
| [**Status**](docs/STATUS.md) | What's working today, benchmarks, known issues |
| [Changelog](CHANGELOG.md) | Version history |

### Guides

| Document | Description |
|----------|-------------|
| [Deployment Guide](docs/guides/DEPLOYMENT.md) | Full K8s deployment instructions |
| [Client Setup](docs/guides/CLIENT_SETUP.md) | Mac/mobile client configuration |
| [Observability Guide](docs/guides/OBSERVABILITY.md) | Prometheus, Grafana, GPU metrics |
| [Load Testing](docs/guides/features/LOAD_TEST_METRICS_V2.md) | Load test framework, Prometheus metrics |
| [Voice UX Best Practices](docs/guides/VOICE_UX_BEST_PRACTICES.md) | Design principles for natural voice |
| [Configuration Reference](docs/reference/CONFIGURATION.md) | All config options |

## Project Structure

```
voice-voice-workflow/
├── README.md                 # This file
├── CHANGELOG.md              # Version history
├── docs/
│   ├── ROADMAP.md            # What's next (Now/Next/Later)
│   ├── STATUS.md             # What's working, benchmarks, issues
│   ├── decisions/            # Architecture Decision Records
│   ├── guides/               # How-to guides
│   │   └── features/         # Detailed feature specs
│   └── reference/            # Reference documentation
├── helm/voice-workflow/      # Gateway Helm chart
├── k8s/
│   ├── infra/                # NIM manifests, PVCs, namespace
│   │   ├── 00-namespace-pvc.yaml  # Storage setup
│   │   ├── asr-nim.yaml           # ASR NIMService
│   │   ├── tts-nim.yaml           # TTS NIMService
│   │   ├── nim-llm.yaml           # LLM NIMService
│   │   └── redis.yaml             # Redis session store
│   ├── observability/        # ServiceMonitors, PrometheusRules
│   └── autoscaling/          # HPA configurations
├── proto/                    # gRPC protocol definitions
├── scripts/                  # Deployment scripts
│   ├── deploy_asr_nim.sh     # Deploy ASR NIM
│   ├── deploy_tts_nim.sh     # Deploy TTS NIM
│   ├── deploy_gateway.sh     # Deploy voice gateway
│   └── build_gateway.sh      # Build gateway image
└── services/voice-gateway/   # Gateway service source
```

## Version History

| Version | Date | Description |
|---------|------|-------------|
| **v1.9.2** | 2026-01-30 | ASR compute latency from Riva (true NIM timing) |
| v1.9.1 | 2026-01-30 | Load Test Metrics v2 Phase 2: Prometheus queries |
| v1.9.0 | 2026-01-30 | Queue/compute separation with semaphores |
| v1.8.0 | 2026-01-29 | Load Test Metrics v2 Phase 1: Event-based timing |
| v1.7.0 | 2026-01-11 | Phrase-level TTS with smart heuristic buffering |
| v1.6.0 | 2026-01-10 | Barge-in support with Hot-Cut pattern |
| v1.5.0 | 2026-01-09 | Filler audio with First-Chunk Timeout pattern |
| v1.4.0 | 2026-01-07 | Conversation memory with Redis session store |
| v1.3.0 | 2026-01-06 | Natural conversation system prompt |
| v1.2.0 | 2026-01-06 | Swap LLM to Qwen 2.5 7B Instruct |
| v1.0.0 | 2026-01-04 | Full NIM stack (Parakeet 1.1B + Magpie TTS) |

See [CHANGELOG.md](CHANGELOG.md) for detailed changes.

### Versioning Strategy

**Single source of truth**: `services/voice-gateway/pyproject.toml`

The version is read at runtime via `importlib.metadata`. See [docs/reference/VERSIONING.md](docs/reference/VERSIONING.md) for:
- Complete version locations table
- Release checklist
- Build commands with version ARG

## Performance

**Benchmark Results** (50 concurrent users, v1.9.2):

| Metric | Value | Source |
|--------|-------|--------|
| E2E P50 | ~1.2s | Prometheus server-side |
| E2E P95 | ~2.1s | Prometheus server-side |
| LLM TTFT P50 | ~44ms | Gateway histogram |
| Success Rate | 95-99% | Depends on HPA scaling |
| Throughput | ~2.4 req/s | GPU-bound |

**Component Breakdown** (queue + compute separation):
- ASR Compute: ~50-150ms (stable under load)
- LLM TTFT: ~44-89ms (queue wait varies)
- TTS TTFB: ~120-180ms

See [Load Test Metrics v2](docs/guides/features/LOAD_TEST_METRICS_V2.md) for methodology.

## Contributing

1. Check [ROADMAP.md](docs/ROADMAP.md) for planned features
2. Follow existing code patterns
3. Test changes locally before submitting

## License

MIT License - See LICENSE file for details.
