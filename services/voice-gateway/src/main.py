"""
Voice Gateway Service - Main Entry Point

ADR-003: Conversation Memory with Redis Session Store
See: docs/decisions/ADR-003-conversation-memory.md

Filler Audio: First-Chunk Timeout Pattern (Producer-Consumer)
See: docs/guides/features/FILLER_AUDIO_ACKNOWLEDGMENT.md

Barge-In: Hot-Cut Pattern with Pre-Roll Audio (v1.6.0)
See: docs/guides/features/BARGE_IN_SUPPORT.md

Phrase-Level TTS: Smart Heuristic Buffering (v1.7.0)
See: docs/guides/features/PHRASE_LEVEL_TTS.md
"""

import asyncio
import logging
import grpc
import os
import random
import re
import signal
import time
import uuid
import riva.client
from concurrent import futures
from importlib.metadata import version as get_version, PackageNotFoundError
from contextlib import asynccontextmanager
from typing import AsyncGenerator, Dict, Optional


def get_app_version() -> str:
    """
    Get application version from pyproject.toml (single source of truth).
    
    Falls back to environment variable or default if package not installed.
    """
    try:
        return get_version("voice-gateway")
    except PackageNotFoundError:
        # Fallback for development or when running outside package
        return os.getenv("APP_VERSION", "dev")

# Generated proto imports
import voice_workflow_pb2
import voice_workflow_pb2_grpc

from clients.asr import ASRClient
from clients.llm import LLMClient
from clients.tts import TTSClient
from metrics import METRICS, metrics_server, Timer
from session import create_session_store

# Configure logging
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()
logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

# Graceful shutdown configuration
SHUTDOWN_GRACE_PERIOD = int(os.getenv("SHUTDOWN_GRACE_PERIOD", "10"))  # seconds

# Metrics configuration
METRICS_PORT = int(os.getenv("METRICS_PORT", "8080"))

