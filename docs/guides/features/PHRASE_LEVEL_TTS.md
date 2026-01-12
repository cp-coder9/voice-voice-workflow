# Feature: Phrase-Level TTS (Smart Heuristic Buffering)

**Status**: ✅ Implemented  
**Version**: 1.7.0  
**Pattern**: Smart Heuristic Buffering  
**Effort**: 1 day  

---

## Overview

Reduces time-to-first-audio by **~200-300ms** by synthesizing speech at phrase boundaries instead of waiting for complete sentences. Uses intelligent heuristics to avoid the "prosody reset" problem that makes naive splitting sound robotic.

### The Problem (Before v1.7.0)

The gateway waited for complete sentences before starting TTS:

```
LLM output: "The weather today is sunny, with temperatures around 72 degrees."
                                                                            ^
                                                                   TTS starts HERE
```

This added unnecessary latency—users waited for the entire sentence even though the first phrase was ready much earlier.

### The Solution

Split at phrase boundaries while preserving natural speech prosody:

```
LLM output: "The weather today is sunny, with temperatures around 72 degrees."
                                       ^                                     ^
                              TTS #1 HERE (weak)                    TTS #2 HERE (strong)
```

---

## How It Works

### Delimiter Hierarchy

| Type | Characters | Behavior | Example |
|------|------------|----------|---------|
| **Strong** | `.` `?` `!` `।` `\n` | Always trigger TTS immediately | "Hello." → TTS |
| **Weak** | `,` `;` `:` | Trigger only if buffer ≥ N words | "Hello, world" → wait |

### Smart Buffering Algorithm

```python
for each LLM token:
    buffer += token
    
    # 1. Check strong delimiters (highest priority)
    if strong_delimiter in token:
        if not is_abbreviation(buffer):  # Skip "Dr.", "Mr.", etc.
            if not is_number_context(buffer):  # Skip "3.5", "1,000"
                synthesize(buffer)
                buffer = ""
    
    # 2. Check weak delimiters (latency optimization)
    elif weak_delimiter in token:
        if word_count(buffer) >= MIN_WORDS:  # Default: 5
            synthesize(buffer)
            buffer = ""
    
# 3. Flush remaining buffer at end
if buffer:
    synthesize(buffer)
```

### The "Prosody Reset" Problem

**Why naive splitting fails:**

TTS models generate a pitch curve (F0 contour) that naturally declines toward sentence end. If you split mid-sentence:

```
Sentence: "I like apples, bananas, and oranges"

Naive split:
  Chunk 1: "I like apples" → pitch drops ↘ (sounds final)
  Chunk 2: "bananas"       → pitch drops ↘ (sounds final)  
  Chunk 3: "and oranges"   → pitch drops ↘ (sounds final)
  
Result: Choppy, robotic speech 🤖
```

**How smart buffering mitigates this:**

1. **Minimum phrase length**: Requires 5+ words before weak delimiter split
2. **Strong delimiters only at true boundaries**: Sentence-ending punctuation
3. **Abbreviation detection**: "Dr. Smith" stays together
4. **Number preservation**: "3.5 acres" and "1,000 users" stay together

---

## Configuration

### Helm Values (`values.yaml`)

```yaml
config:
  tts:
    # Phrase-Level TTS (v1.7.0)
    phraseLevelEnabled: "true"      # Master switch
    strongDelimiters: ".?!।\n"      # Always trigger
    weakDelimiters: ",;:"           # Conditional trigger
    minWordsForWeakSplit: "5"       # Threshold for weak splits
    abbreviations: "Mr.,Ms.,Dr.,St.,No.,vs.,e.g.,i.e.,U.S.,U.K."
```

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `TTS_PHRASE_LEVEL_ENABLED` | `true` | Enable/disable phrase-level TTS |
| `TTS_STRONG_DELIMITERS` | `.?!।\n` | Characters that always trigger TTS |
| `TTS_WEAK_DELIMITERS` | `,;:` | Characters that conditionally trigger TTS |
| `TTS_MIN_WORDS_FOR_WEAK_SPLIT` | `5` | Minimum words before weak split |
| `TTS_ABBREVIATIONS` | `Mr.,Ms.,...` | Abbreviations to preserve |

