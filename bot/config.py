from __future__ import annotations

from dataclasses import dataclass
import os


@dataclass(frozen=True)
class Settings:
    """Runtime configuration loaded from environment variables."""

    token: str
    log_level: str
    ytdl_search_timeout: float
    ytdl_extract_timeout: float
    ytdl_retries: int
    idle_timeout: float
    buffered_playback: bool
    refresh_stream_url: bool
    enable_diagnostics: bool
    spotify_client_id: str
    spotify_client_secret: str
    spotify_timeout: float
    spotify_retries: int


def load_settings() -> Settings:
    """Load settings from environment variables."""

    token = os.getenv("DISCORD_TOKEN", "").strip()
    if not token:
        raise RuntimeError("DISCORD_TOKEN is not set.")

    log_level = os.getenv("LOG_LEVEL", "INFO").upper()
    ytdl_search_timeout = float(os.getenv("YTDL_SEARCH_TIMEOUT", "8"))
    ytdl_extract_timeout = float(os.getenv("YTDL_EXTRACT_TIMEOUT", "20"))
    ytdl_retries = int(os.getenv("YTDL_RETRIES", "2"))
    idle_timeout = float(os.getenv("IDLE_TIMEOUT", "300"))
    buffered_playback = os.getenv("BUFFERED_PLAYBACK", "0").strip() == "1"
    refresh_stream_url = os.getenv("REFRESH_STREAM_URL", "1").strip() == "1"
    enable_diagnostics = os.getenv("ENABLE_AUDIO_DIAGNOSTICS", "0").strip() == "1"
    spotify_client_id = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
    spotify_client_secret = os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()
    spotify_timeout = float(os.getenv("SPOTIFY_TIMEOUT", "10"))
    spotify_retries = int(os.getenv("SPOTIFY_RETRIES", "2"))

    return Settings(
        token=token,
        log_level=log_level,
        ytdl_search_timeout=ytdl_search_timeout,
        ytdl_extract_timeout=ytdl_extract_timeout,
        ytdl_retries=ytdl_retries,
        idle_timeout=idle_timeout,
        buffered_playback=buffered_playback,
        refresh_stream_url=refresh_stream_url,
        enable_diagnostics=enable_diagnostics,
        spotify_client_id=spotify_client_id,
        spotify_client_secret=spotify_client_secret,
        spotify_timeout=spotify_timeout,
        spotify_retries=spotify_retries,
    )