class VoiceGatewayServicer(voice_workflow_pb2_grpc.VoiceGatewayServicer):
    """Implementation of the Voice Gateway Service."""

    def __init__(self):
        # Load configuration from environment variables
        # Support separate ASR and TTS endpoints for NIM migration
        self.asr_uri = os.getenv("ASR_URI", os.getenv("RIVA_URI", "localhost:50051"))
        self.tts_uri = os.getenv("TTS_URI", os.getenv("RIVA_URI", "localhost:50051"))
        self.nim_url = os.getenv("LLM_SERVICE_URL", "http://localhost:8000/v1")
        
        logger.info(f"Connecting to ASR at {self.asr_uri}")
        logger.info(f"Connecting to TTS at {self.tts_uri}")
        logger.info(f"Connecting to LLM at {self.nim_url}")

        # Initialize Riva Auth for ASR and TTS (may be different endpoints)
        self.asr_auth = riva.client.Auth(uri=self.asr_uri)
        self.tts_auth = riva.client.Auth(uri=self.tts_uri)

        # Initialize LLM Client
        self.llm_client = LLMClient(base_url=self.nim_url)
        
        # ADR-003: Initialize Session Store for conversation memory
        # Decision 3: Abstracted SessionStore class for testability
        redis_uri = os.getenv("REDIS_URI", "redis://localhost:6379")
        session_ttl = int(os.getenv("SESSION_TIMEOUT_SECONDS", "300"))
        session_max_turns = int(os.getenv("SESSION_MAX_TURNS", "5"))
        self.session_store = create_session_store(
            redis_uri=redis_uri,
            ttl_seconds=session_ttl,
            max_turns=session_max_turns
        )
        logger.info(f"Session store initialized: ttl={session_ttl}s, max_turns={session_max_turns}")
        
        # Set service info for metrics
        # Version read from pyproject.toml (single source of truth)
        METRICS.set_info(
            version=get_app_version(),
            model=self.llm_client.model,
            asr_lang=os.getenv("ASR_LANGUAGE", "en-US")
        )
        
        # =====================================================================
        # Filler Audio Configuration (First-Chunk Timeout Pattern)
        # =====================================================================
        self.filler_enabled = os.getenv("FILLER_ENABLED", "true").lower() == "true"
        self.filler_phrases = [
            p.strip() for p in 
            os.getenv("FILLER_PHRASES", "Hmm...,Let me think...,One moment...").split(",")
            if p.strip()
        ]
        self.filler_silence_timeout_ms = int(os.getenv("FILLER_SILENCE_TIMEOUT_MS", "600"))
        
        # Filler audio cache (Voice Clone Cache)
        self.filler_audio: Dict[str, bytes] = {}
        self._last_filler: Optional[str] = None
        
        # Initialize filler cache at startup
        if self.filler_enabled:
            self._init_filler_cache()
        else:
            logger.info("Filler audio disabled via config")
        
        # =====================================================================
        # Barge-In Configuration (Hot-Cut Pattern) - v1.6.0
        # =====================================================================
        self.barge_in_enabled = os.getenv("BARGE_IN_ENABLED", "true").lower() == "true"
        if self.barge_in_enabled:
            logger.info("Barge-in support enabled")
        else:
            logger.info("Barge-in support disabled via config")
        
        # =====================================================================
        # Phase 2: Queue Timing Semaphores (v1.9.0)
        # =====================================================================
        # Semaphores control concurrency to each NIM and enable queue time measurement.
        # When a request waits for the semaphore, that's "queue time".
        # When inside the semaphore, that's when NIM is actually processing.
        # 
        # Values should match or slightly exceed NIM's actual parallelism.
        # Set to 0 to disable semaphores entirely (no queue timing, no backpressure).
        # =====================================================================
        self.queue_timing_enabled = os.getenv("QUEUE_TIMING_ENABLED", "true").lower() == "true"
        
        asr_max = int(os.getenv("ASR_MAX_CONCURRENT", "8"))
        llm_max = int(os.getenv("LLM_MAX_CONCURRENT", "16"))
        tts_max = int(os.getenv("TTS_MAX_CONCURRENT", "8"))
        
        # Create semaphores (None if disabled or max=0)
        self.asr_semaphore = asyncio.Semaphore(asr_max) if asr_max > 0 and self.queue_timing_enabled else None
        self.llm_semaphore = asyncio.Semaphore(llm_max) if llm_max > 0 and self.queue_timing_enabled else None
        self.tts_semaphore = asyncio.Semaphore(tts_max) if tts_max > 0 and self.queue_timing_enabled else None
        
        if self.queue_timing_enabled:
            logger.info(
                f"Queue timing enabled: ASR={asr_max}, LLM={llm_max}, TTS={tts_max} max concurrent"
            )
        else:
            logger.info("Queue timing disabled via config")
        
        # =====================================================================
        # Phrase-Level TTS Configuration (Smart Heuristic Buffering) - v1.7.0
        # =====================================================================
        self.phrase_level_enabled = os.getenv("TTS_PHRASE_LEVEL_ENABLED", "true").lower() == "true"
        
        # Strong delimiters: Always trigger TTS immediately
        self.strong_delimiters = set(os.getenv("TTS_STRONG_DELIMITERS", ".?!।\n"))
        
        # Weak delimiters: Only trigger if buffer has enough words
        self.weak_delimiters = set(os.getenv("TTS_WEAK_DELIMITERS", ",;:"))
        
        # Minimum words required before weak delimiter can trigger TTS
        self.min_words_for_weak_split = int(os.getenv("TTS_MIN_WORDS_FOR_WEAK_SPLIT", "5"))
        
        # Abbreviations that should NOT trigger sentence-end split
        abbreviations_str = os.getenv("TTS_ABBREVIATIONS", "Mr.,Ms.,Dr.,St.,No.,vs.,e.g.,i.e.,U.S.,U.K.")
        self.abbreviations = set(a.strip() for a in abbreviations_str.split(",") if a.strip())
        
        if self.phrase_level_enabled:
            logger.info(
                f"Phrase-level TTS enabled: strong={self.strong_delimiters}, "
                f"weak={self.weak_delimiters}, min_words={self.min_words_for_weak_split}"
            )
        else:
            logger.info("Phrase-level TTS disabled via config (using sentence-level)")
    
    def _init_filler_cache(self) -> None:
        """
        Pre-generate filler audio using TTS at startup (Voice Clone Cache).
        
        Uses synchronous TTS synthesis - safe at startup, blocks ~1 second total.
        Gracefully degrades if TTS is unavailable.
        """
        logger.info(f"Initializing filler audio cache ({len(self.filler_phrases)} phrases)...")
        
        try:
            # Create TTS client for filler generation
            tts_client = TTSClient(
                auth=self.tts_auth,
                language_code=os.getenv("ASR_LANGUAGE", "en-US"),
                sample_rate=int(os.getenv("TTS_SAMPLE_RATE", "16000"))
            )
            
            total_bytes = 0
            for phrase in self.filler_phrases:
                try:
                    audio = tts_client.synthesize_sync(phrase)
                    if audio:
                        self.filler_audio[phrase] = audio
                        total_bytes += len(audio)
                        logger.info(f"Cached filler: '{phrase}' ({len(audio):,} bytes)")
                except Exception as e:
                    logger.warning(f"Failed to generate filler '{phrase}': {e}")
            
            METRICS.filler_cache_size.set(total_bytes)
            
            if self.filler_audio:
                logger.info(
                    f"Filler cache ready: {len(self.filler_audio)} phrases, "
                    f"{total_bytes:,} bytes, timeout={self.filler_silence_timeout_ms}ms"
                )
            else:
                logger.warning("Filler cache is empty - fillers will be skipped")
                
        except Exception as e:
            logger.error(f"Failed to initialize filler cache: {e}")
            METRICS.filler_skipped.labels(reason='init_failed').inc()
    
    def _get_random_filler(self) -> tuple[Optional[bytes], Optional[str]]:
        """
        Get random filler audio, avoiding repetition.
        
        Returns:
            tuple: (audio_bytes, phrase) or (None, None) if no fillers available
        """
        if not self.filler_audio:
            return None, None
        
        # Avoid repeating the same filler consecutively
        available = [p for p in self.filler_audio.keys() if p != self._last_filler]
        if not available:
            available = list(self.filler_audio.keys())
        
        phrase = random.choice(available)
        self._last_filler = phrase
        
        return self.filler_audio[phrase], phrase
    
    # =========================================================================
    # Phase 2: Queue Timing Helpers (v1.9.0)
    # =========================================================================
    
    async def _stream_with_queue_timing(
        self,
        stream: AsyncGenerator,
        semaphore: Optional[asyncio.Semaphore],
        metric: any,
        timing_storage: dict,
        timing_key: str,
    ) -> AsyncGenerator:
        """
        Wrap an async generator stream with queue timing using semaphore.
        
        Holds the semaphore for the ENTIRE duration of the stream, which is
        important for accurate queue/compute measurement with streaming APIs.
        
        Args:
            stream: The async generator to wrap (e.g., LLM or TTS stream)
            semaphore: The semaphore to acquire (None = no queue timing)
            metric: Prometheus histogram to record queue wait time
            timing_storage: Dict to store the queue wait time
            timing_key: Key to use in timing_storage
        
        Yields:
            Items from the wrapped stream
        """
        if semaphore is None:
            # Queue timing disabled - pass through
            async for item in stream:
                yield item
            return
        
        queue_enter = time.perf_counter()
        async with semaphore:
            queue_exit = time.perf_counter()
            queue_wait = queue_exit - queue_enter
            
            # Record to Prometheus and storage
            metric.observe(queue_wait)
            timing_storage[timing_key] = queue_wait * 1000  # Store in ms
            
            # Stream while holding semaphore
            async for item in stream:
                yield item

    async def StreamAudio(self, request_iterator, context):
        """
        Bidirectional streaming RPC.
        
        ADR-003: Conversation Memory Integration
        - Decision 1: Hybrid session ID (client preferred, server fallback)
        - Decision 2: Per-turn read/write for crash resilience
        
        Metrics collected:
        - active_streams: Number of concurrent streams (gauge)
        - e2e_latency: Time from final ASR transcript to first TTS audio
        - requests_total: Total request count with status label
        """
        # Track active streams
        METRICS.active_streams.inc()
        request_status = "success"
        
        # ADR-003 Decision 1: Session ID will be set from config or generated
        session_id = None
        
        # Phase 2: Queue timing storage for this request (v1.9.0)
        # Accumulated across all turns in the stream
        queue_timing = {
            "asr_queue_ms": 0.0,
            "llm_queue_ms": 0.0,
            "tts_queue_ms": 0.0,
        }
        
        # Queue to decouple input request stream from processing logic
        # We can also just use an async generator adapter.
        
        # We need a way to pass audio chunks to ASR. 
        # Since ASRClient takes an async generator, we can create one that yields from request_iterator.
        # BUT, request_iterator also contains Config and Text.
        
        input_queue = asyncio.Queue()
        
        # Barge-in coordination (v1.6.0)
        barge_in_event = asyncio.Event()
        barge_in_preroll: bytes = b""
        barge_in_lock = asyncio.Lock()
        
        async def input_processor():
            """Reads from gRPC stream and pushes to input_queue. Handles barge-in signals."""
            nonlocal barge_in_preroll
            
            try:
                async for request in request_iterator:
                    # ─────────────────────────────────────────────
                    # Handle Barge-In Message (v1.6.0)
                    # ─────────────────────────────────────────────
                    if request.HasField('barge_in'):
                        if self.barge_in_enabled:
                            async with barge_in_lock:
                                barge_in_preroll = request.barge_in.pre_roll_audio
                                barge_in_event.set()
                            
                            # Record metrics
                            METRICS.barge_in_count.inc()
                            METRICS.barge_in_preroll_bytes.observe(len(barge_in_preroll))
                            
                            if request.barge_in.client_timestamp_ms:
                                client_ts = request.barge_in.client_timestamp_ms
                                latency_ms = int(time.time() * 1000) - client_ts
                                METRICS.barge_in_latency.observe(latency_ms / 1000.0)
                            
                            logger.info(f"⚡ Barge-in received: {len(barge_in_preroll)} bytes pre-roll")
                        else:
                            logger.debug("Barge-in received but disabled via config")
                    else:
                        await input_queue.put(request)
            finally:
                await input_queue.put(None) # Sentinel

        # Start input processing in background
        input_task = asyncio.create_task(input_processor())

        try:
            # 1. Wait for Config (first message)
            first_msg = await input_queue.get()
            if not first_msg or not first_msg.HasField('config'):
                logger.warning("First message was not config, using defaults.")
                # ADR-003 Decision 1: Generate session ID if not provided
                session_id = str(uuid.uuid4())
                
                # Initialize with defaults
                language = "en-US"
                sample_rate = 16000
                asr_client = ASRClient(auth=self.asr_auth, language_code=language, sample_rate=sample_rate)
                tts_client = TTSClient(auth=self.tts_auth, language_code=language, sample_rate=sample_rate)
                
                yield voice_workflow_pb2.ServerMessage(
                    event=voice_workflow_pb2.ServerEvent(
                        type=voice_workflow_pb2.LISTENING,
                        message="Ready (using defaults)"
                    )
                )
            else:
                # ADR-003 Decision 1: Hybrid session ID
                # Use client-provided session_id if available, otherwise generate
                session_id = first_msg.config.session_id if first_msg.config.session_id else str(uuid.uuid4())
                logger.info(f"Session started: {session_id}, config={first_msg.config}")
                
                # Initialize ASR Client with session language
                language = first_msg.config.language_code if first_msg.config.language_code else "en-US"
                sample_rate = first_msg.config.sample_rate if first_msg.config.sample_rate else 16000
                # Use separate auth for ASR (may be ASR NIM or Riva)
                asr_client = ASRClient(auth=self.asr_auth, language_code=language, sample_rate=sample_rate)
                
                # Initialize TTS Client with matching language and sample rate for client playback
                # Use separate auth for TTS (may be TTS NIM or Riva)
                tts_client = TTSClient(auth=self.tts_auth, language_code=language, sample_rate=sample_rate)
                
                yield voice_workflow_pb2.ServerMessage(
                    event=voice_workflow_pb2.ServerEvent(
                        type=voice_workflow_pb2.LISTENING,
                        message="Ready"
                    )
                )

            # 2. Define audio source generator for ASR
            async def audio_source_gen():
                # If the first message wasn't config and was audio, yield it
                if first_msg and first_msg.HasField('audio_chunk'):
                    yield first_msg.audio_chunk
                
                while True:
                    msg = await input_queue.get()
                    if msg is None:
                        logger.info("End of input stream received.")
                        break
                    if msg.HasField('audio_chunk'):
                        # logger.debug(f"Received audio chunk: {len(msg.audio_chunk)} bytes")
                        yield msg.audio_chunk
                    elif msg.HasField('text_input'):
                        # TODO: Handle text input (bypass ASR)
                        # For now, we focus on voice-to-voice
                        pass
            
            # 3. Process Pipeline: ASR -> LLM -> TTS
            # We iterate over ASR results. This drives the whole loop.
            
            asr_stream = asr_client.transcribe_stream(audio_source_gen())
            
            async for transcript, is_final in asr_stream:
                if not is_final:
                    # Send interim transcript
                    yield voice_workflow_pb2.ServerMessage(transcript_chunk=transcript)
                else:
                    logger.info(f"Final ASR: {transcript}")
                    yield voice_workflow_pb2.ServerMessage(transcript_chunk=transcript)
                    
                    # v1.8.0: Send explicit TRANSCRIPT_FINAL event for accurate latency measurement
                    # This enables load test clients to definitively know when ASR is complete,
                    # fixing the negative latency bug caused by heuristic-based detection
                    yield voice_workflow_pb2.ServerMessage(
                        event=voice_workflow_pb2.ServerEvent(
                            type=voice_workflow_pb2.TRANSCRIPT_FINAL,
                            message=transcript
                        )
                    )
                    
                    yield voice_workflow_pb2.ServerMessage(
                        event=voice_workflow_pb2.ServerEvent(type=voice_workflow_pb2.PROCESSING)
                    )
                    
                    # Start E2E timer (ASR final -> first TTS audio)
                    e2e_timer = Timer()
                    e2e_timer.start()
                    e2e_recorded = False

                    # ADR-003 Decision 2: Per-turn READ before LLM call
                    # This ensures crash resilience - previous turns are already in Redis
                    session_state = await self.session_store.get(session_id)
                    messages = session_state.get_messages_for_llm(transcript)
                    logger.debug(f"Session {session_id}: {len(session_state.history)//2} previous turns")

                    # ==========================================================
                    # PRODUCER-CONSUMER PATTERN (First-Chunk Timeout)
                    # ==========================================================
                    # Instead of linear LLM→TTS→yield, we:
                    # 1. Start producer (LLM→TTS→queue) in background
                    # 2. Consumer races first chunk against timeout
                    # 3. If timeout wins, send filler first
                    # ==========================================================
                    
                    audio_queue: asyncio.Queue = asyncio.Queue()
                    full_response_container = [""]  # Mutable container for producer
                    
                    async def audio_producer():
                        """
                        Producer: LLM → TTS → Queue (runs in background).
                        
                        v1.7.0: Smart Heuristic Buffering for Phrase-Level TTS
                        - Strong delimiters (.?!।) trigger TTS immediately
                        - Weak delimiters (,;:) trigger only if buffer >= min_words
                        - Abbreviations (Dr., Mr., etc.) are NOT treated as sentence ends
                        """
                        phrase_buffer = ""
                        speaking_event_sent = False
                        phrase_count = 0  # Track phrases per turn for metrics
                        
                        async def synthesize_phrase(text: str, trigger_type: str):
                            """Helper to synthesize and record metrics."""
                            nonlocal speaking_event_sent, phrase_count
                            
                            clean_text = text.strip()
                            if not clean_text:
                                return
                            
                            if not speaking_event_sent:
                                await audio_queue.put(('speaking_event', None))
                                speaking_event_sent = True
                            
                            # Record phrase metrics
                            word_count = len(clean_text.split())
                            char_count = len(clean_text)
                            METRICS.tts_phrase_length_words.labels(trigger_type=trigger_type).observe(word_count)
                            METRICS.tts_phrase_length_chars.labels(trigger_type=trigger_type).observe(char_count)
                            METRICS.tts_phrase_trigger.labels(trigger_type=trigger_type).inc()
                            phrase_count += 1
                            
                            logger.debug(f"TTS phrase ({trigger_type}): {word_count} words, {char_count} chars")
                            
                            # Phase 2: Wrap TTS stream with queue timing (v1.9.0)
                            # TTS is called multiple times per turn, so we accumulate timing
                            tts_timing_temp = {}
                            raw_tts_stream = tts_client.synthesize_stream(clean_text)
                            tts_stream = self._stream_with_queue_timing(
                                raw_tts_stream,
                                self.tts_semaphore,
                                METRICS.tts_queue_wait,
                                tts_timing_temp,
                                "tts_queue_ms",
                            )
                            
                            async for audio_chunk in tts_stream:
                                await audio_queue.put(('audio', audio_chunk))
                            
                            # Accumulate TTS queue time
                            queue_timing["tts_queue_ms"] += tts_timing_temp.get("tts_queue_ms", 0)
                        
                        def is_abbreviation(text: str) -> bool:
                            """Check if text ends with a known abbreviation."""
                            text_stripped = text.rstrip()
                            for abbr in self.abbreviations:
                                if text_stripped.endswith(abbr):
                                    return True
                            return False
                        
                        def is_number_context(text: str, delimiter: str) -> bool:
                            """Check if delimiter is part of a number (e.g., '3.5', '1,000')."""
                            if delimiter not in '.,':
                                return False
                            # Look for digit before delimiter at end of text
                            text_before = text.rstrip(delimiter)
                            if text_before and text_before[-1].isdigit():
                                return True
                            return False
                        
                        try:
                            # Phase 2: Wrap LLM stream with queue timing (v1.9.0)
                            raw_llm_stream = self.llm_client.generate_response_with_history(messages)
                            llm_stream = self._stream_with_queue_timing(
                                raw_llm_stream,
                                self.llm_semaphore,
                                METRICS.llm_queue_wait,
                                queue_timing,
                                "llm_queue_ms",
                            )
                            
                            async for text_chunk in llm_stream:
                                # Send LLM chunk to client (for transcript display)
                                await audio_queue.put(('llm_chunk', text_chunk))
                                
                                phrase_buffer += text_chunk
                                full_response_container[0] += text_chunk
                                
                                # Skip phrase detection if disabled
                                if not self.phrase_level_enabled:
                                    # Legacy behavior: sentence-level only
                                    if any(p in text_chunk for p in ['.', '?', '!', '।', '\n']):
                                        await synthesize_phrase(phrase_buffer, 'strong')
                                        phrase_buffer = ""
                                    continue
                                
                                # ─────────────────────────────────────────────
                                # Smart Heuristic Buffering (v1.7.0)
                                # ─────────────────────────────────────────────
                                
                                to_synthesize = ""
                                trigger_type = ""
                                
                                # Check for strong delimiters first (highest priority)
                                for delimiter in self.strong_delimiters:
                                    if delimiter in text_chunk:
                                        # Find the delimiter position in buffer
                                        idx = phrase_buffer.rfind(delimiter)
                                        if idx != -1:
                                            candidate = phrase_buffer[:idx + 1]
                                            
                                            # Skip if this looks like an abbreviation
                                            if delimiter == '.' and is_abbreviation(candidate):
                                                continue
                                            
                                            # Skip if delimiter is part of a number
                                            if is_number_context(candidate, delimiter):
                                                continue
                                            
                                            to_synthesize = candidate
                                            phrase_buffer = phrase_buffer[idx + 1:]
                                            trigger_type = 'strong'
                                            break
                                
                                # If no strong split, check weak delimiters (latency optimization)
                                if not to_synthesize and self.weak_delimiters:
                                    word_count = len(phrase_buffer.split())
                                    
                                    if word_count >= self.min_words_for_weak_split:
                                        for delimiter in self.weak_delimiters:
                                            # Only split if the NEW chunk added the delimiter
                                            if delimiter in text_chunk:
                                                # Find rightmost delimiter to maximize phrase length
                                                idx = phrase_buffer.rfind(delimiter)
                                                if idx != -1:
                                                    candidate = phrase_buffer[:idx + 1]
                                                    
                                                    # Skip if delimiter is part of a number
                                                    if is_number_context(candidate, delimiter):
                                                        continue
                                                    
                                                    # Ensure the split phrase has enough words
                                                    if len(candidate.split()) >= self.min_words_for_weak_split:
                                                        to_synthesize = candidate
                                                        phrase_buffer = phrase_buffer[idx + 1:]
                                                        trigger_type = 'weak'
                                                        break
                                
                                # Synthesize if we found a valid split point
                                if to_synthesize:
                                    await synthesize_phrase(to_synthesize, trigger_type)
                            
                            # Flush remaining buffer at end of stream
                            if phrase_buffer.strip():
                                await synthesize_phrase(phrase_buffer, 'flush')
                            
                            # Record phrases per turn metric
                            if phrase_count > 0:
                                METRICS.tts_phrases_per_turn.observe(phrase_count)
                                    
                        except Exception as e:
                            logger.error(f"Producer error: {e}")
                            await audio_queue.put(('error', e))
                        finally:
                            await audio_queue.put(('end', None))
                    
                    # Start producer in background
                    producer_task = asyncio.create_task(audio_producer())
                    
                    # Consumer: Race between first audio chunk, timeout, AND barge-in
                    filler_sent = False
                    first_audio_received = False
                    timeout_seconds = self.filler_silence_timeout_ms / 1000.0
                    barge_in_handled = False
                    
                    try:
                        while True:
                            # ─────────────────────────────────────────────
                            # Check for barge-in FIRST (highest priority) - v1.6.0
                            # ─────────────────────────────────────────────
                            if barge_in_event.is_set() and not barge_in_handled:
                                logger.info("⚡ Processing barge-in interruption")
                                barge_in_handled = True
                                
                                # 1. CANCEL: Kill the producer task
                                if not producer_task.done():
                                    producer_task.cancel()
                                    try:
                                        await producer_task
                                    except asyncio.CancelledError:
                                        pass
                                
                                # 2. FLUSH: Drain the audio queue
                                drained_count = 0
                                while not audio_queue.empty():
                                    try:
                                        audio_queue.get_nowait()
                                        drained_count += 1
                                    except asyncio.QueueEmpty:
                                        break
                                logger.debug(f"Drained {drained_count} items from audio queue")
                                
                                # 3. SAVE: Persist partial response (if any)
                                partial_response = full_response_container[0].strip()
                                if partial_response:
                                    session_state.add_turn(
                                        transcript,
                                        partial_response + " [interrupted]"
                                    )
                                    await self.session_store.save(session_id, session_state)
                                    logger.debug(f"Saved interrupted turn: {len(partial_response)} chars")
                                
                                # 4. NOTIFY: Send INTERRUPTED event to client
                                yield voice_workflow_pb2.ServerMessage(
                                    event=voice_workflow_pb2.ServerEvent(
                                        type=voice_workflow_pb2.INTERRUPTED,
                                        message="Response interrupted by user"
                                    )
                                )
                                
                                # 5. INJECT: Get pre-roll and push to input queue for ASR
                                async with barge_in_lock:
                                    preroll_audio = barge_in_preroll
                                    barge_in_preroll = b""
                                    barge_in_event.clear()
                                
                                if preroll_audio:
                                    # Create a synthetic request with the pre-roll audio
                                    await input_queue.put(
                                        voice_workflow_pb2.ClientMessage(audio_chunk=preroll_audio)
                                    )
                                    logger.info(f"Injected {len(preroll_audio)} bytes pre-roll to ASR")
                                
                                # 6. TRANSITION: Back to listening state
                                yield voice_workflow_pb2.ServerMessage(
                                    event=voice_workflow_pb2.ServerEvent(type=voice_workflow_pb2.LISTENING)
                                )
                                
                                # Exit current turn processing, new ASR cycle will start
                                break
                            
                            try:
                                # Wait for next item OR timeout (only before first audio)
                                if not first_audio_received and self.filler_enabled and self.filler_audio:
                                    item = await asyncio.wait_for(
                                        audio_queue.get(),
                                        timeout=timeout_seconds
                                    )
                                else:
                                    # After first audio, use short timeout to check barge-in frequently
                                    item = await asyncio.wait_for(
                                        audio_queue.get(),
                                        timeout=0.1  # 100ms check interval for barge-in
                                    )
                                
                                msg_type, data = item
                                
                                if msg_type == 'end':
                                    break
                                    
                                elif msg_type == 'error':
                                    raise data
                                    
                                elif msg_type == 'llm_chunk':
                                    yield voice_workflow_pb2.ServerMessage(llm_response_chunk=data)
                                    
                                elif msg_type == 'speaking_event':
                                    yield voice_workflow_pb2.ServerMessage(
                                        event=voice_workflow_pb2.ServerEvent(type=voice_workflow_pb2.SPEAKING)
                                    )
                                    
                                elif msg_type == 'audio':
                                    first_audio_received = True
                                    
                                    # Record E2E latency on first audio chunk
                                    if not e2e_recorded:
                                        e2e_timer.stop()
                                        METRICS.e2e_latency.observe(e2e_timer.duration)
                                        logger.info(f"E2E latency: {e2e_timer.duration:.3f}s (filler={filler_sent})")
                                        e2e_recorded = True
                                    
                                    yield voice_workflow_pb2.ServerMessage(audio_chunk=data)
                                    
                            except asyncio.TimeoutError:
                                # Check barge-in on each timeout
                                if barge_in_event.is_set():
                                    continue  # Will be handled at top of loop
                                    
                                # Timeout fired before first audio → send filler
                                if not filler_sent and not first_audio_received:
                                    filler_audio, filler_phrase = self._get_random_filler()
                                    if filler_audio:
                                        yield voice_workflow_pb2.ServerMessage(audio_chunk=filler_audio)
                                        filler_sent = True
                                        METRICS.filler_sent.labels(phrase=filler_phrase).inc()
                                        logger.info(f"Sent filler '{filler_phrase}' (timeout={self.filler_silence_timeout_ms}ms)")
                                # Continue waiting for actual audio (no more timeout)
                                continue
                                
                    finally:
                        # Ensure producer completes
                        if not producer_task.done():
                            producer_task.cancel()
                            try:
                                await producer_task
                            except asyncio.CancelledError:
                                pass
                    
                    # Record if filler was skipped (fast response)
                    if not filler_sent and self.filler_enabled:
                        METRICS.filler_skipped.labels(reason='fast_response').inc()

                    # ADR-003 Decision 2: Per-turn WRITE after LLM response complete
                    # Skip if barge-in handled (already saved partial response above)
                    if not barge_in_handled:
                        # This ensures the turn is persisted before moving to next
                        full_response = full_response_container[0]
                        session_state.add_turn(transcript, full_response.strip())
                        await self.session_store.save(session_id, session_state)
                        logger.debug(f"Session {session_id}: saved turn, now {len(session_state.history)//2} turns")

                    yield voice_workflow_pb2.ServerMessage(
                        event=voice_workflow_pb2.ServerEvent(type=voice_workflow_pb2.LISTENING)
                    )

        except Exception as e:
            logger.error(f"Error in StreamAudio: {e}", exc_info=True)
            request_status = "error"
            yield voice_workflow_pb2.ServerMessage(
                event=voice_workflow_pb2.ServerEvent(
                    type=voice_workflow_pb2.ERROR,
                    message=str(e)
                )
            )
        finally:
            # Decrement active streams and record request status
            METRICS.active_streams.dec()
            METRICS.requests_total.labels(status=request_status).inc()
            
            input_task.cancel()
            
            # Phase 2: Include queue timing in END_OF_TURN event (v1.9.0)
            # Format: "llm_queue_ms=X,tts_queue_ms=Y" for easy parsing
            timing_message = (
                f"llm_queue_ms={queue_timing['llm_queue_ms']:.1f},"
                f"tts_queue_ms={queue_timing['tts_queue_ms']:.1f}"
            )
            logger.debug(f"Queue timing for session {session_id}: {timing_message}")
            
            yield voice_workflow_pb2.ServerMessage(
                event=voice_workflow_pb2.ServerEvent(
                    type=voice_workflow_pb2.END_OF_TURN,
                    message=timing_message
                )
            )

