from __future__ import annotations

import asyncio
import logging

import discord
from discord import app_commands

from ..errors import UserVisibleError
from .formatting import format_duration
from .manager import MusicManager
from .matching import build_spotify_query, select_best_match
from .models import Playlist, PlaylistEntry, Track
from .player import GuildMusicPlayer
from .spotify import SpotifyClient, SpotifyTrack, parse_spotify_playlist_id
from .ytdl import YtdlClient


logger = logging.getLogger(__name__)

PLAYLIST_PREFETCH_COUNT = 15
PLAYLIST_CONCURRENCY = 4
PLAYLIST_PROGRESS_EVERY = 5
SPOTIFY_PREFETCH_COUNT = 15
SPOTIFY_CONCURRENCY = 3
SPOTIFY_MIN_MATCH_SCORE = 35.0


def _build_track_embed(track: Track, status: str) -> discord.Embed:
    embed = discord.Embed(title=track.title, url=track.webpage_url)
    embed.add_field(name="Author", value=track.author or "Unknown", inline=True)
    embed.add_field(name="Duration", value=format_duration(track.duration), inline=True)
    embed.add_field(name="Status", value=status, inline=True)
    if track.thumbnail:
        embed.set_thumbnail(url=track.thumbnail)
    embed.set_footer(text=f"Requested by {track.requester}")
    return embed


def _looks_like_playlist(query: str) -> bool:
    lowered = query.lower()
    return "list=" in lowered or "playlist" in lowered


def _format_queue(player: GuildMusicPlayer, limit: int = 10) -> str:
    lines: list[str] = []
    if player.current:
        lines.append(
            f"Now: {player.current.title} ({format_duration(player.current.duration)})"
        )

    upcoming = player.get_queue()[:limit]
    if upcoming:
        for idx, track in enumerate(upcoming, start=1):
            lines.append(f"{idx}. {track.title} ({format_duration(track.duration)})")
    elif not lines:
        lines.append("Queue is empty.")
    return "\n".join(lines)


async def _send_interaction_message(
    interaction: discord.Interaction, message: str, *, ephemeral: bool = False
) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(message, ephemeral=ephemeral)
    else:
        await interaction.response.send_message(message, ephemeral=ephemeral)


async def _handle_pause(interaction: discord.Interaction, manager: MusicManager) -> None:
    if not interaction.guild:
        await _send_interaction_message(
            interaction, "Use this command in a server.", ephemeral=True
        )
        return

    player = manager.get_existing_player(interaction.guild.id)
    if not player:
        await _send_interaction_message(
            interaction, "Nothing is playing right now.", ephemeral=True
        )
        return

    if player.is_paused():
        if player.resume():
            await _send_interaction_message(interaction, "Resumed.")
            return
        await _send_interaction_message(
            interaction, "Could not resume playback.", ephemeral=True
        )
        return

    if player.pause():
        await _send_interaction_message(interaction, "Paused.")
        return

    await _send_interaction_message(
        interaction, "Nothing is playing right now.", ephemeral=True
    )


async def _handle_resume(interaction: discord.Interaction, manager: MusicManager) -> None:
    if not interaction.guild:
        await _send_interaction_message(
            interaction, "Use this command in a server.", ephemeral=True
        )
        return

    player = manager.get_existing_player(interaction.guild.id)
    if not player or not player.is_paused():
        await _send_interaction_message(
            interaction, "Nothing is paused right now.", ephemeral=True
        )
        return

    if player.resume():
        await _send_interaction_message(interaction, "Resumed.")
        return

    await _send_interaction_message(
        interaction, "Could not resume playback.", ephemeral=True
    )


async def _handle_skip(interaction: discord.Interaction, manager: MusicManager) -> None:
    if not interaction.guild:
        await _send_interaction_message(
            interaction, "Use this command in a server.", ephemeral=True
        )
        return

    player = manager.get_existing_player(interaction.guild.id)
    if not player or not player.is_playing():
        await _send_interaction_message(
            interaction, "Nothing is playing right now.", ephemeral=True
        )
        return

    if player.skip():
        await _send_interaction_message(interaction, "Skipped.")
        return

    await _send_interaction_message(
        interaction, "Could not skip the current track.", ephemeral=True
    )


async def _handle_stop(interaction: discord.Interaction, manager: MusicManager) -> None:
    if not interaction.guild:
        await _send_interaction_message(
            interaction, "Use this command in a server.", ephemeral=True
        )
        return

    player = manager.get_existing_player(interaction.guild.id)
    if not player:
        await _send_interaction_message(
            interaction, "Nothing is playing right now.", ephemeral=True
        )
        return

    await manager.stop(interaction.guild.id)
    await _send_interaction_message(interaction, "Stopped and disconnected.")


