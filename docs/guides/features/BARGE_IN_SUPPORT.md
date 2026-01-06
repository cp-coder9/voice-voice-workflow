# Feature: Barge-In / Interruption Support

**Status**: Planned  
**Priority**: 🔴 Critical  
**Effort**: 2-3 days  
**Impact**: High (natural conversation flow)

## Problem

Users cannot interrupt the assistant during long responses. They must wait for full TTS playback before speaking again. This breaks natural conversation flow where interruptions are common:

- "Actually, never mind..."
- "Wait, I meant..."
- "Okay okay, I got it!"

## Solution

Enable users to interrupt TTS playback by detecting voice during audio output, canceling the current response, and immediately transitioning to listening mode.

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│                         Client                                │
│                                                              │
│   ┌─────────────┐    Detect speech    ┌────────────────┐    │
│   │ Audio Output │◄──────────────────►│  VAD (Voice    │    │
│   │   (Speaker)  │    during playback │  Activity Det) │    │
│   └─────────────┘                     └───────┬────────┘    │
│                                               │              │
│                                    Send cancel_tts=true      │
│                                               │              │
└───────────────────────────────────────────────┼──────────────┘
                                                │
                                                ▼
┌──────────────────────────────────────────────────────────────┐
│                        Gateway                                │
│                                                              │
│   On cancel_tts:                                             │
│   1. Cancel current TTS stream                               │
│   2. Clear LLM buffer                                        │
│   3. Transition to LISTENING state                           │
│   4. Send LISTENING event to client                          │
└──────────────────────────────────────────────────────────────┘
```

## Implementation

### 1. Proto Changes

**File**: `proto/voice_workflow.proto`

```protobuf
message ClientMessage {
  oneof content {
    VoiceConfig config = 1;
    bytes audio_chunk = 2;
    string text_input = 3;
    bool cancel_tts = 4;  // NEW: Interrupt/barge-in signal
  }
}

// Add new event type
enum EventType {
  EVENT_UNSPECIFIED = 0;
  LISTENING = 1;
  PROCESSING = 2;
  SPEAKING = 3;
  ERROR = 4;
  END_OF_TURN = 5;
  INTERRUPTED = 6;  // NEW: Response was interrupted
}
```

Regenerate proto:
```bash
cd services/voice-gateway
python -m grpc_tools.protoc -I../../proto --python_out=src --grpc_python_out=src ../../proto/voice_workflow.proto
```

### 2. Gateway: Handle cancel signal

**File**: `services/voice-gateway/src/main.py`

```python
class VoiceGatewayServicer:
    async def StreamAudio(self, request_iterator, context):
        # ... existing setup ...
        
        # Add cancellation flag
        cancel_requested = asyncio.Event()
        
        async def input_processor():
            """Reads from gRPC stream and handles cancel signals."""
            try:
                async for request in request_iterator:
                    # Check for cancel signal
                    if request.HasField('cancel_tts') and request.cancel_tts:
                        logger.info("Barge-in: Cancel requested by client")
                        cancel_requested.set()
                    else:
                        await input_queue.put(request)
            finally:
                await input_queue.put(None)
        
        # ... in the TTS streaming section ...
        async for audio_chunk in tts_stream:
            # Check if client requested cancellation
            if cancel_requested.is_set():
                logger.info("Barge-in: Cancelling TTS stream")
                cancel_requested.clear()
                
                # Notify client of interruption
                yield voice_workflow_pb2.ServerMessage(
                    event=voice_workflow_pb2.ServerEvent(
                        type=voice_workflow_pb2.INTERRUPTED,
                        message="Response interrupted"
                    )
                )
                
                # Transition to listening
                yield voice_workflow_pb2.ServerMessage(
                    event=voice_workflow_pb2.ServerEvent(type=voice_workflow_pb2.LISTENING)
                )
                break  # Exit TTS loop
            
            yield voice_workflow_pb2.ServerMessage(audio_chunk=audio_chunk)
```

### 3. Client: VAD during playback

**File**: `services/voice-gateway/tests/test_mic_client_v2.py`

```python
import webrtcvad  # or use simple energy-based detection

