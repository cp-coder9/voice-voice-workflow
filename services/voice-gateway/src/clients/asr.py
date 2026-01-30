"""
ASR Client - Riva Speech-to-Text integration.

v1.9.2: Added audio_processed tracking for true NIM compute latency.
Based on NVIDIA voice-agent-examples pattern:
- Track cumulative audio duration sent to Riva
- Extract audio_processed from Riva response (NIM-reported)
- Compute latency = audio_sent - audio_processed (how far behind NIM is)

This gives us TRUE ASR compute time from NIM, excluding queue wait.
"""

import logging
import riva.client
from typing import AsyncGenerator
import asyncio
import queue

from metrics import METRICS, Timer

logger = logging.getLogger(__name__)

# Audio format constants for duration calculation
BYTES_PER_SAMPLE = 2  # 16-bit PCM
AUDIO_CHANNELS = 1    # Mono


class ASRClient:
    def __init__(self, auth: riva.client.Auth, language_code: str = "en-US", sample_rate: int = 16000):
        self.auth = auth
        self.language_code = language_code
        self.sample_rate = sample_rate
        self.asr_service = riva.client.ASRService(self.auth)
        
        logger.info(f"Initializing ASR Client: Language={self.language_code}, SampleRate={self.sample_rate}")
        
        # Configuration for streaming recognition
        self.config = riva.client.StreamingRecognitionConfig(
            config=riva.client.RecognitionConfig(
                encoding=riva.client.AudioEncoding.LINEAR_PCM,
                language_code=self.language_code,
                max_alternatives=1,
                enable_automatic_punctuation=False,
                verbatim_transcripts=True,
                sample_rate_hertz=self.sample_rate, 
            ),
            interim_results=True,
        )

    async def transcribe_stream(self, audio_generator: AsyncGenerator[bytes, None]) -> AsyncGenerator[str, None]:
        """
        Consumes an audio generator and yields transcript results.
        Uses a thread-safe queue to bridge asyncio generator and Riva's blocking iterator.
        
        Metrics collected:
        - asr_latency: Time from first audio chunk to final transcript (includes queue)
        - asr_compute_latency: NIM-reported compute time (excludes queue) [v1.9.2]
        
        v1.9.2: Added audio_processed tracking from Riva response.
        Based on NVIDIA voice-agent-examples pattern for true NIM compute latency.
        """
        # Create a queue to buffer audio chunks for the Riva client
        audio_queue = queue.Queue()
        
        # Flag to signal the end of the stream
        stream_closed = False
        
        # Timer for ASR latency (start on first audio, stop on final transcript)
        asr_timer = Timer()
        first_audio_received = False
        
        # v1.9.2: Track cumulative audio duration sent to Riva (in seconds)
        # Used to calculate NIM compute latency from audio_processed field
        audio_duration_counter = 0.0

        def audio_chunk_iterator():
            nonlocal first_audio_received, audio_duration_counter
            while True:
                try:
                    chunk = audio_queue.get(timeout=1.0) # Wait for audio
                    if chunk is None: # Sentinel for end of stream
                        return
                    # Start timer on first audio chunk
                    if not first_audio_received:
                        asr_timer.start()
                        first_audio_received = True
                    
                    # v1.9.2: Track cumulative audio duration sent
                    # Formula: bytes / (bytes_per_sample * channels) / sample_rate = seconds
                    total_samples = len(chunk) // (BYTES_PER_SAMPLE * AUDIO_CHANNELS)
                    duration_seconds = total_samples / self.sample_rate
                    audio_duration_counter += duration_seconds
                    
                    yield chunk
                except queue.Empty:
                    if stream_closed:
                        return
                    continue

        async def fill_queue():
            nonlocal stream_closed
            try:
                async for chunk in audio_generator:
                    audio_queue.put(chunk)
            finally:
                stream_closed = True
                audio_queue.put(None)

        # Start filling the queue in the background
        fill_task = asyncio.create_task(fill_queue())

        try:
            # Riva client's streaming_recognize is a blocking call that accepts an iterator
            # We run it in a separate thread/executor to avoid blocking the async loop if needed,
            # but for simplicity, we'll iterate over the responses.
            # Ideally, we should wrap the blocking generator in an async wrapper.
            
            # NOTE: In a true async production setup, we would run this blocking call in an executor.
            # For this implementation, we will assume the Riva client call iterates quickly enough or use to_thread.
            
            responses = self.asr_service.streaming_response_generator(
                audio_chunks=audio_chunk_iterator(),
                streaming_config=self.config
            )

            # We iterate the blocking generator in a non-blocking way
            # This is a bit tricky with Riva's synchronous client.
            # A common pattern is to run the consumption in a separate thread and put results in an async queue.
            
            loop = asyncio.get_running_loop()
            result_queue = asyncio.Queue()

            def consume_riva_responses():
                nonlocal audio_duration_counter
                try:
                    for response in responses:
                        if not response.results:
                            continue
                        for result in response.results:
                            # We only care about the first alternative
                            if not result.alternatives:
                                continue
                            transcript = result.alternatives[0].transcript
                            is_final = result.is_final
                            
                            # v1.9.2: Extract audio_processed for NIM compute latency
                            # This field tells us how much audio the NIM has processed
                            audio_processed = getattr(result, 'audio_processed', None)
                            
                            if transcript:
                                logger.debug(f"ASR Result: '{transcript}' (final={is_final})")
                                asyncio.run_coroutine_threadsafe(
                                    result_queue.put((transcript, is_final, audio_processed)), loop
                                )
                except Exception as e:
                    logger.error(f"Error in Riva consumption: {e}")
                    # Record error metric
                    METRICS.asr_errors.labels(error_type=type(e).__name__).inc()
                finally:
                    asyncio.run_coroutine_threadsafe(result_queue.put(None), loop)

            # Start the consumer in a background thread (don't await - run concurrently!)
            consumer_future = loop.run_in_executor(None, consume_riva_responses)

            # Yield results as they come from the background thread
            while True:
                item = await result_queue.get()
                if item is None:
                    break
                transcript, is_final, audio_processed = item
                
                # Record ASR latency on final transcript
                if is_final and first_audio_received:
                    asr_timer.stop()
                    
                    # Record total ASR latency (includes queue time)
                    METRICS.asr_latency.labels(language=self.language_code).observe(asr_timer.duration)
                    logger.debug(f"ASR total latency: {asr_timer.duration:.3f}s")
                    
                    # v1.9.2: Record NIM compute latency from audio_processed field
                    # This is the TRUE compute time from NIM, excluding queue wait
                    # Formula: audio_sent - audio_processed = how far behind NIM is
                    if audio_processed is not None and audio_processed > 0:
                        compute_latency = audio_duration_counter - audio_processed
                        if compute_latency >= 0:
                            METRICS.asr_compute_latency.labels(language=self.language_code).observe(compute_latency)
                            logger.debug(
                                f"ASR compute latency: {compute_latency:.3f}s "
                                f"(audio_sent={audio_duration_counter:.3f}s, audio_processed={audio_processed:.3f}s)"
                            )
                        else:
                            logger.warning(
                                f"Negative ASR compute latency: {compute_latency:.3f}s "
                                f"(audio_sent={audio_duration_counter:.3f}s, audio_processed={audio_processed:.3f}s)"
                            )
                    else:
                        logger.debug("ASR audio_processed not available in response")
                
                yield transcript, is_final
            
            # Wait for the consumer to finish cleanly
            await consumer_future

        except Exception as e:
            logger.error(f"Error during transcription: {e}")
            METRICS.asr_errors.labels(error_type=type(e).__name__).inc()
            raise e
        finally:
            # ensure background task is cleaned up
            fill_task.cancel()