async def _handle_queue(interaction: discord.Interaction, manager: MusicManager) -> None:
    if not interaction.guild:
        await _send_interaction_message(
            interaction, "Use this command in a server.", ephemeral=True
        )
        return

    player = manager.get_existing_player(interaction.guild.id)
    if not player:
        await _send_interaction_message(
            interaction, "Queue is empty.", ephemeral=True
        )
        return

    await _send_interaction_message(
        interaction, _format_queue(player), ephemeral=True
    )


class MusicControlsView(discord.ui.View):
    def __init__(self, manager: MusicManager) -> None:
        super().__init__(timeout=300)
        self._manager = manager

    @discord.ui.button(label="Pause/Resume", style=discord.ButtonStyle.secondary)
    async def pause_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await _handle_pause(interaction, self._manager)

    @discord.ui.button(label="Skip", style=discord.ButtonStyle.primary)
    async def skip_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await _handle_skip(interaction, self._manager)

    @discord.ui.button(label="Stop", style=discord.ButtonStyle.danger)
    async def stop_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await _handle_stop(interaction, self._manager)

    @discord.ui.button(label="Queue", style=discord.ButtonStyle.secondary)
    async def queue_button(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ) -> None:
        await _handle_queue(interaction, self._manager)


async def _resolve_entry(
    entry: PlaylistEntry,
    *,
    index: int,
    requester: str,
    ytdl: YtdlClient,
    semaphore: asyncio.Semaphore,
) -> tuple[int, Track | None]:
    async with semaphore:
        try:
            return index, await ytdl.resolve_track(entry.url, requester=requester)
        except UserVisibleError:
            return index, None


async def _enqueue_playlist_batch(
    entries: list[PlaylistEntry],
    *,
    requester: str,
    ytdl: YtdlClient,
    player: GuildMusicPlayer,
    voice_client: discord.VoiceClient,
    semaphore: asyncio.Semaphore,
) -> list[Track]:
    tasks = [
        asyncio.create_task(
            _resolve_entry(
                entry,
                index=idx,
                requester=requester,
                ytdl=ytdl,
                semaphore=semaphore,
            )
        )
        for idx, entry in enumerate(entries)
    ]
    results = await asyncio.gather(*tasks)
    ordered = [item for item in sorted(results, key=lambda item: item[0])]
    tracks: list[Track] = [track for _, track in ordered if track]
    for track in tracks:
        await player.enqueue(track, voice_client)
    return tracks


async def _import_playlist_background(
    playlist: Playlist,
    *,
    start_index: int,
    requester: str,
    ytdl: YtdlClient,
    player: GuildMusicPlayer,
    voice_client: discord.VoiceClient,
    progress_message: discord.Message,
) -> None:
    semaphore = asyncio.Semaphore(PLAYLIST_CONCURRENCY)
    total = len(playlist.entries)
    processed = start_index
    last_update = asyncio.get_running_loop().time()

    index = start_index
    while index < total:
        batch = playlist.entries[index : index + PLAYLIST_CONCURRENCY]
        await _enqueue_playlist_batch(
            batch,
            requester=requester,
            ytdl=ytdl,
            player=player,
            voice_client=voice_client,
            semaphore=semaphore,
        )
        processed += len(batch)
        index += len(batch)

        now = asyncio.get_running_loop().time()
        if processed % PLAYLIST_PROGRESS_EVERY == 0 or now - last_update > 5:
            last_update = now
            await progress_message.edit(
                content=f"Sto importando la playlist: {processed}/{total}"
            )

    await progress_message.edit(
        content=f"Import completato: {processed}/{total}"
    )


def _clone_track_with_requester(track: Track, requester: str) -> Track:
    return Track(
        title=track.title,
        webpage_url=track.webpage_url,
        stream_url=track.stream_url,
        duration=track.duration,
        author=track.author,
        thumbnail=track.thumbnail,
        requester=requester,
    )


async def _match_spotify_track(
    spotify_track: SpotifyTrack,
    *,
    ytdl: YtdlClient,
    requester: str,
    match_cache: dict[str, str],
) -> Track | None:
    cached = match_cache.get(spotify_track.id)
    if cached:
        try:
            return await ytdl.resolve_track(cached, requester=requester)
        except UserVisibleError:
            match_cache.pop(spotify_track.id, None)

    query = build_spotify_query(spotify_track)
    candidates = await ytdl.search_tracks(query, limit=6)
    match = select_best_match(spotify_track, candidates)
    if not match:
        return None
    if match.score < SPOTIFY_MIN_MATCH_SCORE:
        logger.debug(
            "Low Spotify match score=%s title=%s candidate=%s",
            match.score,
            spotify_track.title,
            match.track.title,
        )
    match_cache[spotify_track.id] = match.track.webpage_url
    return _clone_track_with_requester(match.track, requester)


