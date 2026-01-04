#!/usr/bin/env python3
"""
Voice-to-Voice Client - Minimal Audio-First Mode

This is the PUREST voice-to-voice experience:
- No text streaming during conversation
- Just simple state indicators
- Focus entirely on audio interaction
- Like talking to Siri/Alexa

Usage:
    uv run test_mic_client_minimal.py

The experience:
    🎤 ●●● (listening animation)
    [you speak]
    💭 ●●● (thinking animation)  
    [audio plays]
    🎤 ●●● (back to listening)
"""

import asyncio
import grpc
import pyaudio
import sys
import threading
import time
from datetime import datetime

import voice_workflow_pb2
import voice_workflow_pb2_grpc

# Audio config
CHUNK_SIZE = 4096
FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 16000


class Colors:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    CYAN = "\033[36m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    MAGENTA = "\033[35m"


class AnimatedState:
    """Animated state indicator for natural feel."""
    
    def __init__(self):
        self.current_state = None
        self.running = False
        self.thread = None
        self.frame = 0
        
        # Animation frames for different states
        self.animations = {
            "listening": ["🎤 ●○○", "🎤 ○●○", "🎤 ○○●", "🎤 ○●○"],
            "thinking":  ["💭 ◐  ", "💭 ◓  ", "💭 ◑  ", "💭 ◒  "],
            "speaking":  ["🔊 ▁▃▅", "🔊 ▃▅▇", "🔊 ▅▇▅", "🔊 ▇▅▃", "🔊 ▅▃▁", "🔊 ▃▁▃"],
        }
    
    def _animate(self):
        """Animation loop running in background thread."""
        while self.running:
            if self.current_state and self.current_state in self.animations:
                frames = self.animations[self.current_state]
                frame = frames[self.frame % len(frames)]
                print(f"\r{Colors.CYAN}{frame}{Colors.RESET}  ", end="", flush=True)
                self.frame += 1
            time.sleep(0.15)
    
    def set_state(self, state):
        """Change displayed state."""
        self.current_state = state
        self.frame = 0
    
    def start(self):
        """Start animation thread."""
        self.running = True
        self.thread = threading.Thread(target=self._animate, daemon=True)
        self.thread.start()
    
    def stop(self):
        """Stop animation."""
        self.running = False
        if self.thread:
            self.thread.join(timeout=0.5)
        print("\r" + " " * 20 + "\r", end="", flush=True)


class MinimalVoiceClient:
    def __init__(self):
        self.animator = AnimatedState()
        self.turn_count = 0
        
        # Audio
        self.p_in = None
        self.p_out = None
        self.input_stream = None
        self.output_stream = None

    def setup_audio(self):
        self.p_in = pyaudio.PyAudio()
        self.p_out = pyaudio.PyAudio()
        
        try:
            self.input_stream = self.p_in.open(
                format=FORMAT, channels=CHANNELS, rate=RATE,
                input=True, frames_per_buffer=CHUNK_SIZE
            )
            self.output_stream = self.p_out.open(
                format=FORMAT, channels=CHANNELS, rate=RATE,
                output=True
            )
            return True
        except Exception as e:
            print(f"Audio error: {e}")
            return False

    def cleanup_audio(self):
        if self.input_stream:
            self.input_stream.stop_stream()
            self.input_stream.close()
        if self.output_stream:
            self.output_stream.stop_stream()
            self.output_stream.close()
        if self.p_in:
            self.p_in.terminate()
        if self.p_out:
            self.p_out.terminate()

    def print_header(self):
        print(f"\n{Colors.CYAN}╭{'─' * 40}╮{Colors.RESET}")
        print(f"{Colors.CYAN}│{Colors.BOLD}    🎙️  Voice Assistant (Minimal)     {Colors.RESET}{Colors.CYAN}│{Colors.RESET}")
        print(f"{Colors.CYAN}├{'─' * 40}┤{Colors.RESET}")
        print(f"{Colors.CYAN}│{Colors.DIM}  Just speak naturally. Ctrl+C to exit {Colors.RESET}{Colors.CYAN}│{Colors.RESET}")
        print(f"{Colors.CYAN}╰{'─' * 40}╯{Colors.RESET}\n")

    async def run(self):
        if not self.setup_audio():
            return

        self.print_header()
        self.animator.start()
        self.animator.set_state("listening")

        async with grpc.aio.insecure_channel('localhost:50051') as channel:
            stub = voice_workflow_pb2_grpc.VoiceGatewayStub(channel)

            async def request_generator():
                yield voice_workflow_pb2.ClientMessage(
                    config=voice_workflow_pb2.VoiceConfig(
                        language_code="en-US",
                        session_id=f"minimal-{datetime.now().strftime('%H%M%S')}",
                        sample_rate=RATE
                    )
                )
                
                loop = asyncio.get_event_loop()
                while True:
                    try:
                        data = await loop.run_in_executor(
                            None, self.input_stream.read, CHUNK_SIZE, False
                        )
                        if data:
                            yield voice_workflow_pb2.ClientMessage(audio_chunk=data)
                    except IOError:
                        continue

            try:
                last_transcript = ""
                
                async for response in stub.StreamAudio(request_generator()):
                    
                    # Final ASR transcript triggers thinking state
                    if response.HasField('transcript_chunk'):
                        transcript = response.transcript_chunk
                        is_final = not transcript.endswith('...')
                        
                        if is_final and transcript != last_transcript and transcript.strip():
                            self.animator.set_state("thinking")
                            last_transcript = transcript
                    
                    # Play audio (this is the main output!)
                    elif response.HasField('audio_chunk'):
                        self.animator.set_state("speaking")
                        if self.output_stream:
                            self.output_stream.write(response.audio_chunk)
                    
                    # Handle state events
                    elif response.HasField('event'):
                        event_type = response.event.type
                        
                        if event_type == voice_workflow_pb2.LISTENING:
                            self.animator.set_state("listening")
                        elif event_type == voice_workflow_pb2.PROCESSING:
                            self.animator.set_state("thinking")
                        elif event_type == voice_workflow_pb2.SPEAKING:
                            self.animator.set_state("speaking")
                        elif event_type == voice_workflow_pb2.END_OF_TURN:
                            self.turn_count += 1

            except KeyboardInterrupt:
                pass
            finally:
                self.animator.stop()
                self.cleanup_audio()
                print(f"\n{Colors.DIM}Bye! ({self.turn_count} turns){Colors.RESET}\n")


def main():
    client = MinimalVoiceClient()
    try:
        asyncio.run(client.run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

