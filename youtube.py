"""Authorized audio catalogue. Wikimedia public-domain/CC0 tracks only by default.

The historic module name is preserved so playback, queue and playlist handlers
remain compatible. It does not use YouTube extraction or private music APIs.
"""
import asyncio
import math
import re
from urllib.parse import urlsplit
import aiohttp
from commons_video import trusted, LICENSES

API = "https://commons.wikimedia.org/w/api.php"
HEADERS = {"User-Agent":"YashMusic/1.0 (https://github.com/yashproject19-bot/YASH-MUSIC)"}
MIMES = {"audio/ogg","audio/mpeg","audio/wav","audio/x-wav","audio/flac","audio/webm","audio/midi","application/ogg","audio/mp4","audio/x-flac","audio/x-mpeg"}
MAX_BYTES = 30 * 1024 * 1024
MAX_SECONDS = 1200
_slots = asyncio.Semaphore(3)

class DownloadError(Exception):
    """Authorized audio could not be resolved."""

def parse_page(page):
    try:
        info = page["imageinfo"][0]
        metadata = info.get("extmetadata", {})
        license_name = str(metadata.get("LicenseShortName", {}).get("value","")).strip()
        if license_name.casefold() not in LICENSES:
            return None
        if metadata.get("Restrictions",{}).get("value") or str(metadata.get("Copyrighted",{}).get("value","")).casefold() == "true":
            return None
        if info.get("mime") not in MIMES or info.get("mediatype") not in ("AUDIO","SOUND","MULTIMEDIA"):
            return None
        size = int(info["size"])
        seconds = float(info.get("duration") or 0)
        if not 0 < size <= MAX_BYTES or not math.isfinite(seconds) or not 0 <= seconds <= MAX_SECONDS:
            return None
        url, source = info["url"], info["descriptionurl"]
        if not trusted(url,"upload.wikimedia.org") or not trusted(source,"commons.wikimedia.org"):
            return None
        pid = int(page["pageid"])
        if pid <= 0 or not urlsplit(url).path.startswith("/wikipedia/commons/"):
            return None
        minutes = int(seconds)
        title = str(page["title"]).removeprefix("File:").rsplit(".",1)[0].replace("_"," ")[:160]
        return {"id":"commons:"+str(pid),"title":title,"duration":f"{minutes//60}:{minutes%60:02d}" if minutes else "Live",
                "thumbnail":"","channel":"Wikimedia Commons • "+license_name,"source_page":source,"url":url}
    except (KeyError,IndexError,TypeError,ValueError,OverflowError,AttributeError):
        return None

async def _query(params):
    args = {"action":"query","format":"json","formatversion":2,"prop":"imageinfo",
            "iiprop":"url|size|mime|mediatype|extmetadata","iiextmetadatafilter":"LicenseShortName|Copyrighted|Restrictions",**params}
    async with _slots:
        async with aiohttp.ClientSession(headers=HEADERS, timeout=aiohttp.ClientTimeout(total=15)) as session:
            async with session.get(API,params=args,allow_redirects=False) as response:
                if response.status != 200:
                    raise DownloadError("Audio catalogue currently unavailable.")
                data=await response.json()
    if "error" in data:
        raise DownloadError("Audio catalogue currently unavailable.")
    return [track for page in sorted(data.get("query",{}).get("pages",[]),key=lambda x:x.get("index",0)) if (track:=parse_page(page))]

async def search_tracks(query,limit=8):
    words=" ".join(re.findall(r"[^\W_]+",str(query)[:160],re.UNICODE))
    if not words: return []
    try:
        result=await _query({"generator":"search","gsrsearch":words+" music filetype:audio","gsrnamespace":6,"gsrlimit":25})
        # Search results never expose direct media URLs to menus or stored playlists.
        return [{k:v for k,v in track.items() if k!="url"} for track in result[:max(1,min(15,limit))]]
    except (aiohttp.ClientError,DownloadError,TimeoutError,ValueError):
        return []

async def search_track(query):
    results=await search_tracks(query,1)
    return results[0] if results else None

async def get_stream_url(video):
    if not re.fullmatch(r"commons:[1-9][0-9]{0,15}",str(video)):
        raise DownloadError("Track is not in the authorized audio catalogue. Create a new playlist.")
    results=await _query({"pageids":int(video.split(":",1)[1])})
    if not results:
        raise DownloadError("Track is no longer available under an eligible license.")
    return results[0]["url"]

async def get_related_track(title,exclude_id=None,recent=None):
    excluded=set(recent or [])
    excluded.add(exclude_id)
    return next((track for track in await search_tracks(title,15) if track["id"] not in excluded),None)
