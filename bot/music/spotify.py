from __future__ import annotations

import base64
import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Optional

from ..config import Settings
from ..utils.async_utils import run_blocking


@dataclass(slots=True)
class SpotifyTrack:
    id: str
    title: str
    artist: str
    album: str
    duration_ms: int


def parse_spotify_playlist_id(value: str) -> Optional[str]:
    lowered = value.lower()
    if "spotify:playlist:" in lowered:
        parts = value.split(":")
        return parts[-1] if parts else None
    if "open.spotify.com/playlist/" in lowered:
        parsed = urllib.parse.urlparse(value)
        path_parts = parsed.path.rstrip("/").split("/")
        if path_parts:
            return path_parts[-1]
    return None


class SpotifyClient:
    def __init__(self, settings: Settings) -> None:
        self._client_id = settings.spotify_client_id
        self._client_secret = settings.spotify_client_secret
        self._timeout = settings.spotify_timeout
        self._retries = settings.spotify_retries
        self._token: Optional[str] = None
        self._token_expiry: float = 0.0

    async def get_playlist_tracks(self, playlist_id: str) -> list[SpotifyTrack]:
        token = await self._get_token()
        tracks: list[SpotifyTrack] = []
        limit = 100
        offset = 0

        while True:
            url = (
                f"https://api.spotify.com/v1/playlists/{playlist_id}/tracks"
                f"?limit={limit}&offset={offset}"
            )
            payload = await self._request_json(url, token)
            items = payload.get("items") or []
            for item in items:
                track = item.get("track") or {}
                track_id = track.get("id")
                title = track.get("name")
                artists = track.get("artists") or []
                artist = artists[0].get("name") if artists else None
                album = (track.get("album") or {}).get("name")
                duration_ms = track.get("duration_ms")
                if not track_id or not title or not artist or duration_ms is None:
                    continue
                tracks.append(
                    SpotifyTrack(
                        id=track_id,
                        title=title,
                        artist=artist,
                        album=album or "",
                        duration_ms=duration_ms,
                    )
                )

            if not payload.get("next"):
                break
            offset += limit

        return tracks

    async def _get_token(self) -> str:
        now = time.time()
        if self._token and now < self._token_expiry - 60:
            return self._token

        def _fetch_token() -> tuple[str, float]:
            data = urllib.parse.urlencode({"grant_type": "client_credentials"}).encode()
            credentials = f"{self._client_id}:{self._client_secret}".encode()
            encoded = base64.b64encode(credentials).decode()
            request = urllib.request.Request(
                "https://accounts.spotify.com/api/token",
                data=data,
                headers={
                    "Authorization": f"Basic {encoded}",
                    "Content-Type": "application/x-www-form-urlencoded",
                },
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                payload = json.loads(response.read().decode("utf-8"))
            access_token = payload["access_token"]
            expires_in = payload.get("expires_in", 3600)
            return access_token, now + float(expires_in)

        token, expiry = await run_blocking(
            _fetch_token, timeout=self._timeout, retries=self._retries
        )
        self._token = token
        self._token_expiry = expiry
        return token

    async def _request_json(self, url: str, token: str) -> dict:
        def _fetch() -> dict:
            request = urllib.request.Request(
                url,
                headers={"Authorization": f"Bearer {token}"},
                method="GET",
            )
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                return json.loads(response.read().decode("utf-8"))

        return await run_blocking(_fetch, timeout=self._timeout, retries=self._retries)
