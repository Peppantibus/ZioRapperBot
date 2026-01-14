from __future__ import annotations

import logging

import discord
from discord import app_commands

from .config import Settings, load_settings
from .logging_config import setup_logging
from .music.commands import register_commands
from .music.manager import MusicManager
from .music.spotify import SpotifyClient
from .music.ytdl import YtdlClient


logger = logging.getLogger(__name__)


class MusicBot(discord.Client):
    """Discord client with slash-command music controls."""

    def __init__(self, settings: Settings) -> None:
        intents = discord.Intents.default()
        super().__init__(intents=intents)

        self._settings = settings
        self.tree = app_commands.CommandTree(self)
        self._manager = MusicManager(self, self._settings)
        self._ytdl = YtdlClient(self._settings)
        spotify = None
        if self._settings.spotify_client_id and self._settings.spotify_client_secret:
            spotify = SpotifyClient(self._settings)
        register_commands(self.tree, self._manager, self._ytdl, spotify)

    async def setup_hook(self) -> None:
        await self.tree.sync()

    async def on_ready(self) -> None:
        logger.info("Logged in as %s", self.user)


def main() -> None:
    settings = load_settings()
    setup_logging(settings.log_level)
    bot = MusicBot(settings)
    bot.run(settings.token)


if __name__ == "__main__":
    main()
