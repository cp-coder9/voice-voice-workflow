# Experiments Log

Track all latency/accuracy experiments against the v0.5.1 baseline.

## Baseline (v0.5.1)

| Metric | Value |
|--------|-------|
| ASR Model | Riva Parakeet |
| LLM Model | Llama 3.1 8B (NIM) |
| TTS Model | FastPitch + HiFiGAN |
| E2E P50 | 3.3s |
| E2E P95 | 4.0s |
| Throughput | 11 req/s (GPU-bound) |
| Success Rate | 100% |

---

## Experiment Template

### Experiment: [Name]

**Branch**: `experiment/xxx`  
**Date**: YYYY-MM-DD  
**Goal**: What are you trying to improve?

**Changes**:
- Change 1
- Change 2

**Results**:

| Metric | Baseline | Experiment | Delta |
|--------|----------|------------|-------|
| E2E P50 | 3.3s | ? | ? |
| E2E P95 | 4.0s | ? | ? |
| Throughput | 11 req/s | ? | ? |
| Success Rate | 100% | ? | ? |

**Conclusion**: Keep / Discard / Needs more testing

**Notes**: Any observations, issues encountered

---

## Completed Experiments

_None yet_

---

## Planned Experiments

### 1. Speculative Decoding for LLM
- **Hypothesis**: Can reduce TTFT by 30-50%
- **Branch**: `experiment/speculative-decoding`
- **Risk**: May need model support

### 2. Whisper vs Riva ASR
- **Hypothesis**: Whisper may have better accuracy for accents
- **Branch**: `experiment/whisper-asr`
- **Risk**: Whisper may have higher latency

### 3. Smaller LLM (3B / Quantized)
- **Hypothesis**: Faster inference, may trade accuracy
- **Branch**: `experiment/llm-3b`
- **Risk**: Response quality degradation

### 4. Streaming Optimizations
- **Hypothesis**: Start LLM before ASR fully complete
- **Branch**: `experiment/early-llm-start`
- **Risk**: May get partial/incorrect transcripts

### 5. TTS Model Comparison
- **Hypothesis**: Alternative TTS may be faster
- **Branch**: `experiment/tts-comparison`
- **Risk**: Voice quality differences

