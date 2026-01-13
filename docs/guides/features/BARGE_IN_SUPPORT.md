# Feature: Barge-In / Interruption Support

**Status**: ✅ Implemented  
**Version**: 1.6.0  
**Pattern**: Hot-Cut with Adaptive VAD  
**Effort**: 2-3 days  

---

## Overview

Users can interrupt the assistant mid-response by speaking. The system provides:
- **Instant feedback**: Speaker mutes locally within ~50ms
- **Zero lost words**: Pre-roll buffer captures "Wait, stop..." before detection
- **Noise immunity**: Adaptive VAD ignores fans, AC, door slams
- **Seamless transition**: Pre-roll audio injected into ASR for uninterrupted transcription

### The Problem (Before v1.6.0)

Users could not interrupt the assistant during long responses. They had to wait for full TTS playback before speaking again. This breaks natural conversation flow where interruptions are common:

- "Actually, never mind..."
- "Wait, I meant..."
- "Okay okay, I got it!"

---

## Architecture: Hot-Cut Pattern

The key insight: **Control belongs on the client**. The client decides when to interrupt, ensuring immediate feedback for the user.

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                              CLIENT                                           │
│                                                                              │
│   ┌────────────────┐     ┌─────────────────┐     ┌──────────────────┐        │
│   │    Mic Input   │────▶│   Smart VAD     │────▶│  Circular Buffer │        │
│   │   (16kHz PCM)  │     │ (Adaptive Floor)│     │   (~500ms)       │        │
│   └────────────────┘     └────────┬────────┘     └────────┬─────────┘        │
│                                   │                       │                  │
│   ┌────────────────┐              │ Trigger               │ Pre-roll         │
│   │  TTS Playback  │◀─────────────┤                       │                  │
│   │   (Speaker)    │    Mute      │                       │                  │
│   └────────────────┘              ▼                       ▼                  │
│                          ┌─────────────────────────────────────┐             │
│                          │      BargeInMessage                 │             │
│                          │  { pre_roll_audio: bytes }          │─────────────┼──▶
│                          └─────────────────────────────────────┘             │
└──────────────────────────────────────────────────────────────────────────────┘
                                                │
                                        │ gRPC
                                                ▼
