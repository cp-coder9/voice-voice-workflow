#!/usr/bin/env python3
"""
Voice-to-Voice Client v2 - Natural Conversation Experience with Barge-In Support

Features:
- Clean turn-based display (no ASR spam)
- Accumulated LLM response (no word-by-word prefix)
- Clear state indicators (Listening/Thinking/Speaking)
- Audio-first design (text is secondary)
- **Barge-In Support (v1.6.0)**: Interrupt assistant mid-response
  - Adaptive VAD ignores background noise (fans) and transients (door slams)
  - Circular buffer captures pre-roll audio (~500ms)
  - Instant local speaker mute on interruption
  - Pre-roll audio sent to server for seamless ASR transition

Usage:
    uv run test_mic_client_v2.py              # Normal mode with barge-in
    uv run test_mic_client_v2.py --minimal    # Audio-only mode
    uv run test_mic_client_v2.py --debug      # Show all events including VAD
    uv run test_mic_client_v2.py --no-barge-in # Disable barge-in support
"""

import asyncio
import logging
import grpc
import pyaudio
import sys
import os
import argparse
try:
    import audioop
except ImportError:
    # Python 3.13+ removed audioop, use the LTS package
    import audioop_lts as audioop
import time
import collections
from datetime import datetime
from threading import Thread, Event
from queue import Queue, Empty

# Import generated protos
import voice_workflow_pb2
import voice_workflow_pb2_grpc

# Configuration
CHUNK_SIZE = 1024          # ~64ms at 16kHz (good for VAD)
FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 16000

# Barge-In Configuration (Hot-Cut Pattern)
PREROLL_BUFFER_SIZE = 15   # ~500ms of audio (15 chunks × ~32ms each)
INITIAL_NOISE_FLOOR = 500  # Starting RMS estimate
NOISE_FLOOR_ALPHA = 0.95   # How slowly noise floor adapts (higher = slower)
SPEECH_THRESHOLD_OFFSET = 500  # Added to noise floor to get speech threshold (lowered for sensitivity)
MIN_SPEECH_FRAMES = 3      # ~60ms of sustained speech to trigger (lowered for responsiveness)

# ANSI Colors for beautiful terminal output
class Colors:
    RESET = "\033[0m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    
    # Foreground
    CYAN = "\033[36m"
    GREEN = "\033[32m"
    YELLOW = "\033[33m"
    MAGENTA = "\033[35m"
    BLUE = "\033[34m"
    RED = "\033[31m"
    WHITE = "\033[37m"
    
    # Styles
    USER = "\033[38;5;39m"      # Bright blue
    ASSISTANT = "\033[38;5;183m" # Light purple
    STATE = "\033[38;5;245m"     # Gray
    INTERRUPT = "\033[38;5;208m" # Orange for interruptions


class ConversationState:
    IDLE = "idle"
    LISTENING = "listening"
    PROCESSING = "processing"
    SPEAKING = "speaking"


class SmartVAD:
    """
    Adaptive Voice Activity Detector (Hot-Cut Pattern).
    
    Key features:
    1. Tracks background noise floor (fans, AC) - adapts slowly
    2. Ignores short spikes (door slams, coughs) - requires sustained speech
    3. Triggers only on sustained speech (~100ms)
    
    Algorithm:
        noise_floor = (noise_floor * 0.95) + (current_rms * 0.05)
        threshold = noise_floor + 800
        
        if rms > threshold for 5+ consecutive frames:
            trigger_barge_in()
    """
    
    def __init__(self, debug=False):
        self.noise_floor = INITIAL_NOISE_FLOOR
        self.speech_frames = 0
        self.debug = debug
        
    def process(self, chunk: bytes) -> bool:
        """
        Process audio chunk and return True if sustained speech detected.
        
        Args:
            chunk: Raw audio bytes (16-bit mono PCM)
            
        Returns:
            True if barge-in should trigger, False otherwise
        """
        try:
            rms = audioop.rms(chunk, 2)
        except audioop.error:
            return False
        
        # Adaptive noise floor (slowly tracks ambient noise like fans)
        self.noise_floor = (self.noise_floor * NOISE_FLOOR_ALPHA) + (rms * (1 - NOISE_FLOOR_ALPHA))
        
        # Dynamic threshold that rises with background noise
        threshold = self.noise_floor + SPEECH_THRESHOLD_OFFSET
        
        # Duration check - require sustained speech
        if rms > threshold:
            self.speech_frames += 1
            if self.debug and self.speech_frames <= MIN_SPEECH_FRAMES:
                print(f"\r{Colors.DIM}VAD: frame={self.speech_frames}/{MIN_SPEECH_FRAMES} rms={rms:.0f} floor={self.noise_floor:.0f} thresh={threshold:.0f}{Colors.RESET}", end="", flush=True)
        else:
            if self.speech_frames > 0 and self.debug:
                print(f"\r{Colors.DIM}VAD: reset (was {self.speech_frames} frames){Colors.RESET}" + " " * 30, end="", flush=True)
            self.speech_frames = 0  # Reset on silence
        
        # Trigger only on sustained speech
        return self.speech_frames >= MIN_SPEECH_FRAMES
    
    def reset(self):
        """Reset speech frame counter (after barge-in trigger)."""
        self.speech_frames = 0


