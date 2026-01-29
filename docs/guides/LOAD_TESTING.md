# Load Testing Guide

End-to-end load testing for the Voice Gateway pipeline.

> ⚠️ **Known Issues with Current Metrics** (January 2026)
> 
> The current measurement system has **18 identified problems**. See:
> - 📊 **[Measurement Problems Analysis](MEASUREMENT_PROBLEMS_ANALYSIS.md)** — Full breakdown with Priority Matrix
> - 🔧 **[Load Test Metrics v2](features/LOAD_TEST_METRICS_V2.md)** — Implementation plan (expanded with quality/UX metrics)
> 
> | Issue | Impact | Status |
> |-------|--------|--------|
> | Negative latency values | Data invalid for some metrics | 🔴 Critical |
> | Queue time conflated with compute | Can't diagnose bottlenecks | 🔴 Critical |
> | E2E anchor points wrong | Not comparable to industry | 🔴 Critical |
> | Missing TTFT/ITL token metrics | Can't characterize LLM | 🟠 High |
> | No first-sentence latency | Missing UX-critical metric | 🟠 High |
> | No TTS TTFB separation | Can't optimize TTS | 🟠 High |
> | No RTFX throughput | Can't compare to real-time | 🟠 High |
> | No audio duration normalization | Results not comparable | 🟠 High |
> | No intermediate vs final ASR | Can't evaluate speculative | 🟠 High |
> | Only min/max/avg (no percentiles) | Can't track P95/P99 for SLAs | 🟠 High |
> | No GPU metrics correlation | Missing resource data | 🟡 Medium |
> | No time-series data | Can't see degradation | 🟡 Medium |
> | **No quality metrics (WER/MOS)** | Can't detect ASR/TTS degradation | 🔵 NEW |
> | **No UX latency targets (TTFW)** | Can't verify <400ms first word | 🔵 NEW |
> | **No conversation-level metrics** | Missing turn completion rates | 🔵 NEW |

## Benchmark Results (January 11, 2026 - v1.7.0 with Phrase-Level TTS + HPA Fix)

| Scenario | Users | Requests | Success Rate | P50 | P95 | P99 | Throughput |
|----------|-------|----------|--------------|-----|-----|-----|------------|
| Baseline | 1 | 5 | 100% | **181ms** | **989ms** | 989ms | 0.17 req/s |
| Light | 5 | 87 | 100% | **270ms** | **406ms** | 484ms | 0.66 req/s |
| Medium | 20 | 649 | 99.8% | **579ms** | **782ms** | 836ms | 1.92 req/s |
| **Heavy** | 50 | 678 | 95.4% | **601ms** | **630ms** | **1,083ms** | 1.81 req/s |

### v1.6.0 vs v1.7.0 Comparison (Heavy Load - 50 Users)

| Metric | v1.6.0 (Barge-In) | v1.7.0 (Phrase-Level TTS) | **Change** |
|--------|-------------------|---------------------------|------------|
| E2E P50 | 602ms | **601ms** | Same ✅ |
| E2E P95 | 624ms | **630ms** | Same ✅ |
| E2E P99 | 895ms | 1,083ms | +21% |
| Success Rate | 98.4% | 95.4% | -3% |
| Throughput | 1.86 req/s | 1.81 req/s | ~Same |

> **Note**: Phrase-level TTS (v1.7.0) splits LLM output at natural phrase boundaries (sentences, clauses) to start TTS earlier. This reduces time-to-first-audio for long responses while maintaining natural prosody.

### 🔧 HPA Fix Applied (January 11, 2026)

