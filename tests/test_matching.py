from bot.music.matching import select_best_match
from bot.music.models import Track
from bot.music.spotify import SpotifyTrack


def test_select_best_match_prefers_title_and_artist() -> None:
    spotify_track = SpotifyTrack(
        id="1",
        title="My Song",
        artist="The Artist",
        album="Album",
        duration_ms=180000,
    )
    candidates = [
        Track(
            title="Random Upload",
            webpage_url="https://youtube.com/watch?v=1",
            stream_url="https://stream",
            duration=180,
            author="Random",
            thumbnail=None,
            requester="",
        ),
        Track(
            title="The Artist - My Song (Official Audio)",
            webpage_url="https://youtube.com/watch?v=2",
            stream_url="https://stream2",
            duration=181,
            author="The Artist - Topic",
            thumbnail=None,
            requester="",
        ),
    ]
    match = select_best_match(spotify_track, candidates)
    assert match is not None
    assert match.track.webpage_url.endswith("v=2")


def test_select_best_match_filters_bad_duration() -> None:
    spotify_track = SpotifyTrack(
        id="1",
        title="My Song",
        artist="The Artist",
        album="Album",
        duration_ms=180000,
    )
    candidates = [
        Track(
            title="The Artist - My Song (Official Audio)",
            webpage_url="https://youtube.com/watch?v=2",
            stream_url="https://stream2",
            duration=400,
            author="The Artist - Topic",
            thumbnail=None,
            requester="",
        )
    ]
    match = select_best_match(spotify_track, candidates)
    assert match is None