class VoiceClient:
    def __init__(self):
        self.vad = webrtcvad.Vad(2)  # Aggressiveness 0-3
        self.is_speaking_response = False
    
    def detect_speech_during_playback(self, mic_audio: bytes) -> bool:
        """Check if user is speaking while TTS is playing."""
        if not self.is_speaking_response:
            return False
        
        # Simple energy-based VAD
        import audioop
        rms = audioop.rms(mic_audio, 2)  # 2 bytes per sample (int16)
        
        # Threshold tuned for typical mic input
        # Higher = less sensitive, lower = more sensitive
        return rms > 1000
    
    async def run(self):
        # ... in response handling ...
        
        elif response.HasField('audio_chunk'):
            self.is_speaking_response = True
            self.output_stream.write(response.audio_chunk)
            
            # Concurrently check mic for barge-in
            # (This needs to run in parallel with audio playback)
        
        elif response.HasField('event'):
            if event_type in [LISTENING, END_OF_TURN, INTERRUPTED]:
                self.is_speaking_response = False
```

### 4. Client: Send cancel signal

```python
async def monitor_for_bargein(self, stub, cancel_func):
    """Monitor mic during TTS playback for barge-in."""
    while self.is_speaking_response:
        # Read mic in non-blocking way
        mic_data = await self.read_mic_async()
        
        if self.detect_speech_during_playback(mic_data):
            logger.info("Barge-in detected! Sending cancel signal.")
            
            # Stop local audio playback immediately
            self.stop_audio_playback()
            
            # Send cancel to server
            await cancel_func()
            break
        
        await asyncio.sleep(0.05)  # Check every 50ms
```

## VAD Options

### Option A: WebRTC VAD (Recommended)
```bash
pip install webrtcvad
```

```python
import webrtcvad
vad = webrtcvad.Vad(2)  # 0=least aggressive, 3=most aggressive

# Requires specific frame sizes: 10, 20, or 30 ms
frame_duration_ms = 20
frame_size = int(16000 * frame_duration_ms / 1000) * 2  # bytes

is_speech = vad.is_speech(frame, 16000)
```

### Option B: Simple Energy Detection
```python
import audioop

def is_speech_energy(audio_chunk: bytes, threshold: int = 500) -> bool:
    rms = audioop.rms(audio_chunk, 2)
    return rms > threshold
```

### Option C: Silero VAD (Most Accurate)
```python
# Requires torch, heavier but more accurate
import torch
model, utils = torch.hub.load('snakers4/silero-vad', 'silero_vad')
```

## Edge Cases

1. **Echo from speakers**: If user uses speakers (not headphones), mic picks up TTS audio.
   - Solution: Require headphones, or implement AEC (separate feature)
   - Workaround: Higher VAD threshold during playback

2. **False positives**: Background noise triggers barge-in
   - Solution: Require sustained speech (e.g., 200ms continuous)

3. **Network latency**: Cancel arrives after TTS already sent
   - Solution: Client-side audio buffer, stop playback locally first

## Configuration

```yaml
data:
  ENABLE_BARGE_IN: "true"
  BARGE_IN_VAD_THRESHOLD: "1000"
  BARGE_IN_MIN_DURATION_MS: "200"  # Require sustained speech
```

## Files to Modify

- `proto/voice_workflow.proto` - Add `cancel_tts` field
- `services/voice-gateway/src/main.py` - Handle cancel signal
- `services/voice-gateway/tests/test_mic_client_v2.py` - Add VAD and cancel logic
- `services/voice-gateway/pyproject.toml` - Add `webrtcvad` dependency

## Testing

1. Start conversation, during long response, speak "stop"
2. Verify TTS stops within ~200ms
3. Verify system transitions to LISTENING
4. Verify new speech is processed correctly
5. Test with headphones (no echo) vs speakers (with echo)

## Related

- [Echo Cancellation](../ROADMAP.md#issue-1-echofeedback-loop-speaker-mode) - Required for speaker mode
- [Full-Duplex Architecture](FULL_DUPLEX_ARCHITECTURE.md) - Advanced version

