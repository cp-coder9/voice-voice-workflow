# Voice Gateway

Central orchestrator for the Voice-to-Voice AI pipeline.

## Overview

The Voice Gateway is a Python gRPC service that orchestrates:
- **ASR NIM** (Parakeet 1.1B) - Speech to text
- **LLM NIM** (Llama 3.1 8B) - AI response generation  
- **TTS NIM** (Magpie) - Text to speech

## Architecture

```
User Audio → Gateway → ASR NIM → LLM NIM → TTS NIM → User Audio
                ↓
         Prometheus Metrics (:8080)
```

## Configuration

Environment variables:
| Variable | Default | Description |
|----------|---------|-------------|
| `ASR_URI` | `asr-nim:50051` | ASR NIM gRPC endpoint |
| `TTS_URI` | `tts-nim:50051` | TTS NIM gRPC endpoint |
| `LLM_SERVICE_URL` | `http://meta-llama3-8b-instruct:8000/v1` | LLM NIM HTTP endpoint |
| `GRPC_PORT` | `50051` | Gateway listen port |
| `LOG_LEVEL` | `INFO` | Logging level |

## Local Development

```bash
cd services/voice-gateway

# Create virtual environment
uv venv
source .venv/bin/activate

# Install dependencies
uv pip install -r requirements.txt

# Run locally (requires NIM endpoints)
python src/main.py
```

## Docker Build

```bash
export REGISTRY=docker.io/yourusername
export IMAGE_TAG=v1.0.0

./scripts/build_gateway.sh
```

## Health Endpoints

| Port | Path | Description |
|------|------|-------------|
| 8080 | `/metrics` | Prometheus metrics |
| 50051 | TCP | gRPC health (liveness/readiness) |

