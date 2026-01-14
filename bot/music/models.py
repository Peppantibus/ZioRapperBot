from __future__ import annotations

from dataclasses import dataclass
from typing import Optional


@dataclass(slots=True)
class Track:
    """Audio track metadata."""

    title: str
    webpage_url: str
    stream_url: str
    duration: Optional[int]
    author: Optional[str]
    thumbnail: Optional[str]
    requester: str


@dataclass(slots=True)
class SearchResult:
    """Lightweight search result for autocomplete."""

    title: str
    url: str


@dataclass(slots=True)
class PlaylistEntry:
    """Lightweight playlist entry."""

    title: str
    url: str


@dataclass(slots=True)
class Playlist:
    """Playlist metadata with flat entries."""

    title: str
    webpage_url: str
    entries: list[PlaylistEntry]
