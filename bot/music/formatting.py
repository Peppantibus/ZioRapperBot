from __future__ import annotations

from typing import Optional


def format_duration(seconds: Optional[int]) -> str:
    """Return a mm:ss or hh:mm:ss duration label."""

    if seconds is None:
        return "Unknown"
    if seconds < 0:
        return "Unknown"

    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:d}:{secs:02d}"
