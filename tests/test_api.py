import asyncio
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from app import Downloads, DownloadError, canonical_url, create_app, validate_metadata

URL = "https://youtu.be/AbCdEfGhI00?si=fixture"


class FakeDownloader:
    def __init__(self, fixture):
        self.fixture = fixture
        self.gate = None
        self.mode = "ok"

    async def download(self, job):
        if self.gate is not None:
            await self.gate.wait()
        if self.mode == "blocked":
            raise DownloadError("upstream_verification_required", "YouTube requires verification from this server")
        if self.mode == "timeout":
            await asyncio.sleep(10)
        job.title = "Silent video fixture"
        target = job.directory / "media.mp4"
        if self.mode == "bad":
            target.write_bytes(b"This is not a video")
        else:
            shutil.copyfile(self.fixture, target)
        return target


class ValidationTests(unittest.TestCase):
    def test_youtube_url_forms_and_case(self):
        for value in (URL, "https://www.youtube.com/watch?v=AbCdEfGhI00&t=10",
                      "https://youtube.com/shorts/AbCdEfGhI00"):
            self.assertEqual(canonical_url(value), "https://www.youtube.com/watch?v=AbCdEfGhI00")

    def test_untrusted_urls_rejected(self):
        for value in (None, "http://127.0.0.1/", "https://youtube.com.evil.example/watch?v=AbCdEfGhI00",
                      "https://user@youtube.com/watch?v=AbCdEfGhI00", "https://youtube.com:abc/watch?v=AbCdEfGhI00",
                      "file:///etc/passwd", "https://youtube.com/watch?v=bad"):
            with self.subTest(url=value), self.assertRaises(web.HTTPBadRequest):
                canonical_url(value)

    def test_music_and_live_streams_rejected(self):
        for metadata in ({"categories": ["Music"], "duration": 30}, {"is_live": True, "duration": 30}, {"duration": 4000}):
            with self.assertRaises(DownloadError):
                validate_metadata(metadata, 3600)
        validate_metadata({"categories": ["Education"], "duration": 30}, 3600)


class APITests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture_dir = tempfile.TemporaryDirectory()
        cls.fixture = Path(cls.fixture_dir.name) / "silent.mp4"
        subprocess.run(["ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                        "color=c=black:s=32x32:r=5", "-t", "0.4", "-c:v", "mpeg4", str(cls.fixture)], check=True)

    @classmethod
    def tearDownClass(cls):
        cls.fixture_dir.cleanup()

    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.fake = FakeDownloader(self.fixture)
        self.downloads = Downloads(self.temp.name, self.fake)
        self.client = TestClient(TestServer(create_app(self.downloads)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.temp.cleanup()

    async def new_job(self):
        response = await self.client.post("/v1/downloads", json={"url": URL})
        self.assertEqual(response.status, 202)
        return await response.json()

    async def finished(self, identity):
        await asyncio.wait_for(self.downloads.jobs[identity].done.wait(), 5)
        response = await self.client.get(f"/v1/downloads/{identity}")
        return await response.json()

    async def test_complete_file_delivery_and_range(self):
        created = await self.new_job()
        result = await self.finished(created["id"])
        self.assertEqual(result["status"], "ready")
        response = await self.client.get(result["download_url"])
        self.assertEqual(response.status, 200)
        self.assertEqual(response.headers["Content-Type"], "video/mp4")
        self.assertEqual(await response.read(), self.fixture.read_bytes())
        partial = await self.client.get(result["download_url"], headers={"Range": "bytes=0-31"})
        self.assertEqual(partial.status, 206)
        self.assertEqual(await partial.read(), self.fixture.read_bytes()[:32])

    async def test_not_ready_file_never_returns_media(self):
        self.fake.gate = asyncio.Event()
        created = await self.new_job()
        response = await self.client.get(f"/v1/downloads/{created['id']}/file")
        self.assertEqual(response.status, 409)
        self.fake.gate.set()
        self.assertEqual((await self.finished(created["id"]))["status"], "ready")

    async def test_upstream_verification_failure_is_explicit(self):
        self.fake.mode = "blocked"
        created = await self.new_job()
        result = await self.finished(created["id"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["error"]["code"], "upstream_verification_required")
        self.assertIsNone(result["download_url"])
        self.assertFalse(self.downloads.jobs[created["id"]].directory.exists())

    async def test_invalid_file_cannot_be_published(self):
        self.fake.mode = "bad"
        created = await self.new_job()
        result = await self.finished(created["id"])
        self.assertEqual(result["status"], "failed")
        self.assertIsNone(result["download_url"])

    async def test_bounded_queue(self):
        self.downloads.max_jobs = 1
        self.fake.gate = asyncio.Event()
        created = await self.new_job()
        response = await self.client.post("/v1/downloads", json={"url": URL})
        self.assertEqual(response.status, 503)
        self.fake.gate.set()
        await self.finished(created["id"])

    async def test_timeout_cleans_partial_files(self):
        self.fake.mode = "timeout"
        self.downloads.timeout = 0.05
        created = await self.new_job()
        result = await self.finished(created["id"])
        self.assertEqual(result["error"]["code"], "upstream_timeout")
        self.assertFalse(self.downloads.jobs[created["id"]].directory.exists())

    async def test_dead_worker_fails_health_check(self):
        self.downloads.worker_task.cancel()
        await asyncio.gather(self.downloads.worker_task, return_exceptions=True)
        response = await self.client.get("/health")
        self.assertEqual(response.status, 503)

    async def test_invalid_request_and_expired_id(self):
        response = await self.client.post("/v1/downloads", json={"url": "http://localhost/private"})
        self.assertEqual(response.status, 400)
        missing = await self.client.get("/v1/downloads/not-a-job/file")
        self.assertEqual(missing.status, 404)

    async def test_browser_preflight_and_public_response_headers(self):
        response = await self.client.options("/v1/downloads", headers={"Origin": "https://example.com"})
        self.assertEqual(response.status, 204)
        self.assertEqual(response.headers["Access-Control-Allow-Origin"], "*")
        created = await self.client.post("/v1/downloads", json={"url": URL})
        self.assertEqual(created.headers["Access-Control-Allow-Origin"], "*")
        data = await created.json()
        await self.finished(data["id"])
