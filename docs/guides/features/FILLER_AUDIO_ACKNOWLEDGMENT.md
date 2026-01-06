# Feature: Filler Audio & Acknowledgment Sounds

**Status**: Planned  
**Priority**: 🔴 Critical  
**Effort**: 0.5 day  
**Impact**: High (masks latency perception)

## Problem

Complete silence during processing (1-2 seconds) feels like eternity to users. They don't know if they were heard, leading to:

- Repeating themselves
- Talking over the AI when it finally responds
- Perception of slowness even when latency is acceptable

## Solution

Generate instant audio acknowledgment before LLM processing begins. This creates the illusion of responsiveness.

## Options

### Option 1: Pre-synthesized Filler Phrases

Pre-generate common filler audio at startup:

```python
FILLER_PHRASES = [
    "Hmm...",
    "Let me think...",
    "One moment...",
    "Okay...",
    "Sure...",
]
```

### Option 2: Non-verbal Acknowledgment Sounds

- Soft "thinking" tone/click
- Brief musical note
- Subtle "uh-huh" sound

### Option 3: Dynamic Fillers (Advanced)

Context-aware fillers:
- "Interesting question..." (for complex queries)
- "Let me check..." (for factual queries)
- "Hmm, good point..." (for opinions)

## Implementation

### 1. Pre-generate filler audio at startup

**File**: `services/voice-gateway/src/main.py`

```python
class VoiceGatewayServicer:
    def __init__(self):
        # ... existing init ...
        self.filler_audio = self._pregenerate_fillers()
    
    def _pregenerate_fillers(self) -> Dict[str, bytes]:
        """Pre-synthesize filler audio at startup."""
        fillers = {}
        phrases = ["Hmm...", "Let me see...", "One moment..."]
        
        # Use TTS to synthesize each phrase once
        for phrase in phrases:
            try:
                # Blocking call at startup is fine
                audio = self._synthesize_sync(phrase)
                fillers[phrase] = audio
                logger.info(f"Pre-generated filler: {phrase}")
            except Exception as e:
                logger.warning(f"Failed to generate filler '{phrase}': {e}")
        
        return fillers
    
    def get_random_filler(self) -> bytes:
        """Get random filler audio."""
        import random
        if self.filler_audio:
            phrase = random.choice(list(self.filler_audio.keys()))
            return self.filler_audio[phrase]
        return b''
```

### 2. Send filler immediately after ASR final

```python
# In StreamAudio, after receiving final transcript:
async for transcript, is_final in asr_stream:
    if is_final:
        logger.info(f"Final ASR: {transcript}")
        
        # Send filler IMMEDIATELY (before LLM processing)
        filler_audio = self.get_random_filler()
        if filler_audio:
            yield voice_workflow_pb2.ServerMessage(audio_chunk=filler_audio)
        
        # Then proceed with LLM call
        yield voice_workflow_pb2.ServerMessage(
            event=voice_workflow_pb2.ServerEvent(type=voice_workflow_pb2.PROCESSING)
        )
        
        llm_stream = self.llm_client.generate_response(transcript)
        # ... rest of processing ...
```

### 3. Configuration

```yaml
# ConfigMap
data:
  ENABLE_FILLER_AUDIO: "true"
  FILLER_PHRASES: "Hmm...,Let me think...,One moment..."
```

## Alternative: Static Audio Files

If TTS synthesis at startup is slow, use pre-recorded audio files:

```
services/voice-gateway/src/audio/
├── filler_hmm.wav
├── filler_thinking.wav
└── filler_moment.wav
```

```python
import wave
import os

def load_filler_files(self) -> Dict[str, bytes]:
    fillers = {}
    audio_dir = os.path.join(os.path.dirname(__file__), 'audio')
    
    for filename in os.listdir(audio_dir):
        if filename.startswith('filler_'):
            path = os.path.join(audio_dir, filename)
            with wave.open(path, 'rb') as wav:
                fillers[filename] = wav.readframes(wav.getnframes())
    
    return fillers
```

## Timing Considerations

```
User stops speaking
    │
    ▼ (~100ms) ASR final transcript
    │
    ▼ (IMMEDIATE) Send filler audio "Hmm..."
    │
    ▼ (~500-1000ms) LLM first token arrives
    │
    ▼ Stream real response
```

**Key**: Filler must be sent **before** waiting for LLM. Don't await LLM then send filler.

## Audio Format

Filler audio should match TTS output format:
- Sample rate: 16000 Hz (match client config)
- Format: LINEAR_PCM (int16)
- Channels: 1 (mono)

## Variation to Avoid Repetition

```python
def get_random_filler(self) -> bytes:
    """Get filler, avoiding recent repeats."""
    if not self.filler_audio:
        return b''
    
    available = [k for k in self.filler_audio.keys() 
                 if k != self._last_filler]
    
    if not available:
        available = list(self.filler_audio.keys())
    
    phrase = random.choice(available)
    self._last_filler = phrase
    return self.filler_audio[phrase]
```

## Files to Modify

- `services/voice-gateway/src/main.py` - Add filler generation and sending
- `helm/voice-workflow/templates/configmap.yaml` - Add config options
- Optionally: `services/voice-gateway/src/audio/` - Static filler files

## Testing

1. Enable debug logging, verify filler sent before LLM TTFT
2. Time perception test: Does it feel faster with fillers?
3. Verify filler audio plays correctly on client
4. Test with fillers disabled (config toggle)

## Related

- [Pipeline Decoupling](../ROADMAP.md#1-pipeline-decoupling--critical) - Further latency reduction
- [Conversational System Prompt](CONVERSATIONAL_SYSTEM_PROMPT.md) - Natural language style