class VoiceClient:
    def __init__(self, minimal_mode=False, debug_mode=False, barge_in_enabled=True):
        self.minimal_mode = minimal_mode
        self.debug_mode = debug_mode
        self.barge_in_enabled = barge_in_enabled
        
        self.state = ConversationState.IDLE
        self.current_transcript = ""
        self.current_response = ""
        self.turn_count = 0
        
        # Audio setup
        self.p_in = None
        self.p_out = None
        self.input_stream = None
        self.output_stream = None
        
        # Barge-In State (Hot-Cut Pattern)
        self.is_playing_tts = False
        self.vad = SmartVAD(debug=debug_mode)
        self.preroll_buffer = collections.deque(maxlen=PREROLL_BUFFER_SIZE)
        self.barge_in_queue = Queue()  # Signals from VAD thread to main
        self.running = True
        self.vad_thread = None
        
        logging.basicConfig(
            level=logging.DEBUG if debug_mode else logging.WARNING,
            format='%(message)s'
        )
        self.logger = logging.getLogger(__name__)

    def setup_audio(self):
        """Initialize audio streams."""
        self.p_in = pyaudio.PyAudio()
        self.p_out = pyaudio.PyAudio()
        
        try:
            self.input_stream = self.p_in.open(
                format=FORMAT,
                channels=CHANNELS,
                rate=RATE,
                input=True,
                frames_per_buffer=CHUNK_SIZE
            )
            self.output_stream = self.p_out.open(
                format=FORMAT,
                channels=CHANNELS,
                rate=RATE,
                output=True
            )
            return True
        except Exception as e:
            self.logger.error(f"Audio setup failed: {e}")
            return False

    def cleanup_audio(self):
        """Clean up audio resources."""
        self.running = False
        if self.vad_thread and self.vad_thread.is_alive():
            self.vad_thread.join(timeout=1.0)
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

    def vad_monitor_loop(self):
        """
        Background thread: Monitor mic during TTS playback for barge-in.
        
        Runs independently to ensure low-latency detection (~20ms check interval).
        Only active when is_playing_tts is True.
        """
        while self.running:
            if not self.is_playing_tts:
                time.sleep(0.02)  # Idle when not playing
                continue
            
            try:
                # Read small chunk for VAD analysis
                chunk = self.input_stream.read(CHUNK_SIZE, exception_on_overflow=False)
                
                # Always buffer (so we don't lose "Wait, stop...")
                self.preroll_buffer.append(chunk)
                
                # Check for speech during TTS playback
                if self.vad.process(chunk):
                    self.trigger_barge_in()
                    
            except Exception as e:
                if self.debug_mode:
                    self.logger.debug(f"VAD read error: {e}")
            
            time.sleep(0.01)  # ~10ms between checks
    
    def trigger_barge_in(self):
        """
        Execute barge-in: mute speaker locally, signal main thread to send BargeInMessage.
        
        This provides instant feedback (~50ms) to the user while the network
        message is being sent.
        """
        print(f"\n{Colors.INTERRUPT}⚡ BARGE-IN{Colors.RESET}", end="", flush=True)
        
        # A. Stop local audio playback (instant feedback)
        self.is_playing_tts = False
        
        # B. Collect pre-roll audio from circular buffer
        preroll_audio = b"".join(self.preroll_buffer)
        
        # C. Signal main thread to send BargeInMessage
        self.barge_in_queue.put(preroll_audio)
        
        # D. Reset state for next detection
        self.preroll_buffer.clear()
        self.vad.reset()

    def clear_line(self):
        """Clear current terminal line."""
        print("\r" + " " * 80 + "\r", end="", flush=True)

    def print_state(self, state_text, state_icon=""):
        """Print current state indicator."""
        self.clear_line()
        print(f"{Colors.STATE}{state_icon} {state_text}{Colors.RESET}", end="", flush=True)

    def print_divider(self):
        """Print a subtle divider."""
        if not self.minimal_mode:
            print(f"\n{Colors.DIM}{'─' * 50}{Colors.RESET}")

    def print_user_turn(self, transcript):
        """Print the user's final transcript."""
        self.clear_line()
        print(f"\n{Colors.USER}{Colors.BOLD}You:{Colors.RESET} {transcript}")

    def print_assistant_start(self):
        """Start assistant response line."""
        if not self.minimal_mode:
            print(f"{Colors.ASSISTANT}{Colors.BOLD}Assistant:{Colors.RESET} ", end="", flush=True)

    def print_assistant_chunk(self, chunk):
        """Print a chunk of assistant response (streaming)."""
        if not self.minimal_mode:
            print(f"{Colors.ASSISTANT}{chunk}{Colors.RESET}", end="", flush=True)

    def print_assistant_complete(self):
        """Complete assistant response line."""
        if not self.minimal_mode:
            print()  # Newline

    def print_interrupted(self):
        """Show that response was interrupted."""
        print(f" {Colors.DIM}[interrupted]{Colors.RESET}")

    def print_welcome(self):
        """Print welcome message."""
        print(f"\n{Colors.CYAN}{'═' * 50}{Colors.RESET}")
        print(f"{Colors.CYAN}{Colors.BOLD}  🎙️  Voice-to-Voice Assistant{Colors.RESET}")
        print(f"{Colors.CYAN}{'═' * 50}{Colors.RESET}")
        print(f"{Colors.DIM}  Press Ctrl+C to stop{Colors.RESET}")
        if self.minimal_mode:
            print(f"{Colors.DIM}  Mode: Minimal (audio-only){Colors.RESET}")
        if self.barge_in_enabled:
            print(f"{Colors.DIM}  Barge-In: Enabled (speak to interrupt){Colors.RESET}")
        else:
            print(f"{Colors.DIM}  Barge-In: Disabled{Colors.RESET}")
        print(f"{Colors.CYAN}{'═' * 50}{Colors.RESET}\n")

    async def run(self):
        """Main client loop with barge-in support."""
        if not self.setup_audio():
            print(f"{Colors.RED}Could not initialize microphone. Check permissions!{Colors.RESET}")
            return

        self.print_welcome()
        self.print_state("Listening...", "🎤")

        # Start VAD monitoring thread (Hot-Cut Pattern)
        if self.barge_in_enabled:
            self.vad_thread = Thread(target=self.vad_monitor_loop, daemon=True)
            self.vad_thread.start()

        async with grpc.aio.insecure_channel('localhost:50051') as channel:
            stub = voice_workflow_pb2_grpc.VoiceGatewayStub(channel)

            async def request_generator():
                # Send config
                yield voice_workflow_pb2.ClientMessage(
                    config=voice_workflow_pb2.VoiceConfig(
                        language_code="en-US",
                        session_id=f"client-v2-{datetime.now().strftime('%H%M%S')}",
                        sample_rate=RATE
                    )
                )
                
                loop = asyncio.get_event_loop()
                
                while self.running:
                    # Check for barge-in signal from VAD thread (highest priority)
                    try:
                        preroll_audio = self.barge_in_queue.get_nowait()
                        
                        # Send BargeInMessage with pre-roll audio
                        yield voice_workflow_pb2.ClientMessage(
                            barge_in=voice_workflow_pb2.BargeInMessage(
                                pre_roll_audio=preroll_audio,
                                client_timestamp_ms=int(time.time() * 1000)
                            )
                        )
                        self.logger.debug(f"Sent barge-in: {len(preroll_audio)} bytes pre-roll")
                        continue
                        
                    except Empty:
                        pass
                    
                    # Normal audio streaming (when not playing TTS)
                    if not self.is_playing_tts:
                        try:
                            data = await loop.run_in_executor(
                                None, 
                                lambda: self.input_stream.read(CHUNK_SIZE, exception_on_overflow=False)
                            )
                            if data:
                                # Also buffer during listening (for seamless transition)
                                self.preroll_buffer.append(data)
                                yield voice_workflow_pb2.ClientMessage(audio_chunk=data)
                        except IOError:
                            pass
                    else:
                        # During TTS playback, yield control briefly
                        await asyncio.sleep(0.02)

            try:
                # Track state for clean output
                in_llm_response = False
                last_transcript = ""
                user_speaking = False
                final_user_transcript = ""
                
                async for response in stub.StreamAudio(request_generator()):
                    
                    # Handle transcript chunks (ASR)
                    if response.HasField('transcript_chunk'):
                        transcript = response.transcript_chunk.strip()
                        
                        if transcript and transcript != last_transcript:
                            last_transcript = transcript
                            final_user_transcript = transcript
                            
                            # Overwrite same line with carriage return
                            self.clear_line()
                            print(f"{Colors.USER}You: {transcript}{Colors.RESET}", end="", flush=True)
                            user_speaking = True
                        
                        if self.debug_mode:
                            self.logger.debug(f"ASR: {transcript}")
                    
                    # Handle LLM response chunks
                    elif response.HasField('llm_response_chunk'):
                        chunk = response.llm_response_chunk
                        
                        # Finalize user line if still showing
                        if user_speaking:
                            print()  # Newline after "You: ..." line
                            user_speaking = False
                        
                        # Start new response line on first chunk
                        if not in_llm_response:
                            in_llm_response = True
                            self.clear_line()
                            self.print_assistant_start()
                        
                        # Accumulate and print chunk
                        self.print_assistant_chunk(chunk)
                        self.current_response += chunk
                    
                    # Handle audio chunks (TTS)
                    elif response.HasField('audio_chunk'):
                        # Only play if still in TTS mode (not interrupted)
                        if self.is_playing_tts and self.output_stream:
                            self.output_stream.write(response.audio_chunk)
                    
                    # Handle events
                    elif response.HasField('event'):
                        event_type = response.event.type
                        
                        if event_type == voice_workflow_pb2.LISTENING:
                            # New turn starting
                            if in_llm_response:
                                self.print_assistant_complete()
                                in_llm_response = False
                                self.current_response = ""
                            
                            # Disable TTS playback mode
                            self.is_playing_tts = False
                            self.state = ConversationState.LISTENING
                            user_speaking = False
                            final_user_transcript = ""
                            last_transcript = ""
                            self.print_divider()
                            self.print_state("Listening...", "🎤")
                        
                        elif event_type == voice_workflow_pb2.PROCESSING:
                            # Finalize user transcript
                            if user_speaking:
                                print()  # Newline after "You: ..." line
                                user_speaking = False
                            
                            self.state = ConversationState.PROCESSING
                            self.print_state("Thinking...", "💭")
                            
                            if self.debug_mode:
                                self.logger.debug("Event: PROCESSING")
                        
                        elif event_type == voice_workflow_pb2.SPEAKING:
                            # Enable TTS playback mode (VAD thread will monitor)
                            self.is_playing_tts = True
                            self.state = ConversationState.SPEAKING
                            if self.debug_mode:
                                self.logger.debug("Event: SPEAKING")
                        
                        # Handle INTERRUPTED event (v1.6.0)
                        elif event_type == voice_workflow_pb2.INTERRUPTED:
                            self.is_playing_tts = False
                            if in_llm_response:
                                self.print_interrupted()
                                in_llm_response = False
                                self.current_response = ""
                            self.turn_count += 1
                            if self.debug_mode:
                                self.logger.debug("Event: INTERRUPTED")
                        
                        elif event_type == voice_workflow_pb2.END_OF_TURN:
                            self.is_playing_tts = False
                            self.turn_count += 1
                            if self.debug_mode:
                                self.logger.debug(f"Turn {self.turn_count} complete")
                        
                        elif event_type == voice_workflow_pb2.ERROR:
                            print(f"\n{Colors.RED}Error: {response.event.message}{Colors.RESET}")

            except KeyboardInterrupt:
                print(f"\n\n{Colors.DIM}Session ended. {self.turn_count} turns completed.{Colors.RESET}")
            except Exception as e:
                print(f"\n{Colors.RED}Error: {e}{Colors.RESET}")
            finally:
                self.cleanup_audio()


