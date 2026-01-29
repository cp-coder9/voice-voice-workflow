"""
Results Collector - Aggregates metrics from load test workers.

Provides real-time statistics, percentile calculations, and report generation.

v1.8.0: Event-based timing model
- Added RequestTimestamps for absolute timestamp tracking
- Latencies computed from correct anchor points (always positive)
- Enhanced report structure with timing breakdown
"""

import time
import json
import statistics
import logging
from dataclasses import dataclass, field, asdict
from typing import List, Dict, Optional, Any
from collections import defaultdict
from datetime import datetime
import threading

logger = logging.getLogger(__name__)


@dataclass
class RequestTimestamps:
    """
    Absolute timestamps for all pipeline events (v1.8.0).
    
    Using absolute timestamps ensures latency calculations are always positive.
    Each field represents when that event was observed by the client.
    
    Timing flow:
        request_start
        └─► first_audio_sent ─► last_audio_sent (user audio streaming)
            └─► first_transcript_chunk (ASR interim)
                └─► final_transcript_event (TRANSCRIPT_FINAL from server)
                    └─► processing_event (PROCESSING from server)
                        └─► first_llm_token ─► last_llm_token (LLM streaming)
                            └─► speaking_event (SPEAKING from server)
                                └─► first_audio_received ─► last_audio_received (TTS)
                                    └─► request_end
    """
    
    # Request lifecycle
    request_start: float = 0.0
    request_end: float = 0.0
    
    # Audio sending (client-side, simulating user speech)
    first_audio_sent: float = 0.0      # First audio chunk sent to server
    last_audio_sent: float = 0.0       # Last audio chunk sent (end of "user speech")
    
    # ASR events (from server responses)
    first_transcript_chunk: float = 0.0   # First interim transcript received
    final_transcript_event: float = 0.0   # TRANSCRIPT_FINAL event (definitive ASR done)
    
    # LLM events
    processing_event: float = 0.0      # PROCESSING event from server (LLM started)
    first_llm_token: float = 0.0       # First LLM response token received
    last_llm_token: float = 0.0        # Last LLM response token received
    
    # TTS events
    speaking_event: float = 0.0        # SPEAKING event from server (TTS started)
    first_audio_received: float = 0.0  # First TTS audio chunk received
    last_audio_received: float = 0.0   # Last TTS audio chunk received
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization (only non-zero values)."""
        return {k: v for k, v in asdict(self).items() if v != 0.0}
    
    def compute_latencies(self) -> Dict[str, Optional[float]]:
        """
        Compute all latencies from absolute timestamps.
        
        All values are guaranteed to be positive or None.
        Uses correct anchor points per industry standards.
        """
        def safe_delta(end: float, start: float) -> Optional[float]:
            """Compute delta only if both timestamps are set."""
            if end > 0 and start > 0:
                delta = end - start
                return delta if delta >= 0 else None  # Extra safety
            return None
        
        return {
            # ASR metrics
            "asr_streaming_duration": safe_delta(self.last_audio_sent, self.first_audio_sent),
            "asr_total": safe_delta(self.final_transcript_event, self.first_audio_sent),
            "asr_processing": safe_delta(self.final_transcript_event, self.last_audio_sent),
            
            # LLM metrics
            "llm_ttft": safe_delta(self.first_llm_token, self.processing_event),
            "llm_generation": safe_delta(self.last_llm_token, self.first_llm_token),
            "llm_total": safe_delta(self.last_llm_token, self.processing_event),
            
            # TTS metrics
            "tts_ttfb": safe_delta(self.first_audio_received, self.first_llm_token),
            "tts_total": safe_delta(self.last_audio_received, self.first_audio_received),
            
            # E2E metrics (industry standard definitions)
            "e2e_audio_to_audio": safe_delta(self.first_audio_received, self.last_audio_sent),
            "e2e_transcript_to_audio": safe_delta(self.first_audio_received, self.final_transcript_event),
            
            # Total request duration
            "total_duration": safe_delta(self.request_end, self.request_start),
        }


@dataclass
class RequestResult:
    """
    Result of a single voice request.
    
    v1.8.0: Added timestamps field for event-based timing model.
    Legacy latency fields are kept for backward compatibility.
    """
    
    # Identification
    worker_id: int
    request_id: int
    audio_file: str
    
    # Timing (all in seconds)
    start_time: float
    end_time: float
    
    # v1.8.0: Absolute timestamps for all events
    timestamps: Optional[RequestTimestamps] = None
    
    # Component latencies (seconds, None if not captured)
    # These are computed from timestamps for backward compatibility
    asr_latency: Optional[float] = None
    llm_ttft: Optional[float] = None
    llm_total: Optional[float] = None
    tts_latency: Optional[float] = None
    e2e_latency: Optional[float] = None
    
    # Results
    status: str = "success"  # success, error, timeout
    error_message: Optional[str] = None
    transcript: Optional[str] = None
    response_text: Optional[str] = None
    
    @property
    def total_duration(self) -> float:
        """Total request duration in seconds."""
        return self.end_time - self.start_time
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        data = asdict(self)
        # Convert timestamps to dict if present
        if self.timestamps:
            data['timestamps'] = self.timestamps.to_dict()
        return data


@dataclass
class AggregateStats:
    """Aggregated statistics for a metric."""
    count: int = 0
    min: float = 0.0
    max: float = 0.0
    mean: float = 0.0
    median: float = 0.0
    p90: float = 0.0
    p95: float = 0.0
    p99: float = 0.0
    stddev: float = 0.0
    
    @classmethod
    def from_values(cls, values: List[float]) -> "AggregateStats":
        """Calculate statistics from a list of values."""
        if not values:
            return cls()
        
        sorted_values = sorted(values)
        n = len(values)
        
        return cls(
            count=n,
            min=sorted_values[0],
            max=sorted_values[-1],
            mean=statistics.mean(values),
            median=statistics.median(values),
            p90=sorted_values[int(n * 0.90)] if n > 1 else sorted_values[0],
            p95=sorted_values[int(n * 0.95)] if n > 1 else sorted_values[0],
            p99=sorted_values[int(n * 0.99)] if n > 1 else sorted_values[0],
            stddev=statistics.stdev(values) if n > 1 else 0.0,
        )


class ResultsCollector:
    """
    Thread-safe collector for load test results.
    
    Usage:
        collector = ResultsCollector()
        
        # Workers submit results
        collector.add_result(result)
        
        # Get live stats
        stats = collector.get_live_stats()
        
        # Generate final report
        report = collector.generate_report()
    """
    
    def __init__(self):
        self._results: List[RequestResult] = []
        self._lock = threading.Lock()
        self._start_time: Optional[float] = None
        self._end_time: Optional[float] = None
        
        # Live counters (for real-time stats without locking full list)
        self._success_count = 0
        self._error_count = 0
        self._timeout_count = 0
    
    def start(self):
        """Mark the start of the load test."""
        self._start_time = time.time()
    
    def stop(self):
        """Mark the end of the load test."""
        self._end_time = time.time()
    
    def add_result(self, result: RequestResult):
        """Add a request result (thread-safe)."""
        with self._lock:
            self._results.append(result)
            
            if result.status == "success":
                self._success_count += 1
            elif result.status == "error":
                self._error_count += 1
            elif result.status == "timeout":
                self._timeout_count += 1
    
    def get_live_stats(self) -> Dict[str, Any]:
        """
        Get current statistics for live display.
        Returns lightweight stats without full aggregation.
        """
        with self._lock:
            total = len(self._results)
            if total == 0:
                return {
                    "total_requests": 0,
                    "success_rate": 0.0,
                    "avg_latency": 0.0,
                }
            
            # Get last N results for recent latency
            recent = self._results[-min(100, total):]
            recent_latencies = [
                r.e2e_latency for r in recent 
                if r.e2e_latency is not None and r.status == "success"
            ]
            
            elapsed = time.time() - (self._start_time or time.time())
            
            return {
                "total_requests": total,
                "success_count": self._success_count,
                "error_count": self._error_count,
                "timeout_count": self._timeout_count,
                "success_rate": self._success_count / total if total > 0 else 0.0,
                "elapsed_seconds": elapsed,
                "requests_per_second": total / elapsed if elapsed > 0 else 0.0,
                "avg_e2e_latency": (
                    statistics.mean(recent_latencies) 
                    if recent_latencies else 0.0
                ),
            }
    
    def generate_report(self, config: Optional[Dict] = None) -> Dict[str, Any]:
        """
        Generate comprehensive load test report.
        
        v1.8.0: Enhanced with timing model metadata and data quality validation.
        
        Args:
            config: Optional test configuration to include in report.
        
        Returns:
            Complete report as dictionary.
        """
        with self._lock:
            results = self._results.copy()
        
        if not results:
            return {
                "status": "no_data",
                "message": "No results collected",
            }
        
        # Separate by status
        success_results = [r for r in results if r.status == "success"]
        error_results = [r for r in results if r.status == "error"]
        timeout_results = [r for r in results if r.status == "timeout"]
        
        # Calculate duration
        total_duration = (self._end_time or time.time()) - (self._start_time or 0)
        
        # v1.8.0: Data quality validation - check for negative latencies
        negative_latency_count = 0
        negative_latency_types = defaultdict(int)
        for r in success_results:
            for name, val in [
                ('asr', r.asr_latency),
                ('llm_ttft', r.llm_ttft),
                ('llm_total', r.llm_total),
                ('tts', r.tts_latency),
                ('e2e', r.e2e_latency),
            ]:
                if val is not None and val < 0:
                    negative_latency_count += 1
                    negative_latency_types[name] += 1
        
        report = {
            # v1.8.0: Timing model metadata
            "timing_model": {
                "version": "v1.8.0",
                "type": "event_based",
                "description": "Uses absolute timestamps with server TRANSCRIPT_FINAL event",
                "anchor_points": {
                    "e2e": "last_audio_sent → first_audio_received",
                    "asr": "first_audio_sent → final_transcript_event",
                    "llm_ttft": "processing_event → first_llm_token",
                    "tts": "first_llm_token → first_audio_received",
                },
            },
            "summary": {
                "timestamp": datetime.now().isoformat(),
                "total_duration_seconds": total_duration,
                "total_requests": len(results),
                "successful_requests": len(success_results),
                "failed_requests": len(error_results),
                "timeout_requests": len(timeout_results),
                "success_rate": len(success_results) / len(results) if results else 0,
                "requests_per_second": len(results) / total_duration if total_duration > 0 else 0,
            },
            # v1.8.0: Data quality section
            "data_quality": {
                "negative_latencies_total": negative_latency_count,
                "negative_latencies_by_type": dict(negative_latency_types),
                "data_valid": negative_latency_count == 0,
            },
            "latency": {},
            "errors": [],
        }
        
        # Helper to filter positive values only (extra safety)
        def positive_values(values: List[Optional[float]]) -> List[float]:
            return [v for v in values if v is not None and v >= 0]
        
        # Latency statistics (only from successful requests, only positive values)
        if success_results:
            # E2E Latency (industry standard: end of user audio to first agent audio)
            e2e_values = positive_values([r.e2e_latency for r in success_results])
            if e2e_values:
                report["latency"]["e2e"] = asdict(AggregateStats.from_values(e2e_values))
                report["latency"]["e2e"]["description"] = "End of user audio → first TTS audio"
            
            # ASR Latency
            asr_values = positive_values([r.asr_latency for r in success_results])
            if asr_values:
                report["latency"]["asr"] = asdict(AggregateStats.from_values(asr_values))
                report["latency"]["asr"]["description"] = "First audio sent → final transcript"
            
            # LLM TTFT
            llm_ttft_values = positive_values([r.llm_ttft for r in success_results])
            if llm_ttft_values:
                report["latency"]["llm_ttft"] = asdict(AggregateStats.from_values(llm_ttft_values))
                report["latency"]["llm_ttft"]["description"] = "PROCESSING event → first LLM token"
            
            # LLM Total (generation time)
            llm_total_values = positive_values([r.llm_total for r in success_results])
            if llm_total_values:
                report["latency"]["llm_total"] = asdict(AggregateStats.from_values(llm_total_values))
                report["latency"]["llm_total"]["description"] = "First LLM token → last LLM token"
            
            # TTS Latency (TTFB)
            tts_values = positive_values([r.tts_latency for r in success_results])
            if tts_values:
                report["latency"]["tts"] = asdict(AggregateStats.from_values(tts_values))
                report["latency"]["tts"]["description"] = "First LLM token → first TTS audio"
            
            # Total Duration
            duration_values = positive_values([r.total_duration for r in success_results])
            if duration_values:
                report["latency"]["total_duration"] = asdict(AggregateStats.from_values(duration_values))
        
        # Error summary
        if error_results:
            error_messages = defaultdict(int)
            for r in error_results:
                msg = r.error_message or "Unknown error"
                error_messages[msg] += 1
            
            report["errors"] = [
                {"message": msg, "count": count}
                for msg, count in sorted(error_messages.items(), key=lambda x: -x[1])
            ]
        
        # Include config if provided
        if config:
            report["config"] = config
        
        return report
    
    def save_report(self, filepath: str, config: Optional[Dict] = None):
        """Save report to JSON file."""
        report = self.generate_report(config)
        
        with open(filepath, 'w') as f:
            json.dump(report, f, indent=2)
        
        logger.info(f"Report saved to {filepath}")
    
    def save_raw_results(self, filepath: str):
        """Save raw results to JSON for detailed analysis."""
        with self._lock:
            data = [r.to_dict() for r in self._results]
        
        with open(filepath, 'w') as f:
            json.dump(data, f, indent=2)
        
        logger.info(f"Raw results saved to {filepath}")
    
    def print_summary(self):
        """Print a human-readable summary to console."""
        report = self.generate_report()
        
        print("\n" + "=" * 60)
        print("LOAD TEST RESULTS (v1.8.0 Timing Model)")
        print("=" * 60)
        
        # Data quality check
        data_quality = report.get("data_quality", {})
        if data_quality.get("data_valid"):
            print("\n✅ Data Quality: VALID (no negative latencies)")
        else:
            neg_count = data_quality.get("negative_latencies_total", 0)
            neg_types = data_quality.get("negative_latencies_by_type", {})
            print(f"\n⚠️  Data Quality: {neg_count} negative latencies detected")
            for lat_type, count in neg_types.items():
                print(f"    - {lat_type}: {count}")
        
        summary = report.get("summary", {})
        print(f"\n📊 Summary:")
        print(f"  Duration:        {summary.get('total_duration_seconds', 0):.2f}s")
        print(f"  Total Requests:  {summary.get('total_requests', 0)}")
        print(f"  Successful:      {summary.get('successful_requests', 0)}")
        print(f"  Failed:          {summary.get('failed_requests', 0)}")
        print(f"  Success Rate:    {summary.get('success_rate', 0) * 100:.1f}%")
        print(f"  Throughput:      {summary.get('requests_per_second', 0):.2f} req/s")
        
        latency = report.get("latency", {})
        
        # E2E Latency (most important)
        if "e2e" in latency:
            e2e = latency["e2e"]
            print(f"\n⏱️  E2E Latency (end of user audio → first agent audio):")
            print(f"  P50:  {e2e.get('median', 0) * 1000:.0f}ms")
            print(f"  P95:  {e2e.get('p95', 0) * 1000:.0f}ms")
            print(f"  P99:  {e2e.get('p99', 0) * 1000:.0f}ms")
            print(f"  Max:  {e2e.get('max', 0) * 1000:.0f}ms")
        
        # Component breakdown
        print(f"\n📈 Component Breakdown (P50 / P95 / P99):")
        
        if "asr" in latency:
            asr = latency["asr"]
            print(f"  ASR:      {asr.get('median', 0) * 1000:6.0f}ms / {asr.get('p95', 0) * 1000:6.0f}ms / {asr.get('p99', 0) * 1000:6.0f}ms")
        
        if "llm_ttft" in latency:
            ttft = latency["llm_ttft"]
            print(f"  LLM TTFT: {ttft.get('median', 0) * 1000:6.0f}ms / {ttft.get('p95', 0) * 1000:6.0f}ms / {ttft.get('p99', 0) * 1000:6.0f}ms")
        
        if "llm_total" in latency:
            llm = latency["llm_total"]
            print(f"  LLM Gen:  {llm.get('median', 0) * 1000:6.0f}ms / {llm.get('p95', 0) * 1000:6.0f}ms / {llm.get('p99', 0) * 1000:6.0f}ms")
        
        if "tts" in latency:
            tts = latency["tts"]
            print(f"  TTS TTFB: {tts.get('median', 0) * 1000:6.0f}ms / {tts.get('p95', 0) * 1000:6.0f}ms / {tts.get('p99', 0) * 1000:6.0f}ms")
        
        if report.get("errors"):
            print(f"\n❌ Top Errors:")
            for err in report["errors"][:5]:
                print(f"  [{err['count']}x] {err['message'][:60]}")
        
        print("\n" + "=" * 60)