┌──────────────────────────────────────────────────────────────────────────────┐
│                              SERVER (Gateway)                                 │
│                                                                              │
│   On BargeInMessage:                                                         │
│     1. Cancel producer task (LLM → TTS)                                      │
│     2. Flush audio queue                                                     │
│     3. Save partial response "[interrupted]" to session                      │
│     4. Send INTERRUPTED event                                                │
│     5. Inject pre-roll audio into ASR input queue                            │
│     6. Send LISTENING event                                                  │
└──────────────────────────────────────────────────────────────────────────────┘
```

### Why "Hot-Cut"?

Unlike traditional approaches that send a simple "cancel" signal, our Hot-Cut pattern:

1. **Buffers continuously**: Circular buffer keeps last ~500ms of audio
2. **Triggers on sustained speech**: Ignores transients (door slams, coughs)
3. **Sends pre-roll**: Server receives audio from *before* detection
4. **Injects into ASR**: No words are lost, even "Wait, st—" is captured

---

## ⚡ Advanced: "Mute & Collect" Pattern

The basic Hot-Cut pattern works, but real-world testing revealed edge cases where users were still frustrated. We evolved to a **state-based "Mute & Collect" pattern**.

### The Problem: Conflicting Requirements

| Requirement | Challenge |
|-------------|-----------|
| **Instant Feedback** | User expects AI to stop *immediately* when they speak ("Stop!") |
| **Complete Context** | Server needs the *full sentence* ("Stop telling me about France, tell me about Germany") |

### Failure Modes We Solved

| Issue | Symptom | Root Cause |
|-------|---------|------------|
| **"Zombie" Voice** | AI detects interrupt but keeps playing for ~500ms | Buffered audio still in playback queue |
| **"Cut-Off"** | System triggers too fast on "What—", AI responds "I don't understand" | Incomplete sentence sent to server |
| **"Hand-Off Gap"** | Middle of sentence lost ("What ~~about~~ Germany?") | Mic stopped during mode switch |

### The Solution: Mute First, Send Later

**Key insight:** Separate the *mute action* (instant) from the *data send* (after user finishes speaking).

```
┌─────────────────────────────────────────────────────────────────────────┐
│  STAGE 1: FAST TRIGGER ("The Shush")                                    │
│  ─────────────────────────────────────                                  │
│  • Detect: ~60ms of energy (2 frames)                                   │
│  • Action: Set `stop_playback_event` → Speaker mutes INSTANTLY          │
│  • Server: Receives NOTHING yet                                         │
└─────────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  STAGE 2: COLLECTION PHASE                                              │
│  ──────────────────────────                                             │
│  • State: COLLECTING (mic reads, no server sends)                       │
│  • Buffer: Accumulate audio locally                                     │
│  • Exit: ~800ms of silence detected                                     │
└─────────────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌─────────────────────────────────────────────────────────────────────────┐
│  STAGE 3: BULK SEND                                                     │
│  ──────────────────                                                     │
│  • Bundle: Pre-roll + collected buffer = full sentence                  │
│  • Send: Single `BargeInMessage` with complete audio                    │
│  • Result: AI hears "What about Germany?" not "What—"                   │
└─────────────────────────────────────────────────────────────────────────┘
```

### Client-Level Changes Required

Clients implementing barge-in **MUST** make these changes:

#### 1. Dedicated Audio Input Thread

Decouple mic reading from main loop to prevent sample loss:

```python
class AudioInputHandler:
    def __init__(self):
        self.mode = "MONITORING"  # or "COLLECTING"
        self.buffer = []
        self.stop_playback_event = threading.Event()
    
    def _run_loop(self):
        """Always-on background thread - never stops reading mic"""
        while True:
            data = stream.read(CHUNK)
            
            if self.mode == "MONITORING":
                if self.vad.detect_speech_start(data):  # Fast trigger
                    self.stop_playback_event.set()      # INSTANT mute
                    self.mode = "COLLECTING"
            
            elif self.mode == "COLLECTING":
                self.buffer.append(data)
                if self.vad.detect_silence(data):       # Slow release
                    self.send_barge_in(self.buffer)
                    self.buffer = []
                    self.mode = "MONITORING"
```

#### 2. Two-Stage VAD Sensitivity

Use different thresholds for triggering vs. completing:

| State | VAD Sensitivity | Frames | Purpose |
|-------|-----------------|--------|---------|
| **MONITORING** | High (fast trigger) | 2 (~60ms) | Detect speech *start* → mute instantly |
| **COLLECTING** | Low (slow release) | 12 (~800ms) | Wait for *long pause* → ensure sentence complete |

#### 3. Kill Switch for Playback

Thread-safe event flag to stop audio immediately:

```python
def process_and_play_audio(self, chunk):
    """Called by playback loop - checks kill switch before every write"""
    if self.stop_playback_event.is_set():
        return  # Drop audio, don't write to speaker
    self.stream.write(chunk)
```

### Updated Settings (v1.6.1)

| Parameter | v1.6.0 | v1.6.1 (Mute & Collect) | Reason |
|-----------|--------|-------------------------|--------|
| `TRIGGER_FRAMES` | 3 | **2** (~60ms) | Faster mute reaction |
| `SILENCE_FRAMES` | - | **12** (~800ms) | Wait for full sentence |
| `PREROLL_BUFFER` | 15 chunks | **20** (~600ms) | Capture more context |

---

## Adaptive VAD Algorithm

The Smart VAD tracks background noise and requires sustained speech to trigger:

```python
# Adaptive noise floor (slowly tracks ambient noise like fans)
noise_floor = (noise_floor * 0.95) + (current_rms * 0.05)

# Dynamic threshold rises with noise
threshold = noise_floor + SPEECH_THRESHOLD_OFFSET  # Default: 500

# Only triggers on sustained speech
if rms > threshold:
    speech_frames += 1
    if speech_frames >= MIN_SPEECH_FRAMES:  # Default: 3 (~60ms)
        trigger_barge_in()
