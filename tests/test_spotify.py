from bot.music.spotify import parse_spotify_playlist_id


def test_parse_spotify_playlist_id_uri() -> None:
    value = "spotify:playlist:37i9dQZF1DXcBWIGoYBM5M"
    assert parse_spotify_playlist_id(value) == "37i9dQZF1DXcBWIGoYBM5M"


def test_parse_spotify_playlist_id_url() -> None:
    value = "https://open.spotify.com/playlist/37i9dQZF1DXcBWIGoYBM5M"
    assert parse_spotify_playlist_id(value) == "37i9dQZF1DXcBWIGoYBM5M"


def test_parse_spotify_playlist_id_invalid() -> None:
    assert parse_spotify_playlist_id("https://example.com") is None
