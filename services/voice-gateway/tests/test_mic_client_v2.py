#!/usr/bin/env python3
"""
Voice-to-Voice Client v4.4 - "Mute & Collect" (Silence-Based Barge-In)

The Ultimate Fix:
1. "Instant Mute": Mutes AI the moment you make a sound (2 frames).
2. "Smart Collection": Records UNTIL you stop speaking (Silence detection).
3. "Full Context": Sends the complete sentence, not just the first word.
"""

import asyncio
import logging
import grpc
import pyaudio
import sys
import os
import argparse
import numpy as np
import scipy.signal
try:
    import audioop
except ImportError:
    import audioop_lts as audioop
import time
import collections
from threading import Thread, Event
from queue import Queue, Empty

import voice_workflow_pb2
import voice_workflow_pb2_grpc

# --- CONFIGURATION ---
CHUNK_SIZE = 1024
FORMAT = pyaudio.paInt16
CHANNELS = 1

# 1. Microphone Settings
MIC_RATE = 16000

# 2. AI Voice Settings
TTS_INPUT_RATE = 16000 

# 3. Speaker Settings
SPEAKER_RATE = 48000

# 4. Silence Settings
# We wait for ~800ms of silence before assuming the barge-in sentence is done.
SILENCE_THRESHOLD_FRAMES = 12 

# ANSI Colors
class Colors:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    USER = "\033[38;5;39m"
    ASSISTANT = "\033[38;5;183m"
    STATE = "\033[38;5;245m"
    INTERRUPT = "\033[38;5;208m"
    RED = "\033[31m"
    CYAN = "\033[36m"

class SmartVAD:
    """
    Two-Stage VAD:
    1. Returns 'TRIGGER' if speech starts (Fast).
    2. Returns 'SILENCE' if speech ends (Slow).
    """
    def __init__(self):
        self.noise_floor = 500
        self.speech_frames = 0
        self.silence_frames = 0
        self.is_speaking = False
        
    def process(self, chunk: bytes):
        try:
            rms = audioop.rms(chunk, 2)
        except audioop.error:
            return "NONE"
        
        # Adaptive noise floor
        self.noise_floor = (self.noise_floor * 0.95) + (rms * 0.05)
        threshold = self.noise_floor + 600
        
        if rms > threshold:
            self.speech_frames += 1
            self.silence_frames = 0
        else:
            self.silence_frames += 1
            self.speech_frames = 0

        # State Machine
        if not self.is_speaking:
            # We are waiting for speech to start (Fast Trigger)
            if self.speech_frames >= 2:
                self.is_speaking = True
                return "START"
        else:
            # We are waiting for speech to end (Silence Timeout)
            if self.silence_frames >= SILENCE_THRESHOLD_FRAMES:
                self.is_speaking = False
                return "END"
        
        return "SPEAKING" if self.is_speaking else "NONE"

    def reset(self):
        self.speech_frames = 0
        self.silence_frames = 0
        self.is_speaking = False