else:
    speech_frames = 0  # Reset on silence
```

### Why This Works

| Scenario | VAD Behavior |
|----------|--------------|
| **Fan running** | `noise_floor` adapts upward; threshold rises; no trigger |
| **Door slam** | Single spike; `speech_frames` resets to 0; no trigger |
| **User: "Wait..."** | Sustained above threshold; `speech_frames` reaches 3; **TRIGGER** |

### Tuning Notes (v1.6.0)

During real-world testing, we found the original settings (threshold offset=800, frames=5) were **too conservative**:
- Speech RMS would barely exceed threshold (e.g., 1421 vs threshold 1410)
- Counter would reach 1-2 frames then reset before hitting 5

**Adjusted settings for better responsiveness:**

| Parameter | Original | Tuned | Reason |
|-----------|----------|-------|--------|
| `SPEECH_THRESHOLD_OFFSET` | 800 | **500** | Lower threshold = easier to trigger |
| `MIN_SPEECH_FRAMES` | 5 (~100ms) | **3 (~60ms)** | Faster response time |

> **Tip**: If barge-in triggers too easily (false positives), increase these values. If it's hard to trigger, decrease them. The optimal values depend on your microphone quality and environment.

---

## Protocol Changes

### Proto Definition (`voice_workflow.proto`)

```protobuf
message ClientMessage {
  oneof content {
    VoiceConfig config = 1;
    bytes audio_chunk = 2;
    string text_input = 3;
    BargeInMessage barge_in = 4;  // Hot-Cut interruption signal
  }
}

message BargeInMessage {
  bytes pre_roll_audio = 1;      // ~500ms buffered audio
  int64 client_timestamp_ms = 2; // For latency metrics
}

enum EventType {
  // ... existing types ...
  INTERRUPTED = 6;  // Response was interrupted by user
}
```

---

## Configuration

### Server Configuration (Helm)

```yaml
# values.yaml
config:
  bargeIn:
    enabled: true    # Master switch for barge-in support
```

### Environment Variable

| Variable | Default | Description |
|----------|---------|-------------|
| `BARGE_IN_ENABLED` | `true` | Enable/disable barge-in handling on server |

### Client Parameters

| Parameter | Default | Description |
|-----------|---------|-------------|
| `PREROLL_BUFFER_SIZE` | 15 chunks | ~500ms of buffered audio |
| `INITIAL_NOISE_FLOOR` | 500 | Starting RMS estimate |
| `NOISE_FLOOR_ALPHA` | 0.95 | Noise floor adaptation rate (higher = slower) |
| `SPEECH_THRESHOLD_OFFSET` | **500** | RMS offset above noise floor (lowered in v1.6.0) |
| `MIN_SPEECH_FRAMES` | **3** | ~60ms sustained speech required (lowered in v1.6.0) |

---

## Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `voice_gateway_barge_in_total` | Counter | Total barge-in events received |
| `voice_gateway_barge_in_latency_seconds` | Histogram | Client detection → server ack latency |
| `voice_gateway_barge_in_preroll_bytes` | Histogram | Pre-roll buffer sizes |

### Grafana Queries

```promql
# Barge-in rate per minute
rate(voice_gateway_barge_in_total[1m]) * 60

# Average barge-in latency
histogram_quantile(0.50, rate(voice_gateway_barge_in_latency_seconds_bucket[5m]))

# Barge-in as % of total requests
sum(rate(voice_gateway_barge_in_total[5m])) / 
sum(rate(voice_gateway_requests_total[5m])) * 100
```

---

## Session Handling

When a barge-in occurs, the partial response is saved to the session with an `[interrupted]` suffix:

```
Session State:
  Turn 1: User: "Tell me about Paris"
          Assistant: "Paris is the capital of France. It's known for the Eiff [interrupted]"
  Turn 2: User: "Actually, tell me about Berlin instead"
          Assistant: "Berlin is the capital of Germany..."