async def _enqueue_spotify_batch(
    tracks: list[SpotifyTrack],
    *,
    requester: str,
    ytdl: YtdlClient,
    player: GuildMusicPlayer,
    voice_client: discord.VoiceClient,
    semaphore: asyncio.Semaphore,
    match_cache: dict[str, str],
) -> list[Track]:
    async def _resolve(index: int, track: SpotifyTrack) -> tuple[int, Track | None]:
        async with semaphore:
            matched = await _match_spotify_track(
                track, ytdl=ytdl, requester=requester, match_cache=match_cache
            )
            return index, matched

    tasks = [
        asyncio.create_task(_resolve(idx, track))
        for idx, track in enumerate(tracks)
    ]
    results = await asyncio.gather(*tasks)
    ordered = [item for item in sorted(results, key=lambda item: item[0])]
    resolved: list[Track] = [track for _, track in ordered if track]
    for track in resolved:
        await player.enqueue(track, voice_client)
    return resolved


async def _import_spotify_background(
    tracks: list[SpotifyTrack],
    *,
    start_index: int,
    requester: str,
    ytdl: YtdlClient,
    player: GuildMusicPlayer,
    voice_client: discord.VoiceClient,
    progress_message: discord.Message,
    match_cache: dict[str, str],
) -> None:
    semaphore = asyncio.Semaphore(SPOTIFY_CONCURRENCY)
    total = len(tracks)
    processed = start_index
    last_update = asyncio.get_running_loop().time()

    index = start_index
    while index < total:
        batch = tracks[index : index + SPOTIFY_CONCURRENCY]
        await _enqueue_spotify_batch(
            batch,
            requester=requester,
            ytdl=ytdl,
            player=player,
            voice_client=voice_client,
            semaphore=semaphore,
            match_cache=match_cache,
        )
        processed += len(batch)
        index += len(batch)

        now = asyncio.get_running_loop().time()
        if processed % PLAYLIST_PROGRESS_EVERY == 0 or now - last_update > 5:
            last_update = now
            await progress_message.edit(
                content=f"Sto importando la playlist Spotify: {processed}/{total}"
            )

    await progress_message.edit(
        content=f"Import Spotify completato: {processed}/{total}"
    )

