# ZioRapper Discord Music Bot

ZioRapper is a Discord music bot built with Python 3.11+ and `discord.py` slash commands.

## Features
- Slash commands only (`/play`, `/skip`, `/pause`, `/resume`, `/queue`, `/stop`)
- Per-guild queues with rich now-playing embeds and control buttons
- YouTube autocomplete suggestions
- YouTube playlist lazy loading (fast start, background import)
- Spotify playlist import with YouTube matching
- Async-safe yt-dlp extraction

## Requirements
- Python 3.11+
- FFmpeg available in your PATH
- A Discord bot token
- Optional: Spotify API credentials for playlist import

## Quick start
1. Create and activate a virtual environment.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Set the required environment variable:

Windows PowerShell:
```powershell
$env:DISCORD_TOKEN="your_token_here"
```

Windows CMD:
```bat
set DISCORD_TOKEN=your_token_here
```

macOS or Linux:
```bash
export DISCORD_TOKEN="your_token_here"
```

## Configuration
Environment variables used by the bot:

| Variable | Default | Description |
| --- | --- | --- |
| `DISCORD_TOKEN` | required | Discord bot token. |
| `LOG_LEVEL` | `INFO` | Logging level. |
| `YTDL_SEARCH_TIMEOUT` | `8` | Seconds to wait for search calls. |
| `YTDL_EXTRACT_TIMEOUT` | `20` | Seconds to wait for extraction calls. |
| `YTDL_RETRIES` | `2` | Retry count for yt-dlp operations. |
| `IDLE_TIMEOUT` | `300` | Seconds before disconnecting when idle. |
| `BUFFERED_PLAYBACK` | `0` | Set to `1` to pre-download each track before playback. |
| `REFRESH_STREAM_URL` | `1` | Set to `1` to refresh YouTube URLs before playback (prevents expiry). |
| `ENABLE_AUDIO_DIAGNOSTICS` | `0` | Set to `1` to enable audio streaming diagnostics logging. |
| `SPOTIFY_CLIENT_ID` | empty | Spotify client id (optional). |
| `SPOTIFY_CLIENT_SECRET` | empty | Spotify client secret (optional). |
| `SPOTIFY_TIMEOUT` | `10` | Seconds to wait for Spotify API calls. |
| `SPOTIFY_RETRIES` | `2` | Retry count for Spotify API calls. |

## Run

```bash
python -m bot.main
```

## Commands
- `/play <query>`: Play a track (URL or search query). Supports autocomplete.
- `/play <Spotify playlist URL>`: Import Spotify playlist into the queue.
- `/skip`: Skip the current track.
- `/pause`: Pause playback (toggles resume if already paused).
- `/resume`: Resume paused playback.
- `/queue`: Show the current queue.
- `/stop`: Stop playback, clear the queue, and disconnect.

## Testing

```bash
pytest
```
