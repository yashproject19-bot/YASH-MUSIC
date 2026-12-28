"""Exercise real bot metadata consumers without Telegram login or external media."""
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest


class BotSearchIntegrationTests(unittest.TestCase):
    def test_track_details_inline_and_short_result_navigation(self):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, API_ID="123", API_HASH="0" * 32,
                   BOT_TOKEN="123:fixture", OWNER_ID="123", LOGGER_ID="0", LOG_GROUP_ID="0",
                   MONGO_DB_URI="mongodb://127.0.0.1:27017", DISABLE_UPSTREAM_SYNC="1",
                   PERSIST_SESSION="0", PYTHONPATH=str(root))
        for suffix in ("", "2", "3", "4", "5"):
            env["STRING_SESSION" + suffix] = ""
        code = textwrap.dedent('''
            import asyncio
            import importlib
            from types import SimpleNamespace
            from unittest.mock import AsyncMock, patch
            from aiohttp import web
            import ShrutixMusic
            import yash_provider

            async def check():
                queries = []
                video_id = "AbCdEfGhI00"
                canonical = "https://www.youtube.com/watch?v=" + video_id
                async def search(request):
                    query = request.query.get("q")
                    queries.append(query)
                    accepted = query in ("Doraemon", "photography", canonical)
                    items = [{"type": "video", "videoId": "AbCdEfGhI0" + str(i),
                              "title": "Fixture " + str(i), "lengthText": "1:02",
                              "channel": "Fixture channel", "channelId": "UCfixture",
                              "thumbnail": "https://example.invalid/thumbnail.jpg"}
                             for i in range(3)] if accepted else []
                    return web.json_response({"ok": True, "items": items})
                app = web.Application()
                app.router.add_get("/search", search)
                runner = web.AppRunner(app)
                await runner.setup()
                site = web.TCPSite(runner, "127.0.0.1", 0)
                await site.start()
                port = site._server.sockets[0].getsockname()[1]
                inline = importlib.import_module("ShrutixMusic.plugins.bot.inline")
                try:
                    with patch.object(yash_provider, "SEARCH_URL", f"http://127.0.0.1:{port}/search"):
                        track, found_id = await ShrutixMusic.YouTube.track("Doraemon")
                        assert found_id == video_id
                        assert track["link"] == canonical
                        assert track["duration_min"] == "1:02"
                        short = f"https://youtu.be/{video_id}?si=fixture"
                        details = await ShrutixMusic.YouTube.details(short)
                        assert details[2] == 62 and details[4] == video_id
                        await ShrutixMusic.YouTube.track("photography")
                        assert queries[-1] == "photography"
                        client = SimpleNamespace(answer_inline_query=AsyncMock())
                        with patch.object(ShrutixMusic.nand, "name", "YASH MUSIC"):
                            await inline.inline_query_handler(client, SimpleNamespace(query=short, id="fixture"))
                        assert queries[-1] == canonical
                        assert len(client.answer_inline_query.call_args.kwargs["results"]) == 1
                        selected = await ShrutixMusic.YouTube.slider("Doraemon", 9)
                        assert selected[3] == video_id
                        print("PASS: bot track, short-link details, name search, inline search and navigation")
                finally:
                    await runner.cleanup()
            asyncio.get_event_loop().run_until_complete(check())
        ''')
        result = subprocess.run([sys.executable, "-c", code], cwd=root, env=env,
                                text=True, capture_output=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PASS: bot track", result.stdout)
