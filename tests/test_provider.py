import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import aiohttp
from aiohttp import web
import yash_provider as provider


class ProviderTests(unittest.TestCase):
    def test_urls(self):
        for value in ("abcdefghijk", "https://youtu.be/abcdefghijk?si=x",
                      "https://youtube.com/shorts/abcdefghijk", "https://www.youtube.com/watch?v=abcdefghijk&t=1"):
            self.assertEqual(provider.extract_id(value), "abcdefghijk")
        self.assertIsNone(provider.extract_id("https://evil.example/watch?v=abcdefghijk"))
        self.assertIsNone(provider.extract_id("../../etc/passwd"))

    def test_search_contract(self):
        payload = {"ok": True, "items": [{"type": "video", "videoId": "abcdefghijk", "title": "Fixture",
                    "lengthText": "1:02", "channel": "Fixture channel", "views": "1 view"}]}
        result = provider.normalize_search(payload)[0]
        self.assertEqual(result["channel"]["name"], "Fixture channel")
        self.assertEqual(provider.seconds(result["duration"]), 62)
        with self.assertRaises(provider.ProviderError):
            provider.normalize_search({"ok": False})

    def test_actions_and_json(self):
        self.assertEqual(provider.download_params("abcdefghijk", "audio")["action"], "ytmp3")
        self.assertEqual(provider.download_params("abcdefghijk", "video")["action"], "ytmp4")
        self.assertEqual(provider.media_url({"data": {"download_url": "https://cdn.example/file.mp3"}}, "audio"), "https://cdn.example/file.mp3")
        self.assertIsNone(provider.media_url({"thumbnail": "https://cdn.example/cover.jpg", "developer": {"url": "https://t.me/example"}}, "audio"))
        with self.assertRaises(provider.ProviderError):
            provider.media_url({"status": False, "url": "https://cdn.example/file"}, "audio")


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.mode = "json"
        self.params = None
        async def endpoint(request):
            self.params = dict(request.query)
            if self.mode == "error":
                return web.json_response({"status": False, "error": "fixture failure"})
            if self.mode == "html":
                return web.Response(text="<html>upstream error</html>", content_type="text/html")
            if self.mode == "json":
                return web.json_response({"data": {"download_url": self.base + "/media"}})
            return await media(request)
        async def media(request):
            # Arbitrary fixture bytes, not music.
            return web.Response(body=b"fixture-payload", content_type="audio/mpeg")
        app = web.Application()
        app.router.add_get("/download", endpoint)
        app.router.add_get("/media", media)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        self.base = f"http://127.0.0.1:{port}"
        self.tmp = tempfile.TemporaryDirectory()
        self.target = Path(self.tmp.name) / "media.part"
        self.patcher = patch.object(provider, "DOWNLOAD_URL", self.base + "/download")
        self.patcher.start()

    async def asyncTearDown(self):
        self.patcher.stop()
        self.tmp.cleanup()
        await self.runner.cleanup()

    async def test_direct_media(self):
        self.mode = "direct"
        async with aiohttp.ClientSession() as session:
            await provider.fetch_media(session, "abcdefghijk", "video", self.target, lambda _: True, 1000)
        self.assertEqual(self.target.read_bytes(), b"fixture-payload")
        self.assertEqual(self.params["action"], "ytmp4")

    async def test_json_media(self):
        # Production accepts HTTPS; local HTTP is restricted to this test fixture.
        original = provider.media_url
        def local_url(payload, kind):
            value = original({"download_url": "https://fixture.invalid/media"}, kind)
            self.assertTrue(value)
            return self.base + "/media"
        with patch.object(provider, "media_url", local_url):
            async with aiohttp.ClientSession() as session:
                await provider.fetch_media(session, "abcdefghijk", "audio", self.target, lambda _: True, 1000)
        self.assertEqual(self.target.read_bytes(), b"fixture-payload")

    async def test_error_json(self):
        self.mode = "error"
        async with aiohttp.ClientSession() as session:
            with self.assertRaises(provider.ProviderError):
                await provider.fetch_media(session, "abcdefghijk", "audio", self.target, lambda _: True, 1000)
        self.assertFalse(self.target.exists())

    async def test_html_rejected(self):
        self.mode = "html"
        async with aiohttp.ClientSession() as session:
            with self.assertRaises(provider.ProviderError):
                await provider.fetch_media(session, "abcdefghijk", "audio", self.target, lambda _: True, 1000)
        self.assertFalse(self.target.exists())

    async def test_size_and_disk_limits(self):
        self.mode = "direct"
        async with aiohttp.ClientSession() as session:
            for allowed, maximum in ((True, 3), (False, 1000)):
                with self.assertRaises(provider.ProviderError):
                    await provider.fetch_media(session, "abcdefghijk", "audio", self.target, lambda _: allowed, maximum)
        self.assertFalse(self.target.exists())
