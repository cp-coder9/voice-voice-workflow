# Feature: Filler Audio & Acknowledgment Sounds

**Status**: ✅ Implemented  
**Version**: 1.5.0  
**Pattern**: First-Chunk Timeout (Producer-Consumer)

---

## Overview

Provides instant audio acknowledgment ("Hmm...", "Let me think...") when response generation is slow. Uses the **First-Chunk Timeout** pattern - the gold standard for voice UX.

### How It Works

```
User stops speaking
    │
    ▼ ASR Final transcript
    │
    ├──────────────────────────────┐
    │                              │
    ▼                              ▼
  Producer                    Timeout Timer
  (LLM → TTS → Queue)          (600ms default)
    │                              │
    │                              │
    ▼                              ▼
  First Audio Chunk           Timer Fires
    │                              │
    └────────── RACE ──────────────┘
                │
                ▼
        If audio wins: Send audio directly (no filler)
        If timer wins: Send filler, then audio when ready
```

### Key Benefits

| Benefit | Description |
|---------|-------------|
| **Zero false positives** | Filler only sent when actually needed |
| **Perfect timing** | User hears something at exactly `timeout` ms |
| **Voice consistency** | Fillers use same TTS voice as responses |
| **No prediction needed** | Reacts to actual timing, not guesses |

---

## Configuration

### Helm Values (`values.yaml`)

```yaml
config:
  filler:
    enabled: true                              # Master switch
    phrases: "Hmm...,Let me think...,One moment..."  # Comma-separated
    silenceTimeoutMs: "600"                    # When to send filler
```

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `FILLER_ENABLED` | `true` | Enable/disable filler audio |
| `FILLER_PHRASES` | `Hmm...,Let me think...,One moment...` | Phrases to pre-generate |
| `FILLER_SILENCE_TIMEOUT_MS` | `600` | Timeout before sending filler |

---

## Architecture: Producer-Consumer Pattern

### Why This Pattern?

The challenge: You can't easily "race" a timeout against audio arrival in a linear async loop.

**Solution**: Decouple generation (Producer) from streaming (Consumer) using `asyncio.Queue`.

```python
# Producer (background task)
async def audio_producer():
    async for text in llm_stream:
        await queue.put(('llm_chunk', text))
        if sentence_complete:
            async for audio in tts_stream:
                await queue.put(('audio', audio))
    await queue.put(('end', None))

# Consumer (main loop)
while True:
    try:
        item = await asyncio.wait_for(queue.get(), timeout=0.6)
        # Process item...
    except asyncio.TimeoutError:
        # Send filler!
        yield filler_audio
```

### Flow Diagram

```
┌─────────────────────────────────────────────────────────────────┐
│                         StreamAudio                              │
│                                                                  │
│  ┌────────────────────┐         ┌────────────────────────────┐  │
│  │   Audio Producer   │         │      Audio Consumer         │  │
│  │   (Background)     │         │      (Main Generator)       │  │
│  │                    │         │                              │  │
│  │  LLM Stream        │         │  wait_for(queue, timeout)   │  │
│  │      │             │ Queue   │         │                    │  │
│  │      ▼             │────────▶│         ▼                    │  │
│  │  TTS Synthesis     │         │  TimeoutError?               │  │
│  │      │             │         │    YES → Send Filler         │  │
│  │      ▼             │         │    NO  → Send Audio          │  │
│  │  queue.put(audio)  │         │                              │  │
│  └────────────────────┘         └────────────────────────────┘  │
└─────────────────────────────────────────────────────────────────┘
```

---

## Implementation Details

### Voice Clone Cache (Startup)

At gateway startup, filler phrases are pre-generated using TTS:

```python
def _init_filler_cache(self):
    """Pre-generate fillers using same TTS voice as responses."""
    tts_client = TTSClient(auth=self.tts_auth, ...)
    
    for phrase in ["Hmm...", "Let me think...", "One moment..."]:
        audio = tts_client.synthesize_sync(phrase)
        self.filler_audio[phrase] = audio  # ~16KB per phrase
```

