"""Yash Project: temporary downloads for non-music YouTube videos."""
import asyncio
from dataclasses import dataclass, field
import json
import logging
import os
from pathlib import Path
import re
import shutil
import signal
import sys
import tempfile
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from aiohttp import web

LOG = logging.getLogger("yash-video-api")
VIDEO_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")


class DownloadError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def canonical_url(value):
    if not isinstance(value, str) or len(value) > 4096:
        raise web.HTTPBadRequest(text="A YouTube video URL is required")
    try:
        parsed = urlsplit(value.strip())
        port = parsed.port
    except ValueError:
        raise web.HTTPBadRequest(text="Invalid YouTube URL")
    if parsed.scheme not in ("https", "http") or parsed.username or parsed.password or port:
        raise web.HTTPBadRequest(text="Use a public YouTube video URL")
    host = (parsed.hostname or "").lower()
    parts = parsed.path.strip("/").split("/")
    if host in ("youtu.be", "www.youtu.be"):
        video_id = parts[0]
    elif host in ("youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"):
        video_id = parts[1] if len(parts) == 2 and parts[0] in ("shorts", "embed", "live") else parse_qs(parsed.query).get("v", [""])[0]
    else:
        raise web.HTTPBadRequest(text="Only YouTube video URLs are supported")
    if not VIDEO_ID.fullmatch(video_id):
        raise web.HTTPBadRequest(text="Invalid YouTube video ID")
    return f"https://www.youtube.com/watch?v={video_id}"


def validate_metadata(info, duration_limit):
    if "music" in {str(x).lower() for x in (info.get("categories") or [])}:
        raise DownloadError("unsupported_content", "This service accepts non-music videos")
    if info.get("is_live") or info.get("live_status") in ("is_live", "is_upcoming"):
        raise DownloadError("unsupported_content", "Live streams are not supported")
    duration = info.get("duration")
    if not isinstance(duration, (int, float)) or duration <= 0 or duration > duration_limit:
        raise DownloadError("duration_limit", "Video duration is unavailable or exceeds this service's limit")


