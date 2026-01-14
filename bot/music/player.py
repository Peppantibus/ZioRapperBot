from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from typing import Optional

import discord
import yt_dlp

from ..config import Settings
from ..utils.async_utils import run_blocking
from ..utils.diagnostics import PlaybackMonitor
from .models import Track
from .ytdl import YTDL_AUDIO_FORMAT, YTDL_BASE_OPTS


logger = logging.getLogger(__name__)

FFMPEG_STREAM_OPTIONS = {
    "before_options": (
        "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5 "
        "-reconnect_on_network_error 1 -reconnect_on_http_error 4xx,5xx,403 "
        "-multiple_requests 1 "
        "-analyzeduration 200000 -probesize 1M "
        "-fflags +discardcorrupt+genpts "
        "-loglevel warning"
    ),
    "options": "-vn -sn -dn -bufsize 1M -b:a 128k -ar 48000 -ac 2",
}

FFMPEG_LOCAL_OPTIONS = {
    "before_options": (
        "-analyzeduration 200000 -probesize 1M "
        "-fflags +discardcorrupt+genpts "
        "-loglevel warning"
    ),
    "options": "-vn -sn -dn -bufsize 1M -b:a 128k -ar 48000 -ac 2",
}


class GuildMusicPlayer:
    """Manage per-guild playback and queueing."""

    def __init__(self, bot: discord.Client, settings: Settings) -> None:
        self._bot = bot
        self._settings = settings
        self._queue: asyncio.Queue[Optional[Track]] = asyncio.Queue()
        self._player_task: Optional[asyncio.Task] = None
        self._voice_client: Optional[discord.VoiceClient] = None
        self.current: Optional[Track] = None
        # Prefetch cache: (webpage_url, fresh_stream_url)
        self._prefetched_url: Optional[tuple[str, str]] = None
        self._prefetch_task: Optional[asyncio.Task] = None
        # Diagnostics monitor (lazy initialized)
        self._monitor: Optional[PlaybackMonitor] = None

    async def enqueue(self, track: Track, voice_client: discord.VoiceClient) -> None:
        """Add a track to the queue and start playback if idle."""

        self._voice_client = voice_client
        logger.debug("Enqueue track title=%s queue_size=%s", track.title, self._queue.qsize())
        await self._queue.put(track)
        if not self._player_task or self._player_task.done():
            self._player_task = asyncio.create_task(self._player_loop())

    async def stop(self, disconnect: bool = True) -> None:
        """Stop playback, clear the queue, and optionally disconnect."""

        self._drain_queue()
        if self._voice_client and (self._voice_client.is_playing() or self._voice_client.is_paused()):
            self._voice_client.stop()
        if disconnect and self._voice_client and self._voice_client.is_connected():
            await self._voice_client.disconnect(force=True)
        if self._player_task and not self._player_task.done():
            await self._queue.put(None)

    def skip(self) -> bool:
        """Skip the currently playing track."""

        if not self._voice_client or not self._voice_client.is_playing():
            return False
        self._voice_client.stop()
        return True

    def pause(self) -> bool:
        """Pause the current track if playing."""

        if not self._voice_client or not self._voice_client.is_playing():
            return False
        self._voice_client.pause()
        return True

    def resume(self) -> bool:
        """Resume the current track if paused."""

        if not self._voice_client or not self._voice_client.is_paused():
            return False
        self._voice_client.resume()
        return True

    def is_playing(self) -> bool:
        return bool(self._voice_client and self._voice_client.is_playing())

    def is_paused(self) -> bool:
        return bool(self._voice_client and self._voice_client.is_paused())

    def get_queue(self) -> list[Track]:
        if not self._queue:
            return []
        return list(self._queue._queue)  # type: ignore[attr-defined]

    async def _player_loop(self) -> None:
        try:
            while True:
                try:
                    track = await asyncio.wait_for(
                        self._queue.get(), timeout=self._settings.idle_timeout
                    )
                except asyncio.TimeoutError:
                    await self.stop(disconnect=True)
                    return

                if track is None:
                    return

                await self._play_track(track)
                self._queue.task_done()
        except asyncio.CancelledError:
            logger.info("Player loop cancelled")
        finally:
            self.current = None

    async def _play_track(self, track: Track) -> None:
        self.current = track
        if not self._voice_client:
            return

        done = asyncio.Event()
        start_time = asyncio.get_running_loop().time()
        expected_duration = track.duration
        local_path: Optional[str] = None
        monitor_task: Optional[asyncio.Task] = None

        # Initialize diagnostics monitor if enabled
        if self._settings.enable_diagnostics and not self._monitor:
            self._monitor = PlaybackMonitor(enable_loop_monitor=True)
            await self._monitor.start()

        # Start tracking this track's playback stats
        if self._monitor:
            self._monitor.start_track(track.title)

        def _after(error: Optional[Exception]) -> None:
            if error:
                logger.exception("Playback error", exc_info=error)
            elapsed = self._bot.loop.time() - start_time
            if expected_duration and elapsed + 2 < expected_duration:
                logger.debug(
                    "Playback ended early title=%s elapsed=%.2fs expected=%ss",
                    track.title,
                    elapsed,
                    expected_duration,
                )
            logger.debug(
                "Playback finished title=%s elapsed=%.2fs",
                track.title,
                elapsed,
            )
            self._bot.loop.call_soon_threadsafe(done.set)

        if self._settings.buffered_playback:
            buffered_start = asyncio.get_running_loop().time()
            local_path = await self._download_to_file(track.webpage_url)
            buffered_elapsed = asyncio.get_running_loop().time() - buffered_start
            if local_path:
                logger.debug(
                    "Buffered playback ready file=%s download_time=%.2fs",
                    local_path,
                    buffered_elapsed,
                )
            else:
                logger.debug(
                    "Buffered playback unavailable, falling back to stream download_time=%.2fs",
                    buffered_elapsed,
                )

        # Determine the source URL, potentially refreshing for YouTube
        source_url = track.stream_url
        if not local_path:
            source_url = await self._get_playback_url(track)

        logger.debug(
            "Starting playback title=%s duration=%s",
            track.title,
            track.duration,
        )
        if local_path:
            source_input = local_path
            ffmpeg_opts = FFMPEG_LOCAL_OPTIONS
        else:
            source_input = source_url
            ffmpeg_opts = FFMPEG_STREAM_OPTIONS
        
        source = discord.FFmpegOpusAudio(source_input, **ffmpeg_opts)
        self._voice_client.play(source, after=_after)

        # Start background prefetch of next track
        self._prefetch_task = asyncio.create_task(self._maybe_prefetch_next())

        monitor_task = asyncio.create_task(
            self._monitor_playback(track.title, done, start_time)
        )
        await done.wait()

        # Log playback stats
        if self._monitor:
            self._monitor.end_track()

        if self._prefetch_task:
            self._prefetch_task.cancel()

        if monitor_task:
            monitor_task.cancel()

        if local_path:
            await self._cleanup_buffered_file(local_path)

    def _drain_queue(self) -> None:
        while True:
            try:
                self._queue.get_nowait()
                self._queue.task_done()
            except asyncio.QueueEmpty:
                break

    async def _monitor_playback(
        self, title: str, done: asyncio.Event, start_time: float
    ) -> None:
        """Log brief playback gaps (debug-only)."""

        saw_gap = False
        try:
            while not done.is_set():
                await asyncio.sleep(0.5)
                if not self._voice_client:
                    continue
                if self._voice_client.is_paused():
                    saw_gap = False
                    continue
                if not self._voice_client.is_playing():
                    if not saw_gap:
                        elapsed = self._bot.loop.time() - start_time
                        logger.debug(
                            "Playback gap detected title=%s elapsed=%.2fs",
                            title,
                            elapsed,
                        )
                        saw_gap = True
                    continue
                if saw_gap:
                    elapsed = self._bot.loop.time() - start_time
                    logger.debug(
                        "Playback resumed title=%s elapsed=%.2fs",
                        title,
                        elapsed,
                    )
                    saw_gap = False
        except asyncio.CancelledError:
            return

    async def _download_to_file(self, url: str) -> Optional[str]:
        def _download() -> Optional[str]:
            temp_dir = tempfile.mkdtemp(prefix="ziopper_")
            ydl_opts = {
                **YTDL_BASE_OPTS,
                "skip_download": False,
                "format": YTDL_AUDIO_FORMAT,
                "noplaylist": True,
                "outtmpl": os.path.join(temp_dir, "%(id)s.%(ext)s"),
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                if "entries" in info:
                    entries = info.get("entries") or []
                    if not entries:
                        return None
                    info = entries[0]
                filename = ydl.prepare_filename(info)
            return filename if filename and os.path.exists(filename) else None

        try:
            return await run_blocking(
                _download,
                timeout=self._settings.ytdl_extract_timeout,
                retries=self._settings.ytdl_retries,
            )
        except Exception:
            logger.debug("Buffered playback download failed", exc_info=True)
            return None

    async def _cleanup_buffered_file(self, path: str) -> None:
        """Robustly clean up buffered file with retries."""
        for i in range(3):
            try:
                if os.path.exists(path):
                    os.remove(path)
                break
            except (OSError, PermissionError):
                if i < 2:
                    await asyncio.sleep(1.0)
                else:
                    logger.debug("Failed to remove buffered file %s", path, exc_info=True)

        try:
            os.rmdir(os.path.dirname(path))
        except OSError:
            pass

    async def _get_playback_url(self, track: Track) -> str:
        """Get the best URL for playback, using prefetch or refresh as needed."""
        # Check if we have a prefetched URL for this track
        if self._prefetched_url and self._prefetched_url[0] == track.webpage_url:
            logger.debug("Using prefetched URL for title=%s", track.title)
            url = self._prefetched_url[1]
            self._prefetched_url = None
            return url

        # Refresh the stream URL if enabled and it's a YouTube URL
        if self._settings.refresh_stream_url and "googlevideo.com" in track.stream_url:
            try:
                fresh_url = await self._refresh_stream_url(track.webpage_url)
                if fresh_url:
                    logger.debug("Refreshed stream URL for title=%s", track.title)
                    return fresh_url
            except Exception:
                logger.debug("Stream URL refresh failed, using cached URL", exc_info=True)

        return track.stream_url

    async def _refresh_stream_url(self, webpage_url: str) -> Optional[str]:
        """Re-extract a fresh stream URL from a webpage URL.

        YouTube stream URLs have signed tokens that expire after a few hours.
        This method fetches a fresh URL right before playback to avoid
        403 errors mid-stream.
        """
        def _extract() -> Optional[str]:
            ydl_opts = {
                **YTDL_BASE_OPTS,
                "skip_download": True,
                "format": YTDL_AUDIO_FORMAT,
                "noplaylist": True,
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(webpage_url, download=False)
                if "entries" in info:
                    entries = info.get("entries") or []
                    if not entries:
                        return None
                    info = entries[0]
                return info.get("url")

        return await run_blocking(
            _extract,
            timeout=5.0,
            retries=1,
        )

    async def _maybe_prefetch_next(self) -> None:
        """Prefetch the stream URL for the next track in queue.

        This runs in the background while the current track is playing,
        so the next track can start immediately without waiting for
        URL extraction.
        """
        try:
            # Wait a bit before prefetching to not compete with current playback
            await asyncio.sleep(5.0)

            queue_items = self.get_queue()
            if not queue_items:
                return

            next_track = queue_items[0]

            # Skip if already prefetched
            if self._prefetched_url and self._prefetched_url[0] == next_track.webpage_url:
                return

            # Only prefetch if refresh is enabled
            if not self._settings.refresh_stream_url:
                return

            try:
                fresh_url = await self._refresh_stream_url(next_track.webpage_url)
                if fresh_url:
                    self._prefetched_url = (next_track.webpage_url, fresh_url)
                    logger.debug("Prefetched next track: %s", next_track.title)
            except Exception:
                logger.debug("Prefetch failed for %s", next_track.title, exc_info=True)

        except asyncio.CancelledError:
            return

