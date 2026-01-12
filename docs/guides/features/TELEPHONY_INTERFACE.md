# Feature: Telephony Interface (Dual-Mode Testing)

**Status**: 📋 Planned  
**Priority**: 🔴 High  
**Effort**: 2-3 days  
**Pattern**: SIP Bridge with FreeSWITCH  

---

## Overview

Add a telephone interface alongside the existing microphone client (`test_mic_client_v2.py`). Both interfaces coexist and connect to the same Voice Gateway, enabling:

- **Realistic telephony testing** without cellular network
- **Phone-quality audio simulation** (8kHz µ-law codec)
- **Open source stack** (FreeSWITCH + Linphone)
- **Laptop-only operation** (no external phone service needed)

---

## The Problem

### Current State (Single Interface)

```
┌─────────────────────────────────────────────────────────────────────────┐
│                         CURRENT ARCHITECTURE                            │
│                                                                         │
│   ┌─────────────┐        gRPC        ┌─────────────────────────────┐    │
│   │  Laptop     │───────────────────▶│     Voice Gateway           │    │
│   │  Microphone │     (Direct)       │     (Orchestrator)          │    │
│   │             │◀───────────────────│                             │    │
│   │  PyAudio    │                    │   ASR → LLM → TTS           │    │
│   └─────────────┘                    └─────────────────────────────┘    │
│                                                                         │
│   test_mic_client_v2.py                                                 │
└─────────────────────────────────────────────────────────────────────────┘
```

### Problems with Current Approach

| Problem | Impact |
|---------|--------|
| **Single interface** | Only PyAudio test client exists |
| **Not production-realistic** | Real users won't run Python scripts |
| **No telephony testing** | Can't test phone-quality audio behavior |
| **Different audio characteristics** | Phone audio has compression, lower sample rate, different noise patterns |
| **Missing call lifecycle** | No testing for answer, hangup, DTMF, hold scenarios |

### Why This Matters

When deploying as a phone service (IVR, call center, etc.):
- Audio is **8kHz µ-law** (not 16kHz PCM)
- Latency patterns are different
- Background noise characteristics differ (cell noise vs room noise)
- VAD/barge-in thresholds need adjustment
- Call lifecycle events must be handled

---

## Proposed Architecture (Dual-Mode)

```
┌────────────────────────────────────────────────────────────────────────────────────┐
│                           DUAL-INTERFACE ARCHITECTURE                               │
│                                                                                    │
│   MODE 1: Direct Mic (Existing)                                                    │
│   ┌─────────────────┐                                                              │
│   │ test_mic_client │────────────────────────┐                                     │
│   │ (PyAudio/gRPC)  │                        │                                     │
│   └─────────────────┘                        │   gRPC                              │
│                                              ▼   :50051                            │
│   MODE 2: Telephone Simulation       ┌──────────────────────────────┐              │
│   ┌─────────────────┐               │                              │              │
│   │ SIP Softphone   │──┐             │      Voice Gateway           │              │
│   │ (Linphone)      │  │   SIP       │      (Orchestrator)          │              │
│   └─────────────────┘  ▼   :5060     │                              │              │
│                ┌──────────────┐      │   ┌─────┐ ┌─────┐ ┌─────┐   │              │
│                │ Telephony    │──────▶   │ ASR │→│ LLM │→│ TTS │   │              │
│                │ Bridge       │      │   └─────┘ └─────┘ └─────┘   │              │
│                │ (FreeSWITCH) │◀─────│                              │              │
│                └──────────────┘      └──────────────────────────────┘              │
│                                                                                    │
└────────────────────────────────────────────────────────────────────────────────────┘
```

### Key Design Decisions

1. **Both interfaces coexist** - Same Voice Gateway serves both
2. **Open source only** - FreeSWITCH (MPL), Linphone (GPL)
3. **Laptop-local** - No cellular/PSTN needed for testing
4. **Extensible** - Can add SIP trunk later for real phone calls

---

## Component Selection

### Recommended Stack (Option A: FreeSWITCH)

| Component | Software | License | Purpose |
|-----------|----------|---------|---------|
| SIP Server | **FreeSWITCH** | MPL 1.1 | PBX/media gateway |
| Softphone | **Linphone** | GPL v3 | Desktop SIP client |
| Bridge | **Python (ESL)** | - | FreeSWITCH → gRPC |

