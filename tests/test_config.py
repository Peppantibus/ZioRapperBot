import os
import unittest
from unittest.mock import patch

from bot.config import load_settings


class TestLoadSettings(unittest.TestCase):
    def test_missing_token_raises(self) -> None:
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(RuntimeError):
                load_settings()

    def test_loads_values(self) -> None:
        env = {
            "DISCORD_TOKEN": "token",
            "LOG_LEVEL": "debug",
            "YTDL_SEARCH_TIMEOUT": "4.5",
            "YTDL_EXTRACT_TIMEOUT": "9",
            "YTDL_RETRIES": "3",
            "IDLE_TIMEOUT": "120",
            "BUFFERED_PLAYBACK": "1",
            "SPOTIFY_CLIENT_ID": "client",
            "SPOTIFY_CLIENT_SECRET": "secret",
            "SPOTIFY_TIMEOUT": "7",
            "SPOTIFY_RETRIES": "4",
        }
        with patch.dict(os.environ, env, clear=True):
            settings = load_settings()

        self.assertEqual(settings.token, "token")
        self.assertEqual(settings.log_level, "DEBUG")
        self.assertEqual(settings.ytdl_search_timeout, 4.5)
        self.assertEqual(settings.ytdl_extract_timeout, 9.0)
        self.assertEqual(settings.ytdl_retries, 3)
        self.assertEqual(settings.idle_timeout, 120.0)
        self.assertTrue(settings.buffered_playback)
        self.assertEqual(settings.spotify_client_id, "client")
        self.assertEqual(settings.spotify_client_secret, "secret")
        self.assertEqual(settings.spotify_timeout, 7.0)
        self.assertEqual(settings.spotify_retries, 4)


if __name__ == "__main__":
    unittest.main()
