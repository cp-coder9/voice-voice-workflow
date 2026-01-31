# Voice Gateway

Central orchestrator for the Voice-to-Voice AI pipeline.

## Overview

The Voice Gateway is a Python gRPC service that orchestrates the full voice-to-voice pipeline with:
- **ASR NIM** (Parakeet 1.1B) - Speech to text
- **LLM NIM** (Qwen 2.5 7B) - AI response generation  
- **TTS NIM** (Magpie) - Text to speech
- **Redis** - Conversation memory (multi-turn context)

### Key Features (v1.9.2)

| Feature | Version | Description |
|---------|---------|-------------|
| **Conversation Memory** | v1.4.0 | 5-turn sliding window with Redis session store |
| **Filler Audio** | v1.5.0 | "Hmm...", "Let me think..." when response is slow (>600ms) |
| **Barge-In** | v1.6.0 | Interrupt assistant mid-response with pre-roll capture |
| **Phrase-Level TTS** | v1.7.0 | Faster first-audio via smart phrase splitting |
| **Load Test Metrics v2** | v1.8.0+ | Prometheus-based metrics, queue/compute separation |

## Architecture

```
                                    ┌─────────────────┐
                                    │      Redis      │
                                    │ (Session Store) │
                                    └────────┬────────┘
                                             │
User Audio ──► Gateway ──► ASR NIM ──► LLM NIM ──► TTS NIM ──► User Audio
                 │              │           │           │
                 │         Conversation Memory          │
                 │        (5-turn sliding window)       │
                 ▼                                      │
         Prometheus Metrics (:8080)                     │
         - Latency histograms (e2e, asr, llm, tts)     │
         - Queue wait times (semaphore contention)     │
         - Filler/barge-in/phrase-level metrics        │
                                                       │
         ┌──────────────────────────────────────────────┘
         │ Latency Masking:
         │ - Filler audio if LLM takes >600ms
         │ - Phrase-level TTS for faster first-audio
         └───────────────────────────────────────────────
```

## Configuration

### Core Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `ASR_URI` | `asr-nim:50051` | ASR NIM gRPC endpoint |
| `TTS_URI` | `tts-nim:50051` | TTS NIM gRPC endpoint |
| `LLM_SERVICE_URL` | `http://qwen-2-5-7b-instruct:8000/v1` | LLM NIM HTTP endpoint |
| `GRPC_PORT` | `50051` | Gateway listen port |
| `LOG_LEVEL` | `INFO` | Logging level |

### Conversation Memory (v1.4.0)

| Variable | Default | Description |
|----------|---------|-------------|
| `REDIS_URI` | `redis://redis:6379` | Redis connection URI |
| `SESSION_TIMEOUT_SECONDS` | `300` | Session TTL (5 minutes) |
| `SESSION_MAX_TURNS` | `5` | Max conversation turns to keep |

### Filler Audio (v1.5.0)

| Variable | Default | Description |
|----------|---------|-------------|
| `FILLER_ENABLED` | `true` | Enable filler audio |
| `FILLER_PHRASES` | `Hmm...,Let me think...,One moment...` | Filler phrases |
| `FILLER_SILENCE_TIMEOUT_MS` | `600` | Timeout before filler plays |

### Barge-In (v1.6.0)

| Variable | Default | Description |
|----------|---------|-------------|
| `BARGE_IN_ENABLED` | `true` | Enable barge-in support |

### Phrase-Level TTS (v1.7.0)

| Variable | Default | Description |
|----------|---------|-------------|
| `PHRASE_LEVEL_ENABLED` | `true` | Enable phrase-level splitting |
| `STRONG_DELIMITERS` | `.?!।\n` | Always trigger TTS |
| `WEAK_DELIMITERS` | `,;:` | Trigger TTS if ≥5 words |
| `MIN_WORDS_FOR_WEAK_SPLIT` | `5` | Min words for weak delimiter |

### Queue/Concurrency Control (v1.9.0)

| Variable | Default | Description |
|----------|---------|-------------|
| `ASR_MAX_CONCURRENT` | `8` | Max concurrent ASR requests |
| `LLM_MAX_CONCURRENT` | `16` | Max concurrent LLM requests |
| `TTS_MAX_CONCURRENT` | `8` | Max concurrent TTS requests |

