from __future__ import annotations

import logging
from typing import Dict, Optional

import discord

from ..config import Settings
from ..errors import UserVisibleError
from .player import GuildMusicPlayer


logger = logging.getLogger(__name__)


class MusicManager:
    """Store per-guild music players and voice helpers."""

    def __init__(self, bot: discord.Client, settings: Settings) -> None:
        self._bot = bot
        self._settings = settings
        self._players: Dict[int, GuildMusicPlayer] = {}

    def get_player(self, guild: discord.Guild) -> GuildMusicPlayer:
        player = self._players.get(guild.id)
        if not player:
            player = GuildMusicPlayer(self._bot, self._settings)
            self._players[guild.id] = player
        return player

    def get_existing_player(self, guild_id: int) -> Optional[GuildMusicPlayer]:
        return self._players.get(guild_id)

    async def ensure_voice(self, interaction: discord.Interaction) -> discord.VoiceClient:
        if not interaction.guild or not interaction.user:
            raise UserVisibleError("This command can only be used in a server.")

        member = interaction.user
        if not isinstance(member, discord.Member) or not member.voice:
            raise UserVisibleError("Join a voice channel first.")

        channel = member.voice.channel
        if channel is None:
            raise UserVisibleError("Join a voice channel first.")

        voice_client = interaction.guild.voice_client
        if not voice_client or not voice_client.is_connected():
            logger.debug("Connecting to voice channel guild=%s channel=%s", interaction.guild.id, channel.id)
            return await channel.connect(timeout=10, reconnect=True)

        if voice_client.channel != channel:
            logger.debug("Moving voice channel guild=%s channel=%s", interaction.guild.id, channel.id)
            await voice_client.move_to(channel)

        return voice_client

    async def stop(self, guild_id: int) -> None:
        player = self._players.pop(guild_id, None)
        if player:
            await player.stop(disconnect=True)
