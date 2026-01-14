from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional

from .models import Track
from .spotify import SpotifyTrack


BAD_KEYWORDS = (
    "live",
    "cover",
    "reaction",
    "remix",
    "sped up",
    "slowed",
    "karaoke",
    "instrumental",
    "nightcore",
)


@dataclass(slots=True)
class MatchResult:
    track: Track
    score: float


def build_spotify_query(track: SpotifyTrack) -> str:
    return f"{track.artist} - {track.title} official audio"


def score_candidate(spotify_track: SpotifyTrack, candidate: Track) -> Optional[float]:
    if spotify_track.duration_ms and candidate.duration:
        expected = spotify_track.duration_ms / 1000
        delta = abs(candidate.duration - expected)
        if delta > expected * 0.15:
            return None

    title = _normalize(candidate.title)
    artist = _normalize(spotify_track.artist)
    song = _normalize(spotify_track.title)
    author = _normalize(candidate.author or "")

    score = 0.0
    if song and song in title:
        score += 45
    if artist and artist in title:
        score += 30
    if "official audio" in title:
        score += 12
    if "topic" in author:
        score += 8
    if "vevo" in author:
        score += 6
    if "music" in author:
        score += 4

    for keyword in BAD_KEYWORDS:
        if keyword in title:
            return None

    return score


def select_best_match(
    spotify_track: SpotifyTrack, candidates: list[Track]
) -> Optional[MatchResult]:
    best: Optional[MatchResult] = None
    for candidate in candidates:
        score = score_candidate(spotify_track, candidate)
        if score is None:
            continue
        if not best or score > best.score:
            best = MatchResult(track=candidate, score=score)
    return best


def _normalize(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9\s]", " ", value.lower())
    return re.sub(r"\s+", " ", cleaned).strip()
