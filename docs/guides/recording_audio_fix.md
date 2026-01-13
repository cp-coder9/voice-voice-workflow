# 🎙️ High-Quality Audio Recording Setup (BlackHole Method)

> This documentation captures the exact architecture, system configuration, and code logic required to achieve clean, conflict-free audio recording.

## 1. Overview
This setup solves the common **"OS Resource Conflict"** and **"Sample Rate Mismatch"** issues when recording AI voice agents on macOS.

### The Problem
* **The Conflict:** Standard Python scripts try to "hog" the audio device while screen recorders (Loom/OBS) also try to grab it. This causes audio dropouts ("breaking" voice).
* **The Noise ("Kirr"):** Forcing low-quality AI audio (16kHz) directly into a high-quality video stream (48kHz) without proper resampling creates digital distortion.
* **The Speed:** Mismatched sample rates cause the voice to sound like a "Chipmunk" (too fast) or a "Monster" (too slow).

### The Solution: "The Splitter & Resampler"
We use a **Virtual Audio Driver (BlackHole)** to create a dedicated digital pipe for the recorder, while physically splitting the audio so you can still hear it.

```mermaid
graph TD
    subgraph "Your Voice (Input)"
        MIC[Physical Microphone] -->|Input| AGG[Aggregate Device]
    end
    
    subgraph "AI Voice (Output)"
        AI[AI Response 16kHz] -->|Python Resampler| PY[Python Client 48kHz]
        PY -->|Output| MOD[Multi-Output Device]
        MOD -->|Path A| BH[BlackHole 2ch]
        MOD -->|Path B| SPK[Headphones]
    end
    
    BH -->|Input| AGG
    AGG -->|Combined Stream| REC[Loom / OBS / Zoom]
    SPK --> EAR[Your Ears]
```

**Two MIDI Devices Required:**
| Device | Type | Purpose |
|--------|------|---------|
| `AI Recording Mode` | Multi-Output | Split AI voice → BlackHole + Headphones |
| `Recording Input` | Aggregate | Combine Your Mic + BlackHole → Loom |

---

## 2. System Requirements

### Install the Virtual Driver

You need **BlackHole 2ch** to act as the virtual audio cable.

```bash
brew install blackhole-2ch
# OR download installer from: [https://github.com/ExistentialAudio/BlackHole](https://github.com/ExistentialAudio/BlackHole)

```

> **Critical:** You MUST restart your Mac (or CoreAudio) after installing for the driver to appear.

### Python Dependencies

The client uses scientific libraries to perform real-time Fourier resampling.

```bash
pip install numpy scipy pyaudio

```

---

## 3. MacOS Audio Configuration

You need **two** virtual devices in Audio MIDI Setup:
1. **Multi-Output Device** - Splits AI voice to BlackHole + your ears
2. **Aggregate Device** - Combines your mic + AI voice for recording

### Step A: Create Multi-Output Device (for Speaker)

1. Open **Audio MIDI Setup** (`Cmd + Space` → Type "Audio MIDI").
2. Click **+** (Bottom Left) → **Create Multi-Output Device**.
3. **Check these boxes** (Order matters):
   * [x] **BlackHole 2ch** (The recording pipe)
   * [x] **Your Headphones/Speakers** (The monitoring device)

4. **Settings:**
   * **Master Device:** Set to your *Headphones*.
   * **Drift Correction:** Check the box next to **BlackHole 2ch**.
   * **Sample Rate:** Ensure all devices are set to **48.0 kHz**.

5. **Rename:** Right-click → Name the device `AI Recording Mode`.

### Step B: Create Aggregate Device (for Mic + AI Combined)

This is the missing piece! To record **both sides of the conversation** (your voice + AI voice):

1. In **Audio MIDI Setup**, click **+** → **Create Aggregate Device**.
2. **Check these boxes:**
   * [x] **Your Physical Microphone** (MacBook Mic, AirPods, USB Mic, etc.)
   * [x] **BlackHole 2ch** (The AI voice routed from Multi-Output)

