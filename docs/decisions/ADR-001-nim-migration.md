# ADR-001: Migration from Riva SDK to NVIDIA NIMs

**Status**: Accepted  
**Date**: 2026-01-04  
**Decision Makers**: Platform Team  
**Related**: [NIM_MIGRATION_PLAN.md](../guides/NIM_MIGRATION_PLAN.md)

---

## Context

### Current Architecture (Riva SDK)

The voice-voice-workflow project uses the **traditional Riva SDK deployment** with a monolithic server:

```
┌─────────────────────────────────────┐
│       Riva Server (1 GPU)           │
│  ┌─────────┐  ┌─────────┐          │
│  │   ASR   │  │   TTS   │          │
│  │ Parakeet│  │FastPitch│          │
│  │  600M   │  │+HiFiGAN │          │
│  └─────────┘  └─────────┘          │
└─────────────────────────────────────┘
```

**Key characteristics:**
- Single `riva-speech` container serving ASR + TTS
- Uses RMIR (Riva Model Intermediate Representation) files from NGC
- Models: `rmir_asr_parakeet_0-6b_en_us_str_thr:2.17.0` (600M params, English-only)
- First deployment takes 20-40 minutes (model optimization phase)
- ASR and TTS scale together (coupled)

### Client Code Pattern

```python
# Current: Single endpoint for all services
auth = riva.client.Auth(uri="riva-server:50051")
asr_service = riva.client.ASRService(auth)
tts_service = riva.client.SpeechSynthesisService(auth)
```

### Performance Baseline

| Metric | Value |
|--------|-------|
| Success Rate | 100% at 100 concurrent users |
| E2E Latency P50 | 3.3s |
| E2E Latency P95 | 4.0s |
| First Deploy Time | 20-40 minutes |

---

## Decision Drivers

1. **Multi-language requirement**: Hindi ASR/TTS is in the roadmap
2. **Independent scaling need**: ASR load patterns differ from TTS
3. **Deployment consistency**: LLM already uses NIM pattern
4. **Startup time**: 20-40 min first deploy is problematic for CI/CD
5. **Model quality**: Newer Parakeet 1.1B (25 languages) vs current 600M (English-only)

---

## Considered Options

### Option 1: Keep Traditional Riva SDK (Status Quo)

**Pros:**
- Working, production-tested setup
- Full customization (vocabulary, fine-tuning)
- Mature ecosystem

**Cons:**
- Coupled ASR/TTS scaling
- Long first-deploy time
- English-only model
- Different deployment pattern from LLM NIM

### Option 2: Migrate to Riva NIMs

**Pros:**
- Independent ASR/TTS scaling
- Pre-optimized containers (5-10 min startup)
- Better model (Parakeet 1.1B, 25 languages)
- Consistent pattern with LLM NIM
- Simpler updates (just change container tag)

**Cons:**
- Less customization flexibility
- Newer (less battle-tested than SDK)
- Requires endpoint configuration changes

### Option 3: Hybrid (NIM for ASR, SDK for TTS)

**Pros:**
- Gradual migration
- Keeps TTS customization options

**Cons:**
- Mixed deployment patterns
- More operational complexity
- Doesn't solve long-term TTS scaling

---

## Decision

**Chosen: Option 2 - Full migration to Riva NIMs**

### Rationale

| Factor | Weight | Riva SDK | Riva NIMs | Winner |
|--------|--------|----------|-----------|--------|
| Deployment Time | High | 20-40 min | 5-10 min | ✅ NIM |
| Model Updates | Medium | Rebuild RMIR | Pull new tag | ✅ NIM |
| Independent Scaling | High | No | Yes | ✅ NIM |
| Deployment Consistency | Medium | Different pattern | Same as LLM | ✅ NIM |
| Model Quality | High | 600M EN-only | 1.1B 25 langs | ✅ NIM |
| Customization | Low | Full control | Limited | ⚠️ SDK |
| Maturity | Medium | Proven | Newer but stable | ⚠️ SDK |

**The benefits outweigh the drawbacks**, especially for our multi-language roadmap.

---

## Technical Comparison

### Traditional Riva SDK vs NIMs