async def serve():
    """
    Start the gRPC server with graceful shutdown support.
    
    Graceful shutdown flow:
    1. SIGTERM/SIGINT received (from Kubernetes or Ctrl+C)
    2. Server stops accepting NEW connections
    3. Waits up to SHUTDOWN_GRACE_PERIOD seconds for existing requests to complete
    4. Forcefully terminates remaining connections
    5. Exit cleanly
    
    Metrics:
    - Prometheus metrics exposed on port 8080 (configurable via METRICS_PORT)
    - Separate from gRPC to ensure zero impact on main flow
    """
    port = os.getenv("GRPC_PORT", "50051")
    max_workers = int(os.getenv("GRPC_MAX_WORKERS", "10"))
    
    # Start Prometheus metrics server (runs in background thread, non-blocking)
    # This is on a SEPARATE port from gRPC to ensure zero latency impact
    try:
        metrics_server.port = METRICS_PORT
        metrics_server.start()
        logger.info(f"Prometheus metrics available at http://localhost:{METRICS_PORT}/metrics")
    except Exception as e:
        logger.warning(f"Failed to start metrics server: {e} - continuing without metrics")
    
    server = grpc.aio.server(
        futures.ThreadPoolExecutor(max_workers=max_workers),
        options=[
            # Maximum time to wait for in-flight RPCs to complete during shutdown
            ('grpc.max_connection_idle_ms', 60000),
        ]
    )
    voice_workflow_pb2_grpc.add_VoiceGatewayServicer_to_server(VoiceGatewayServicer(), server)
    
    server.add_insecure_port('[::]:' + port)
    
    # Graceful shutdown handler
    shutdown_event = asyncio.Event()
    
    async def graceful_shutdown(sig_name: str):
        """Handle shutdown signal gracefully."""
        logger.info(f"Received {sig_name}, initiating graceful shutdown...")
        logger.info(f"Waiting up to {SHUTDOWN_GRACE_PERIOD}s for active requests to complete...")
        
        # Stop accepting new requests, wait for existing ones
        # grace parameter: time to wait for RPCs to complete
        await server.stop(grace=SHUTDOWN_GRACE_PERIOD)
        
        logger.info("Graceful shutdown complete.")
        shutdown_event.set()
    
    # Register signal handlers
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(
            sig,
            lambda s=sig: asyncio.create_task(graceful_shutdown(s.name))
        )
    
    logger.info(f"Starting Voice Gateway on port {port}")
    logger.info(f"Max workers: {max_workers}, Shutdown grace period: {SHUTDOWN_GRACE_PERIOD}s")
    
    await server.start()
    
    # Wait for shutdown signal or server termination
    await shutdown_event.wait()


def main():
    """Entry point with proper signal handling."""
    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        logger.info("Keyboard interrupt received, exiting...")
    except Exception as e:
        logger.error(f"Server crashed: {e}", exc_info=True)
        raise


if __name__ == '__main__':
    main()
