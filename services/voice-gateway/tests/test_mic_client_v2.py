#!/usr/bin/env python3
"""
Voice-to-Voice Client v2 - Natural Conversation Experience

Improvements over v1:
- Clean turn-based display (no ASR spam)
- Accumulated LLM response (no word-by-word prefix)
- Clear state indicators (Listening/Thinking/Speaking)
- Audio-first design (text is secondary)
- Optional minimal mode (--minimal)

Usage:
    uv run test_mic_client_v2.py              # Normal mode
    uv run test_mic_client_v2.py --minimal    # Audio-only mode (no text streaming)
    uv run test_mic_client_v2.py --debug      # Show all events for debugging
"""

import asyncio
import logging
import grpc
import pyaudio
import sys
import os
import argparse
from datetime import datetime

# Import generated protos
import voice_workflow_pb2
import voice_workflow_pb2_grpc

# Configuration
CHUNK_SIZE = 4096
FORMAT = pyaudio.paInt16
CHANNELS = 1
RATE = 16000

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


class ConversationState:
    IDLE = "idle"
    LISTENING = "listening"
    PROCESSING = "processing"
    SPEAKING = "speaking"


class VoiceClient:
    def __init__(self, minimal_mode=False, debug_mode=False):
        self.minimal_mode = minimal_mode
        self.debug_mode = debug_mode
        self.state = ConversationState.IDLE
        self.current_transcript = ""
        self.current_response = ""
        self.turn_count = 0
        
        # Audio setup
        self.p_in = None
        self.p_out = None
        self.input_stream = None
        self.output_stream = None
        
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

    def print_welcome(self):
        """Print welcome message."""
        print(f"\n{Colors.CYAN}{'═' * 50}{Colors.RESET}")
        print(f"{Colors.CYAN}{Colors.BOLD}  🎙️  Voice-to-Voice Assistant{Colors.RESET}")
        print(f"{Colors.CYAN}{'═' * 50}{Colors.RESET}")
        print(f"{Colors.DIM}  Press Ctrl+C to stop{Colors.RESET}")
        if self.minimal_mode:
            print(f"{Colors.DIM}  Mode: Minimal (audio-only){Colors.RESET}")
        print(f"{Colors.CYAN}{'═' * 50}{Colors.RESET}\n")

    async def run(self):
        """Main client loop."""
        if not self.setup_audio():
            print(f"{Colors.RED}Could not initialize microphone. Check permissions!{Colors.RESET}")
            return

        self.print_welcome()
        self.print_state("Listening...", "🎤")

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
                
                # Stream audio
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
                # Track state for clean output
                in_llm_response = False
                last_transcript = ""
                user_speaking = False  # Track if we're showing user transcript
                final_user_transcript = ""  # Store the final transcript
                
                async for response in stub.StreamAudio(request_generator()):
                    
                    # Handle transcript chunks (ASR)
                    if response.HasField('transcript_chunk'):
                        transcript = response.transcript_chunk.strip()
                        
                        if transcript and transcript != last_transcript:
                            last_transcript = transcript
                            final_user_transcript = transcript
                            
                            # Overwrite same line with carriage return (no newline)
                            # This creates smooth "live transcription" effect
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
                        
                        # Accumulate and print chunk (no per-word prefix!)
                        self.print_assistant_chunk(chunk)
                        self.current_response += chunk
                    
                    # Handle audio chunks (TTS)
                    elif response.HasField('audio_chunk'):
                        if self.output_stream:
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
                            
                            self.state = ConversationState.LISTENING
                            user_speaking = False
                            final_user_transcript = ""
                            last_transcript = ""
                            self.print_divider()
                            self.print_state("Listening...", "🎤")
                        
                        elif event_type == voice_workflow_pb2.PROCESSING:
                            # Finalize user transcript (add newline after the live transcription)
                            if user_speaking:
                                print()  # Newline after "You: ..." line
                                user_speaking = False
                            
                            self.state = ConversationState.PROCESSING
                            self.print_state("Thinking...", "💭")
                            
                            if self.debug_mode:
                                self.logger.debug("Event: PROCESSING")
                        
                        elif event_type == voice_workflow_pb2.SPEAKING:
                            self.state = ConversationState.SPEAKING
                            if self.debug_mode:
                                self.logger.debug("Event: SPEAKING")
                        
                        elif event_type == voice_workflow_pb2.END_OF_TURN:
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
        description="Voice-to-Voice Client with Natural UX",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  uv run test_mic_client_v2.py              # Normal mode
  uv run test_mic_client_v2.py --minimal    # Audio-only, minimal text
  uv run test_mic_client_v2.py --debug      # Show all debug info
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
        help="Debug mode: show all events and ASR partials"
    )
    
    args = parser.parse_args()
    
    client = VoiceClient(
        minimal_mode=args.minimal,
        debug_mode=args.debug
    )
    
    try:
        asyncio.run(client.run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

