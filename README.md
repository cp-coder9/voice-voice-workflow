# Voice-to-Voice Workflow

A scalable, low-latency Voice-to-Voice AI pipeline using NVIDIA NIMs on Kubernetes.

[![Status](https://img.shields.io/badge/status-production-brightgreen)]()
[![Version](https://img.shields.io/badge/version-1.6.0-blue)]()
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

- **Full NIM Stack**: Parakeet 1.1B ASR + Magpie TTS + Qwen 2.5 7B LLM
- **Conversation Memory**: Multi-turn context with Redis session store (v1.4.0)
- **Filler Audio**: "Hmm...", "Let me think..." acknowledgment for slow responses (v1.5.0)
- **Barge-In Support**: Interrupt assistant mid-response with adaptive VAD (v1.6.0)
- **Multilingual**: 25 languages supported (ASR + TTS)
- **Real-time Streaming**: gRPC bidirectional streaming for minimal latency
- **Independent Scaling**: ASR, TTS, LLM scale independently
- **Fast Deployment**: Pre-optimized containers (5-10 min vs 20-40 min)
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
GPU 0: LLM NIM (Qwen 2.5 7B) - ~20GB VRAM
GPU 1: ASR NIM (Parakeet 1.1B) - ~6GB VRAM
GPU 2: TTS NIM (Magpie) - ~8GB VRAM
```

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

| Version | Description |
|---------|-------------|
| **v1.6.0** | Barge-in support with Hot-Cut pattern and adaptive VAD |
| v1.5.0 | Filler audio with First-Chunk Timeout pattern |
| v1.4.0 | Conversation memory with Redis session store |
| v1.3.0 | Natural conversation system prompt |
| v1.2.0 | Swap LLM to Qwen 2.5 7B Instruct |
| v1.1.1 | Fix PV/PVC deployment, MIG support |
| v1.0.0 | Full NIM stack (Parakeet 1.1B + Magpie TTS) |
| v0.6.0 | LLM parameter optimization |

See [CHANGELOG.md](CHANGELOG.md) for detailed changes.

### Versioning Strategy

**Single source of truth**: `services/voice-gateway/pyproject.toml`

The version is read at runtime via `importlib.metadata`. See [docs/reference/VERSIONING.md](docs/reference/VERSIONING.md) for:
- Complete version locations table
- Release checklist
- Build commands with version ARG

## Performance

**Benchmark Results** (100 concurrent users):
- P50 Latency: 3.3s
- P95 Latency: 4.0s  
- Success Rate: 100%
- Throughput: 11 req/s (GPU-bound)

## Contributing

1. Check [ROADMAP.md](docs/ROADMAP.md) for planned features
2. Follow existing code patterns
3. Test changes locally before submitting

## License

MIT License - See LICENSE file for details.
