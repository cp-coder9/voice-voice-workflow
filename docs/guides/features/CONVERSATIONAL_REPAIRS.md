# Feature: Conversational Repairs

**Status**: Planned  
**Priority**: 🟢 Quick Win  
**Effort**: 0.5 day  
**Impact**: Medium (reduces frustration from misheard input)

## Problem

When ASR mishears something:
1. LLM responds to garbage/wrong text
2. User gets confused, frustrated response
3. No opportunity to correct before processing

Real humans say: "Sorry, I didn't catch that. Could you say that again?"

## Solution

Detect low-confidence ASR results and request clarification instead of processing garbage.

## Implementation

### 1. Check ASR Confidence

ASR (Parakeet/Riva) returns confidence scores with transcripts.

**File**: `services/voice-gateway/src/clients/asr.py`

```python
async def transcribe_stream(...) -> AsyncGenerator[tuple, None]:
    # ... existing code ...
    
    for result in response.results:
        if not result.alternatives:
            continue
        
        transcript = result.alternatives[0].transcript
        confidence = result.alternatives[0].confidence  # 0.0 to 1.0
        is_final = result.is_final
        
        if transcript:
            yield transcript, is_final, confidence  # Add confidence
```

### 2. Handle Low Confidence in Gateway

**File**: `services/voice-gateway/src/main.py`

```python
# Configuration
ASR_CONFIDENCE_THRESHOLD = float(os.getenv("ASR_CONFIDENCE_THRESHOLD", "0.7"))

# Clarification responses (pre-synthesized or dynamic)
CLARIFICATION_PHRASES = [
    "Sorry, I didn't quite catch that. Could you say that again?",
    "I'm not sure I understood. Can you repeat that?",
    "Could you say that one more time?",
]

async for transcript, is_final, confidence in asr_stream:
    if is_final:
        logger.info(f"Final ASR: '{transcript}' (confidence: {confidence:.2f})")
        
        # Check confidence threshold
        if confidence < ASR_CONFIDENCE_THRESHOLD:
            logger.warning(f"Low confidence ({confidence:.2f}), requesting clarification")
            
            # Send clarification request
            clarification = random.choice(CLARIFICATION_PHRASES)
            yield voice_workflow_pb2.ServerMessage(
                event=voice_workflow_pb2.ServerEvent(type=voice_workflow_pb2.SPEAKING)
            )
            
            async for audio_chunk in tts_client.synthesize_stream(clarification):
                yield voice_workflow_pb2.ServerMessage(audio_chunk=audio_chunk)
            
            # Return to listening without calling LLM
            yield voice_workflow_pb2.ServerMessage(
                event=voice_workflow_pb2.ServerEvent(type=voice_workflow_pb2.LISTENING)
            )
            continue  # Skip LLM processing
        
        # Normal processing for high-confidence transcripts
        llm_stream = self.llm_client.generate_response(transcript)
        # ...
```

### 3. Additional Quality Checks

Beyond confidence, check for:

```python
def is_valid_input(transcript: str, confidence: float) -> tuple[bool, str]:
    """Validate ASR output, return (is_valid, reason)."""
    
    # Too short (likely noise)
    if len(transcript.strip()) < 2:
        return False, "too_short"
    
    # Low confidence
    if confidence < ASR_CONFIDENCE_THRESHOLD:
        return False, "low_confidence"
    
    # Repeated characters (ASR glitch)
    if any(c * 5 in transcript for c in 'abcdefghijklmnopqrstuvwxyz'):
        return False, "repeated_chars"
    
    # Only punctuation/noise
    if not any(c.isalpha() for c in transcript):
        return False, "no_words"
    
    return True, "ok"

# Usage
is_valid, reason = is_valid_input(transcript, confidence)
if not is_valid:
    logger.warning(f"Invalid input ({reason}): '{transcript}'")
    # Request clarification...
```

### 4. Natural Clarification Variations

```python
def get_clarification_message(reason: str, attempt: int) -> str:
    """Get appropriate clarification based on reason and attempt count."""
    
    if attempt == 1:
        messages = {
            "low_confidence": "Sorry, I didn't quite catch that. Could you say that again?",
            "too_short": "I didn't hear anything. Are you still there?",
            "repeated_chars": "Sorry, there was some interference. Could you repeat that?",
        }
    else:  # 2nd attempt
        messages = {
            "low_confidence": "I'm still having trouble hearing you. Can you speak a bit louder?",
            "too_short": "I'm not picking up your voice. Is your microphone working?",
            "repeated_chars": "Still having audio issues. Let's try again.",
        }
    
    return messages.get(reason, "Sorry, could you say that again?")
```

### 5. Retry Limit

Don't loop forever on bad audio:

```python
MAX_CLARIFICATION_ATTEMPTS = 2
clarification_attempts = 0

async for transcript, is_final, confidence in asr_stream:
    if is_final:
        is_valid, reason = is_valid_input(transcript, confidence)
        
        if not is_valid:
            clarification_attempts += 1
            
            if clarification_attempts > MAX_CLARIFICATION_ATTEMPTS:
                # Give up gracefully
                yield synthesized_audio(
                    "I'm having trouble understanding. Let's try something else."
                )
                clarification_attempts = 0
                continue
            
            # Request clarification
            clarification = get_clarification_message(reason, clarification_attempts)
            yield synthesized_audio(clarification)
            continue
        
        # Valid input - reset counter and process
        clarification_attempts = 0
        # ... normal LLM processing ...
```

## Configuration

```yaml
data:
  ASR_CONFIDENCE_THRESHOLD: "0.7"
  MAX_CLARIFICATION_ATTEMPTS: "2"
  ENABLE_CONVERSATIONAL_REPAIRS: "true"
```

## Metrics

Track repair frequency:

```python
METRICS.clarification_requests.labels(reason=reason).inc()
```

High clarification rate indicates ASR or audio quality issues.

## Files to Modify

- `services/voice-gateway/src/clients/asr.py` - Return confidence score
- `services/voice-gateway/src/main.py` - Add validation and clarification logic
- `helm/voice-workflow/templates/configmap.yaml` - Config options

## Testing

1. Mumble/whisper into mic → Should request clarification
2. Speak clearly → Should process normally
3. Test retry limit (3+ unclear inputs)
4. Verify clarification audio plays correctly

## Related

- [Conversation Memory](CONVERSATION_MEMORY.md) - Track clarification context
- [Filler Audio](FILLER_AUDIO_ACKNOWLEDGMENT.md) - Natural acknowledgments

