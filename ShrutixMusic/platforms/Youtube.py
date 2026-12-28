import asyncio
import os
import re
from typing import Union
import yt_dlp
from pyrogram.enums import MessageEntityType
from pyrogram.types import Message
from py_yt import Playlist
import aiohttp
import time
from urllib.parse import urlencode
from uuid import uuid4

from ShrutixMusic.logging import LOGGER
from ShrutixMusic.core.storage import ensure_space, free_bytes, is_enospc, reclaim
from ShrutixMusic.core.error_logger import (
    format_report,
    key_state,
    mask,
    remember_failure,
    send_log,
)

from yash_provider import (ProviderError, VideosSearch, extract_id, fetch_playable, search, seconds)

DOWNLOAD_DIR = "downloads"


def _remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _env_dir(name: str) -> str:
    value = os.environ.get(name, "").strip()
    return os.path.abspath(os.path.expanduser(value)) if value else ""


AUDIO_DOWNLOAD_PATH = _env_dir("AUDIO_DOWNLOAD_PATH")
VIDEO_DOWNLOAD_PATH = _env_dir("VIDEO_DOWNLOAD_PATH")
AUDIO_EXTENSIONS = ("webm", "m4a", "mp3", "ogg")
VIDEO_EXTENSIONS = ("mp4", "mkv", "webm")


def is_external_path(path) -> bool:
    if not path:
        return False
    full = os.path.abspath(str(path))
    for base in (AUDIO_DOWNLOAD_PATH, VIDEO_DOWNLOAD_PATH):
        if base and full.startswith(base + os.sep):
            return True
    return False


def _find_external(directory: str, video_id: str, extensions, resp=None):
    names = []
    if resp is not None:
        disposition = resp.content_disposition
        if disposition and disposition.filename:
            name = os.path.basename(disposition.filename)
            if name.startswith(video_id + "."):
                names.append(name)
    names.extend(f"{video_id}.{ext}" for ext in extensions)
    for name in names:
        path = os.path.join(directory, name)
        if os.path.isfile(path) and os.path.getsize(path) > 0:
            return path
    return None


def time_to_seconds(time):
    stringt = str(time)
    return sum(int(x) * 60 ** i for i, x in enumerate(reversed(stringt.split(":"))))


_extract_id = extract_id


def _cached_path(video_id: str, kind: str):
    is_audio = kind == "audio"
    external = AUDIO_DOWNLOAD_PATH if is_audio else VIDEO_DOWNLOAD_PATH
    extensions = AUDIO_EXTENSIONS if is_audio else VIDEO_EXTENSIONS
    if external:
        found = _find_external(external, video_id, extensions)
        if found:
            return found
    path = os.path.join(DOWNLOAD_DIR, f"{video_id}.{'mp3' if is_audio else 'mp4'}")
    if os.path.exists(path) and os.path.getsize(path) > 0:
        return path
    return None


def prefetch_live(source, video=False):
    # The supplied providers expose downloads, not the old live-stream API.
    return


_download_locks = {}


async def _download_media(link: str, kind: str, timeout: int, allow_live: bool = False):
    video_id = _extract_id(link)
    if not video_id:
        remember_failure(str(link), {"stage": "validate", "reason": "Invalid YouTube video ID"})
        return None
    key = (video_id, kind)
    lock, users = _download_locks.get(key, (asyncio.Lock(), 0))
    _download_locks[key] = (lock, users + 1)
    try:
        async with lock:
            cached = _cached_path(video_id, kind)
            if cached:
                return cached
            os.makedirs(DOWNLOAD_DIR, exist_ok=True)
            file_path = os.path.join(DOWNLOAD_DIR, f"{video_id}.{'mp3' if kind == 'audio' else 'mp4'}")
            temp_path = f"{file_path}.{uuid4().hex[:8]}.part"
            max_bytes = int(os.getenv("YASH_MAX_DOWNLOAD_BYTES", "536870912"))
            try:
                async with aiohttp.ClientSession(
                    timeout=aiohttp.ClientTimeout(total=timeout, sock_connect=15), trust_env=True
                ) as session:
                    await asyncio.wait_for(
                        fetch_playable(session, video_id, kind, temp_path, ensure_space, max_bytes),
                        timeout=timeout,
                    )
                os.replace(temp_path, file_path)
                return file_path
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                # Network exceptions can contain API keys and signed URLs.
                reason = str(exc) if isinstance(exc, ProviderError) else type(exc).__name__
                LOGGER(__name__).warning("%s download failed for %s: %s", kind, video_id, reason)
                remember_failure(video_id, {"stage": "download", "type": kind,
                                           "reason": reason})
                return None
            finally:
                _remove_quietly(temp_path)
    finally:
        _, users = _download_locks[key]
        if users == 1:
            _download_locks.pop(key, None)
        else:
            _download_locks[key] = (lock, users - 1)


async def download_song(link: str, allow_live: bool = False) -> str:
    return await _download_media(link, "audio", 300, allow_live)


async def download_video(link: str, allow_live: bool = False) -> str:
    return await _download_media(link, "video", 600, allow_live)


async def get_autoplay(video_id, timeout=20, retries=3, seed_id=None):
    # Search-based suggestions replace the previous provider's /autoplay endpoint.
    try:
        source = await search(video_id, limit=1, timeout=timeout, videoid=True)
        if not source:
            return []
        results = await search(source[0]["title"], limit=12, timeout=timeout)
        return [{"video_id": r["id"], "title": r["title"], "duration": seconds(r["duration"])}
                for r in results if r["id"] not in (video_id, seed_id) and r["duration"]]
    except Exception:
        return []