## Project Structure

```
services/voice-gateway/
├── src/
│   ├── main.py              # gRPC server + pipeline orchestration
│   ├── metrics.py           # Prometheus metrics definitions
│   ├── session.py           # Redis session store (conversation memory)
│   ├── clients/
│   │   ├── asr.py           # ASR NIM gRPC client
│   │   ├── llm.py           # LLM NIM HTTP client (OpenAI-compatible)
│   │   └── tts.py           # TTS NIM gRPC client
│   └── voice_workflow_pb2*.py  # Generated protobuf files
├── tests/
│   ├── load/                # Load testing framework
│   │   ├── load_test.py     # CLI entry point
│   │   ├── runner.py        # Test orchestration
│   │   ├── worker.py        # Concurrent client workers
│   │   ├── collector.py     # Results aggregation
│   │   └── prometheus_metrics.py  # Prometheus queries
│   └── test_*.py            # Unit/integration tests
└── requirements.txt
```

## Local Development

```bash
cd services/voice-gateway

# Create virtual environment
uv venv
source .venv/bin/activate

# Install dependencies
uv pip install -r requirements.txt

# Run locally (requires NIM endpoints + Redis)
python src/main.py
```

## Docker Build

```bash
export REGISTRY=docker.io/yourusername
export IMAGE_TAG=v1.9.2

./scripts/build_gateway.sh
```

## Health Endpoints

| Port | Path | Description |
|------|------|-------------|
| 8080 | `/metrics` | Prometheus metrics |
| 50051 | TCP | gRPC health (liveness/readiness) |

## Prometheus Metrics

### Latency Histograms

| Metric | Description |
|--------|-------------|
| `voice_gateway_e2e_latency_seconds` | End-to-end pipeline latency |
| `voice_gateway_asr_latency_seconds` | ASR total latency (queue + compute) |
| `voice_gateway_asr_compute_latency_seconds` | ASR NIM compute only (v1.9.2) |
| `voice_gateway_llm_ttft_seconds` | LLM time-to-first-token |
| `voice_gateway_llm_total_seconds` | LLM total generation time |
| `voice_gateway_tts_latency_seconds` | TTS synthesis latency |

### Queue Wait Histograms (v1.9.0)

| Metric | Description |
|--------|-------------|
| `voice_gateway_asr_queue_wait_seconds` | Time waiting for ASR semaphore |
| `voice_gateway_llm_queue_wait_seconds` | Time waiting for LLM semaphore |
| `voice_gateway_tts_queue_wait_seconds` | Time waiting for TTS semaphore |

### Feature Metrics

| Metric | Feature | Description |
|--------|---------|-------------|
| `voice_gateway_filler_sent_total` | Filler | Fillers sent (by phrase) |
| `voice_gateway_barge_in_total` | Barge-In | Interruption events |
| `voice_gateway_barge_in_latency_seconds` | Barge-In | Detection-to-ack latency |
| `voice_gateway_tts_phrase_trigger_total` | Phrase TTS | Triggers by type |
| `voice_gateway_tts_phrases_per_turn` | Phrase TTS | Phrases per response |

### Operational Metrics

| Metric | Description |
|--------|-------------|
| `voice_gateway_requests_total` | Total requests (by status) |
| `voice_gateway_active_streams` | Current active streams (for HPA) |

## Load Testing

```bash
cd services/voice-gateway/tests/load

# Run baseline test (5 users, 60s)
uv run python load_test.py --scenario baseline

# Run heavy test (50 users, 5min) with Prometheus
uv run python load_test.py --scenario heavy \
  --prometheus-url http://localhost:9090 \
  --output results/heavy_test.json

# Save raw client data for debugging
uv run python load_test.py --scenario baseline --save-raw
```

See [Load Test Metrics v2](../../../docs/guides/features/LOAD_TEST_METRICS_V2.md) for full documentation.

## Related Documentation

- [CHANGELOG](../../../CHANGELOG.md) - Version history
- [ROADMAP](../../../docs/ROADMAP.md) - Feature roadmap
- [Observability Guide](../../../docs/guides/OBSERVABILITY.md) - Grafana/Prometheus setup
- [ADR-003: Conversation Memory](../../../docs/decisions/ADR-003-conversation-memory.md) - Architecture decision