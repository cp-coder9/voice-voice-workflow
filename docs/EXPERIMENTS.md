# Experiments Log

Track all latency/accuracy experiments against the v0.5.1 baseline.

## Current Production Configuration (v0.6.0)

| Parameter | Value | Changed From | Location |
|-----------|-------|--------------|----------|
| LLM Model | `meta/llama-3.1-8b-instruct` | - | `values.yaml` → `config.llm.model` |
| max_tokens | `512` | `2048` (v0.5.1) | `values.yaml` → `config.llm.maxTokens` |
| temperature | `0.3` | `0.6` (v0.5.1) | `values.yaml` → `config.llm.temperature` |
| stop_sequences | None | - | Not configured |
| System Prompt | ~600 tokens (39 lines) | - | `values.yaml` → `config.llm.systemPrompt` |

---

## Baseline (v0.5.1) - Original Production State

### System Configuration

| Parameter | Value | Location |
|-----------|-------|----------|
| LLM Model | `meta/llama-3.1-8b-instruct` | `values.yaml` → `config.llm.model` |
| max_tokens | `2048` | `values.yaml` → `config.llm.maxTokens` |
| temperature | `0.6` | `values.yaml` → `config.llm.temperature` |
| stop_sequences | None | Not configured |
| System Prompt | ~600 tokens (39 lines) | `values.yaml` → `config.llm.systemPrompt` |

### Performance Metrics (2025-12-31 Baseline Capture)

| Scenario | Users | Requests | Success | RPS | E2E P50 | E2E P95 | E2E P99 |
|----------|-------|----------|---------|-----|---------|---------|---------|
| Baseline | 1 | 10 | 100% | 0.33 | 223ms | 520ms | 520ms |
| Light | 5 | 194 | 100% | 1.47 | 243ms | 541ms | 561ms |
| Medium | 20 | 2,192 | 100% | 6.48 | 374ms | 757ms | 831ms |
| Heavy | 50 | 4,128 | 100% | 11.05 | 1,309ms | 1,823ms | 1,982ms |

### Component Latencies (P50)

| Scenario | ASR | LLM TTFT | LLM Total | TTS |
|----------|-----|----------|-----------|-----|
| Baseline (1 user) | 482ms | 43ms | 430ms | 180ms |
| Light (5 users) | 537ms | 48ms | 446ms | 191ms |
| Medium (20 users) | 568ms | 72ms | 553ms | 291ms |
| Heavy (50 users) | 1,070ms | 492ms | 1,333ms | 784ms |

### LLM Total Latency (P99)

| Scenario | LLM Total P99 | Notes |
|----------|---------------|-------|
| Baseline | 1,180ms | Single user, no contention |
| Light | 1,238ms | Slight queue effects |
| Medium | 1,534ms | Moderate GPU contention |
| Heavy | 2,641ms | Heavy GPU saturation |

### System Configuration

| Component | Model | Deployment |
|-----------|-------|------------|
| ASR | Parakeet 1.1B NIM | K8s (asr-nim) |
| LLM | Llama 3.1 8B NIM | K8s (meta-llama3-8b-instruct) |
| TTS | Magpie TTS NIM | K8s (tts-nim) |

> **Note**: Prior to v1.0.0, ASR/TTS used Riva SDK (Parakeet 600M + FastPitch).

### Token Metrics Architecture

#### Source of Truth: NIM Metrics ONLY

**NIM uses the actual Llama tokenizer** - these counts are ACCURATE.

> ⚠️ **Gateway does NOT count tokens**. All token metrics come from NIM.

| Metric | Type | Description |
|--------|------|-------------|
| `request_generation_tokens_bucket` | Histogram | Per-request completion tokens |
| `request_prompt_tokens_bucket` | Histogram | Per-request prompt tokens |
| `generation_tokens_total` | Counter | Total output tokens |
| `prompt_tokens_total` | Counter | Total input tokens |
| `time_to_first_token_seconds_bucket` | Histogram | TTFT from NIM |

#### Why NIM Only?

