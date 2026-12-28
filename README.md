# YASH MUSIC · Yash Project

Personal deployment based on [ShrutixMusic by NoxxOP](https://github.com/NoxxOP/ShrutixMusic). Original credits and license are retained below and in LICENSE.

Search uses `YASH_SEARCH_URL` (Cyberx); audio/video resolution uses `YASH_DOWNLOAD_URL` (Detor) with `ytmp3`/`ytmp4`. Set `YASH_DOWNLOAD_KEY` in Render Environment. Existing Telegram and MongoDB secrets remain environment variables. `LOGGER_ID` is optional; `LOG_GROUP_ID` is accepted as an alias.

Python 3.11, FFmpeg and Docker are configured. `/health` returns 503 during startup and 200 after bot, assistant and call clients initialize. This does not certify that an upstream download will succeed.

Validation: 18 tests cover canonical short-link/Shorts/ID lookup, eleven-letter name handling, real bot track/details/inline consumers, short result navigation, name-to-URL routing for MP3/MP4, transient upstream retries, local FFmpeg audio fallback, and size/error handling. The reported short link and its title both resolve to the correct video metadata. Live Detor testing with a non-musical speech clip returned an MP4 download manifest once, then HTTP 502 extraction errors for both formats; live media transfer and VC playback are not certified. The bot retries transient 5xx responses once and tries MP4-to-MP3 conversion when MP3 extraction fails. Authentication, quota, size and disk failures do not trigger the audio fallback. Both endpoints can still fail when the upstream provider cannot extract a video.

Uploaded-file playback: reply to a Telegram audio/voice message with `/playfile`, or to a video with `/vplayfile`. The original `/play` and `/vplay` reply flows remain supported. Files are saved to a temporary path, checked for completeness, then published before media validation and the VC transport call. Failed, truncated and cancelled transfers do not start playback. An integration test exercises the real download/playback pipeline using silent media with the Telegram network transfer and final VC transport mocked; it does not certify a live group call.

Autoplay uses search suggestions instead of the original provider's proprietary recommendation API. Playlists retain the original playlist metadata library. Existing bot data remains intact; this implementation uses a separate `YashMusicShruti` MongoDB database by default (`YASH_MONGO_DB_NAME` overrides it).

Run `python -m unittest discover -s tests -v` then `python -m ShrutixMusic`. Configure the variables shown in `.env.example` before starting.

---

# ShrutixMusic

Telegram voice chat music and video bot built with Kurigram (Pyrogram) and PyTgCalls.

## Files

| File | Description |
| --- | --- |
| `config.py` | Loads environment variables and defines bot defaults, limits, and image URLs. |
| `.env` | Sample environment variable template for local or VPS runs. |
| `app.json` | Heroku deployment manifest and environment schema. |
| `Dockerfile` | Container image build definition. |
| `dockerignore` | Files excluded from Docker build context. |
| `gitignore` | Files ignored by Git. |
| `heroku.yml` | Heroku container stack configuration. |
| `Procfile` | Process command for PaaS deployments. |
| `.python-version` | Pinned Python runtime version. |
| `requirements.txt` | Python dependencies. |
| `setup` | Interactive bash installer for system packages and Python requirements. |
| `start` | Startup command that launches `python3 -m ShrutixMusic`. |
| `login_once.py` | One-time helper script to generate the bot session file (`ShrutixMusic.session`). |
| `LICENSE` | Repository license. |

## Directories

| Directory | Purpose |
| --- | --- |
| `.GitHub/` | Extended documentation and license copy. |
| `ShrutixMusic/` | Main bot package (core clients, platform resolvers, plugins, utilities, assets). |
| `strings/` | Multi-language YAML strings and help text definitions. |

## Default Thumbnail Configuration

Thumbnails in group now-playing messages are disabled by default. Group admins can toggle them per chat with `/thumb on`, `/thumb off`, or `/settings`.

To change the global default for chats that have not set a preference:

- Set `DEFAULT_THUMBNAIL=True` (or `False`) in your `.env` / environment variables, or
- Edit `DEFAULT_THUMBNAIL` in `config.py`.

## Quick Start

```bash
pip install -r requirements.txt
bash start
```

## Credits

Developed by [NoxxOP](https://github.com/NoxxOP) (Nand Yaduwanshi)
Powered by [@ShrutiBots](https://t.me/ShrutiBots)