def register_commands(
    tree: app_commands.CommandTree,
    manager: MusicManager,
    ytdl: YtdlClient,
    spotify: SpotifyClient | None = None,
) -> None:
    """Register slash commands on the command tree."""
    spotify_match_cache: dict[str, str] = {}

    @tree.command(name="play", description="Play audio from YouTube.")
    @app_commands.describe(query="Search terms or a YouTube URL")
    async def play(interaction: discord.Interaction, query: str) -> None:
        if not interaction.guild:
            await interaction.response.send_message(
                "Use this command in a server.", ephemeral=True
            )
            return
        if not isinstance(interaction.user, discord.Member) or not interaction.user.voice:
            await interaction.response.send_message(
                "Join a voice channel first.", ephemeral=True
            )
            return

        await interaction.response.defer(thinking=True)

        try:
            voice_client = await manager.ensure_voice(interaction)
            player = manager.get_player(interaction.guild)
            requester = interaction.user.display_name

            spotify_playlist_id = parse_spotify_playlist_id(query)
            if spotify_playlist_id:
                if not spotify:
                    await interaction.followup.send(
                        "Spotify non configurato. Imposta SPOTIFY_CLIENT_ID e SPOTIFY_CLIENT_SECRET.",
                        ephemeral=True,
                    )
                    return
                spotify_tracks = await spotify.get_playlist_tracks(spotify_playlist_id)
                total = len(spotify_tracks)
                if total == 0:
                    await interaction.followup.send(
                        "La playlist Spotify e' vuota o non accessibile.",
                        ephemeral=True,
                    )
                    return
                progress_message = await interaction.followup.send(
                    f"Sto importando la playlist Spotify: 0/{total}",
                    wait=True,
                )
                semaphore = asyncio.Semaphore(SPOTIFY_CONCURRENCY)
                initial = spotify_tracks[:SPOTIFY_PREFETCH_COUNT]
                resolved = await _enqueue_spotify_batch(
                    initial,
                    requester=requester,
                    ytdl=ytdl,
                    player=player,
                    voice_client=voice_client,
                    semaphore=semaphore,
                    match_cache=spotify_match_cache,
                )
                processed = len(initial)
                if not resolved:
                    await progress_message.edit(
                        content="Non sono riuscito a trovare match su YouTube."
                    )
                    return
                await progress_message.edit(
                    content=f"Sto importando la playlist Spotify: {processed}/{total}"
                )
                status = (
                    "In riproduzione"
                    if not player.is_playing() and not player.is_paused()
                    else "In coda"
                )
                embed = _build_track_embed(resolved[0], status)
                view = MusicControlsView(manager)
                await interaction.followup.send(embed=embed, view=view)

                if total > processed:
                    asyncio.create_task(
                        _import_spotify_background(
                            spotify_tracks,
                            start_index=processed,
                            requester=requester,
                            ytdl=ytdl,
                            player=player,
                            voice_client=voice_client,
                            progress_message=progress_message,
                            match_cache=spotify_match_cache,
                        )
                    )
                else:
                    await progress_message.edit(
                        content=f"Import Spotify completato: {processed}/{total}"
                    )
                return

            playlist: Playlist | None = None
            if _looks_like_playlist(query):
                playlist = await ytdl.resolve_playlist(query)

            if playlist:
                total = len(playlist.entries)
                progress_message = await interaction.followup.send(
                    f"Sto importando la playlist: 0/{total}",
                    wait=True,
                )
                semaphore = asyncio.Semaphore(PLAYLIST_CONCURRENCY)
                initial_entries = playlist.entries[:PLAYLIST_PREFETCH_COUNT]
                tracks = await _enqueue_playlist_batch(
                    initial_entries,
                    requester=requester,
                    ytdl=ytdl,
                    player=player,
                    voice_client=voice_client,
                    semaphore=semaphore,
                )
                processed = len(initial_entries)
                if not tracks:
                    await progress_message.edit(
                        content="Non sono riuscito a importare elementi dalla playlist."
                    )
                    return

                await progress_message.edit(
                    content=f"Sto importando la playlist: {processed}/{total}"
                )
                status = (
                    "In riproduzione"
                    if not player.is_playing() and not player.is_paused()
                    else "In coda"
                )
                embed = _build_track_embed(tracks[0], status)
                view = MusicControlsView(manager)
                await interaction.followup.send(embed=embed, view=view)

                if total > processed:
                    asyncio.create_task(
                        _import_playlist_background(
                            playlist,
                            start_index=processed,
                            requester=requester,
                            ytdl=ytdl,
                            player=player,
                            voice_client=voice_client,
                            progress_message=progress_message,
                        )
                    )
                else:
                    await progress_message.edit(
                        content=f"Import completato: {processed}/{total}"
                    )
                return

            track = await ytdl.resolve_track(query, requester=requester)
            await player.enqueue(track, voice_client)
            status = (
                "In riproduzione"
                if not player.is_playing() and not player.is_paused()
                else "In coda"
            )
            embed = _build_track_embed(track, status)
            view = MusicControlsView(manager)
            await interaction.followup.send(embed=embed, view=view)
        except UserVisibleError as exc:
            await interaction.followup.send(str(exc), ephemeral=True)
        except Exception:
            logger.exception("Play command failed")
            await interaction.followup.send(
                "Something went wrong while adding the track.",
                ephemeral=True,
            )

    @play.autocomplete("query")
    async def play_autocomplete(
        interaction: discord.Interaction, current: str
    ) -> list[app_commands.Choice[str]]:
        if not current.strip():
            return []

        try:
            results = await ytdl.search(current, limit=25)
        except Exception:
            return []

        return [
            app_commands.Choice(name=result.title, value=result.url)
            for result in results[:25]
        ]

    @tree.command(name="skip", description="Skip the current track.")
    async def skip(interaction: discord.Interaction) -> None:
        await _handle_skip(interaction, manager)

    @tree.command(name="stop", description="Stop playback and clear the queue.")
    async def stop(interaction: discord.Interaction) -> None:
        await _handle_stop(interaction, manager)

    @tree.command(name="pause", description="Pause playback, or resume if paused.")
    async def pause(interaction: discord.Interaction) -> None:
        await _handle_pause(interaction, manager)

    @tree.command(name="resume", description="Resume paused playback.")
    async def resume(interaction: discord.Interaction) -> None:
        await _handle_resume(interaction, manager)

    @tree.command(name="queue", description="Show the current queue.")
    async def queue(interaction: discord.Interaction) -> None:
        await _handle_queue(interaction, manager)
