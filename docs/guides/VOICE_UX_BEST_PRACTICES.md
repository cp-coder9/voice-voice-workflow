# Voice-to-Voice UX Best Practices

Guidelines for creating natural voice conversation experiences.

## The Problem

Many voice interfaces feel robotic or "working" because they:
- Show every ASR partial result (flooding the screen)
- Stream LLM tokens word-by-word with repeated prefixes
- Focus on text instead of audio
- Lack clear conversational turn structure

## Core Principles

### 1. Audio is Primary

In voice-to-voice, **the response IS the audio**. Text should be:
- Debug information (optional)
- Transcript for reference (after the fact)
- NOT the primary output

```
❌ Bad: Watch LLM tokens stream across screen
✅ Good: Hear the response, see transcript later
```

### 2. Minimal Visual States (Testing Only)

> ⚠️ **Note**: Visual state indicators are for **testing/development only**. In production voice applications, users need **audio acknowledgment** (filler sounds like "Hmm...", "Let me think...") since they won't be watching a screen.

For test clients, users need to know 3 things:
1. **Listening** - "I'm ready for your input"
2. **Thinking** - "I heard you, processing..."
3. **Speaking** - "Here's my response"

```
❌ Bad: "ASR processing... LLM generating token 47... TTS synthesizing..."
✅ Good: 🎤 → 💭 → 🔊 (for testing)
✅ Production: Audio acknowledgment "Hmm..." while thinking
```

### 3. Final Results Only

ASR partial results are implementation details:

```
❌ Bad (flooding):
   ASR: What
   ASR: What are
   ASR: What are you
   ASR: What are you doing?

✅ Good (clean):
   You: What are you doing?
```

### 4. Turn-Based Clarity

Clear separation between user and assistant:

```
✅ Good:
───────────────────────────────
You: What's the weather like?
───────────────────────────────
Assistant: It's sunny and 72 degrees.
───────────────────────────────
```

### 5. Time to First Audio

Users perceive speed based on when they hear the response, not when they see text.

| Metric | Target | Notes |
|--------|--------|-------|
| Time to First Audio | < 1.5s | When user hears first sound |
| Full Response | < 5s | For typical queries |

## Implementation Patterns

### Pattern A: Clean Turn-Based Display

```python
# Don't print every ASR chunk
if response.HasField('transcript_chunk'):
    transcript = response.transcript_chunk
    is_final = not transcript.endswith('...')
    
    # Only show FINAL transcripts
    if is_final:
        print(f"You: {transcript}")
```

### Pattern B: Accumulated LLM Response

```python
# Print prefix ONCE, then stream content
if response.HasField('llm_response_chunk'):
    if not response_started:
        print("Assistant: ", end="")
        response_started = True
    
    # No prefix per chunk!
    print(chunk, end="", flush=True)
```

### Pattern C: State Animation

```python
# Use simple animations for states
animations = {
    "listening": ["🎤 ●○○", "🎤 ○●○", "🎤 ○○●"],
    "thinking":  ["💭 ◐  ", "💭 ◓  ", "💭 ◑  "],
    "speaking":  ["🔊 ▁▃▅", "🔊 ▃▅▇", "🔊 ▅▇▅"],
}
```

### Pattern D: Audio-First Mode

For purest voice experience, show NO text:

```python
# Only handle audio, ignore text streams
if response.HasField('audio_chunk'):
    output_stream.write(response.audio_chunk)

# Show only state changes
if response.HasField('event'):
    update_state_indicator(event.type)
```

## Client Modes

> ⚠️ **Important**: These test clients are for **development and testing only**. The visual feedback (state animations, text displays) is NOT a production UX solution. In production, users need **audio feedback** (filler sounds, acknowledgments) since they won't be looking at a terminal.
>
> ✅ **Filler Audio is now implemented (v1.5.0)**: See [Filler Audio](features/FILLER_AUDIO_ACKNOWLEDGMENT.md) for the First-Chunk Timeout pattern that provides "Hmm...", "Let me think..." acknowledgment when responses are slow.

We provide three client implementations:

| Client | File | Use Case |
|--------|------|----------|
| **v1 (Original)** | `test_mic_client.py` | Debug/development |
| **v2 (Clean)** | `test_mic_client_v2.py` | Testing |
| **Minimal** | `test_mic_client_minimal.py` | Demo/presentation |

### Usage

```bash
# Development/Debug (shows everything)
uv run test_mic_client.py

# Normal usage (clean turn-based)
uv run test_mic_client_v2.py

# Demo mode (audio-only, animated states)
uv run test_mic_client_minimal.py

# Debug mode for v2
uv run test_mic_client_v2.py --debug
```

## Future Improvements

### Barge-In Support
Allow users to interrupt while assistant is speaking.

### Echo Cancellation
Enable speaker mode without feedback loops.

### Voice Activity Detection (VAD)
Show visual feedback when user is speaking.

### Typing Effect
After audio plays, show transcript with typing animation.

## Comparison

| Aspect | v1 (Original) | v2 (Clean) | Minimal |
|--------|---------------|------------|---------|
| ASR Partials | ✅ Shows all | ❌ Final only | ❌ None |
| LLM Streaming | Per-word prefix | Clean accumulate | Hidden |
| State Indicators | Events logged | Icons | Animated |
| Audio | ✅ | ✅ | ✅ (primary) |
| Best For | Debugging | Daily use | Demos |

## References

- [Google Conversation Design](https://designguidelines.withgoogle.com/conversation/)
- [Amazon Alexa Voice Design Guide](https://developer.amazon.com/en-US/docs/alexa/alexa-design/get-started.html)
- [Apple Siri Guidelines](https://developer.apple.com/design/human-interface-guidelines/siri)

