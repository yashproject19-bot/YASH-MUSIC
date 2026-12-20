"""Owner-authorized music catalogue, with eligible Wikimedia audio fallback.

Use only recordings licensed for Telegram voice-chat streaming. The original
API is restored without changing persisted song IDs or the player interface.
"""
import asyncio
import math
import re
from urllib.parse import urlsplit, quote
import aiohttp
from commons_video import trusted, LICENSES

API = "https://commons.wikimedia.org/w/api.php"
API_BASE_URL = "https://jiosavanapiryden.vercel.app/api"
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

async def search_commons(query,limit=8):
    words=" ".join(re.findall(r"[^\W_]+",str(query)[:160],re.UNICODE))
    if not words: return []
    try:
        result=await _query({"generator":"search","gsrsearch":words+" music filetype:audio","gsrnamespace":6,"gsrlimit":25})
        # Search results never expose direct media URLs to menus or stored playlists.
        return [{k:v for k,v in track.items() if k!="url"} for track in result[:max(1,min(15,limit))]]
    except (aiohttp.ClientError,DownloadError,TimeoutError,ValueError):
        return []

async def get_commons_stream_url(video):
    if not re.fullmatch(r"commons:[1-9][0-9]{0,15}",str(video)):
        raise DownloadError("Invalid Wikimedia catalogue track ID.")
    results=await _query({"pageids":int(video.split(":",1)[1])})
    if not results:
        raise DownloadError("Track is no longer available under an eligible license.")
    return results[0]["url"]


# The owner confirmed permission to use the original API's catalogue.
def _valid_id(value):
    return isinstance(value,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,120}",value) is not None

def _cdn_url(raw, hosts):
    try:
        u=urlsplit(raw)
        if u.scheme!="https" or u.hostname not in hosts or u.username or u.password or u.port is not None:
            return None
        if len(raw)>8192 or not u.path.startswith("/") or any(ord(c)<32 for c in raw):
            return None
        return raw
    except (ValueError,TypeError,AttributeError):
        return None

MEDIA_HOSTS={"aac.saavncdn.com","h.saavncdn.com","c.saavncdn.com"}
IMAGE_HOSTS={"c.saavncdn.com","a.saavncdn.com","images.saavncdn.com"}

def _eligible(song):
    return isinstance(song,dict) and _valid_id(song.get("id")) and str(song.get("explicitContent",False)).lower() not in {"true","1","yes"}

def parse_original_track(song):
    if not _eligible(song):
        return None
    try:
        seconds=max(0,int(song.get("duration") or 0))
    except (ValueError,TypeError,OverflowError):
        seconds=0
    images=song.get("image") or []
    thumbnail=next((url for item in reversed(images) if isinstance(item,dict) and (url:=_cdn_url(item.get("url"),IMAGE_HOSTS))),"")
    artists=(song.get("artists") or {}).get("primary") or []
    artist=", ".join(str(a.get("name") or "") for a in artists if isinstance(a,dict))[:160]
    return {"id":song["id"],"title":str(song.get("name") or "Unknown")[:160],
            "duration":f"{seconds//60}:{seconds%60:02d}" if seconds else "Live",
            "thumbnail":thumbnail,"channel":artist or "Authorized music catalogue"}

def pick_stream(song, track_id):
    if not _eligible(song) or song.get("id")!=track_id:
        raise DownloadError("Track is unavailable or not eligible for playback.")
    allowed=[]
    for entry in song.get("downloadUrl") or []:
        if not isinstance(entry,dict):
            continue
        url=_cdn_url(entry.get("url"),MEDIA_HOSTS)
        if not url:
            continue
        quality=re.search(r"[0-9]+",str(entry.get("quality") or ""))
        allowed.append((int(quality.group()) if quality else 0,url))
    if not allowed:
        raise DownloadError("No supported media URL returned by the catalogue.")
    return max(allowed,key=lambda item:item[0])[1]

async def _original_json(path,params=None):
    # Only fixed API routes; redirects and arbitrary hosts are not accepted.
    try:
        async with _slots:
            async with aiohttp.ClientSession(headers={"Accept":"application/json","User-Agent":HEADERS["User-Agent"]},
                                             timeout=aiohttp.ClientTimeout(total=18),trust_env=True) as session:
                async with session.get(API_BASE_URL+path,params=params,allow_redirects=False) as response:
                    if response.status!=200:
                        raise DownloadError("Original audio catalogue unavailable.")
                    data=await response.json()
        if not isinstance(data,dict) or data.get("success") is not True:
            raise DownloadError("Original audio catalogue returned no result.")
        return data.get("data")
    except (aiohttp.ClientError,TimeoutError,ValueError) as exc:
        raise DownloadError("Original audio catalogue unavailable.") from exc

async def search_tracks(query,limit=8):
    query=str(query or "").strip()[:160]
    if not query:
        return []
    limit=max(1,min(15,int(limit)))
    try:
        data=await _original_json("/search/songs",{"query":query,"page":0,"limit":limit})
        if isinstance(data,dict):
            tracks=[track for song in (data.get("results") or []) if (track:=parse_original_track(song))]
            if tracks:
                return tracks[:limit]
    except (DownloadError,TypeError,AttributeError):
        pass
    # Keep the eligible public-domain catalogue as a secondary source.
    return await search_commons(query,limit)

async def search_track(query):
    tracks=await search_tracks(query,1)
    return tracks[0] if tracks else None

async def get_stream_url(video):
    if isinstance(video,str) and video.startswith("commons:"):
        return await get_commons_stream_url(video)
    if not _valid_id(video):
        raise DownloadError("Invalid catalogue ID.")
    data=await _original_json("/songs/"+quote(video,safe=""))
    if not isinstance(data,list):
        raise DownloadError("Unexpected catalogue response.")
    for song in data:
        if isinstance(song,dict) and song.get("id")==video:
            return pick_stream(song,video)
    raise DownloadError("Song not found in the catalogue.")

async def get_related_track(title,exclude_id=None,recent=None):
    excluded=set(recent or [])
    excluded.add(exclude_id)
    return next((track for track in await search_tracks(title,15) if track["id"] not in excluded),None)
