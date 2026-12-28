import tempfile
import unittest
import asyncio
import shutil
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
        self.assertIn("link", result["channel"])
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
        self.download_requests = 0
        self.search_requests = 0
        async def endpoint(request):
            self.download_requests += 1
            self.params = dict(request.query)
            if self.mode == "transient" and self.download_requests == 1:
                return web.json_response({"status": False}, status=502)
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
        async def search(request):
            self.search_requests += 1
            if self.mode == "search-transient" and self.search_requests == 1:
                return web.json_response({"ok": False}, status=503)
            self.search_query = request.query.get("q")
            # Reproduce Cyberx: noncanonical URLs and bare IDs are not URL lookups.
            good = self.search_query in ("Fixture name", "photography", "https://www.youtube.com/watch?v=abcdefghijk")
            items = [{"type": "video", "videoId": "abcdefghijk", "title": "Fixture name",
                      "lengthText": "0:19", "channel": "Fixture channel", "channelId": "UCfixture"}] if good else []
            return web.json_response({"ok": True, "items": items})
        app = web.Application()
        app.router.add_get("/download", endpoint)
        app.router.add_get("/media", media)
        app.router.add_get("/search", search)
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
        self.search_patcher = patch.object(provider, "SEARCH_URL", self.base + "/search")
        self.search_patcher.start()

    async def asyncTearDown(self):
        self.patcher.stop()
        self.search_patcher.stop()
        self.tmp.cleanup()
        await self.runner.cleanup()

    async def test_direct_media(self):
        self.mode = "direct"
        async with aiohttp.ClientSession() as session:
            await provider.fetch_media(session, "abcdefghijk", "video", self.target, lambda _: True, 1000)
        self.assertEqual(self.target.read_bytes(), b"fixture-payload")
        self.assertEqual(self.params["action"], "ytmp4")

    async def test_temporary_provider_error_is_retried(self):
        self.mode = "transient"
        async with aiohttp.ClientSession() as session:
            await provider.fetch_media(session, "abcdefghijk", "video", self.target, lambda _: True, 1000)
        self.assertEqual(self.download_requests, 2)
        self.assertEqual(self.target.read_bytes(), b"fixture-payload")

    async def test_temporary_search_error_is_retried(self):
        self.mode = "search-transient"
        results = await provider.search("Fixture name", limit=1)
        self.assertEqual(results[0]["id"], "abcdefghijk")
        self.assertEqual(self.search_requests, 2)

    async def test_all_link_forms_use_canonical_lookup(self):
        for query in ("abcdefghijk", "https://youtu.be/abcdefghijk?si=fixture",
                      "https://youtube.com/shorts/abcdefghijk?si=x", "https://youtube.com/live/abcdefghijk",
                      "https://m.youtube.com/watch?v=abcdefghijk&t=12"):
            with self.subTest(query=query):
                items = await provider.search(query, limit=1, videoid=(query == "abcdefghijk"))
                self.assertEqual(items[0]["id"], "abcdefghijk")
                self.assertEqual(self.search_query, "https://www.youtube.com/watch?v=abcdefghijk")

    async def test_eleven_letter_title_is_searched_by_name(self):
        items = await provider.search("photography", limit=1)
        self.assertEqual(self.search_query, "photography")
        self.assertEqual(items[0]["id"], "abcdefghijk")

    async def test_name_search_then_both_download_actions(self):
        self.mode = "direct"
        item = (await provider.search("Fixture name", limit=1))[0]
        self.assertEqual(self.search_query, "Fixture name")
        async with aiohttp.ClientSession() as session:
            for kind, action in (("audio", "ytmp3"), ("video", "ytmp4")):
                await provider.fetch_media(session, item["id"], kind, self.target, lambda _: True, 1000)
                self.assertEqual(self.params["action"], action)
                self.assertEqual(self.params["url"], item["link"])

    async def test_short_link_then_both_download_actions(self):
        self.mode = "direct"
        item = (await provider.search("https://youtu.be/abcdefghijk?si=x", limit=1))[0]
        async with aiohttp.ClientSession() as session:
            for kind, action in (("audio", "ytmp3"), ("video", "ytmp4")):
                await provider.fetch_media(session, item["id"], kind, self.target, lambda _: True, 1000)
                self.assertEqual(self.params["action"], action)
                self.assertEqual(self.params["url"], "https://www.youtube.com/watch?v=abcdefghijk")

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

    async def test_audio_fallback_transcodes_and_cleans_video(self):
        silent = Path(self.tmp.name) / "silent.mp4"
        process = await asyncio.create_subprocess_exec(
            "ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
            "anullsrc=r=16000:cl=mono", "-t", "0.1", "-c:a", "aac", str(silent),
        )
        self.assertEqual(await process.wait(), 0)
        calls = []
        async def upstream(session, video_id, kind, target, ensure_space, max_bytes):
            calls.append(kind)
            if kind == "audio":
                raise provider.ProviderError("Downloader HTTP 502")
            shutil.copyfile(silent, target)
        with patch.object(provider, "fetch_media", upstream):
            await provider.fetch_playable(None, "abcdefghijk", "audio", self.target, lambda _: True, 100000)
        self.assertEqual(calls, ["audio", "video"])
        self.assertGreater(self.target.stat().st_size, 0)
        self.assertFalse(Path(str(self.target) + ".fallback.mp4").exists())
        probe = await asyncio.create_subprocess_exec(
            "ffprobe", "-v", "error", "-show_entries", "format=format_name", "-of", "csv=p=0", str(self.target),
            stdout=asyncio.subprocess.PIPE,
        )
        stdout, _ = await probe.communicate()
        self.assertEqual(probe.returncode, 0)
        self.assertEqual(stdout.strip(), b"mp3")

    async def test_audio_quota_failure_does_not_double_request(self):
        calls = []
        async def upstream(*args):
            calls.append(args[2])
            raise provider.ProviderError("Downloader HTTP 429")
        with patch.object(provider, "fetch_media", upstream):
            with self.assertRaises(provider.ProviderError):
                await provider.fetch_playable(None, "abcdefghijk", "audio", self.target, lambda _: True, 1000)
        self.assertEqual(calls, ["audio"])