- **Accuracy**: NIM uses the actual Llama tokenizer internally
- **Completeness**: Both prompt AND completion tokens available
- **No approximation**: Exact counts, not streaming chunk estimates
- **Standard**: Industry practice to get token counts from LLM inference engine

#### ServiceMonitor Configuration

NIM metrics are scraped via `nim-llm-monitor` ServiceMonitor:
```yaml
# k8s/observability/nim-servicemonitor.yaml
spec:
  endpoints:
    - port: api
      path: /v1/metrics
      interval: 15s
```

#### Recording Rules (Pre-computed Metrics)

Defined in `k8s/observability/prometheus-rules.yaml`:

| Recording Rule | Source | Use Case |
|----------------|--------|----------|
| `nim:completion_tokens:p50` | `request_generation_tokens_bucket` | Avg output tokens |
| `nim:completion_tokens:p95` | `request_generation_tokens_bucket` | Typical max output |
| `nim:completion_tokens:p99` | `request_generation_tokens_bucket` | Tune max_tokens |
| `nim:prompt_tokens:p50` | `request_prompt_tokens_bucket` | System prompt size |
| `nim:prompt_tokens:p95` | `request_prompt_tokens_bucket` | Prompt optimization |
| `nim:tokens_per_second:rate` | `generation_tokens_total` | Throughput |
| `nim:max_tokens_utilization:percent` | P50 / 2048 * 100 | Wastage indicator |
| `nim:tokens_total:1h` | prompt + generation | Cost tracking |

#### How to Verify Token Metrics

```bash
# Check NIM token metrics directly
kubectl port-forward -n voice-workflow svc/meta-llama3-8b-instruct 8000:8000
curl -s localhost:8000/v1/metrics | grep -E "request.*tokens|generation_tokens|prompt_tokens"

# Query K8s Prometheus for token recording rules
kubectl port-forward -n prometheus svc/kube-prometheus-stack-prometheus 9091:9090
curl -s "http://localhost:9091/api/v1/query?query=nim:completion_tokens:p50" | jq '.data.result[0].value[1]'
curl -s "http://localhost:9091/api/v1/query?query=nim:prompt_tokens:p50" | jq '.data.result[0].value[1]'
curl -s "http://localhost:9091/api/v1/query?query=generation_tokens_total" | jq '.data.result[0].value[1]'
```

#### Dashboard Panels

Grafana dashboard "🪙 Token Usage & Optimization (Source: NIM Metrics)" panels:

| Panel | Source |
|-------|--------|
| Avg Completion Tokens | `nim:completion_tokens:p50` |
| Avg Prompt Tokens | `nim:prompt_tokens:p50` |
| Tokens/sec | `nim:tokens_per_second:rate` |
| max_tokens Utilization % | `nim:max_tokens_utilization:percent` |
| Max Tokens (P99) | `nim:completion_tokens:p99` |
| Completion Tokens Distribution | `nim:completion_tokens:p50/p95/p99` |
| Prompt Tokens per Request | `nim:prompt_tokens:p50/p95` |
| Token Throughput | `generation_tokens_total`, `prompt_tokens_total` |
| Token Usage Over Time | `generation_tokens_total`, `prompt_tokens_total` |

#### Token Baseline (2025-12-31, from NIM metrics after load tests)

| Metric | Value | Notes |
|--------|-------|-------|
| **Completion P50** | 35 tokens | Typical response length |
| **Completion P95** | 92 tokens | Most responses stay under this |
| **Completion P99** | 98 tokens | Max needed for 99% of requests |
| **Prompt P50** | 350 tokens | System prompt + user query |
| **Prompt P95** | 485 tokens | Higher for complex queries |
| **Throughput** | 367 tokens/sec | Under heavy load (50 users) |

**max_tokens Analysis**:
| Current | Utilization | Recommendation |
|---------|-------------|----------------|
| 2048 | **~4%** | Lower to 256-512 |

> ⚠️ **Key Finding**: P99 completion is only 98 tokens, but max_tokens=2048.
> This means 96% of the token budget is wasted, causing unnecessary GPU memory pressure.

---

## Experiment Template

### Experiment: [Name]

**Branch**: `experiment/xxx`  
**Date**: YYYY-MM-DD  
**Goal**: What are you trying to improve?