### Alternative Options Considered

| Option | Pros | Cons | Verdict |
|--------|------|------|---------|
| **A: FreeSWITCH + Linphone** | Most realistic, battle-tested, extensible | More complex setup | ✅ **Recommended** |
| **B: PJSIP Direct** | Simpler, single Python service | PJSIP bindings tricky | Good for simple cases |
| **C: Baresip** | Very lightweight | Less feature-rich | Good for CI/CD |
| **D: WebRTC + Janus** | Browser-based, modern | Different from telephone | Good for web demo |

---

## Detailed Architecture

### System Components

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                              LAPTOP SETUP                                        │
│                                                                                 │
│  ┌────────────────────────────────────────────────────────────────────────┐     │
│  │                                                                        │     │
│  │  ┌─────────────────┐                                                   │     │
│  │  │   Linphone      │  SIP call to localhost:5060                       │     │
│  │  │   (Softphone)   │──────────────┐                                    │     │
│  │  └─────────────────┘              │                                    │     │
│  │                                   ▼                                    │     │
│  │                         ┌──────────────────┐                           │     │
│  │                         │   FreeSWITCH     │  (Docker)                 │     │
│  │                         │   :5060 SIP      │                           │     │
│  │                         │   :8021 ESL      │                           │     │
│  │                         └────────┬─────────┘                           │     │
│  │                                  │ ESL Events + Audio                  │     │
│  │                                  ▼                                     │     │
│  │                         ┌──────────────────┐                           │     │
│  │                         │  telephony_      │  (Python)                 │     │
│  │                         │  bridge.py       │                           │     │
│  │                         │                  │                           │     │
│  │                         │  • µ-law → PCM   │                           │     │
│  │                         │  • 8kHz → 16kHz  │                           │     │
│  │                         │  • VAD/Barge-in  │                           │     │
│  │                         │  • Call lifecycle│                           │     │
│  │                         └────────┬─────────┘                           │     │
│  │                                  │ gRPC :50051                         │     │
│  └──────────────────────────────────┼─────────────────────────────────────┘     │
│                                     │                                           │
│  K8S CLUSTER                        ▼                                           │
│  ┌──────────────────────────────────────────────────────────────────────────┐   │
│  │                       Voice Gateway                                      │   │
│  │                       (ASR → LLM → TTS)                                  │   │
│  └──────────────────────────────────────────────────────────────────────────┘   │
│                                                                                 │
└─────────────────────────────────────────────────────────────────────────────────┘
```

### Data Flow

```
1. User speaks into Linphone softphone
2. Linphone sends SIP INVITE to FreeSWITCH (localhost:5060)
3. FreeSWITCH answers, starts media stream
4. FreeSWITCH sends audio via ESL to telephony_bridge.py
5. Bridge converts: µ-law 8kHz → PCM 16kHz
6. Bridge sends audio chunks via gRPC to Voice Gateway
7. Gateway processes: ASR → LLM → TTS
8. Gateway returns audio chunks to Bridge
9. Bridge converts: PCM 16kHz → µ-law 8kHz
10. FreeSWITCH plays audio to Linphone
11. User hears response
```

---

## Deployment Topology

### What Runs Where?

```
┌─────────────────────────────────────────────────────────────────────────────────────┐
│                                   LAPTOP (Client)                                   │
│                                                                                     │
│   ┌─────────────────────────────────────────────────────────────────────────────┐   │
│   │                                                                             │   │
│   │   ┌─────────────────┐     ┌─────────────────┐     ┌─────────────────────┐   │   │
│   │   │   Linphone      │     │  FreeSWITCH     │     │  telephony_bridge   │   │   │
│   │   │   (Softphone)   │────▶│  (Docker)       │────▶│  (Python)           │   │   │
│   │   │                 │ SIP │  :5060 SIP      │ ESL │                     │   │   │
│   │   │   🖥️ Native App │     │  :8021 ESL      │     │  • Audio conversion │   │   │
│   │   └─────────────────┘     └─────────────────┘     │  • VAD / Barge-in   │   │   │
│   │                                                   │  • gRPC client      │   │   │
│   │   ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─ ─   └──────────┬──────────┘   │   │
│   │                                                              │              │   │
│   │   OR (existing):                                             │ gRPC         │   │
│   │   ┌─────────────────────┐                                    │              │   │
│   │   │  test_mic_client_v2 │────────────────────────────────────┤              │   │
│   │   │  (PyAudio + gRPC)   │                                    │              │   │
│   │   └─────────────────────┘                                    │              │   │
│   │                                                              │              │   │
│   └──────────────────────────────────────────────────────────────┼──────────────┘   │
│                                                                  │                  │
│                                              ┌───────────────────┘                  │
│                                              │ kubectl port-forward                 │
│                                              │ localhost:50051 → gateway:50051      │
│                                              ▼                                      │
└──────────────────────────────────────────────┼──────────────────────────────────────┘
                                               │
