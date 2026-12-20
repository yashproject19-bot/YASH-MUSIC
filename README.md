# YASH MUSIC · YASH PROJECT

Original voice-chat music bot rebranded from the user's Ananya Music backup.
V1.0.0 retains queue, audio/video playback, personal playlists, DJ permissions,
group settings, owner monitor, and live progress. Text menus use native rich
message blocks with colored in-body buttons; older clients fall back to inline
buttons. No old personal owner links or old bot credentials are included.

## Render free web service (Docker)

- Dockerfile installs FFmpeg and the existing Telegram voice-call dependencies.
- Start command: `python3 launcher.py`, port supplied by Render, health `/health`.
- Unconfigured service exposes only a safe setup status. After configuring
  credentials in Render Environment, redeploy. Never commit actual values.
- Free web service may suspend when inactive; no always-on guarantee.
- Use a dedicated authorized assistant session; never run one session on multiple servers.

Required variables (see `sample.env`): BOT_TOKEN (new BotFather token), API_ID,
API_HASH, STRING_SESSION (assistant account session), MONGO_DB_URI (dedicated
least-privilege database account), OWNER_ID (numeric owner ID).
ASSISTANT_USERNAME is recommended. MONGO_DB_NAME defaults to YashMusicDB.
SUPPORT_URL defaults to @YashProjectSupportBot. Optional CHANNEL_URL and LOG_GROUP_ID.

## Usage

Add the bot and assistant account to a group you manage, start a voice chat,
then use /play, /search, /playfile (reply to authorized audio, admin), /vplay
(reply to authorized video, admin) or /vsearch. /start and /help contain rich
category menus. Use /playlist, /addplaylist, /appendplaylist, /myplaylists,
/delplaylist, /player, /queue, /shuffle, /loop, /pause, /resume, /skip, /stop.
Admins can manage DJ mode and authorized DJs; owner can view live stats with /ping.

The default online catalogue uses Wikimedia Commons recordings marked public
domain or CC0 only, with source and license displayed. User-supplied media
must be authorized. Existing owner-registered videos and authorized uploads
are supported. The previous unverified commercial music source is not enabled;
old catalogue track IDs cannot play on the new source and must be recreated.
No automatic copying of old users or database records.

## Tests

`python -m compileall -q . && python -m unittest discover -s tests -v`
Docker builds run the suite. Offline tests cannot demonstrate live VC playback.
