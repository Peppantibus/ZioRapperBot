from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

logger = logging.getLogger(__name__)


@dataclass
class AudioStreamStats:
    """Collect metrics for audio streaming diagnostics."""

    track_title: str = ""
    start_time: float = 0.0
    packets_sent: int = 0
    gaps_detected: int = 0
    max_gap_ms: float = 0.0
    last_packet_time: float = 0.0
    _gap_threshold_ms: float = 25.0  # Expected 20ms, 25% tolerance

    def record_packet(self) -> None:
        """Record an audio packet send event."""
        now = time.perf_counter()
        if self.last_packet_time > 0:
            gap = (now - self.last_packet_time) * 1000  # ms
            if gap > self._gap_threshold_ms:
                self.gaps_detected += 1
                self.max_gap_ms = max(self.max_gap_ms, gap)
                if gap > 100:  # Log significant gaps (>100ms)
                    logger.warning(
                        "Audio gap detected: %.1fms (track=%s, packets=%d)",
                        gap,
                        self.track_title,
                        self.packets_sent,
                    )
        self.last_packet_time = now
        self.packets_sent += 1

    def reset(self, title: str = "") -> None:
        """Reset stats for a new track."""
        self.track_title = title
        self.start_time = time.perf_counter()
        self.packets_sent = 0
        self.gaps_detected = 0
        self.max_gap_ms = 0.0
        self.last_packet_time = 0.0

    def summary(self) -> str:
        """Return a human-readable summary of the stats."""
        elapsed = time.perf_counter() - self.start_time if self.start_time else 0
        return (
            f"Track: {self.track_title} | "
            f"Duration: {elapsed:.1f}s | "
            f"Packets: {self.packets_sent} | "
            f"Gaps: {self.gaps_detected} | "
            f"Max gap: {self.max_gap_ms:.1f}ms"
        )


class EventLoopMonitor:
    """Monitor event loop for blocking operations.

    This monitors the asyncio event loop and logs warnings when the loop
    is blocked for longer than the configured threshold. Useful for
    detecting synchronous code that starves the audio send loop.
    """

    def __init__(self, threshold_ms: float = 50.0) -> None:
        self._threshold = threshold_ms / 1000
        self._task: Optional[asyncio.Task] = None
        self._running = False

    async def start(self) -> None:
        """Start the monitoring task."""
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._monitor_loop())
        logger.debug("Event loop monitor started (threshold=%.1fms)", self._threshold * 1000)

    async def stop(self) -> None:
        """Stop the monitoring task."""
        self._running = False
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None
        logger.debug("Event loop monitor stopped")

    async def _monitor_loop(self) -> None:
        """Continuously check for event loop blocking."""
        interval = 0.02  # 20ms - matches audio frame timing
        consecutive_blocks = 0

        while self._running:
            start = time.perf_counter()
            try:
                await asyncio.sleep(interval)
            except asyncio.CancelledError:
                break

            elapsed = time.perf_counter() - start
            delay = elapsed - interval

            if delay > self._threshold:
                consecutive_blocks += 1
                logger.warning(
                    "Event loop blocked for %.1fms (threshold: %.1fms, consecutive: %d)",
                    delay * 1000,
                    self._threshold * 1000,
                    consecutive_blocks,
                )
            else:
                consecutive_blocks = 0


class PlaybackMonitor:
    """High-level playback health monitor.

    Combines event loop monitoring with playback state tracking to provide
    comprehensive diagnostics for audio streaming issues.
    """

    def __init__(self, enable_loop_monitor: bool = True, loop_threshold_ms: float = 50.0) -> None:
        self._enable_loop_monitor = enable_loop_monitor
        self._loop_monitor = EventLoopMonitor(threshold_ms=loop_threshold_ms)
        self._current_stats: Optional[AudioStreamStats] = None

    async def start(self) -> None:
        """Start all monitoring tasks."""
        if self._enable_loop_monitor:
            await self._loop_monitor.start()

    async def stop(self) -> None:
        """Stop all monitoring tasks."""
        await self._loop_monitor.stop()

    def start_track(self, title: str) -> AudioStreamStats:
        """Start tracking a new track and return its stats object."""
        stats = AudioStreamStats()
        stats.reset(title)
        self._current_stats = stats
        logger.debug("Playback monitor started for: %s", title)
        return stats

    def end_track(self) -> Optional[str]:
        """End tracking the current track and return summary."""
        if self._current_stats:
            summary = self._current_stats.summary()
            logger.info("Playback stats: %s", summary)
            self._current_stats = None
            return summary
        return None

    @property
    def current_stats(self) -> Optional[AudioStreamStats]:
        """Get the current track's stats."""
        return self._current_stats