┌──────────────────────────────────────────────┼──────────────────────────────────────┐
│                              K8S CLUSTER (Server)                                   │
│                                              │                                      │
│   ┌──────────────────────────────────────────▼───────────────────────────────────┐  │
│   │                          Voice Gateway  :50051                               │  │
│   │                          (Python gRPC Orchestrator)                          │  │
│   └───────────┬──────────────────────┬───────────────────────┬───────────────────┘  │
│               │                      │                       │                      │
│               ▼                      ▼                       ▼                      │
│   ┌───────────────────┐  ┌───────────────────┐  ┌───────────────────┐              │
│   │    ASR NIM        │  │    LLM NIM        │  │    TTS NIM        │              │
│   │  Parakeet 1.1B    │  │  Qwen 2.5 7B      │  │  Magpie TTS       │              │
│   │  GPU 1 (A100)     │  │  GPU 0 (A100)     │  │  GPU 2 (A100)     │              │
│   └───────────────────┘  └───────────────────┘  └───────────────────┘              │
│                                                                                     │
│   ┌───────────────────┐                                                             │
│   │      Redis        │  Session store for conversation memory                      │
│   └───────────────────┘                                                             │
│                                                                                     │
└─────────────────────────────────────────────────────────────────────────────────────┘
```

### Component Location Summary

| Component | Location | Why? |
|-----------|----------|------|
| **Linphone** | 🖥️ Laptop | User interface (softphone UI) |
| **FreeSWITCH** | 🖥️ Laptop (Docker) | SIP server for local testing, no need for cluster resources |
| **telephony_bridge.py** | 🖥️ Laptop | Client-side audio conversion, VAD, barge-in detection |
| **test_mic_client_v2.py** | 🖥️ Laptop | Existing mic client (alternative interface) |
| **Voice Gateway** | ☸️ K8s Cluster | Orchestrator needs access to ASR/LLM/TTS NIMs |
| **ASR NIM** | ☸️ K8s Cluster | Requires GPU (A100) |
| **LLM NIM** | ☸️ K8s Cluster | Requires GPU (A100) |
| **TTS NIM** | ☸️ K8s Cluster | Requires GPU (A100) |
| **Redis** | ☸️ K8s Cluster | Session store, co-located with Gateway |

### Why This Split?

**Laptop (Client) handles:**
- User interface (mic/speaker, softphone)
- Audio format conversion (µ-law ↔ PCM)
- Client-side VAD and barge-in detection (instant feedback)
- Low-latency local processing

**K8s Cluster (Server) handles:**
- GPU-intensive workloads (ASR, LLM, TTS)
- Shared infrastructure (Redis, observability)
- Scalable backend (HPA for load)

---

## Connecting Laptop to K8s Cluster

### Port Forwarding (Development)

The laptop connects to the Voice Gateway via `kubectl port-forward`:

```bash
# Terminal 1: Port-forward Voice Gateway from K8s to localhost
kubectl port-forward svc/voice-gateway-gateway 50051:50051

# Now localhost:50051 → Voice Gateway in K8s cluster
```

Both clients use the same forwarded port:

```bash
# Terminal 2: Option A - Direct mic client
cd services/voice-gateway/tests
uv run test_mic_client_v2.py
# Connects to localhost:50051 (port-forwarded)