async def command(*argv, timeout=180):
    process = await asyncio.create_subprocess_exec(
        *map(str, argv), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(process.wait(), 3)
        except asyncio.TimeoutError:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()
        raise
    if process.returncode:
        message = err.decode(errors="replace").lower()
        if "confirm" in message and "bot" in message:
            raise DownloadError("upstream_verification_required", "YouTube requires verification from this server")
        if "private video" in message or "not available" in message or "unavailable" in message:
            raise DownloadError("video_unavailable", "The video is unavailable to this server")
        if "requested format is not available" in message:
            raise DownloadError("format_unavailable", "No supported MP4 format is available")
        raise DownloadError("upstream_failed", "The upstream download failed")
    return out


async def verify_video(path, max_bytes):
    if not path.is_file() or not 0 < path.stat().st_size <= max_bytes:
        raise DownloadError("invalid_download", "The downloaded file is empty or exceeds the size limit")
    raw = await command("ffprobe", "-v", "error", "-show_entries", "stream=codec_type:format=duration", "-of", "json", path, timeout=20)
    info = json.loads(raw)
    if not any(s.get("codec_type") == "video" for s in info.get("streams", [])):
        raise DownloadError("invalid_download", "The downloaded file has no video stream")
    duration = float(info.get("format", {}).get("duration", 0))
    if duration <= 0:
        raise DownloadError("invalid_download", "The downloaded video has no valid duration")
    return duration


@dataclass
class Job:
    id: str
    url: str
    directory: Path
    status: str = "queued"
    title: str = ""
    error: dict | None = None
    path: Path | None = None
    touched: float = field(default_factory=time.monotonic)
    done: asyncio.Event = field(default_factory=asyncio.Event)


class YouTubeDownloader:
    def __init__(self, max_bytes, duration_limit):
        self.max_bytes, self.duration_limit = max_bytes, duration_limit

    async def download(self, job):
        base = [sys.executable, "-m", "yt_dlp", "--ignore-config", "--no-playlist", "--no-cache-dir",
                "--no-warnings", "--quiet", "--socket-timeout", "20", "--retries", "1",
                "--extractor-retries", "1", "--js-runtimes", "node"]
        if os.getenv("API_SYSTEM_CERTS") == "1":
            base += ["--compat-options", "no-certifi"]
        raw = await command(*base, "--dump-single-json", "--skip-download", job.url, timeout=75)
        info = json.loads(raw)
        validate_metadata(info, self.duration_limit)
        job.title = str(info.get("title") or info.get("id") or "video")[:300]
        await command(*base, "--max-filesize", str(self.max_bytes), "--no-progress",
                      "-f", "b[ext=mp4][height<=720]/bv[ext=mp4][height<=720]+ba[ext=m4a]",
                      "--merge-output-format", "mp4", "--remux-video", "mp4",
                      "-o", job.directory / "media.%(ext)s", job.url, timeout=180)
        return job.directory / "media.mp4"


class Downloads:
    def __init__(self, root, downloader=None, *, max_bytes=134217728, max_jobs=8, ttl=900, timeout=240):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.max_bytes, self.max_jobs, self.ttl, self.timeout = max_bytes, max_jobs, ttl, timeout
        self.downloader = downloader or YouTubeDownloader(max_bytes, 3600)
        self.jobs = {}
        self.queue = asyncio.Queue(maxsize=max_jobs)
        self.worker_task = self.cleaner_task = None

    def create(self, url):
        if len(self.jobs) >= self.max_jobs:
            raise web.HTTPServiceUnavailable(text="Download queue is full; retry later", headers={"Retry-After": "30"})
        if shutil.disk_usage(self.root).free < self.max_bytes * 3:
            raise web.HTTPInsufficientStorage(text="Not enough temporary storage")
        identity = uuid4().hex
        job = Job(identity, canonical_url(url), self.root / identity)
        self.jobs[identity] = job
        self.queue.put_nowait(job)
        return job

    async def worker(self):
        while True:
            job = await self.queue.get()
            try:
                job.directory.mkdir()
                job.status = "downloading"
                async with asyncio.timeout(self.timeout):
                    candidate = Path(await self.downloader.download(job)).resolve()
                    if not candidate.is_relative_to(job.directory.resolve()):
                        raise DownloadError("invalid_download", "Invalid output path")
                    await verify_video(candidate, self.max_bytes)
                job.path = candidate
                job.status = "ready"
            except asyncio.CancelledError:
                job.status = "failed"
                job.error = {"code": "server_stopping", "message": "Server is restarting"}
                raise
            except asyncio.TimeoutError:
                job.status = "failed"
                job.error = {"code": "upstream_timeout", "message": "The download timed out"}
            except DownloadError as exc:
                job.status = "failed"
                job.error = {"code": exc.code, "message": str(exc)}
            except Exception:
                job.status = "failed"
                job.error = {"code": "download_failed", "message": "The download could not be completed"}
            finally:
                job.touched = time.monotonic()
                job.done.set()
                self.queue.task_done()
                if job.status == "failed":
                    LOG.warning("Download %s failed: %s", job.id, job.error["code"])
                    shutil.rmtree(job.directory, ignore_errors=True)

    async def cleaner(self):
        while True:
            await asyncio.sleep(30)
            for identity, job in list(self.jobs.items()):
                if job.done.is_set() and time.monotonic() - job.touched > self.ttl:
                    shutil.rmtree(job.directory, ignore_errors=True)
                    self.jobs.pop(identity, None)

    async def start(self, app):
        self.worker_task = asyncio.create_task(self.worker())
        self.cleaner_task = asyncio.create_task(self.cleaner())

    async def close(self, app):
        for task in (self.worker_task, self.cleaner_task):
            task.cancel()
        await asyncio.gather(self.worker_task, self.cleaner_task, return_exceptions=True)


def job_json(job):
    return {"id": job.id, "status": job.status, "title": job.title,
            "status_url": f"/v1/downloads/{job.id}",
            "download_url": f"/v1/downloads/{job.id}/file" if job.status == "ready" else None,
            "error": job.error}


def create_app(downloads=None):
    downloads = downloads or Downloads(os.getenv("DOWNLOAD_DIR", tempfile.mkdtemp(prefix="yash-video-api-")))
    @web.middleware
    async def cors(request, handler):
        try:
            response = web.Response(status=204) if request.method == "OPTIONS" else await handler(request)
        except web.HTTPException as exc:
            response = web.Response(status=exc.status, headers=exc.headers, body=exc.body)
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, HEAD, POST, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Range"
        response.headers["Access-Control-Expose-Headers"] = "Location, Content-Disposition, Content-Length, Content-Range"
        return response
    app = web.Application(client_max_size=16384, middlewares=[cors])
    app.on_startup.append(downloads.start)
    app.on_cleanup.append(downloads.close)

    async def health(request):
        alive = not downloads.worker_task.done()
        return web.json_response({"service": "YASH VIDEO API", "status": "ok" if alive else "worker_failed",
                                  "worker_alive": alive,
                                  "download_readiness": "verify with a completed download job"}, status=200 if alive else 503)

    async def index(request):
        return web.json_response({"service": "YASH VIDEO API", "scope": "non-music YouTube videos",
            "create": "POST /v1/downloads with JSON {url: YouTube video URL}",
            "download": "GET /download?url=YouTube-video-URL",
            "limits": {"max_file_bytes": downloads.max_bytes, "max_duration_seconds": 3600,
                       "temporary_file_lifetime_seconds": downloads.ttl},
            "notes": "Files are served only after a completed download and FFprobe validation. YouTube may reject this server."})

    def find(request):
        job = downloads.jobs.get(request.match_info["id"])
        if job is None:
            raise web.HTTPNotFound(text="Download not found or expired")
        job.touched = time.monotonic()
        return job

    async def status(request):
        return web.json_response(job_json(find(request)))

    async def file_response(request):
        job = find(request)
        if job.status != "ready" or job.path is None or not job.path.is_file():
            return web.json_response(job_json(job), status=409)
        return web.FileResponse(job.path, headers={"Content-Type": "video/mp4",
                                "Content-Disposition": f'attachment; filename="{job.id}.mp4"',
                                "Cache-Control": "no-store"})

    async def create(request):
        if request.method == "POST":
            try:
                data = await request.json()
                url = data.get("url") if isinstance(data, dict) else None
            except (ValueError, TypeError):
                raise web.HTTPBadRequest(text="Send a JSON object with a url field")
        else:
            url = request.query.get("url")
        job = downloads.create(url)
        if request.method == "GET":
            try:
                await asyncio.wait_for(job.done.wait(), 20)
            except asyncio.TimeoutError:
                pass
            if job.status == "ready":
                raise web.HTTPSeeOther(location=f"/v1/downloads/{job.id}/file")
            if job.status == "failed":
                return web.json_response(job_json(job), status=502)
        return web.json_response(job_json(job), status=202, headers={"Location": f"/v1/downloads/{job.id}"})

    app.router.add_get("/", index)
    app.router.add_get("/health", health)
    app.router.add_post("/v1/downloads", create)
    app.router.add_get("/download", create)
    app.router.add_get("/v1/downloads/{id}", status)
    app.router.add_get("/v1/downloads/{id}/file", file_response)
    return app


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    web.run_app(create_app(), host="0.0.0.0", port=int(os.getenv("PORT", "10000")), access_log=None)
