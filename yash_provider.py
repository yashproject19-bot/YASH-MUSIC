"""Yash Project provider adapters. No Telegram initialization on import."""
import asyncio
import logging
import os
import re
from urllib.parse import parse_qs, urlsplit

import aiohttp

SEARCH_URL = os.getenv("YASH_SEARCH_URL", "https://youtube.cyberxapi.workers.dev/search")
DOWNLOAD_URL = os.getenv("YASH_DOWNLOAD_URL", "https://vippanel12.site/AIODownloader/detor_api.php")
DOWNLOAD_KEY = os.getenv("YASH_DOWNLOAD_KEY", "FREE_30")
_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_LOGGER = logging.getLogger(__name__)


class ProviderError(RuntimeError):
    pass


def extract_id(source):
    text = str(source or "").strip()
    if _ID.fullmatch(text):
        return text
    parsed = urlsplit(text)
    host = (parsed.hostname or "").lower()
    if host in ("youtu.be", "www.youtu.be"):
        candidate = parsed.path.strip("/").split("/")[0]
    elif host in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"):
        bits = parsed.path.strip("/").split("/")
        candidate = bits[1] if len(bits) > 1 and bits[0] in ("shorts", "embed", "live") else parse_qs(parsed.query).get("v", [""])[0]
    else:
        return None
    return candidate if _ID.fullmatch(candidate) else None


def seconds(value):
    if isinstance(value, (int, float)):
        return max(0, int(value))
    try:
        parts = str(value).split(":")
        return sum(int(p) * 60 ** i for i, p in enumerate(reversed(parts)))
    except (ValueError, TypeError):
        return 0


def normalize_search(payload, limit=20):
    if not isinstance(payload, dict) or payload.get("ok") is False:
        raise ProviderError("Search API returned an error")
    items = payload.get("items")
    if not isinstance(items, list):
        raise ProviderError("Search API response is missing items")
    out = []
    seen = set()
    for item in items:
        if not isinstance(item, dict) or item.get("type", "video") != "video":
            continue
        vid = extract_id(item.get("videoId") or item.get("url"))
        if not vid or vid in seen:
            continue
        seen.add(vid)
        duration = None if item.get("isLive") else item.get("lengthText")
        out.append({
            "id": vid, "title": item.get("title") or "Untitled",
            "link": f"https://www.youtube.com/watch?v={vid}",
            "duration": duration,
            "thumbnails": item.get("thumbnails") or [{"url": item.get("thumbnail") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"}],
            "channel": {"name": item.get("channel") or "Unknown", "id": item.get("channelId"),
                        "link": f"https://www.youtube.com/channel/{item['channelId']}" if item.get("channelId") else "https://www.youtube.com"},
            "viewCount": {"short": item.get("views") or "Unknown"},
            "publishedTime": item.get("published") or "Unknown",
        })
        if len(out) >= limit:
            break
    return out


async def search(query, limit=20, timeout=20, *, videoid=False):
    # Cyberx's URL lookup accepts canonical watch URLs. Short links, Shorts URLs
    # and bare IDs otherwise use its text-search branch and can return no match.
    # An eleven-letter title is still a name. Internal callers identify a bare
    # video ID explicitly instead of treating every such word as an ID.
    query = str(query).strip()
    wanted = extract_id(query) if videoid or urlsplit(query).hostname else None
    if videoid and not wanted:
        raise ProviderError("Invalid video ID")
    lookup = f"https://www.youtube.com/watch?v={wanted}" if wanted else str(query).strip()
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout), trust_env=True) as session:
            for attempt in range(2):
                try:
                    async with session.get(SEARCH_URL, params={"q": lookup}) as response:
                        if response.status != 200:
                            if response.status in (429, 500, 502, 503, 504) and attempt == 0:
                                continue
                            raise ProviderError(f"Search API HTTP {response.status}")
                        payload = await response.json(content_type=None)
                        break
                except (asyncio.TimeoutError, aiohttp.ClientError):
                    if attempt:
                        raise ProviderError("Search API connection failed") from None
                except ValueError:
                    raise ProviderError("Search API returned invalid JSON") from None
    except ProviderError as exc:
        _LOGGER.warning("Search metadata failed [%s]: %s", "video-url" if wanted else "name", exc)
        raise
    results = normalize_search(payload, limit=50)
    if wanted:
        results = [r for r in results if r["id"] == wanted]
    if not results:
        _LOGGER.warning("Search metadata returned no matches [%s]", "video-url" if wanted else "name")
    return results[:limit]


class VideosSearch:
    """Compatibility interface used by existing bot commands."""
    def __init__(self, query, limit=20):
        self.query, self.limit = query, limit

    async def next(self):
        result = await search(self.query, self.limit)
        if not result:
            raise ProviderError("No matching video found")
        return {"result": result}