# Terminal 3: Option B - Telephony bridge  
cd services/telephony-bridge
uv run bridge.py --gateway-host localhost:50051
# Also connects to localhost:50051 (port-forwarded)
```

### Complete Startup Sequence

```bash
# Step 1: Ensure K8s services are running
kubectl get pods -n voice-workflow
# Should show: voice-gateway, asr-nim, llm-nim, tts-nim, redis

# Step 2: Port-forward Gateway to laptop
kubectl port-forward svc/voice-gateway-gateway 50051:50051 &

# Step 3a: Test with direct mic client (existing)
cd services/voice-gateway/tests
uv run test_mic_client_v2.py

# OR

# Step 3b: Test with telephony simulation (new)
# Start FreeSWITCH on laptop
docker-compose -f docker-compose.telephony.yml up -d

# Start telephony bridge
cd services/telephony-bridge
uv run bridge.py

# Open Linphone → Dial sip:100@localhost:5060
```

### Network Diagram

```
┌──────────────────────────────────────────────────────────────────────────┐
│                              LAPTOP                                      │
│                                                                          │
│   Linphone ──▶ FreeSWITCH:5060 ──▶ Bridge ──┐                            │
│                                             │                            │
│   test_mic_client_v2.py ────────────────────┤                            │
│                                             │                            │
│                                             ▼                            │
│                                     localhost:50051                      │
│                                             │                            │
└─────────────────────────────────────────────┼────────────────────────────┘
                                              │
                                              │ kubectl port-forward
                                              │
┌─────────────────────────────────────────────┼────────────────────────────┐
│                           K8S CLUSTER       │                            │
│                                             ▼                            │
│                              voice-gateway-gateway:50051                 │
│                                             │                            │
│                    ┌────────────────────────┼────────────────────┐       │
│                    │                        │                    │       │
│                    ▼                        ▼                    ▼       │
│              asr-nim:50051           qwen-2-5:8000         tts-nim:50051 │
│                                                                          │
└──────────────────────────────────────────────────────────────────────────┘
```

### Production Deployment (Future)

For production, the telephony bridge would move to K8s:

```
┌──────────────────────────────────────────────────────────────────────────┐
│                              PRODUCTION                                  │
│                                                                          │
│   External Phone ──▶ SIP Trunk (Twilio) ──▶ K8s Ingress                  │
│                                                   │                      │
│                                                   ▼                      │
│                              ┌────────────────────────────────┐          │
│                              │     telephony-bridge (K8s)     │          │
│                              │     (Deployment, HPA)          │          │
│                              └───────────────┬────────────────┘          │
│                                              │                           │
│                                              ▼                           │
│                              ┌────────────────────────────────┐          │
│                              │     voice-gateway (K8s)        │          │
│                              └────────────────────────────────┘          │
└──────────────────────────────────────────────────────────────────────────┘
```

But for **testing on laptop**, the current split (FreeSWITCH + Bridge on laptop, GPU services on K8s) is optimal.

---

## Implementation

### Phase 1: FreeSWITCH Setup (Docker)

**File: `docker-compose.telephony.yml`**

```yaml
version: '3.8'

services:
  freeswitch:
    image: signalwire/freeswitch:latest
    container_name: freeswitch
    ports:
      - "5060:5060/udp"   # SIP UDP
      - "5060:5060/tcp"   # SIP TCP
      - "8021:8021"       # ESL (Event Socket)
      - "16384-16484:16384-16484/udp"  # RTP media ports
    volumes:
      - ./freeswitch/conf:/etc/freeswitch:ro
      - ./freeswitch/sounds:/usr/share/freeswitch/sounds
    environment:
      - DEFAULT_PASSWORD=voice123
    restart: unless-stopped
    networks:
      - voice-network

networks:
  voice-network:
    driver: bridge
```

**File: `freeswitch/conf/dialplan/default.xml`** (minimal)

```xml
<?xml version="1.0" encoding="utf-8"?>
<include>
  <context name="default">
    <!-- Route all calls to the voice assistant -->
    <extension name="voice-assistant">
      <condition field="destination_number" expression="^(\d+)$">
        <action application="answer"/>
        <action application="set" data="RECORD_STEREO=true"/>
        <action application="socket" data="127.0.0.1:9000 async full"/>
      </condition>
    </extension>
  </context>