---

## Metrics

### Prometheus Metrics

| Metric | Type | Labels | Description |
|--------|------|--------|-------------|
| `voice_gateway_tts_phrase_length_words` | Histogram | `trigger_type` | Words per TTS phrase |
| `voice_gateway_tts_phrase_length_chars` | Histogram | `trigger_type` | Characters per TTS phrase |
| `voice_gateway_tts_phrase_trigger_total` | Counter | `trigger_type` | Triggers by type |
| `voice_gateway_tts_phrases_per_turn` | Histogram | - | Phrases per conversation turn |

### Trigger Types

- `strong`: Triggered by `.`, `?`, `!`, `।`, `\n`
- `weak`: Triggered by `,`, `;`, `:` (when buffer sufficient)
- `flush`: End of LLM stream (remaining buffer)

### Grafana Queries

```promql
# Average phrase length (words)
histogram_quantile(0.50, rate(voice_gateway_tts_phrase_length_words_bucket[5m]))

# Phrase trigger distribution
sum by (trigger_type) (rate(voice_gateway_tts_phrase_trigger_total[5m]))

# Weak split ratio (indicates latency optimization effectiveness)
sum(rate(voice_gateway_tts_phrase_trigger_total{trigger_type="weak"}[5m])) /
sum(rate(voice_gateway_tts_phrase_trigger_total[5m]))

# Average phrases per turn
histogram_quantile(0.50, rate(voice_gateway_tts_phrases_per_turn_bucket[5m]))
```

---

## Tuning Guide

### Adjusting `minWordsForWeakSplit`

| Value | Latency | Voice Quality | Use Case |
|-------|---------|---------------|----------|
| **3** | Best | ⚠️ May sound choppy | Aggressive latency optimization |
| **5** | Good | ✅ Natural | **Recommended default** |
| **7** | Moderate | ✅ Very smooth | Conservative, prioritize quality |
| **10+** | Minimal gain | ✅ Sentence-like | Effectively disables weak splits |

### When to Increase `minWordsForWeakSplit`

- Users report "robotic" or "choppy" speech
- Many short phrases being split (check metrics)
- Lists sound unnatural ("apples, bananas, oranges")

### When to Decrease `minWordsForWeakSplit`

- Latency is still too high
- LLM generates very long sentences
- Users report waiting too long for first audio

### Adding Custom Abbreviations

If you see false splits on domain-specific abbreviations:

```yaml
config:
  tts:
    abbreviations: "Mr.,Ms.,Dr.,St.,No.,vs.,e.g.,i.e.,U.S.,U.K.,Inc.,Ltd.,Corp."
```

---

## Testing

### Manual Test Scenarios

| Test | Input | Expected Behavior |
|------|-------|-------------------|
| **Counting** | "Count to 10" | Multiple weak splits, fast first audio |
| **Narrative** | "Tell me a story" | Mix of strong/weak splits, natural flow |
| **Short answer** | "What's 2+2?" | Single phrase, no unnecessary splits |
| **List** | "Name 5 fruits" | Should NOT split between list items if < 5 words |
| **Abbreviation** | "Dr. Smith is here" | Should NOT split at "Dr." |
| **Number** | "It costs $3.50" | Should NOT split at "3." |

### Verify via Logs

```bash
# Watch for phrase-level TTS activity
kubectl logs -l app=voice-gateway -f | grep "TTS phrase"

# Expected output:
# TTS phrase (strong): 8 words, 42 chars
# TTS phrase (weak): 6 words, 31 chars
# TTS phrase (flush): 3 words, 15 chars
```

### Verify via Metrics