def main():
    parser = argparse.ArgumentParser(
        description="Voice-to-Voice Client with Barge-In Support (Hot-Cut Pattern)",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  uv run test_mic_client_v2.py              # Normal mode with barge-in
  uv run test_mic_client_v2.py --minimal    # Audio-only, minimal text
  uv run test_mic_client_v2.py --debug      # Show VAD events and debug info
  uv run test_mic_client_v2.py --no-barge-in # Disable barge-in support

Barge-In (v1.6.0):
  Speak during assistant response to interrupt. System uses adaptive VAD
  that ignores background noise (fans) and short spikes (door slams).
  Pre-roll buffer ensures your words aren't lost.
        """
    )
    parser.add_argument(
        "--minimal", "-m",
        action="store_true",
        help="Minimal mode: only show final transcripts, no streaming text"
    )
    parser.add_argument(
        "--debug", "-d",
        action="store_true",
        help="Debug mode: show all events, ASR partials, and VAD state"
    )
    parser.add_argument(
        "--no-barge-in",
        action="store_true",
        help="Disable barge-in support (must wait for response to complete)"
    )
    
    args = parser.parse_args()
    
    client = VoiceClient(
        minimal_mode=args.minimal,
        debug_mode=args.debug,
        barge_in_enabled=not args.no_barge_in
    )
    
    try:
        asyncio.run(client.run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