def download_params(video_id, kind):
    if not extract_id(video_id) or kind not in ("audio", "video"):
        raise ProviderError("Invalid video ID or media kind")
    return {"action": "ytmp3" if kind == "audio" else "ytmp4", "key": DOWNLOAD_KEY,
            "url": f"https://www.youtube.com/watch?v={extract_id(video_id)}"}


def media_url(payload, kind):
    """Accept explicit media fields; never pick thumbnails or developer links."""
    if not isinstance(payload, (dict, list)):
        return None
    if isinstance(payload, dict):
        if payload.get("status") is False or payload.get("success") is False or payload.get("ok") is False:
            raise ProviderError("Downloader API reported failure")
        keys = ("download_url", "downloadUrl", "download", "dlink", "audio_url", "audio", "mp3", "url", "link") if kind == "audio" else ("download_url", "downloadUrl", "download", "dlink", "video_url", "video", "mp4", "url", "link")
        for key in keys:
            value = payload.get(key)
            if isinstance(value, str):
                parsed = urlsplit(value)
                if parsed.scheme == "https" and parsed.hostname and not extract_id(value):
                    return value
        for key in ("data", "result", "downloads", "links", "formats") + keys:
            child = payload.get(key)
            if isinstance(child, (dict, list)):
                found = media_url(child, kind)
                if found:
                    return found
    else:
        for item in payload:
            found = media_url(item, kind)
            if found:
                return found
    return None


async def _media_response(session, url, params):
    for attempt in range(2):
        response = await session.get(url, params=params)
        if response.status in (500, 502, 503, 504) and attempt == 0:
            response.release()
            await asyncio.sleep(1)
            continue
        return response


async def fetch_media(session, video_id, kind, target, ensure_space, max_bytes):
    """Resolve JSON or direct media, then stream into an unpublished .part file."""
    request_url, params = DOWNLOAD_URL, download_params(video_id, kind)
    for _ in range(3):
        async with await _media_response(session, request_url, params) as response:
            if response.status != 200:
                raise ProviderError(f"Downloader HTTP {response.status}")
            content_type = response.headers.get("Content-Type", "").lower()
            if "json" in content_type:
                payload = await response.json(content_type=None)
                request_url = media_url(payload, kind)
                params = None
                if not request_url:
                    raise ProviderError("Downloader JSON contains no supported media URL")
                continue
            if not (content_type.startswith(("audio/", "video/")) or "application/octet-stream" in content_type):
                raise ProviderError("Downloader returned a non-media response")
            expected = response.content_length if not response.headers.get("Content-Encoding") else None
            if expected and expected > max_bytes:
                raise ProviderError("Media exceeds configured size limit")
            if not await asyncio.to_thread(ensure_space, expected or 0):
                raise ProviderError("Not enough disk space")
            size = 0
            with open(target, "wb") as handle:
                async for chunk in response.content.iter_chunked(131072):
                    size += len(chunk)
                    if size > max_bytes:
                        raise ProviderError("Media exceeds configured size limit")
                    handle.write(chunk)
            if not size or (expected and expected != size):
                raise ProviderError("Empty or incomplete media response")
            return
    raise ProviderError("Too many downloader JSON responses")


async def fetch_playable(session, video_id, kind, target, ensure_space, max_bytes):
    """Use the MP4 route plus FFmpeg if the MP3 extraction route fails."""
    try:
        await fetch_media(session, video_id, kind, target, ensure_space, max_bytes)
        return
    except ProviderError as exc:
        if kind != "audio" or str(exc) in ("Downloader HTTP 401", "Downloader HTTP 403", "Downloader HTTP 429",
                                           "Media exceeds configured size limit", "Not enough disk space"):
            raise
        _LOGGER.warning("MP3 extraction failed; trying MP4 audio conversion for %s", video_id)

    video_path = str(target) + ".fallback.mp4"
    process = None
    completed = False
    try:
        if os.path.exists(target):
            os.remove(target)
        await fetch_media(session, video_id, "video", video_path, ensure_space, max_bytes)
        # Reserve space for the second file while the downloaded MP4 still exists.
        if not await asyncio.to_thread(ensure_space, min(os.path.getsize(video_path), max_bytes)):
            raise ProviderError("Not enough disk space for audio conversion")
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-nostdin", "-hide_banner", "-loglevel", "error", "-y",
            "-i", video_path, "-vn", "-codec:a", "libmp3lame", "-b:a", "128k",
            "-f", "mp3", str(target), stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
        )
        await asyncio.wait_for(process.communicate(), timeout=90)
        if process.returncode != 0:
            raise ProviderError("MP4-to-audio conversion failed")
        size = os.path.getsize(target)
        if not size or size > max_bytes:
            raise ProviderError("Converted audio is empty or exceeds configured size limit")
        completed = True
    finally:
        if process is not None and process.returncode is None:
            process.kill()
            await process.wait()
        for path in (video_path,) if completed else (video_path, target):
            try:
                os.remove(path)
            except OSError:
                pass