The LLM HPA was incorrectly targeting `meta-llama3-8b-instruct` (doesn't exist) instead of `qwen-2-5-7b-instruct`. This has been corrected:

```bash
kubectl patch hpa nim-llm-hpa -n voice-workflow --type='json' \
  -p='[{"op": "replace", "path": "/spec/scaleTargetRef/name", "value": "qwen-2-5-7b-instruct"}]'
```

**After fix:**
- ✅ LLM HPA now correctly scales `qwen-2-5-7b-instruct` (1→2 replicas under load)
- ✅ Gateway HPA working correctly (scaled to 5 pods during heavy test)
- ✅ Custom metrics (`num_requests_waiting`) now flowing correctly

**Key Findings (v1.7.0 - Phrase-Level TTS):**
- ✅ **P50/P95 latency maintained** - phrase splitting doesn't degrade perceived latency
- ✅ **Smart heuristic buffering** prevents "prosody reset" issues with natural speech
- ✅ **HPA scaling working** - LLM scaled from 1→2, Gateway scaled to max (5)
- ⚠️ Higher error rate under sustained heavy load (31 DEADLINE_EXCEEDED vs 11 in v1.6.0)
- 📊 New metrics: `tts_phrase_length_words`, `tts_phrase_trigger_total` (strong/weak/flush)

### Comparison: With vs Without Filler Audio (Heavy Load - 50 Users)

| Metric | v1.3.0 (No Filler) | v1.5.0 (With Filler) | **Improvement** |
|--------|-------------------|---------------------|-----------------|
| E2E P50 | 1,319ms | **602ms** | **-54%** ✅ |
| E2E P95 | 1,844ms | **636ms** | **-66%** ✅ |
| E2E P99 | 2,034ms | **931ms** | **-54%** ✅ |

> 📊 **Detailed analysis**: See [LOAD_TEST_RESULTS.md](./LOAD_TEST_RESULTS.md) for component-level breakdown and interpretation.

**Key Findings (v1.5.0 - Filler Audio):**
- ✅ **Filler audio reduces perceived latency by 54-66%** under heavy load
- ✅ Users receive audio feedback within 600ms (filler timeout threshold)
- ✅ Voice Clone Cache works perfectly (3 phrases, ~77KB, zero runtime inference)
- ⚠️ 7 DEADLINE_EXCEEDED errors under heavy load (1.1%)
- 📊 Filler audio triggered under load (validates First-Chunk Timeout pattern)

### v1.6.0 Results (January 10, 2026 - Barge-In + Filler Audio)

| Scenario | Users | Requests | Success Rate | P50 | P95 | P99 | Throughput |
|----------|-------|----------|--------------|-----|-----|-----|------------|
| Baseline | 1 | 5 | 100% | **180ms** | **316ms** | 316ms | 0.17 req/s |
| Light | 5 | 105 | 100% | **235ms** | **399ms** | 445ms | 0.80 req/s |
| Medium | 20 | 637 | 99.7% | **663ms** | **818ms** | 907ms | 1.88 req/s |
| **Heavy** | 50 | 696 | 98.4% | **602ms** | **624ms** | **895ms** | 1.86 req/s |

**Key Findings (v1.6.0 - Barge-In):**
- ✅ Barge-in enables mid-response interruption (Hot-Cut pattern)
- ✅ Client-side VAD with adaptive noise floor
- ✅ Pre-roll buffer captures ~500ms audio before interrupt
- ⚠️ 11 DEADLINE_EXCEEDED errors under heavy load (1.6%)
- ✅ TTS NIM MIG configuration validated with new deployment

### v1.5.0 Results (January 9, 2026 - Filler Audio)

| Scenario | Users | Requests | Success Rate | P50 | P95 | P99 | Throughput |
|----------|-------|----------|--------------|-----|-----|-----|------------|
| Baseline | 1 | 5 | 100% | **138ms** | **288ms** | 288ms | 0.17 req/s |
| Light | 5 | 99 | 100% | **259ms** | **487ms** | 622ms | 0.75 req/s |
| Medium | 20 | 549 | 100% | **610ms** | **1,265ms** | 1,349ms | 1.62 req/s |
| **Heavy** | 50 | 618 | 98.9% | **602ms** | **636ms** | **931ms** | 1.65 req/s |

### Historical Results (v1.3.0 - December 2025 - No Filler Audio)

| Scenario | Users | Requests | Success Rate | P50 | P95 | P99 | Throughput |
|----------|-------|----------|--------------|-----|-----|-----|------------|
| Baseline | 1 | 10 | 100% | 242ms | 516ms | 516ms | 0.33 req/s |
| Light | 5 | 192 | 100% | 243ms | 539ms | 569ms | 1.45 req/s |
| Medium | 20 | 2,177 | 100% | 373ms | 745ms | 838ms | 6.44 req/s |
| Heavy | 50 | 4,108 | 100% | 1,319ms | 1,844ms | 2,034ms | 11.00 req/s |
| GPU Saturation | 75 | 3,497 | 100% | 2,496ms | 3,116ms | 3,334ms | 10.99 req/s |
| Breakpoint | 100 | 5,679 | 100% | 3,304ms | 4,045ms | 4,231ms | 11.18 req/s |

**Key Findings (v1.3.0 - No Filler):**
- ✅ System handles 50 concurrent users with 100% success rate
- ⚠️ E2E latency increases ~5.4x under 50x load (242ms → 1,319ms P50)
- ✅ Throughput scales from 0.33 to 11 req/s (33x improvement)
- 🔴 **Primary bottleneck**: LLM TTFT (11x degradation under heavy load)
- 🟡 **Secondary bottleneck**: TTS (4x degradation under heavy load)

## Architecture

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                           LOAD TEST FRAMEWORK                                 │
├──────────────────────────────────────────────────────────────────────────────┤
│                                                                               │
│   ┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐        │
│   │  LoadTestConfig │     │   AudioPool     │     │ ResultsCollector│        │
│   │  (scenarios)    │     │ (WAV files)     │     │ (metrics)       │        │
│   └─────────────────┘     └─────────────────┘     └─────────────────┘        │
│           │                       │                       ▲                   │
│           ▼                       ▼                       │                   │
│   ┌───────────────────────────────────────────────────────┴───────────────┐  │
│   │                      LoadTestRunner (asyncio)                          │  │
│   │   ┌───────────┐  ┌───────────┐  ┌───────────┐       ┌───────────┐     │  │
│   │   │ Worker 1  │  │ Worker 2  │  │ Worker 3  │  ...  │ Worker N  │     │  │
│   │   └─────┬─────┘  └─────┬─────┘  └─────┬─────┘       └─────┬─────┘     │  │
│   │         └──────────────┴──────────────┴───────────────────┘           │  │
│   └───────────────────────────────────────────────────────────────────────┘  │
│                                        │                                      │
└────────────────────────────────────────┼──────────────────────────────────────┘
                                         │ gRPC BiDi Stream
                                         ▼
                              ┌────────────────────┐
                              │  Voice Gateway     │
                              │  (port 50051)      │
                              └────────────────────┘
                                         │
                              Prometheus metrics (port 8080)
                                         │
                                         ▼
                              ┌────────────────────┐
                              │  Grafana Dashboard │
                              │  "Load Testing"    │
                              └────────────────────┘
```

## Quick Start

### 1. Prepare Test Audio

Create a directory with 16kHz WAV files:

```bash
mkdir -p ~/voice-voice-workflow/services/voice-gateway/tests/load/test_audio
cd ~/voice-voice-workflow/services/voice-gateway/tests/load

# Option A: Create silence for testing
uv run python load_test.py --create-test-audio --audio-dir ./test_audio

# Option B: Copy real audio files (recommended for accurate testing)
cp /path/to/your/test-queries/*.wav ./test_audio/
```

### 2. Setup Port Forwarding (on Server)

```bash
# Gateway (required for load tests)
kubectl port-forward -n voice-workflow svc/voice-gateway-gateway 50051:50051 --address 0.0.0.0 &

# Grafana (for monitoring) - use 3000
kubectl port-forward -n prometheus svc/kube-prometheus-stack-grafana 3000:80 --address 0.0.0.0 &

# Prometheus (optional) - use 9091 if 9090 is busy
kubectl port-forward -n prometheus svc/kube-prometheus-stack-prometheus 9091:9090 --address 0.0.0.0 &

# Verify ports
nc -zv localhost 50051 && nc -zv localhost 3000 && nc -zv localhost 9091
```

### 3. SSH Tunnel from Mac (for Grafana access)

```bash
# On your Mac - open SSH tunnel
ssh -L 3001:localhost:3000 -L 9092:localhost:9091 sagdesai@10.41.88.111

# Then access on Mac:
# Grafana: http://localhost:3001 (login: admin / prom-operator)
# Prometheus: http://localhost:9092
```

### 4. Run Load Test

```bash
cd ~/voice-voice-workflow/services/voice-gateway/tests/load

# Baseline test (1 user)
uv run python load_test.py --scenario baseline --audio-dir ./test_audio

# Light load (5 users)
uv run python load_test.py --scenario light --audio-dir ./test_audio

# Medium load (20 users)
uv run python load_test.py --scenario medium --audio-dir ./test_audio --output results.json

# Heavy load (50 users)
uv run python load_test.py --scenario heavy --audio-dir ./test_audio -v
```

## Test Scenarios

| Scenario | Users | Ramp Up | Hold | Purpose |
|----------|-------|---------|------|---------|
| `baseline` | 1 | 0s | 30s | Establish latency baseline |
| `light` | 5 | 10s | 2min | Normal operation |
| `medium` | 20 | 30s | 5min | Typical peak load |
| `heavy` | 50 | 60s | 5min | Stress test |
| `spike` | 100 | 5s | 30s | Sudden burst |
| `endurance` | 20 | 30s | 30min | Stability test |
| `breakpoint` | 100 | 3min | 5min | Find failure threshold |
| `gpu_saturation` | 75 | 2min | 3min | Saturate GPU with aggressive load |

## Custom Configuration

```bash
# Custom user count and duration
uv run python load_test.py --users 30 --duration 180 --ramp-up 60 --audio-dir ./test_audio

# With output files
uv run python load_test.py --scenario medium \
    --audio-dir ./test_audio \
    --output report.json \
    --output-raw raw_results.json \
    -v
```

## CLI Options

```
--target, -t        Target URL (default: localhost:50051)
--audio-dir, -a     Directory with test WAV files
--scenario, -s      Predefined scenario (baseline/light/medium/heavy/spike/endurance)
--users, -u         Max concurrent users (overrides scenario)
--duration, -d      Hold duration in seconds
--ramp-up           Ramp up time in seconds
--ramp-down         Ramp down time in seconds
--think-time        Pause between requests per user (default: 1s)
--output, -o        JSON report output file
--output-raw        Raw results output file
--verbose, -v       Verbose output
--debug             Debug output
```

## Metrics & Visualization

### Grafana Dashboard

The load test results are automatically visible in the Grafana dashboard:

1. Access Grafana (see [OBSERVABILITY.md](./OBSERVABILITY.md))
2. Open "Voice Gateway Performance" dashboard
3. Scroll to "Load Testing" section

Key panels:
- **Concurrent Users Over Time**: Shows ramp-up/down pattern
- **Throughput (Requests/min)**: Request rate over time
- **Latency vs Load**: Correlation between users and latency
- **Latency Distribution**: Requests by latency bucket

### Interpreting Results

**Good Results:**
- P95 latency < 3s
- Error rate < 1%
- Latency doesn't spike with more users
- GPU utilization < 90%

**Warning Signs:**
- Latency increases linearly with users → GPU bottleneck
- Error rate spikes → Memory/connection limits
- P99 >> P95 → Outlier issues

## Programmatic Usage

```python
import asyncio
from load import LoadTestConfig, LoadTestRunner, TestScenario

async def main():
    # Use predefined scenario
    config = LoadTestConfig.from_scenario(
        TestScenario.MEDIUM,
        target_url="localhost:50051",
        audio_dir="./test_audio",
    )
    
    # Or custom config
    config = LoadTestConfig(
        target_url="localhost:50051",
        audio_dir="./test_audio",
        max_users=25,
        ramp_up_time=30,
        hold_time=120,
        think_time=2.0,
    )
    
    # Run test
    runner = LoadTestRunner(config)
    collector = await runner.run()
    
    # Get report
    report = collector.generate_report()
    print(f"Success rate: {report['summary']['success_rate']*100:.1f}%")
    print(f"P95 latency: {report['latency']['e2e']['p95']*1000:.0f}ms")
    
    # Save results
    collector.save_report("report.json", config.to_dict())

asyncio.run(main())
```

## Creating Test Audio on Mac

For accurate testing, use real voice queries recorded on your Mac.

### Option A: Using sox (Recommended)

```bash
# Install sox
brew install sox

# Create directory
mkdir -p ~/Desktop/voice-test-audio
cd ~/Desktop/voice-test-audio

# Record queries (press Ctrl+C to stop each recording)
# Format: 16kHz, mono, 16-bit PCM WAV

# Short queries (1-3 seconds)
sox -d -r 16000 -c 1 -b 16 short_time.wav          # "What time is it?"
sox -d -r 16000 -c 1 -b 16 short_hello.wav         # "Hello, how are you?"

# Medium queries (3-8 seconds)
sox -d -r 16000 -c 1 -b 16 medium_explain.wav      # "Explain how AI works"

# Verify recordings
for f in *.wav; do echo "$f: $(sox --info -D $f)s @ $(sox --info -r $f)Hz"; done
```

### Option B: Using QuickTime Player

1. Open **QuickTime Player**
2. **File → New Audio Recording**
3. Click record, speak your query, click stop
4. **File → Export As → Audio Only** (saves as .m4a)
5. Convert to WAV:

```bash
# Install ffmpeg
brew install ffmpeg

# Convert all m4a files
cd ~/Desktop/voice-test-audio
for f in *.m4a; do
    ffmpeg -i "$f" -ar 16000 -ac 1 -acodec pcm_s16le "${f%.m4a}.wav"
done
```

### Transfer to Server

```bash
scp -r ~/Desktop/voice-test-audio/* sagdesai@10.41.88.111:~/voice-voice-workflow/services/voice-gateway/tests/load/test_audio/
```

### Test Audio Recommendations

| Type | Duration | Example Queries |
|------|----------|-----------------|
| Short | 1-3s | "What time is it?", "Hello" |
| Medium | 3-8s | "Explain how machine learning works" |
| Long | 8s+ | Detailed technical questions |

**Tip**: Include variety in your test audio - different query types stress different parts of the pipeline.

## Troubleshooting

### "No WAV files found"
```bash
# Check audio directory
ls -la ./test_audio/*.wav

# Create test audio
uv run python load_test.py --create-test-audio --audio-dir ./test_audio
```

### "Connection refused"
```bash
# Verify port forwarding
kubectl port-forward -n voice-workflow svc/voice-gateway-gateway 50051:50051 --address 0.0.0.0

# Check service
kubectl get svc -n voice-workflow
```

### "Sample rate mismatch"
```bash
# Check file sample rate
ffprobe test.wav 2>&1 | grep "Stream"

# Convert to 16kHz
ffmpeg -i test.wav -ar 16000 test_16k.wav
```

### High error rates
```bash
# Check gateway logs
kubectl logs -n voice-workflow deploy/voice-gateway-gateway -f

# Check GPU memory
kubectl exec -n voice-workflow deploy/voice-gateway-gateway -- nvidia-smi
```

## How Request Flow Works

Each audio file represents one complete conversation turn:

```
┌────────────────────────────────────────────────────────────────────────────┐
│                          SINGLE REQUEST FLOW                                │
├────────────────────────────────────────────────────────────────────────────┤
│                                                                             │
│  1. AUDIO STARTS                                                            │
│     └─► Worker streams audio chunks from WAV file                          │
│                                                                             │
│  2. AUDIO ENDS (all chunks sent)                                           │
│     └─► ASR gets silence/end-of-stream                                     │
│     └─► ASR produces FINAL transcript (is_final=true)                      │
│                                                                             │
│  3. LLM GENERATION                                                          │
│     └─► Gateway sends final transcript to LLM                              │
│     └─► LLM streams tokens until it naturally stops (EOS token)            │
│     └─► OpenAI stream ends when LLM outputs EOS or max_tokens reached      │
│                                                                             │
│  4. TTS SYNTHESIS                                                           │
│     └─► Each sentence is synthesized to audio                              │
│     └─► Audio chunks sent back to client                                   │
│                                                                             │
│  5. END_OF_TURN EVENT                                                       │
│     └─► Gateway sends END_OF_TURN when LLM+TTS complete                    │
│     └─► Worker detects this and records request as complete                │
│                                                                             │
└────────────────────────────────────────────────────────────────────────────┘
```

**Key Points:**
- Each WAV file = one question = one LLM response = one request
- LLM stops when it generates end-of-sequence token or hits `max_tokens`
- Worker waits for `END_OF_TURN` event to mark request complete
- This is single-turn testing (not multi-turn conversation)

## Best Practices

1. **Baseline First**: Always run baseline before load tests
2. **Realistic Audio**: Use real voice queries, not silence
3. **Monitor GPU**: Watch GPU utilization during tests
4. **Gradual Increase**: Start with light load, increase gradually
5. **Multiple Runs**: Run each scenario 2-3 times for consistency
6. **Cool Down**: Wait 1-2 minutes between heavy tests

---

## Future Enhancements (Roadmap)

The following testing expansions are planned to validate production SLAs and find system limits.

### Planned Scenarios

| Scenario | Users | Duration | Purpose |
|----------|-------|----------|---------|
| `breakpoint` | 100+ | 10min | Find failure threshold |
| `endurance_long` | 25 | 4 hours | Catch memory leaks |
| `endurance_overnight` | 20 | 8 hours | Detect slow resource exhaustion |
| `burst` | 75 | 5x60s | Repeated spike bursts with cooldown |

### Breakpoint & Saturation Testing

Find where the system fails:
- **GPU memory limits**: Identify when GPU OOM occurs
- **Connection pool exhaustion**: Max concurrent gRPC streams
- **CPU saturation**: Gateway processing limits

```python
# Planned scenario (not yet implemented)
TestScenario.BREAKPOINT: {
    "max_users": 100,
    "ramp_up_time": 180,     # 3 min slow ramp
    "hold_time": 600,        # 10 min hold
    "ramp_down_time": 60,
    "think_time": 0.5,
}
```

### Extended Endurance Testing

Catch issues that only appear over time:
- **Memory leaks** in gateway or NIM services
- **Connection leaks** in gRPC channels
- **GPU memory fragmentation**

```python
# Planned scenario (not yet implemented)
TestScenario.ENDURANCE_LONG: {
    "max_users": 25,
    "ramp_up_time": 60,
    "hold_time": 14400,      # 4 hours
    "ramp_down_time": 60,
    "think_time": 2.5,
}
```

### Variable Audio Length Testing

Test with realistic traffic distribution:

| Audio Type | Duration | Examples |
|------------|----------|----------|
| Ultra-short | 0.5-1s | "Yes", "No", "Stop" |
| Short | 1-3s | "What time is it?" |
| Medium | 3-8s | Normal queries |
| Long | 10-20s | Detailed questions |
| Very long | 30s+ | Edge case stress |

### Component Isolation Testing

Test individual services to identify bottlenecks:

| Component | Test Type | Goal |
|-----------|-----------|------|
| ASR only | Direct ASR NIM load | Transcription throughput |
| LLM only | Direct NIM load | Token generation rate |
| TTS only | Direct TTS NIM load | Synthesis throughput |
| Gateway (mocked) | Mock backends | Gateway scalability |

### Multi-Language Load Testing

- Concurrent language testing (en-US + hi-IN simultaneous)
- Per-language latency baselines
- Language-specific bottleneck identification

### Failure Injection Testing (Chaos Engineering)

- **Network latency injection**: Simulate degraded network
- **Service timeout simulation**: Test graceful degradation
- **Partial failure testing**: One backend down, others up
- **Recovery testing**: How fast does the system recover?

### Current vs Target Coverage

| Aspect | Current | Target |
|--------|---------|--------|
| Max tested users | 50 | 150+ |
| Max endurance | 30 min | 8 hours |
| Languages tested | 1 (en-US) | 2+ (en-US, hi-IN) |
| Audio length variety | Limited | Full spectrum |
| Component isolation | None | All components |
| Failure injection | None | Network, timeout, partial |

> See [ROADMAP.md](../ROADMAP.md#phase-6-testing-expansion-) for implementation timeline.
