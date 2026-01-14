from __future__ import annotations

import logging
from typing import List

import yt_dlp

from ..config import Settings
from ..errors import UserVisibleError
from ..utils.async_utils import run_blocking
from .models import Playlist, PlaylistEntry, SearchResult, Track


logger = logging.getLogger(__name__)

# Base yt-dlp options to avoid YouTube SABR streaming issues.
# Uses android client which provides direct URLs without SABR.
# See: https://github.com/yt-dlp/yt-dlp/issues/12482
YTDL_BASE_OPTS: dict = {
    "quiet": True,
    "no_warnings": True,
    "extractor_args": {
        "youtube": {
            # Use android client to avoid SABR streaming
            "player_client": ["android"],
        }
    },
}

# Format selector that prefers stable audio formats
YTDL_AUDIO_FORMAT = "bestaudio[ext=m4a]/bestaudio[ext=webm]/bestaudio/best"


class YtdlClient:
    """Thin async wrapper around yt-dlp for search and extraction."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._track_cache: dict[str, Track] = {}

    async def search(self, query: str, limit: int = 25) -> List[SearchResult]:
        """Return up to `limit` YouTube suggestions for autocomplete."""

        def _search() -> List[SearchResult]:
            ydl_opts = {
                "quiet": True,
                "skip_download": True,
                "extract_flat": True,
                "default_search": "ytsearch",
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
            entries = info.get("entries") or []
            results: List[SearchResult] = []
            for entry in entries:
                title = entry.get("title")
                url = entry.get("webpage_url") or entry.get("url")
                if not title or not url:
                    continue
                results.append(SearchResult(title=title, url=url))
            return results

        return await run_blocking(
            _search,
            timeout=self._settings.ytdl_search_timeout,
            retries=self._settings.ytdl_retries,
        )

    async def search_tracks(self, query: str, limit: int = 5) -> List[Track]:
        """Return a list of playable tracks for matching."""

        def _search() -> List[Track]:
            ydl_opts = {
                **YTDL_BASE_OPTS,
                "skip_download": True,
                "format": YTDL_AUDIO_FORMAT,
                "default_search": "ytsearch",
                "noplaylist": True,
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(f"ytsearch{limit}:{query}", download=False)
            entries = info.get("entries") or []
            results: List[Track] = []
            for entry in entries:
                title = entry.get("title")
                webpage_url = entry.get("webpage_url") or entry.get("original_url")
                stream_url = entry.get("url")
                duration = entry.get("duration")
                author = entry.get("uploader") or entry.get("channel")
                thumbnail = entry.get("thumbnail")
                if not title or not webpage_url or not stream_url:
                    continue
                results.append(
                    Track(
                        title=title,
                        webpage_url=webpage_url,
                        stream_url=stream_url,
                        duration=duration,
                        author=author,
                        thumbnail=thumbnail,
                        requester="",
                    )
                )
            return results

        return await run_blocking(
            _search,
            timeout=self._settings.ytdl_search_timeout,
            retries=self._settings.ytdl_retries,
        )

    async def resolve_track(self, query: str, requester: str) -> Track:
        """Resolve a query or URL into a playable audio stream."""

        cache_key = query if query.startswith("http") else None
        if cache_key and cache_key in self._track_cache:
            cached = self._track_cache[cache_key]
            return Track(
                title=cached.title,
                webpage_url=cached.webpage_url,
                stream_url=cached.stream_url,
                duration=cached.duration,
                author=cached.author,
                thumbnail=cached.thumbnail,
                requester=requester,
            )

        def _extract() -> Track:
            ydl_opts = {
                **YTDL_BASE_OPTS,
                "skip_download": True,
                "format": YTDL_AUDIO_FORMAT,
                "noplaylist": True,
                "default_search": "ytsearch",
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(query, download=False)

            if "entries" in info:
                entries = info.get("entries") or []
                if not entries:
                    raise UserVisibleError("No results found for that query.")
                info = entries[0]

            title = info.get("title")
            webpage_url = info.get("webpage_url") or info.get("original_url")
            stream_url = info.get("url")
            duration = info.get("duration")
            author = info.get("uploader") or info.get("channel")
            thumbnail = info.get("thumbnail")

            if not title or not webpage_url or not stream_url:
                raise UserVisibleError("Could not resolve a playable track.")

            return Track(
                title=title,
                webpage_url=webpage_url,
                stream_url=stream_url,
                duration=duration,
                author=author,
                thumbnail=thumbnail,
                requester=requester,
            )

        try:
            track = await run_blocking(
                _extract,
                timeout=self._settings.ytdl_extract_timeout,
                retries=self._settings.ytdl_retries,
            )
            if cache_key:
                self._track_cache[cache_key] = Track(
                    title=track.title,
                    webpage_url=track.webpage_url,
                    stream_url=track.stream_url,
                    duration=track.duration,
                    author=track.author,
                    thumbnail=track.thumbnail,
                    requester="",
                )
            return track
        except UserVisibleError:
            raise
        except Exception as exc:  # pragma: no cover - defensive logging
            logger.exception("yt-dlp extraction failed")
            raise UserVisibleError("Failed to fetch track information.") from exc

    async def resolve_playlist(self, query: str) -> Playlist | None:
        """Resolve a playlist or mix into flat entries, if available."""

        def _extract_flat() -> Playlist | None:
            ydl_opts = {
                **YTDL_BASE_OPTS,
                "skip_download": True,
                "extract_flat": True,
                "default_search": "ytsearch",
                "noplaylist": False,
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(query, download=False)

            entries = info.get("entries")
            if not entries:
                return None

            title = info.get("title") or "Playlist"
            webpage_url = info.get("webpage_url") or query
            flat_entries: list[PlaylistEntry] = []
            for entry in entries:
                if not entry:
                    continue
                title_entry = entry.get("title") or "Unknown title"
                url = entry.get("webpage_url") or entry.get("url")
                if not url:
                    continue
                if not url.startswith("http"):
                    url = f"https://www.youtube.com/watch?v={url}"
                flat_entries.append(PlaylistEntry(title=title_entry, url=url))

            if not flat_entries:
                return None

            return Playlist(
                title=title,
                webpage_url=webpage_url,
                entries=flat_entries,
            )

        try:
            return await run_blocking(
                _extract_flat,
                timeout=self._settings.ytdl_extract_timeout,
                retries=self._settings.ytdl_retries,
            )
        except Exception as exc:
            logger.exception("yt-dlp playlist extraction failed")
            raise UserVisibleError("Failed to fetch playlist information.") from exc