</include>
```

### Phase 2: Telephony Bridge Service

**File: `services/telephony-bridge/src/bridge.py`**

```python
#!/usr/bin/env python3
"""
Telephony Bridge: FreeSWITCH ESL → Voice Gateway gRPC

Handles:
- SIP call events (answer, hangup)
- Audio format conversion (µ-law 8kHz → PCM 16kHz)
- Barge-in detection (reuses SmartVAD from test_mic_client_v2.py)
- Call lifecycle management
"""

import asyncio
import audioop
import collections
import logging
from datetime import datetime

import grpc
from ESL import ESLconnection

import voice_workflow_pb2
import voice_workflow_pb2_grpc

# Audio Configuration
PHONE_RATE = 8000      # Phone standard
GATEWAY_RATE = 16000   # Voice Gateway expects
CHUNK_MS = 20          # 20ms chunks (telephony standard)
PHONE_CHUNK_SIZE = int(PHONE_RATE * CHUNK_MS / 1000) * 2  # bytes

# Barge-In Configuration (Tuned for Phone Audio)
PREROLL_BUFFER_SIZE = 25   # ~500ms at 20ms chunks
INITIAL_NOISE_FLOOR = 300  # Lower for phone (compressed audio)
NOISE_FLOOR_ALPHA = 0.90   # Adapt faster to phone noise
SPEECH_THRESHOLD_OFFSET = 400  # Lower threshold for phone
MIN_SPEECH_FRAMES = 2      # Faster trigger (phone latency already high)


class PhoneVAD:
    """
    Adaptive VAD tuned for telephone audio characteristics.
    
    Phone audio differs from mic audio:
    - Lower sample rate (8kHz vs 16kHz)
    - Compressed (µ-law/A-law)
    - Different noise patterns (cell/line noise)
    """
    
    def __init__(self):
        self.noise_floor = INITIAL_NOISE_FLOOR
        self.speech_frames = 0
    
    def process(self, chunk: bytes) -> bool:
        """Process phone audio chunk, return True if speech detected."""
        try:
            rms = audioop.rms(chunk, 2)
        except audioop.error:
            return False
        
        # Adaptive noise floor
        self.noise_floor = (self.noise_floor * NOISE_FLOOR_ALPHA) + \
                          (rms * (1 - NOISE_FLOOR_ALPHA))
        
        threshold = self.noise_floor + SPEECH_THRESHOLD_OFFSET
        
        if rms > threshold:
            self.speech_frames += 1
        else:
            self.speech_frames = 0
        
        return self.speech_frames >= MIN_SPEECH_FRAMES
    
    def reset(self):
        self.speech_frames = 0