| Aspect | Riva SDK (Current) | Riva NIMs (Target) |
|--------|-------------------|-------------------|
| **Container** | Single `riva-speech` | Separate per model |
| **Model Format** | RMIR downloaded at startup | Pre-optimized in container |
| **Configuration** | Helm chart + model list | Simple env vars |
| **Scaling** | Monolithic | Microservice |
| **Multi-language** | Load all models in one server | Separate NIM per language |
| **API** | gRPC via riva.client | Same gRPC API ✅ |
| **Model Size** | 600M (Parakeet) | 1.1B (Parakeet) |

### Model Comparison: Parakeet 600M vs 1.1B

| Feature | Parakeet 600M (Current) | Parakeet 1.1B (NIM) |
|---------|------------------------|---------------------|
| Parameters | 600 million | 1.1 billion |
| Languages | English only | 25 languages |
| Architecture | Conformer-CTC | RNN-T |
| Accuracy | Good | Better (more params) |
| Latency | Low | Slightly higher |
| Hindi Support | ❌ No | ✅ Yes |

---

## Implementation Impact

### Code Changes Required

Minimal changes - NIMs use the same gRPC API:

```python
# Before (single Riva server)
auth = riva.client.Auth(uri="riva-server:50051")
asr_service = riva.client.ASRService(auth)
tts_service = riva.client.SpeechSynthesisService(auth)

# After (separate NIMs)
asr_auth = riva.client.Auth(uri="asr-nim:50051")
tts_auth = riva.client.Auth(uri="tts-nim:50051")
asr_service = riva.client.ASRService(asr_auth)
tts_service = riva.client.SpeechSynthesisService(tts_auth)
```

### Infrastructure Changes

| Component | Before | After |
|-----------|--------|-------|
| GPU 0 | LLM NIM | LLM NIM (unchanged) |
| GPU 1 | Riva Server (ASR+TTS) | ASR NIM |
| GPU 2 | Available | TTS NIM |

### Configuration Changes

```yaml
# Before
asr_endpoint: "riva-server:50051"
tts_endpoint: "riva-server:50051"

# After
asr_endpoint: "asr-nim:50051"
tts_endpoint: "tts-nim:50051"
```

---

## Risks and Mitigations

| Risk | Likelihood | Impact | Mitigation |
|------|------------|--------|------------|
| NIM API incompatibility | Low | High | Test with riva.client before switching |
| Higher latency | Medium | Medium | Benchmark before/after, rollback if needed |
| Model quality different | Low | Medium | Manual testing of transcription accuracy |
| GPU memory issues | Low | Low | NIMs use ~10GB, plenty of headroom on A100 |

### Rollback Plan

1. Keep old Riva Server running during migration
2. Gateway config change = instant rollback
3. No data migration required

---

## Consequences

### Positive

- ✅ Independent scaling of ASR and TTS
- ✅ Faster startup (CI/CD friendly)
- ✅ Multi-language support (Hindi roadmap)
- ✅ Consistent deployment pattern (all NIMs)
- ✅ Better model (1.1B params, 25 languages)
- ✅ Simpler updates (container tag change)

### Negative

- ❌ Reduced customization flexibility
- ❌ Uses 3 GPUs instead of 2 (can optimize with MIG later)
- ❌ Migration effort (~5 hours)

### Neutral

- 🔄 Same gRPC API, minimal code changes
- 🔄 Same client library (`riva.client`)

---

## Future Considerations

### MIG Optimization (Post v1.0.0)

After migration stabilizes, consolidate GPU usage with MIG:

```
Current (after migration):
GPU 0: LLM NIM (full 80GB)
GPU 1: ASR NIM (uses ~6GB of 80GB = 7.5% utilization)
GPU 2: TTS NIM (uses ~4GB of 80GB = 5% utilization)

Optimized (with MIG):
GPU 0: LLM NIM (full 80GB)
GPU 1: ASR NIM + TTS NIM (using MIG 1g.10gb instances)
GPU 2: Free for scaling
```

### Hindi Support

With Parakeet 1.1B NIM, Hindi ASR is available out-of-box. TTS requires Magpie TTS NIM.

---

## References

- [Parakeet 1.1B RNNT Multilingual ASR](https://build.nvidia.com/nvidia/parakeet-1_1b-rnnt-multilingual-asr)
- [NVIDIA NIM Documentation](https://docs.nvidia.com/nim/)
- [Riva SDK Documentation](https://docs.nvidia.com/deeplearning/riva/)
- [NIM Migration Plan](../guides/NIM_MIGRATION_PLAN.md)

---

## Changelog

| Date | Author | Change |
|------|--------|--------|
| 2026-01-04 | Platform Team | Initial ADR created |

