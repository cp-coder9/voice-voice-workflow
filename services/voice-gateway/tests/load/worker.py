"""
Voice Worker - Simulates a single virtual user making voice requests.

Each worker maintains its own gRPC channel and streams audio files
through the voice gateway, collecting timing metrics for each request.

v1.8.0: Event-based timing model
- Uses absolute timestamps for all events (never negative latencies)
- Relies on server TRANSCRIPT_FINAL event for definitive ASR completion
- Computes latencies from correct anchor points per industry standards
"""

import asyncio
import time
import logging
from typing import Optional, AsyncGenerator, Callable
from dataclasses import dataclass, field

import grpc

# Import proto modules (will be available when running from correct directory)
try:
    import voice_workflow_pb2
    import voice_workflow_pb2_grpc
except ImportError:
    # Try relative import for when running as module
    import sys
    import os
    sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../src'))
    import voice_workflow_pb2
    import voice_workflow_pb2_grpc

try:
    from .audio_pool import AudioFile
    from .collector import RequestResult, RequestTimestamps
except ImportError:
    from audio_pool import AudioFile
    from collector import RequestResult, RequestTimestamps

logger = logging.getLogger(__name__)


@dataclass
class WorkerConfig:
    """Configuration for a single worker."""
    worker_id: int
    target_url: str
    language_code: str = "en-US"
    sample_rate: int = 16000
    chunk_size: int = 4096
    chunk_delay: float = 0.01  # Seconds between chunks (simulates real-time)
    request_timeout: float = 60.0  # Seconds
    think_time: float = 1.0  # Seconds between requests