class TelephonyBridge:
    """
    Bridge between FreeSWITCH (SIP/ESL) and Voice Gateway (gRPC).
    """
    
    def __init__(self, gateway_host: str = "localhost:50051"):
        self.gateway_host = gateway_host
        self.logger = logging.getLogger(__name__)
        self.active_calls = {}
    
    async def handle_call(self, call_uuid: str, esl_conn):
        """Handle a single phone call."""
        self.logger.info(f"New call: {call_uuid}")
        
        # Initialize call state
        vad = PhoneVAD()
        preroll_buffer = collections.deque(maxlen=PREROLL_BUFFER_SIZE)
        is_playing_tts = False
        
        async with grpc.aio.insecure_channel(self.gateway_host) as channel:
            stub = voice_workflow_pb2_grpc.VoiceGatewayStub(channel)
            
            async def request_generator():
                nonlocal is_playing_tts
                
                # Send config
                yield voice_workflow_pb2.ClientMessage(
                    config=voice_workflow_pb2.VoiceConfig(
                        language_code="en-US",
                        session_id=f"phone-{call_uuid}",
                        sample_rate=GATEWAY_RATE
                    )
                )
                
                # Process audio from FreeSWITCH
                while True:
                    # Get audio from ESL (implementation depends on ESL library)
                    phone_audio = await self._read_esl_audio(esl_conn)
                    
                    if phone_audio is None:
                        break  # Call ended
                    
                    # Convert µ-law to PCM
                    pcm_8k = audioop.ulaw2lin(phone_audio, 2)
                    
                    # Upsample 8kHz → 16kHz
                    pcm_16k, _ = audioop.ratecv(pcm_8k, 2, 1, PHONE_RATE, GATEWAY_RATE, None)
                    
                    # Buffer for barge-in pre-roll
                    preroll_buffer.append(pcm_16k)
                    
                    # Check for barge-in during TTS playback
                    if is_playing_tts and vad.process(pcm_8k):
                        # Trigger barge-in
                        preroll_audio = b"".join(preroll_buffer)
                        yield voice_workflow_pb2.ClientMessage(
                            barge_in=voice_workflow_pb2.BargeInMessage(
                                pre_roll_audio=preroll_audio,
                                client_timestamp_ms=int(datetime.now().timestamp() * 1000)
                            )
                        )
                        preroll_buffer.clear()
                        vad.reset()
                        is_playing_tts = False
                        self.logger.info(f"[{call_uuid}] Barge-in triggered")
                    else:
                        # Normal audio streaming
                        yield voice_workflow_pb2.ClientMessage(audio_chunk=pcm_16k)
            
            try:
                async for response in stub.StreamAudio(request_generator()):
                    if response.HasField('audio_chunk'):
                        # Convert PCM 16kHz → 8kHz µ-law for phone
                        pcm_8k, _ = audioop.ratecv(
                            response.audio_chunk, 2, 1, 
                            GATEWAY_RATE, PHONE_RATE, None
                        )
                        ulaw_audio = audioop.lin2ulaw(pcm_8k, 2)
                        
                        # Send to FreeSWITCH for playback
                        await self._write_esl_audio(esl_conn, ulaw_audio)
                    
                    elif response.HasField('event'):
                        event_type = response.event.type
                        
                        if event_type == voice_workflow_pb2.SPEAKING:
                            is_playing_tts = True
                        elif event_type in (voice_workflow_pb2.LISTENING, 
                                           voice_workflow_pb2.INTERRUPTED,
                                           voice_workflow_pb2.END_OF_TURN):
                            is_playing_tts = False
                        
                        self.logger.debug(f"[{call_uuid}] Event: {event_type}")
            
            except Exception as e:
                self.logger.error(f"[{call_uuid}] Error: {e}")
            finally:
                self.logger.info(f"[{call_uuid}] Call ended")
    
    async def _read_esl_audio(self, esl_conn):
        """Read audio from FreeSWITCH ESL connection."""
        # Implementation depends on ESL async wrapper
        # This is a placeholder for the actual ESL audio reading
        pass
    
    async def _write_esl_audio(self, esl_conn, audio):
        """Write audio to FreeSWITCH for playback."""
        # Implementation depends on ESL async wrapper
        pass


async def main():
    logging.basicConfig(level=logging.INFO)
    bridge = TelephonyBridge()
    
    # ESL connection to FreeSWITCH
    # This would connect and listen for incoming calls
    # Implementation depends on specific ESL library choice
    
    print("Telephony Bridge running. Waiting for calls...")
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
```

### Phase 3: Softphone Setup (Linphone)

**Installation:**

```bash
# Ubuntu/Debian
sudo apt install linphone

# macOS
brew install --cask linphone

# Or download from: https://www.linphone.org/releases/
```

**Configuration:**

1. Open Linphone
2. Go to **Preferences → SIP Accounts → Add**
3. Configure:
   - **Username**: `user`
   - **Domain**: `localhost`
   - **Transport**: UDP
   - **Port**: 5060
   - **Register**: No (direct dial)
4. Go to **Preferences → Audio**
   - **Codec**: PCMU (G.711 µ-law)
   - **Sample rate**: 8000 Hz

**Usage:**

```
# Dial the voice assistant
sip:100@localhost:5060
```

---

## Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `TELEPHONY_ENABLED` | `false` | Enable telephony bridge |
| `FREESWITCH_HOST` | `localhost` | FreeSWITCH hostname |
| `FREESWITCH_ESL_PORT` | `8021` | ESL connection port |
| `FREESWITCH_ESL_PASSWORD` | `ClueCon` | ESL password |
| `GATEWAY_HOST` | `localhost:50051` | Voice Gateway endpoint |

### VAD Tuning for Phone Audio

| Parameter | Mic Default | Phone Default | Reason |
|-----------|-------------|---------------|--------|
| `NOISE_FLOOR_ALPHA` | 0.95 | **0.90** | Adapt faster to phone noise |
| `SPEECH_THRESHOLD_OFFSET` | 500 | **400** | Phone audio is quieter |
| `MIN_SPEECH_FRAMES` | 3 | **2** | Compensate for phone latency |

---

## Testing

### Manual Testing Checklist

| Test | Steps | Expected |
|------|-------|----------|
| **Basic call** | Dial `100` from Linphone | Call connects, hear greeting |
| **Voice interaction** | Speak after prompt | ASR transcribes, LLM responds |
| **Barge-in** | Interrupt during response | TTS stops, new speech processed |
| **Call hangup** | End call from Linphone | Graceful cleanup |
| **Audio quality** | Listen to TTS | Clear despite 8kHz conversion |

### Test Commands

```bash
# Start FreeSWITCH
docker-compose -f docker-compose.telephony.yml up -d

