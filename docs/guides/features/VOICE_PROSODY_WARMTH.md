# Feature: Voice Prosody & Warmth

**Status**: Planned  
**Priority**: 🟠 High  
**Effort**: 1-2 days  
**Impact**: Medium (voice sounds alive, not robotic)

## Problem

TTS output uses flat, neutral tone for everything. Every response sounds identical—monotonous and robotic—regardless of content or context.

## Solution

Add variation to TTS output through:
1. SSML markup for emphasis, pauses, pitch
2. Voice style/emotion parameters
3. Content-aware prosody hints

## Magpie TTS Capabilities

Check available voice parameters in Magpie TTS NIM:

```python
# Query available voices and styles
responses = tts_service.synthesize_online(
    text="Hello",
    language_code="en-US",
    voice_name="",  # Check docs for available voices
    # Additional parameters may include:
    # - speaking_rate
    # - pitch
    # - voice_style
)
```

## Implementation Options

### Option 1: SSML Markup

If Magpie TTS supports SSML:

```python
def add_prosody_hints(text: str, sentiment: str = "neutral") -> str:
    """Add SSML markup for natural prosody."""
    
    # Add pauses at natural break points
    text = text.replace(". ", '.<break time="300ms"/> ')
    text = text.replace("? ", '?<break time="400ms"/> ')
    text = text.replace("! ", '!<break time="200ms"/> ')
    
    # Emphasis on key words (simple heuristic)
    emphasis_words = ["important", "key", "critical", "note", "remember"]
    for word in emphasis_words:
        text = text.replace(word, f'<emphasis level="moderate">{word}</emphasis>')
    
    # Wrap in speak tag
    return f'<speak>{text}</speak>'
```

### Option 2: Voice Style Parameters

**File**: `services/voice-gateway/src/clients/tts.py`

```python
class TTSClient:
    def __init__(self, ...):
        # Voice style mapping
        self.voice_styles = {
            "neutral": {"rate": 1.0, "pitch": 0},
            "friendly": {"rate": 1.05, "pitch": 2},
            "calm": {"rate": 0.95, "pitch": -1},
            "excited": {"rate": 1.1, "pitch": 3},
        }
    
    async def synthesize_stream(
        self, 
        text: str, 
        style: str = "friendly"  # Default to friendly
    ) -> AsyncGenerator[bytes, None]:
        
        style_params = self.voice_styles.get(style, self.voice_styles["neutral"])
        
        responses = self.tts_service.synthesize_online(
            text=text,
            language_code=self.language_code,
            sample_rate_hz=self.sample_rate,
            # Apply style parameters if supported
            # speaking_rate=style_params["rate"],
            # pitch=style_params["pitch"],
        )
```

### Option 3: Content-Aware Style Selection

```python
def detect_appropriate_style(text: str) -> str:
    """Detect appropriate voice style based on content."""
    text_lower = text.lower()
    
    # Excitement indicators
    if "!" in text or any(w in text_lower for w in ["great", "awesome", "amazing", "wonderful"]):
        return "excited"
    
    # Empathy indicators
    if any(w in text_lower for w in ["sorry", "unfortunately", "sad", "difficult"]):
        return "calm"
    
    # Question/curiosity
    if "?" in text:
        return "friendly"
    
    return "neutral"
```

### Option 4: Sentence-Level Variation

Apply different styles per sentence to avoid monotony:

```python
async def synthesize_with_variation(self, sentences: List[str]):
    """Synthesize with natural variation between sentences."""
    for i, sentence in enumerate(sentences):
        # Alternate between slight variations
        rate_variation = 1.0 + (0.05 * (i % 3 - 1))  # 0.95, 1.0, 1.05
        
        async for chunk in self.synthesize_stream(sentence, rate=rate_variation):
            yield chunk
```

## Natural Pauses

Add natural pauses between sentences:

```python
# In main.py, TTS section
INTER_SENTENCE_PAUSE_MS = 200
PAUSE_AUDIO = b'\x00' * (16000 * 2 * INTER_SENTENCE_PAUSE_MS // 1000)  # Silence

async for text_chunk in llm_stream:
    if sentence_end_detected:
        # Speak sentence
        async for audio in tts_client.synthesize_stream(sentence):
            yield audio
        
        # Add brief pause between sentences
        yield voice_workflow_pb2.ServerMessage(audio_chunk=PAUSE_AUDIO)
```

## Testing Voice Quality

Create test script to compare styles:

```python
# test_voice_styles.py
styles = ["neutral", "friendly", "calm", "excited"]
test_text = "Hello! How are you doing today?"

for style in styles:
    audio = synthesize(test_text, style=style)
    save_wav(f"test_{style}.wav", audio)
    print(f"Generated: test_{style}.wav")
```

## Sentiment Detection (Advanced)

Use simple keyword-based or model-based sentiment:

```python
def detect_sentiment(text: str) -> str:
    """Simple keyword-based sentiment detection."""
    positive = ["happy", "great", "good", "love", "thanks", "awesome"]
    negative = ["sorry", "unfortunately", "sad", "bad", "problem", "issue"]
    
    text_lower = text.lower()
    
    pos_count = sum(1 for w in positive if w in text_lower)
    neg_count = sum(1 for w in negative if w in text_lower)
    
    if pos_count > neg_count:
        return "positive"
    elif neg_count > pos_count:
        return "negative"
    return "neutral"
```

## Configuration

```yaml
data:
  TTS_DEFAULT_STYLE: "friendly"
  TTS_ENABLE_PROSODY: "true"
  TTS_INTER_SENTENCE_PAUSE_MS: "200"
```

## Files to Modify

- `services/voice-gateway/src/clients/tts.py` - Add style parameters
- `services/voice-gateway/src/main.py` - Style detection and pause insertion
- `helm/voice-workflow/templates/configmap.yaml` - Config options

## Dependencies

Check Magpie TTS documentation for:
- Supported SSML tags
- Voice style/emotion parameters
- Speaking rate and pitch ranges

## Testing

1. Compare neutral vs styled output (A/B test)
2. Verify no audio glitches with SSML
3. Test style transitions within conversation
4. Measure any latency impact from style processing

## Related

- [Conversational System Prompt](CONVERSATIONAL_SYSTEM_PROMPT.md) - Content affects style
- [Filler Audio](FILLER_AUDIO_ACKNOWLEDGMENT.md) - Consistent voice style