class AudioInputHandler:
    """
    Handles the "Mute First, Send Later" logic.
    """
    def __init__(self, mic_stream, stop_event, debug=False):
        self.stream = mic_stream
        self.stop_event = stop_event
        self.queue = Queue()
        self.running = True
        
        # Mode: "LISTENING" (Normal) or "MONITORING" (Waiting for Barge-in)
        self.mode = "LISTENING" 
        
        # Internal buffer for the "Collect" phase
        self.collection_buffer = [] 
        
        self.vad = SmartVAD()
        self.preroll_buffer = collections.deque(maxlen=20)
        self.debug = debug
        
        self.thread = Thread(target=self._run_loop, daemon=True)
        self.thread.start()

    def set_mode_speaking(self):
        """AI is speaking -> Monitor for interruption"""
        self.mode = "MONITORING"
        self.vad.reset()
        self.collection_buffer = []

    def set_mode_listening(self):
        """AI finished -> Stream audio normally"""
        self.mode = "LISTENING"
        self.collection_buffer = []

    def _run_loop(self):
        while self.running:
            try:
                data = self.stream.read(CHUNK_SIZE, exception_on_overflow=False)
                
                if self.mode == "LISTENING":
                    # Normal Mode: Just pass data
                    self.queue.put(("AUDIO", data))
                    self.preroll_buffer.append(data) # Keep history just in case
                
                elif self.mode == "MONITORING":
                    # Barge-In Mode: Check VAD
                    status = self.vad.process(data)
                    
                    if status == "START":
                        # 1. INSTANT MUTE
                        self.stop_event.set()
                        print(f"\n{Colors.INTERRUPT}⚡ BARGE-IN DETECTED (Muted - Listening...){Colors.RESET}", end="", flush=True)
                        
                        # 2. Start Collecting
                        self.mode = "COLLECTING"
                        self.collection_buffer.extend(self.preroll_buffer) # Add history
                        self.collection_buffer.append(data)
                        self.preroll_buffer.clear()
                        
                    else:
                        self.preroll_buffer.append(data)

                elif self.mode == "COLLECTING":
                    # We have muted, now we record until you stop talking
                    self.collection_buffer.append(data)
                    status = self.vad.process(data)
                    
                    # Safety valve: If buffer gets too huge (e.g. 5 seconds), send it anyway
                    if len(self.collection_buffer) > 100: # ~6 seconds
                        status = "END"

                    if status == "END":
                        # 3. SILENCE DETECTED -> SEND EVERYTHING
                        full_audio = b"".join(self.collection_buffer)
                        print(f" {Colors.DIM}[Sent {len(self.collection_buffer)} chunks]{Colors.RESET}")
                        
                        self.queue.put(("BARGE_IN", full_audio))
                        
                        # Reset
                        self.mode = "MONITORING" # Wait for next logic (or server event)
                        self.collection_buffer = []
                        self.vad.reset()

            except Exception:
                time.sleep(0.1)

    def stop(self):
        self.running = False
        self.thread.join()