```

This preserves context even when conversations are interrupted.

---

## Testing

### Manual Testing

1. **Basic interrupt**: Start long response, say "stop" mid-sentence
   - Expected: TTS stops within ~200ms, new speech processed

2. **Noise immunity**: Run fan near mic during TTS playback
   - Expected: No false triggers

3. **Spike immunity**: Clap hands or close door during TTS
   - Expected: No trigger (resets quickly)

4. **Word capture**: Say "Wait, I meant..." during TTS
   - Expected: ASR transcribes full phrase including "Wait"

5. **Session persistence**: Interrupt, then ask follow-up
   - Expected: Context preserved, partial response in history

### Test Commands

```bash
# Normal mode with barge-in
uv run test_mic_client_v2.py

# Debug mode (shows VAD events)
uv run test_mic_client_v2.py --debug

# Disable barge-in (for comparison)
uv run test_mic_client_v2.py --no-barge-in
```

---

## Behavior Summary

| Event | System Reaction |
|-------|-----------------|
| **Fan Noise** | **Ignored.** (Client `noise_floor` adapts up; threshold rises) |
| **Door Slam** | **Ignored.** (Client `speech_frames` counter resets before reaching 5) |
| **User: "Wait..."** | **Buffered.** (Saved in `pre_roll_buffer`) |
| **User: "...Stop"** | **Triggered.** (`speech_frames` > 5). Client mutes speaker. Sends pre-roll to server. |
| **Server** | Cancels LLM/TTS. Feeds pre-roll to ASR. Sends INTERRUPTED → LISTENING. |

---

## Limitations

| Limitation | Workaround | Future Fix |
|------------|------------|------------|
| **Echo with speakers** | Use headphones | WebRTC AEC (Echo Cancellation) |
| **Client must implement VAD** | Reference implementation provided | Server-side full-duplex (long-term) |
| **~100-200ms detection latency** | Acceptable for natural conversation | - |

---

## Files Modified

| File | Changes |
|------|---------|
| `proto/voice_workflow.proto` | Added `BargeInMessage`, `INTERRUPTED` event |
| `services/voice-gateway/src/main.py` | Handle barge-in, cancel producer, inject pre-roll |
| `services/voice-gateway/src/metrics.py` | Added barge-in metrics |
| `services/voice-gateway/tests/test_mic_client_v2.py` | Added SmartVAD, circular buffer, trigger logic |
| `helm/voice-workflow/values.yaml` | Added `config.bargeIn` section |
| `helm/voice-workflow/templates/configmap.yaml` | Added `BARGE_IN_ENABLED` env var |

---

## Deploying as a Phone Caller Service

When deploying this voice workflow as a **phone/IVR service**, additional considerations apply:

### Architecture for Telephony Integration

```
┌─────────────────┐     ┌──────────────────┐     ┌─────────────────────────┐
│   PSTN / SIP    │────▶│  Telephony       │────▶│   Voice Gateway         │
│   Phone Call    │     │  Gateway         │     │   (This Service)        │
│                 │◀────│  (Twilio/Vonage) │◀────│                         │
└─────────────────┘     └──────────────────┘     └─────────────────────────┘
```

### Telephony Gateway Options

| Provider | Protocol | Features | Notes |
|----------|----------|----------|-------|
| **Twilio** | WebSocket / SIP | Media Streams, TTS, ASR | Most mature, easy integration |
| **Vonage (Nexmo)** | WebSocket | Voice API, custom ASR | Good international coverage |
| **Amazon Connect** | WebSocket | Contact Center features | Best for AWS environments |
| **FreeSWITCH** | SIP / ESL | Open-source, full control | Self-hosted option |
| **Asterisk** | SIP / AMI | Open-source PBX | Legacy but widely deployed |

### Implementation Approach

1. **WebSocket Bridge**: Most telephony providers offer WebSocket media streams
   ```
   Phone ──▶ Twilio ──▶ WebSocket ──▶ Your Bridge ──▶ gRPC ──▶ Voice Gateway
   ```

2. **Bridge Service Responsibilities**:
   - Convert telephony audio format (µ-law/A-law 8kHz) → PCM 16kHz
   - Handle call lifecycle (answer, hangup, DTMF)
   - Implement client-side VAD and barge-in logic
   - Buffer pre-roll audio for barge-in

3. **Audio Format Conversion**:
```python
   # Phone typically uses 8kHz µ-law, we need 16kHz PCM
   import audioop
   
   # Upsample from 8kHz to 16kHz
   pcm_16k = audioop.ratecv(pcm_8k, 2, 1, 8000, 16000, None)[0]
   
   # Convert µ-law to PCM if needed
   pcm = audioop.ulaw2lin(ulaw_data, 2)
   ```

### Telephony-Specific VAD Tuning

Phone audio is different from microphone audio:
- **Lower quality**: 8kHz vs 16kHz sample rate
- **More compression**: µ-law/A-law codecs
- **Background noise**: Cell/landline noise patterns differ from room noise

**Recommended phone settings:**

```python
# For telephony - more aggressive detection
SPEECH_THRESHOLD_OFFSET = 400   # Lower (phone audio is quieter)
MIN_SPEECH_FRAMES = 2           # Faster (phone latency is already high)
NOISE_FLOOR_ALPHA = 0.90        # Adapt faster to phone noise
```

### Example: Twilio Media Streams Integration

```python
# WebSocket handler for Twilio Media Streams
async def handle_twilio_websocket(websocket):
    voice_client = VoiceGatewayClient()
    
    async for message in websocket:
        data = json.loads(message)
        
        if data['event'] == 'media':
            # Twilio sends base64 µ-law audio
            audio = base64.b64decode(data['media']['payload'])
            
            # Convert µ-law to PCM, upsample to 16kHz
            pcm = audioop.ulaw2lin(audio, 2)
            pcm_16k = audioop.ratecv(pcm, 2, 1, 8000, 16000, None)[0]
            
            # Add to pre-roll buffer (for barge-in)
            preroll_buffer.append(pcm_16k)
            
            # Check VAD during TTS playback
            if is_playing_tts and vad.process(pcm_16k):
                await voice_client.send_barge_in(preroll_buffer)
            else:
                await voice_client.send_audio(pcm_16k)
        
        elif data['event'] == 'start':
            # New call started
            await voice_client.send_config(session_id=data['start']['callSid'])