```bash
# Port-forward to metrics
kubectl port-forward -n voice-workflow svc/voice-gateway-gateway 8080:8080

# Check phrase metrics
curl localhost:8080/metrics | grep tts_phrase
```

---

## Performance Impact

### Latency Improvement

| Scenario | Before (v1.6.0) | After (v1.7.0) | Improvement |
|----------|-----------------|----------------|-------------|
| Short response | ~600ms | ~600ms | No change |
| Medium response | ~800ms | ~500-600ms | **~200ms** |
| Long response | ~1200ms | ~700-900ms | **~300-500ms** |

### Throughput Impact

- **Neutral to slightly positive**: More TTS calls, but each is smaller
- TTS is typically billed per-character, so no cost increase
- Slight increase in gRPC overhead (more requests)

### Voice Quality

- **Strong splits**: No quality impact (natural sentence boundaries)
- **Weak splits**: Minimal impact with `minWordsForWeakSplit >= 5`
- **Edge cases**: Abbreviations and numbers preserved

---

## Architecture

### Flow Diagram

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        audio_producer() - v1.7.0                        │
│                                                                         │
│   LLM Stream ──▶ phrase_buffer ──▶ Delimiter Check ──▶ TTS Queue       │
│                       │                   │                             │
│                       │           ┌───────┴───────┐                     │
│                       │           │               │                     │
│                       │      Strong?          Weak?                     │
│                       │           │               │                     │
│                       │      ┌────┴────┐    ┌────┴────┐                │
│                       │      │         │    │         │                │
│                       │   Abbrev?   Number?  Words≥5?  Number?         │
│                       │      │         │    │         │                │
│                       │      NO        NO   YES       NO               │
│                       │      │         │    │         │                │
│                       │      └────┬────┘    └────┬────┘                │
│                       │           │              │                      │
│                       │           ▼              ▼                      │
│                       │      synthesize()   synthesize()               │
│                       │      (strong)       (weak)                     │
│                       │                                                 │
│                       └──────────▶ End of stream ──▶ synthesize(flush) │
└─────────────────────────────────────────────────────────────────────────┘
```

### Integration with Existing Features

| Feature | Interaction |
|---------|-------------|
| **Filler Audio** | Phrase-level TTS reduces filler triggers (faster first audio) |
| **Barge-In** | Works normally; phrase queue is cancelled on interrupt |
| **Conversation Memory** | No interaction; operates at different layer |

---

## Files Modified

| File | Changes |
|------|---------|
| `services/voice-gateway/src/main.py` | Smart heuristic buffering in `audio_producer()` |
| `services/voice-gateway/src/metrics.py` | Added phrase-level TTS metrics |
| `helm/voice-workflow/values.yaml` | Added `config.tts.phraseLevel*` settings |
| `helm/voice-workflow/templates/configmap.yaml` | Added `TTS_PHRASE_*` env vars |

---

## Limitations

| Limitation | Impact | Mitigation |
|------------|--------|------------|
| Prosody breaks at weak splits | Minor quality degradation | `minWordsForWeakSplit` threshold |
| Language-specific abbreviations | May split incorrectly | Add to `abbreviations` config |
| Non-Latin scripts | May need different delimiters | Configure `strongDelimiters` |
| Very fast LLM | Fewer opportunities to split | Still benefits from strong splits |

---

## Future Enhancements

1. **Language-specific configs**: Different delimiters/abbreviations per language
2. **Adaptive threshold**: Adjust `minWordsForWeakSplit` based on LLM speed
3. **True streaming TTS**: When available, eliminate phrase buffering entirely
4. **Prosody hints**: Pass continuation markers to TTS for smoother joins

---

## Related

- [Filler Audio](FILLER_AUDIO_ACKNOWLEDGMENT.md) - Complements phrase-level TTS
- [Barge-In Support](BARGE_IN_SUPPORT.md) - Works with phrase queue
- [Voice UX Best Practices](../VOICE_UX_BEST_PRACTICES.md) - Overall voice design