class VoiceClient:
    def __init__(self, minimal_mode=False, debug_mode=False, barge_in_enabled=True):
        self.minimal_mode = minimal_mode
        self.debug_mode = debug_mode
        self.barge_in_enabled = barge_in_enabled
        
        self.p_in = None
        self.p_out = None
        self.input_handler = None
        self.output_stream = None
        self.stop_playback_event = Event()
        self.resample_ratio = SPEAKER_RATE / TTS_INPUT_RATE
        logging.basicConfig(level=logging.DEBUG if debug_mode else logging.WARNING)

    def setup_audio(self):
        self.p_in = pyaudio.PyAudio()
        self.p_out = pyaudio.PyAudio()
        
        try:
            mic_stream = self.p_in.open(
                format=FORMAT, channels=CHANNELS, rate=MIC_RATE,
                input=True, frames_per_buffer=CHUNK_SIZE
            )
            self.input_handler = AudioInputHandler(mic_stream, self.stop_playback_event, self.debug_mode)
            self.output_stream = self.p_out.open(
                format=FORMAT, channels=CHANNELS, rate=SPEAKER_RATE,
                output=True
            )
            return True
        except Exception as e:
            print(f"Audio setup failed: {e}")
            return False

    def process_and_play_audio(self, audio_bytes):
        if self.stop_playback_event.is_set(): return
        if not self.output_stream: return
        try:
            audio_data = np.frombuffer(audio_bytes, dtype=np.int16)
            new_length = int(len(audio_data) * self.resample_ratio)
            resampled_data = scipy.signal.resample(audio_data, new_length)
            self.output_stream.write(resampled_data.astype(np.int16).tobytes())
        except Exception: pass

    async def run(self):
        if not self.setup_audio(): return
        
        print(f"\n{Colors.CYAN}--- Voice Client v4.4 (Mute & Collect) ---{Colors.RESET}")
        print(f"{Colors.DIM}Listening at {MIC_RATE}Hz | Playing at {SPEAKER_RATE}Hz{Colors.RESET}\n")

        async with grpc.aio.insecure_channel('localhost:50051') as channel:
            stub = voice_workflow_pb2_grpc.VoiceGatewayStub(channel)

            async def request_generator():
                yield voice_workflow_pb2.ClientMessage(
                    config=voice_workflow_pb2.VoiceConfig(
                        language_code="en-US",
                        session_id=f"client-v4-4-{int(time.time())}",
                        sample_rate=MIC_RATE
                    )
                )
                
                while True:
                    try:
                        loop = asyncio.get_running_loop()
                        event_type, data = await loop.run_in_executor(None, self.input_handler.queue.get)
                        
                        if event_type == "BARGE_IN":
                            yield voice_workflow_pb2.ClientMessage(
                                barge_in=voice_workflow_pb2.BargeInMessage(
                                    pre_roll_audio=data,
                                    client_timestamp_ms=int(time.time() * 1000)
                                )
                            )
                        elif event_type == "AUDIO":
                            yield voice_workflow_pb2.ClientMessage(audio_chunk=data)
                    except Exception:
                        await asyncio.sleep(0.01)

            try:
                in_llm = False
                user_spoke = False
                
                async for response in stub.StreamAudio(request_generator()):
                    if self.stop_playback_event.is_set() and not response.HasField('event'):
                        continue

                    if response.HasField('transcript_chunk'):
                        txt = response.transcript_chunk.strip()
                        if txt:
                            print(f"\r{Colors.USER}You: {txt}{Colors.RESET}" + " " * 10, end="", flush=True)
                            user_spoke = True
                            
                    elif response.HasField('llm_response_chunk'):
                        if user_spoke: print(); user_spoke = False
                        if not in_llm:
                            in_llm = True
                            print(f"\r{Colors.ASSISTANT}{Colors.BOLD}Assistant:{Colors.RESET} ", end="", flush=True)
                        print(f"{Colors.ASSISTANT}{response.llm_response_chunk}{Colors.RESET}", end="", flush=True)
                        
                    elif response.HasField('audio_chunk'):
                        self.process_and_play_audio(response.audio_chunk)
                        
                    elif response.HasField('event'):
                        evt = response.event.type
                        if evt == voice_workflow_pb2.LISTENING:
                            self.stop_playback_event.clear()
                            if in_llm: print(); in_llm = False
                            self.input_handler.set_mode_listening()
                            print(f"\r{Colors.STATE}🎤 Listening...{Colors.RESET}" + " " * 20, end="", flush=True)
                        elif evt == voice_workflow_pb2.PROCESSING:
                            self.stop_playback_event.clear()
                            print(f"\r{Colors.STATE}💭 Thinking...{Colors.RESET}" + " " * 20, end="", flush=True)
                        elif evt == voice_workflow_pb2.SPEAKING:
                            self.stop_playback_event.clear()
                            if self.barge_in_enabled:
                                self.input_handler.set_mode_speaking()
                        elif evt == voice_workflow_pb2.INTERRUPTED:
                            if in_llm: print(f" {Colors.DIM}[interrupted]{Colors.RESET}"); in_llm = False
                            self.stop_playback_event.clear()

            except Exception as e:
                print(f"\n{Colors.RED}Error: {e}{Colors.RESET}")
            finally:
                if self.input_handler: self.input_handler.stop()
                if self.p_in: self.p_in.terminate()

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--minimal", "-m", action="store_true")
    parser.add_argument("--debug", "-d", action="store_true")
    parser.add_argument("--no-barge-in", action="store_true")
    args = parser.parse_args()
    
    client = VoiceClient(args.minimal, args.debug, not args.no_barge_in)
    try:
        asyncio.run(client.run())
    except KeyboardInterrupt:
        pass

if __name__ == "__main__":
    main()