class YouTubeAPI:
    def __init__(self):
        self.base = "https://www.youtube.com/watch?v="
        self.regex = r"(?:youtube\.com|youtu\.be)"
        self.status = "https://www.youtube.com/oembed?url="
        self.listbase = "https://youtube.com/playlist?list="
        self.reg = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")

    async def exists(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        return bool(re.search(self.regex, link))

    async def url(self, message_1: Message) -> Union[str, None]:
        messages = [message_1]
        if message_1.reply_to_message:
            messages.append(message_1.reply_to_message)
        for message in messages:
            if message.entities:
                for entity in message.entities:
                    if entity.type == MessageEntityType.URL:
                        text = message.text or message.caption
                        return text[entity.offset: entity.offset + entity.length]
            elif message.caption_entities:
                for entity in message.caption_entities:
                    if entity.type == MessageEntityType.TEXT_LINK:
                        return entity.url
        return None

    async def details(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        results = VideosSearch(link, limit=1)
        for result in (await results.next())["result"]:
            title = result["title"]
            duration_min = result["duration"]
            thumbnail = result["thumbnails"][0]["url"].split("?")[0]
            vidid = result["id"]
            duration_sec = int(time_to_seconds(duration_min)) if duration_min else 0
        return title, duration_min, duration_sec, thumbnail, vidid

    async def title(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        results = VideosSearch(link, limit=1)
        for result in (await results.next())["result"]:
            return result["title"]

    async def duration(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        results = VideosSearch(link, limit=1)
        for result in (await results.next())["result"]:
            return result["duration"]

    async def thumbnail(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        results = VideosSearch(link, limit=1)
        for result in (await results.next())["result"]:
            return result["thumbnails"][0]["url"].split("?")[0]

    async def video(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        try:
            downloaded_file = await download_video(link, allow_live=True)
            if downloaded_file:
                return 1, downloaded_file
            return 0, "Video download failed"
        except Exception as e:
            return 0, f"Video download error: {e}"

    def prefetch(self, source, video=False):
        prefetch_live(source, video)

    async def local(self, vidid: str, video: bool = False):
        link = self.base + vidid
        try:
            if video:
                return await download_video(link, allow_live=False)
            return await download_song(link, allow_live=False)
        except Exception:
            return None

    async def playlist(self, link, limit, user_id, videoid: Union[bool, str] = None):
        if videoid:
            link = self.listbase + link
        if "&" in link:
            link = link.split("&")[0]
        try:
            plist = await Playlist.get(link)
        except Exception:
            return []
        videos = plist.get("videos") or []
        ids = []
        for data in videos[:limit]:
            if not data:
                continue
            vid = data.get("id")
            if not vid:
                continue
            ids.append(vid)
        return ids

    async def track(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        results = VideosSearch(link, limit=1)
        for result in (await results.next())["result"]:
            title = result["title"]
            duration_min = result["duration"]
            vidid = result["id"]
            yturl = result["link"]
            thumbnail = result["thumbnails"][0]["url"].split("?")[0]
        track_details = {
            "title": title,
            "link": yturl,
            "vidid": vidid,
            "duration_min": duration_min,
            "thumb": thumbnail,
        }
        return track_details, vidid

    async def formats(self, link: str, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        ytdl_opts = {"quiet": True}
        ydl = yt_dlp.YoutubeDL(ytdl_opts)
        with ydl:
            formats_available = []
            r = ydl.extract_info(link, download=False)
            for format in r["formats"]:
                try:
                    if "dash" not in str(format["format"]).lower():
                        formats_available.append(
                            {
                                "format": format["format"],
                                "filesize": format.get("filesize"),
                                "format_id": format["format_id"],
                                "ext": format["ext"],
                                "format_note": format["format_note"],
                                "yturl": link,
                            }
                        )
                except Exception:
                    continue
        return formats_available, link

    async def slider(self, link: str, query_type: int, videoid: Union[bool, str] = None):
        if videoid:
            link = self.base + link
        if "&" in link:
            link = link.split("&")[0]
        a = VideosSearch(link, limit=10)
        result = (await a.next()).get("result")
        query_type = int(query_type) % len(result)
        title = result[query_type]["title"]
        duration_min = result[query_type]["duration"]
        vidid = result[query_type]["id"]
        thumbnail = result[query_type]["thumbnails"][0]["url"].split("?")[0]
        return title, duration_min, thumbnail, vidid

    async def download(
        self,
        link: str,
        mystic,
        video: Union[bool, str] = None,
        videoid: Union[bool, str] = None,
        songaudio: Union[bool, str] = None,
        songvideo: Union[bool, str] = None,
        format_id: Union[bool, str] = None,
        title: Union[bool, str] = None,
        live: Union[bool, None] = None,
    ) -> str:
        if videoid:
            link = self.base + link
        if live is None:
            allow_live = mystic is not None and not songaudio and not songvideo
        else:
            allow_live = bool(live)
        try:
            if video:
                downloaded_file = await download_video(link, allow_live)
            else:
                downloaded_file = await download_song(link, allow_live)
            if downloaded_file:
                return downloaded_file, True
            return None, False
        except Exception:
            return None, False


YouTube = YouTubeAPI()