**Benefits:**
- Voice matches response audio perfectly
- Zero runtime TTS cost for fillers
- Auto-updates when TTS model changes

**Startup Impact:** ~600ms (3 phrases × 200ms each)

### Timeout Configuration

| Timeout | Use Case |
|---------|----------|
| 400ms | Aggressive - sends filler more often |
| **600ms** | **Recommended** - research-backed sweet spot |
| 800ms | Conservative - fewer fillers, more silence |

---

## Metrics

### Prometheus Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `voice_gateway_filler_sent_total` | Counter | Fillers sent (by phrase) |
| `voice_gateway_filler_skipped_total` | Counter | Fillers skipped (by reason) |
| `voice_gateway_filler_cache_size_bytes` | Gauge | Cache memory usage |

### Grafana Queries

```promql
# Filler rate (what % of responses needed filler?)
sum(rate(voice_gateway_filler_sent_total[5m])) / 
sum(rate(voice_gateway_requests_total[5m]))

# Most common filler phrase
topk(3, sum by (phrase) (voice_gateway_filler_sent_total))

# Skip reasons
sum by (reason) (rate(voice_gateway_filler_skipped_total[5m]))
```

---

## Testing

### Verify Filler Cache at Startup

```bash
# Check logs for filler initialization
kubectl logs -l app=voice-gateway | grep -i filler

# Expected output:
# Initializing filler audio cache (3 phrases)...
# Cached filler: 'Hmm...' (15,872 bytes)
# Cached filler: 'Let me think...' (24,576 bytes)
# Cached filler: 'One moment...' (20,480 bytes)
# Filler cache ready: 3 phrases, 60,928 bytes, timeout=600ms
```

### Verify Filler Metrics

```bash
# Port-forward to metrics
kubectl port-forward -n voice-workflow svc/voice-gateway-gateway 8080:8080

# Check metrics
curl localhost:8080/metrics | grep filler
```

### Test Scenarios

| Scenario | Expected Behavior |
|----------|-------------------|
| Fast response (< 600ms) | No filler, audio plays immediately |
| Slow response (> 600ms) | Filler at 600ms, then audio |
| Very slow (> 2s) | Filler at 600ms, audio whenever ready |
| Filler disabled | No filler ever, normal flow |

### Load Test Verification

```bash
# Run load test, check filler ratio
# High filler ratio = system under stress
# Low filler ratio = system performing well
```

---

## Tuning Guide

### When to Adjust Timeout

| Symptom | Action |
|---------|--------|
| Filler feels unnecessary | Increase timeout (700-800ms) |
| Too much silence before filler | Decrease timeout (400-500ms) |
| Filler interrupts fast responses | Check E2E latency, may need system optimization |

### When to Adjust Phrases

| Language | Recommended Phrases |
|----------|---------------------|
| English | "Hmm...", "Let me think...", "One moment..." |
| Hindi | "हम्म...", "एक पल...", "सोचने दो..." |
| Formal | "One moment please...", "Let me check..." |
| Casual | "Hmm...", "So...", "Well..." |

---

## Files Modified

| File | Changes |
|------|---------|
| `helm/voice-workflow/values.yaml` | Added `config.filler` section |
| `helm/voice-workflow/templates/configmap.yaml` | Added filler env vars |
| `services/voice-gateway/src/metrics.py` | Added filler metrics |
| `services/voice-gateway/src/clients/tts.py` | Added `synthesize_sync()` |
| `services/voice-gateway/src/main.py` | Producer-Consumer implementation |

---

## Related

- [Barge-In Support](BARGE_IN_SUPPORT.md) - Interrupt during filler/response
- [Voice UX Best Practices](../VOICE_UX_BEST_PRACTICES.md) - Overall voice design
- [ADR-003: Conversation Memory](../../decisions/ADR-003-conversation-memory.md) - Session handling