```

### Latency Considerations

Phone services have strict latency requirements:

| Component | Target | Notes |
|-----------|--------|-------|
| Network (caller → Twilio) | ~50-100ms | Carrier dependent |
| Twilio → Your service | ~20-50ms | Use same region |
| ASR processing | ~100-300ms | Stream for lower latency |
| LLM generation | ~200-500ms | Use faster models for IVR |
| TTS synthesis | ~100-200ms | Stream first chunk fast |
| **Total round-trip** | **<1 second** | Target for natural feel |

### Phone-Specific Features to Consider

1. **DTMF Detection**: Handle keypad input alongside voice
2. **Call Recording**: Log conversations for quality/compliance
3. **Transfer/Hold**: Integrate with existing PBX systems
4. **Voicemail Detection**: Skip if answered by machine
5. **Caller ID**: Use for session identification
6. **Timeout Handling**: Graceful handling when user doesn't respond

### Scaling for Production Phone Service

```yaml
# High-availability deployment for phone service
apiVersion: apps/v1
kind: Deployment
spec:
  replicas: 3  # Minimum for phone service reliability
  template:
    spec:
      containers:
      - name: voice-gateway
        resources:
          requests:
            cpu: "500m"
            memory: "512Mi"
          limits:
            cpu: "2"
            memory: "2Gi"
      affinity:
        podAntiAffinity:  # Spread across nodes
          requiredDuringSchedulingIgnoredDuringExecution:
          - labelSelector:
              matchLabels:
                app: voice-gateway
            topologyKey: "kubernetes.io/hostname"
```

---

## Related

- [Filler Audio](FILLER_AUDIO_ACKNOWLEDGMENT.md) - Works alongside barge-in (filler can also be interrupted)
- [Echo Cancellation](../../ROADMAP.md) - Future: Enable speaker mode without feedback loops
- [Full-Duplex Architecture](../../ROADMAP.md) - Future: Listen while speaking
- [Voice UX Best Practices](../VOICE_UX_BEST_PRACTICES.md) - Overall voice design guidelines

