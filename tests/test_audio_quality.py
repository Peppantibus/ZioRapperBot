"""Audio streaming quality test.

This test monitors the audio pipeline to detect gaps and latency issues.
Run with: python -m tests.test_audio_quality
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

# Configure logging
logging.basicConfig(
    level=logging.DEBUG,
    format="[%(asctime)s] %(levelname)s %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@dataclass
class StreamingMetrics:
    """Collect streaming quality metrics."""
    
    start_time: float = 0.0
    total_gaps: int = 0
    gap_durations: list[float] = field(default_factory=list)
    max_gap_ms: float = 0.0
    event_loop_blocks: list[float] = field(default_factory=list)
    max_block_ms: float = 0.0
    
    def record_gap(self, duration_ms: float) -> None:
        self.total_gaps += 1
        self.gap_durations.append(duration_ms)
        self.max_gap_ms = max(self.max_gap_ms, duration_ms)
        logger.warning("Gap detected: %.1fms (total gaps: %d)", duration_ms, self.total_gaps)
    
    def record_block(self, duration_ms: float) -> None:
        self.event_loop_blocks.append(duration_ms)
        self.max_block_ms = max(self.max_block_ms, duration_ms)
        logger.warning("Event loop blocked: %.1fms", duration_ms)
    
    def summary(self) -> str:
        elapsed = time.perf_counter() - self.start_time
        avg_gap = sum(self.gap_durations) / len(self.gap_durations) if self.gap_durations else 0
        avg_block = sum(self.event_loop_blocks) / len(self.event_loop_blocks) if self.event_loop_blocks else 0
        
        lines = [
            f"\n{'=' * 60}",
            f"AUDIO STREAMING QUALITY REPORT",
            f"{'=' * 60}",
            f"Test duration: {elapsed:.1f}s",
            f"",
            f"AUDIO GAPS:",
            f"  Total gaps detected: {self.total_gaps}",
            f"  Max gap duration: {self.max_gap_ms:.1f}ms",
            f"  Average gap duration: {avg_gap:.1f}ms",
            f"  Gap durations: {[f'{d:.0f}ms' for d in self.gap_durations[:10]]}{'...' if len(self.gap_durations) > 10 else ''}",
            f"",
            f"EVENT LOOP HEALTH:",
            f"  Total blocks detected: {len(self.event_loop_blocks)}",
            f"  Max block duration: {self.max_block_ms:.1f}ms",
            f"  Average block duration: {avg_block:.1f}ms",
            f"",
            f"VERDICT: {'❌ POOR - Significant stuttering detected' if self.total_gaps > 2 or self.max_gap_ms > 200 else '⚠️ ACCEPTABLE - Minor issues' if self.total_gaps > 0 else '✅ EXCELLENT - No issues detected'}",
            f"{'=' * 60}",
        ]
        return "\n".join(lines)


class EventLoopHealthChecker:
    """Monitor event loop for blocking operations."""
    
    def __init__(self, metrics: StreamingMetrics, threshold_ms: float = 30.0):
        self._metrics = metrics
        self._threshold_ms = threshold_ms
        self._running = False
        self._task: Optional[asyncio.Task] = None
    
    async def start(self) -> None:
        self._running = True
        self._task = asyncio.create_task(self._monitor())
        logger.info("Event loop health checker started (threshold: %.1fms)", self._threshold_ms)
    
    async def stop(self) -> None:
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
    
    async def _monitor(self) -> None:
        interval = 0.02  # 20ms - matches audio frame timing
        
        while self._running:
            start = time.perf_counter()
            try:
                await asyncio.sleep(interval)
            except asyncio.CancelledError:
                break
            
            elapsed = time.perf_counter() - start
            delay_ms = (elapsed - interval) * 1000
            
            if delay_ms > self._threshold_ms:
                self._metrics.record_block(delay_ms)


async def simulate_audio_workload(duration_seconds: float = 30.0) -> StreamingMetrics:
    """Simulate audio streaming workload and measure quality.
    
    This simulates what discord.py does when streaming audio:
    - Send a packet every 20ms
    - Detect when packets are delayed
    """
    metrics = StreamingMetrics()
    metrics.start_time = time.perf_counter()
    
    # Start event loop monitor
    health_checker = EventLoopHealthChecker(metrics, threshold_ms=30.0)
    await health_checker.start()
    
    logger.info("Starting audio workload simulation for %.1fs", duration_seconds)
    
    packet_interval = 0.02  # 20ms
    last_packet_time = time.perf_counter()
    packets_sent = 0
    
    end_time = time.perf_counter() + duration_seconds
    
    while time.perf_counter() < end_time:
        # Simulate sending an audio packet
        await asyncio.sleep(packet_interval)
        
        now = time.perf_counter()
        actual_interval_ms = (now - last_packet_time) * 1000
        
        # Detect gaps (expected ~20ms, allow up to 30ms)
        if actual_interval_ms > 50:  # More than 50ms indicates a problem
            metrics.record_gap(actual_interval_ms)
        
        last_packet_time = now
        packets_sent += 1
    
    await health_checker.stop()
    
    logger.info("Simulation complete. Sent %d packets.", packets_sent)
    return metrics


async def test_with_yt_dlp_load() -> StreamingMetrics:
    """Test audio quality while yt-dlp operations run in parallel.
    
    This simulates the realistic scenario where yt-dlp extracts
    track info while audio is playing.
    """
    import concurrent.futures
    import yt_dlp
    
    metrics = StreamingMetrics()
    metrics.start_time = time.perf_counter()
    
    # Start event loop monitor
    health_checker = EventLoopHealthChecker(metrics, threshold_ms=30.0)
    await health_checker.start()
    
    logger.info("Starting test with yt-dlp load simulation")
    
    # Create a dedicated executor (as we do in the bot)
    ytdl_executor = concurrent.futures.ThreadPoolExecutor(max_workers=3)
    loop = asyncio.get_running_loop()
    
    async def yt_dlp_search():
        """Simulate yt-dlp search operations."""
        def _search():
            ydl_opts = {
                "quiet": True,
                "skip_download": True,
                "extract_flat": True,
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                return ydl.extract_info("ytsearch5:test song", download=False)
        
        while True:
            try:
                await asyncio.sleep(2.0)  # Every 2 seconds
                future = loop.run_in_executor(ytdl_executor, _search)
                await asyncio.wait_for(future, timeout=10.0)
                logger.debug("yt-dlp search completed")
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.debug("yt-dlp search failed: %s", e)
    
    # Start yt-dlp load in background
    ytdl_task = asyncio.create_task(yt_dlp_search())
    
    # Run audio simulation
    packet_interval = 0.02
    last_packet_time = time.perf_counter()
    packets_sent = 0
    
    end_time = time.perf_counter() + 30.0  # 30 seconds
    
    while time.perf_counter() < end_time:
        await asyncio.sleep(packet_interval)
        
        now = time.perf_counter()
        actual_interval_ms = (now - last_packet_time) * 1000
        
        if actual_interval_ms > 50:
            metrics.record_gap(actual_interval_ms)
        
        last_packet_time = now
        packets_sent += 1
    
    # Cleanup
    ytdl_task.cancel()
    try:
        await ytdl_task
    except asyncio.CancelledError:
        pass
    
    await health_checker.stop()
    ytdl_executor.shutdown(wait=False)
    
    logger.info("Test complete. Sent %d packets.", packets_sent)
    return metrics


async def main():
    """Run all audio quality tests."""
    print("\n" + "=" * 60)
    print("AUDIO STREAMING QUALITY TEST")
    print("=" * 60 + "\n")
    
    # Test 1: Basic event loop health
    print("Test 1: Basic Event Loop Health (30s)")
    print("-" * 40)
    metrics1 = await simulate_audio_workload(30.0)
    print(metrics1.summary())
    
    # Test 2: With yt-dlp load (if yt-dlp is available)
    try:
        import yt_dlp
        print("\nTest 2: With yt-dlp Load (30s)")
        print("-" * 40)
        metrics2 = await test_with_yt_dlp_load()
        print(metrics2.summary())
    except ImportError:
        print("\nTest 2: Skipped (yt-dlp not available)")
    
    print("\n" + "=" * 60)
    print("TESTS COMPLETE")
    print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())