**Hypothesis**: Expected outcome and why

**Changes**:
- Change 1
- Change 2

**Monitoring**:
- Grafana dashboard URL
- Key metrics to watch
- Duration of monitoring

**Results**:

| Metric | Baseline | Experiment | Delta |
|--------|----------|------------|-------|
| E2E P50 | 3.3s | ? | ? |
| E2E P95 | 4.0s | ? | ? |
| Throughput | 11 req/s | ? | ? |
| Success Rate | 100% | ? | ? |
| Completion Tokens (avg) | ? | ? | ? |

**Conclusion**: Keep / Discard / Needs more testing

**Notes**: Any observations, issues encountered

---

## Active Experiments

### Experiment: Lowering max_tokens for Voice

**Branch**: `experiment/loweringtokens`  
**Date**: 2025-12-31  
**Goal**: Reduce LLM response time by lowering max_tokens (voice doesn't need long responses)

**Hypothesis**: 
- Voice responses are typically short (~50-150 tokens)
- Current max_tokens=2048 is wasteful for voice use case
- Lower max_tokens = faster termination checks + less KV cache memory
- Expected: 20-40% reduction in LLM total generation time

**Changes**:
| Parameter | Baseline | Experiment | Rationale |
|-----------|----------|------------|-----------|
| max_tokens | 2048 | 512 | P99 completion tokens expected << 512 |
| temperature | 0.6 | 0.4 | More focused, concise responses |
| stop_sequences | None | `["\n\n", "?"]` | End after paragraph/question |

**Pre-Experiment Baseline Capture**:
```bash
# Run for 10 minutes with baseline config
# Record from Grafana Token Usage dashboard:
# 1. nim:completion_tokens:p50
# 2. nim:completion_tokens:p99
# 3. voice_gateway_llm_total_seconds P50/P95
# 4. voice_gateway_e2e_latency_seconds P50/P95
```

**Monitoring Plan**:
1. **Dashboard**: Voice Gateway - Token Usage & Optimization section
2. **Duration**: 30 minutes per variant (baseline → experiment)
3. **Load**: 10 concurrent users via load test script
4. **Key Metrics**:
   - `nim:completion_tokens:p50` - Should remain similar
   - `nim:completion_tokens:p99` - Must be < new max_tokens (512)
   - `voice_gateway_llm_total_seconds` - Should decrease
   - Truncation rate - Must be < 5%

**Rollback Criteria**:
- Truncation rate > 10% (responses being cut off)
- Success rate drops below 99%
- User-reported quality issues

**Baseline Results (2025-12-31, max_tokens=2048, temp=0.6)**:

| Load | E2E P50 | E2E P99 | LLM Total P50 | LLM Total P99 | RPS | Success |
|------|---------|---------|---------------|---------------|-----|---------|
| Light (5) | 243ms | 561ms | 446ms | 1,238ms | 1.47 | 100% |
| Medium (20) | 374ms | 831ms | 553ms | 1,534ms | 6.48 | 100% |
| Heavy (50) | 1,309ms | 1,982ms | 1,333ms | 2,641ms | 11.05 | 100% |

**Experiment Results (2025-12-31, max_tokens=512, temp=0.6)**:

| Load | E2E P50 | E2E P99 | RPS | Success |
|------|---------|---------|-----|---------|
| Light (5) | 251ms | 625ms | 1.46 | 100% |
| Medium (20) | 368ms | 804ms | 6.50 | 100% |
| Heavy (50) | 1,278ms | 1,963ms | 11.15 | 100% |

**Comparison (Baseline vs Experiment)**:

| Load | E2E P50 | Change | E2E P99 | Change | RPS | Change |
|------|---------|--------|---------|--------|-----|--------|
| Light (5) | 243→251ms | +3.3% | 561→625ms | +11.4% | 1.47→1.46 | -0.7% |
| Medium (20) | 374→368ms | **-1.6%** | 831→804ms | **-3.2%** | 6.48→6.50 | +0.3% |
| Heavy (50) | 1,309→1,278ms | **-2.4%** | 1,982→1,963ms | **-1.0%** | 11.05→11.15 | +0.9% |

**Token Metrics (unchanged)**:

| Metric | Value |
|--------|-------|
| Completion P50 | 35 tokens |
| Completion P95 | 92 tokens |
| Completion P99 | 98 tokens |
| Prompt P50 | 350 tokens |

**Conclusion**: ✅ **Safe to deploy - No degradation observed**

| What We Measured | Result |
|------------------|--------|
| Latency (P50/P99) | No degradation (within variance) |
| Throughput (RPS) | Unchanged (~11 req/s under heavy load) |
| Success rate | 100% (no truncation) |
| Token counts | Unchanged (P99=98, well below 512 limit) |

**What Could NOT Be Quantified**:
- KV cache memory savings (cache usage was <0.01% even under load)
- GPU memory reduction (would require memory-constrained environment)
- Theoretical benefits only apply at higher concurrency or limited GPU memory

**Recommendation**: 
- ✅ Deploy `max_tokens=512` - no downside observed, right-sizes the parameter
- ⚠️ KV cache/memory benefits are theoretical, not measured in this setup

**Notes**: 
- Baseline captured on 2025-12-31 with current production config
- Test audio files: test1.wav, test2.wav, test3.wav (~5s each)
- GPU memory was abundant (80GB), KV cache never exceeded 0.01%

---

### Experiment: Lower Temperature for Focused Responses

**Date**: 2025-12-31  
**Goal**: More consistent, focused responses for voice use case

**Change**:
| Parameter | Before | After | Rationale |
|-----------|--------|-------|-----------|
| temperature | 0.6 | 0.3 | Voice needs consistent, concise responses |

**What Temperature Controls**:
- Lower values (0.0-0.3): More deterministic, focused, repetitive
- Medium values (0.4-0.7): Balanced creativity and consistency
- Higher values (0.8-1.0): More creative, varied, potentially off-topic

**Expected Benefits**:
- More consistent response style
- Shorter, more focused answers
- Less rambling or off-topic content

**What Could NOT Be Tested**:
- ⚠️ **Accuracy/quality testing not in place**
- Cannot measure response relevance or correctness
- Cannot detect hallucination rate changes
- User satisfaction testing not implemented

**Conclusion**: ✅ **Deployed without accuracy testing**

| Tested | Not Tested |
|--------|------------|
| System still functional | Response quality |
| No errors | User satisfaction |
| Latency unchanged (expected) | Hallucination rate |

**Risk Mitigation**:
- Can revert by changing `temperature: "0.6"` in `values.yaml`
- Monitor user feedback for quality issues
- Consider implementing accuracy testing in future

---

## Completed Experiments

### 1. max_tokens Reduction (2025-12-31)
- **Change**: 2048 → 512
- **Result**: ✅ No degradation, deployed to production
- **Version**: v0.6.0

### 2. Temperature Reduction (2025-12-31)
- **Change**: 0.6 → 0.3
- **Result**: ✅ Deployed (accuracy not tested)
- **Version**: v0.6.0

---

## Planned Experiments

### 1. Speculative Decoding for LLM
- **Hypothesis**: Can reduce TTFT by 30-50%
- **Branch**: `experiment/speculative-decoding`
- **Risk**: May need model support

### 2. Whisper vs Parakeet ASR
- **Hypothesis**: Whisper may have better accuracy for accents
- **Branch**: `experiment/whisper-asr`
- **Risk**: Whisper may have higher latency
- **Note**: Current stack uses Parakeet 1.1B NIM

### 3. Smaller LLM (3B / Quantized)
- **Hypothesis**: Faster inference, may trade accuracy
- **Branch**: `experiment/llm-3b`
- **Risk**: Response quality degradation

### 4. Streaming Optimizations
- **Hypothesis**: Start LLM before ASR fully complete
- **Branch**: `experiment/early-llm-start`
- **Risk**: May get partial/incorrect transcripts

### 5. TTS Voice Comparison
- **Hypothesis**: Different Magpie TTS voices may have better quality
- **Branch**: `experiment/tts-voice`
- **Note**: Current stack uses Magpie TTS NIM (multilingual)

