# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added
### Changed
### Fixed
### Removed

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

[Unreleased]: https://github.com/SDcodehub/voice-voice-workflow/compare/v0.5.1...HEAD
[0.5.1]: https://github.com/SDcodehub/voice-voice-workflow/releases/tag/v0.5.1