class VoiceWorker:
    """
    Simulates a single virtual user making voice requests.
    
    Each worker:
    1. Gets an audio file from the pool
    2. Opens a gRPC stream
    3. Sends audio chunks at realistic pace
    4. Captures response and timing metrics
    5. Reports results to collector
    
    Usage:
        worker = VoiceWorker(config, audio_pool, collector)
        await worker.start()  # Runs until stopped
        worker.stop()
    """
    
    def __init__(
        self,
        config: WorkerConfig,
        get_audio: Callable[[], AudioFile],
        on_result: Callable[[RequestResult], None],
    ):
        self.config = config
        self.get_audio = get_audio
        self.on_result = on_result
        
        self._running = False
        self._request_count = 0
        self._channel: Optional[grpc.aio.Channel] = None
        self._stub: Optional[voice_workflow_pb2_grpc.VoiceGatewayStub] = None
    
    async def start(self, max_requests: int = 0):
        """
        Start the worker loop.
        
        Args:
            max_requests: Maximum requests to make (0 = unlimited).
        """
        self._running = True
        
        # Create gRPC channel
        self._channel = grpc.aio.insecure_channel(self.config.target_url)
        self._stub = voice_workflow_pb2_grpc.VoiceGatewayStub(self._channel)
        
        logger.debug(f"Worker {self.config.worker_id} started")
        
        try:
            while self._running:
                # Check max requests
                if max_requests > 0 and self._request_count >= max_requests:
                    logger.debug(f"Worker {self.config.worker_id} reached max requests")
                    break
                
                # Make a request
                await self._make_request()
                self._request_count += 1
                
                # Think time between requests
                if self._running and self.config.think_time > 0:
                    await asyncio.sleep(self.config.think_time)
        
        finally:
            if self._channel:
                await self._channel.close()
            logger.debug(f"Worker {self.config.worker_id} stopped after {self._request_count} requests")
    
    def stop(self):
        """Signal the worker to stop after current request."""
        self._running = False
    
    async def _make_request(self):
        """
        Make a single voice request and collect metrics.
        
        v1.8.0: Uses event-based timing model with absolute timestamps.
        - Captures timestamps for all observable events
        - Relies on TRANSCRIPT_FINAL event for definitive ASR completion
        - Computes latencies from correct anchor points (always positive)
        """
        audio_file = self.get_audio()
        request_id = self._request_count
        
        # v1.8.0: Initialize timestamps tracker
        timestamps = RequestTimestamps()
        timestamps.request_start = time.time()
        
        result = RequestResult(
            worker_id=self.config.worker_id,
            request_id=request_id,
            audio_file=audio_file.name,
            start_time=timestamps.request_start,
            end_time=0,
        )
        
        transcript_buffer = ""
        response_buffer = ""
        
        try:
            # Create request generator with audio timing
            async def request_generator() -> AsyncGenerator:
                nonlocal timestamps
                
                # Send config first
                yield voice_workflow_pb2.ClientMessage(
                    config=voice_workflow_pb2.VoiceConfig(
                        language_code=self.config.language_code,
                        session_id=f"load-test-{self.config.worker_id}-{request_id}",
                        sample_rate=self.config.sample_rate,
                    )
                )
                
                # Stream audio chunks with timing
                first_chunk = True
                for chunk in audio_file.get_chunks(self.config.chunk_size):
                    if first_chunk:
                        timestamps.first_audio_sent = time.time()
                        first_chunk = False
                    
                    yield voice_workflow_pb2.ClientMessage(audio_chunk=chunk)
                    
                    # Simulate real-time audio streaming
                    if self.config.chunk_delay > 0:
                        await asyncio.sleep(self.config.chunk_delay)
                
                # Record when last audio chunk was sent (end of user speech simulation)
                timestamps.last_audio_sent = time.time()
            
            # Make the streaming RPC call with timeout
            stream = self._stub.StreamAudio(
                request_generator(),
                timeout=self.config.request_timeout,
            )
            
            # Process responses with event-based timestamp capture
            async for response in stream:
                current_time = time.time()
                
                if response.HasField('transcript_chunk'):
                    if timestamps.first_transcript_chunk == 0:
                        timestamps.first_transcript_chunk = current_time
                    transcript_buffer = response.transcript_chunk
                
                elif response.HasField('llm_response_chunk'):
                    if timestamps.first_llm_token == 0:
                        timestamps.first_llm_token = current_time
                    timestamps.last_llm_token = current_time
                    response_buffer += response.llm_response_chunk
                
                elif response.HasField('audio_chunk'):
                    if timestamps.first_audio_received == 0:
                        timestamps.first_audio_received = current_time
                    timestamps.last_audio_received = current_time
                
                elif response.HasField('event'):
                    event_type = response.event.type
                    
                    # v1.8.0: Use server events for definitive timing
                    if event_type == voice_workflow_pb2.TRANSCRIPT_FINAL:
                        # Definitive signal that ASR is complete (fixes negative latency bug)
                        timestamps.final_transcript_event = current_time
                        transcript_buffer = response.event.message or transcript_buffer
                    
                    elif event_type == voice_workflow_pb2.PROCESSING:
                        # Server started LLM processing
                        timestamps.processing_event = current_time
                    
                    elif event_type == voice_workflow_pb2.SPEAKING:
                        # Server started TTS output
                        timestamps.speaking_event = current_time
                    
                    elif event_type == voice_workflow_pb2.ERROR:
                        result.status = "error"
                        result.error_message = response.event.message
                    
                    elif event_type == voice_workflow_pb2.END_OF_TURN:
                        break
            
            # Record completion
            timestamps.request_end = time.time()
            result.end_time = timestamps.request_end
            result.transcript = transcript_buffer
            result.response_text = response_buffer[:500]  # Truncate for storage
            
            # Store timestamps for detailed analysis
            result.timestamps = timestamps
            
            # ─────────────────────────────────────────────────────────────────────
            # v1.8.0: Compute latencies from absolute timestamps (ALWAYS POSITIVE)
            # ─────────────────────────────────────────────────────────────────────
            
            # ASR total: from first audio sent to final transcript confirmed
            # This measures the full ASR pipeline from client's perspective
            if timestamps.final_transcript_event and timestamps.first_audio_sent:
                result.asr_latency = timestamps.final_transcript_event - timestamps.first_audio_sent
            
            # LLM TTFT: from PROCESSING event to first LLM token
            # Uses server event as anchor (not ASR completion) to avoid negative values
            if timestamps.first_llm_token and timestamps.processing_event:
                result.llm_ttft = timestamps.first_llm_token - timestamps.processing_event
            elif timestamps.first_llm_token and timestamps.final_transcript_event:
                # Fallback: use final transcript if PROCESSING event not received
                result.llm_ttft = timestamps.first_llm_token - timestamps.final_transcript_event
            
            # LLM generation time: from first to last token
            if timestamps.last_llm_token and timestamps.first_llm_token:
                result.llm_total = timestamps.last_llm_token - timestamps.first_llm_token
            
            # TTS TTFB: from first LLM token to first audio received
            if timestamps.first_audio_received and timestamps.first_llm_token:
                result.tts_latency = timestamps.first_audio_received - timestamps.first_llm_token
            
            # E2E latency (industry standard): end of user audio to first agent audio
            # This is what users actually perceive as response time
            if timestamps.first_audio_received and timestamps.last_audio_sent:
                result.e2e_latency = timestamps.first_audio_received - timestamps.last_audio_sent
            
            # Validate: log warning if any computed latency is negative (should not happen now)
            latencies = {
                'asr': result.asr_latency,
                'llm_ttft': result.llm_ttft,
                'llm_total': result.llm_total,
                'tts': result.tts_latency,
                'e2e': result.e2e_latency,
            }
            negative = {k: v for k, v in latencies.items() if v is not None and v < 0}
            if negative:
                logger.warning(
                    f"Worker {self.config.worker_id} request {request_id}: "
                    f"Negative latencies detected (should not happen): {negative}"
                )
            
            if result.status != "error":
                result.status = "success"
        
        except asyncio.TimeoutError:
            timestamps.request_end = time.time()
            result.end_time = timestamps.request_end
            result.timestamps = timestamps
            result.status = "timeout"
            result.error_message = f"Request timed out after {self.config.request_timeout}s"
            logger.warning(f"Worker {self.config.worker_id} request {request_id} timed out")
        
        except grpc.aio.AioRpcError as e:
            timestamps.request_end = time.time()
            result.end_time = timestamps.request_end
            result.timestamps = timestamps
            result.status = "error"
            result.error_message = f"gRPC error: {e.code()} - {e.details()}"
            logger.warning(f"Worker {self.config.worker_id} request {request_id} failed: {e}")
        
        except Exception as e:
            timestamps.request_end = time.time()
            result.end_time = timestamps.request_end
            result.timestamps = timestamps
            result.status = "error"
            result.error_message = str(e)
            logger.error(f"Worker {self.config.worker_id} request {request_id} error: {e}")
        
        # Report result
        self.on_result(result)
        
        logger.debug(
            f"Worker {self.config.worker_id} request {request_id}: "
            f"status={result.status}, e2e={result.e2e_latency or 0:.3f}s"
        )
    
    @property
    def request_count(self) -> int:
        """Number of requests completed."""
        return self._request_count