# Start telephony bridge
cd services/telephony-bridge
uv run bridge.py

# Test with Linphone
# Open Linphone → Dial sip:100@localhost:5060

# Compare with direct mic client
cd services/voice-gateway/tests
uv run test_mic_client_v2.py
```

### Audio Quality Comparison

| Metric | Direct Mic | Phone Simulation |
|--------|------------|------------------|
| Sample Rate | 16kHz | 8kHz (upsampled to 16kHz) |
| Codec | Raw PCM | µ-law → PCM |
| Latency | ~50ms | ~100-150ms |
| Quality | High | Medium (phone realistic) |

---

## Interface Comparison

| Aspect | test_mic_client_v2.py | Telephony Bridge |
|--------|----------------------|------------------|
| **Protocol** | gRPC direct | SIP → ESL → gRPC |
| **Audio Format** | 16kHz PCM | 8kHz µ-law → 16kHz PCM |
| **Input Device** | PyAudio (laptop mic) | Linphone (softphone) |
| **Use Case** | Developer testing | Telephony simulation |
| **Barge-In** | ✅ SmartVAD | ✅ PhoneVAD (tuned) |
| **Latency** | Lower (~50ms) | Higher (~100-150ms) |
| **Production-like** | No | Yes (phone behavior) |

---

## Future Extensions

### Phase 4: Real PSTN Connection (Optional)

Once testing is complete, add a SIP trunk to FreeSWITCH:

```xml
<!-- freeswitch/conf/sip_profiles/external.xml -->
<gateway name="twilio">
  <param name="username" value="your-twilio-sid"/>
  <param name="password" value="your-twilio-token"/>
  <param name="proxy" value="your-number.pstn.twilio.com"/>
  <param name="register" value="false"/>
</gateway>
```

### Phase 5: Additional Phone Features

| Feature | Priority | Notes |
|---------|----------|-------|
| DTMF detection | Medium | "Press 1 for..." |
| Call recording | Low | Compliance/QA |
| Hold/transfer | Low | Call center integration |
| Voicemail detection | Low | Skip answering machines |

---

## Files to Create

| File | Purpose |
|------|---------|
| `docker-compose.telephony.yml` | FreeSWITCH container |
| `freeswitch/conf/` | FreeSWITCH configuration |
| `services/telephony-bridge/` | Bridge service |
| `services/telephony-bridge/src/bridge.py` | Main bridge code |
| `services/telephony-bridge/pyproject.toml` | Dependencies |
| `docs/guides/TELEPHONY_SETUP.md` | User guide |

---

## Dependencies

```toml
# services/telephony-bridge/pyproject.toml
[project]
name = "telephony-bridge"
version = "0.1.0"
dependencies = [
    "grpcio>=1.60.0",
    "grpcio-tools>=1.60.0",
    "greenswitch>=0.0.12",  # FreeSWITCH ESL async library
    "audioop-lts>=0.2.1",   # Audio conversion (Python 3.13+)
]
```

---

## Related

- [Barge-In Support](BARGE_IN_SUPPORT.md) - VAD implementation reused for phone
- [Voice UX Best Practices](../VOICE_UX_BEST_PRACTICES.md) - Phone-specific UX considerations
- [STATUS.md](../../STATUS.md) - Current system capabilities
