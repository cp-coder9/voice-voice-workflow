# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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

[Unreleased]: https://github.com/SDcodehub/voice-voice-workflow/compare/v0.6.0...HEAD
[0.6.0]: https://github.com/SDcodehub/voice-voice-workflow/compare/v0.5.1...v0.6.0
[0.5.1]: https://github.com/SDcodehub/voice-voice-workflow/releases/tag/v0.5.1