3. **Settings:**
   * **Clock Source:** Set to your *Physical Microphone*.
   * **Drift Correction:** Check the box next to **BlackHole 2ch**.
   * **Sample Rate:** Ensure set to **48.0 kHz**.

4. **Rename:** Right-click → Name the device `Recording Input`.

### Final Recording Setup

| Setting | Value | Why |
|---------|-------|-----|
| **Mac Sound Output** | `AI Recording Mode` | AI voice goes to BlackHole + Headphones |
| **Loom/OBS Mic Input** | `Recording Input` | Captures Your Mic + AI Voice together |

> **Note:** If you only want to record the AI voice (not your mic), set Loom Mic to `BlackHole 2ch` directly instead of the Aggregate Device.

---

## 4. Python Client Configuration

The code must be configured to bridge the gap between the AI's rate (16k) and the System's rate (48k).

### The "Magic Numbers"

Inside `test_mic_client_v3.py`, ensure these constants are set:

```python
# --- AUDIO CONFIGURATION ---

# 1. Microphone (Input)
# Standard for Speech-to-Text (ASR) to ensure accuracy.
MIC_RATE = 16000 

# 2. AI Voice (Source)
# MATCH THIS TO YOUR AI MODEL. 
# If voice is "Chipmunk" (Fast) -> You set this too HIGH (e.g., 24000). Set to 16000.
# If voice is "Monster" (Slow)  -> You set this too LOW (e.g., 8000). Set to 24000.
TTS_INPUT_RATE = 16000 

# 3. System Output (Destination)
# MUST MATCH BlackHole & Loom settings (Standard Video Rate).
SPEAKER_RATE = 48000 

```

### The Resampling Logic

We use `scipy.signal.resample` to mathematically stretch the audio wave. This eliminates the "Kirr" noise by smoothing the digital steps.

```python
# Calculate ratio once (e.g., 48000 / 16000 = 3.0)
self.resample_ratio = SPEAKER_RATE / TTS_INPUT_RATE

# Inside playback loop:
# 1. Calculate new number of samples needed
new_length = int(len(audio_data) * self.resample_ratio)

# 2. Resample using Fourier method (high quality)
resampled_data = scipy.signal.resample(audio_data, new_length)

```

---

## 5. Troubleshooting Guide

| Symptom | Diagnosis | Fix |
| --- | --- | --- |
| **Voice is "Chipmunk" (Fast)** | Code expects 24k audio, but AI sent 16k. | Change `TTS_INPUT_RATE` to `16000`. |
| **Voice is "Monster" (Slow)** | Code expects 16k audio, but AI sent 24k. | Change `TTS_INPUT_RATE` to `24000`. |
| **Metallic "Kirr" / Static** | Sample Rate mismatch or Buffer Underrun. | Ensure `SPEAKER_RATE` = 48000 and `CHUNK_SIZE` >= 1024. |
| **I can't hear anything** | Multi-Output Device not active. | In Mac Sound settings, select `AI Recording Mode`. |
| **Loom records silence** | Loom is listening to wrong Mic. | Set Loom Mic to `Recording Input` or `BlackHole 2ch`. |
| **Volume keys don't work** | Normal behavior for Multi-Output. | Use the volume slider inside the specific app (YouTube, etc). |
| **Only AI voice recorded (no me)** | Using BlackHole directly, not Aggregate. | Set Loom Mic to `Recording Input` (the Aggregate Device). |
| **Only my voice recorded (no AI)** | BlackHole not in Aggregate, or Multi-Output not active. | Verify both devices in Audio MIDI Setup; ensure Mac Output = `AI Recording Mode`. |
| **Echo in recording** | Mic picking up speaker bleed. | Use headphones, or lower speaker volume. |

---

## 6. Quick Start Command

Run the optimized client:

```bash
# Normal mode with barge-in
uv run test_mic_client_v3.py

# Audio-only mode (good for testing connection)
uv run test_mic_client_v3.py --minimal
```