"""Check download-before-play ordering with real media and a mocked VC transport."""
import os
from pathlib import Path
import subprocess
import sys
import textwrap
import unittest


class UploadedFilePlaybackTests(unittest.TestCase):
    def test_complete_download_required_before_vc_transport(self):
        root = Path(__file__).resolve().parents[1]
        env = dict(os.environ, API_ID="123", API_HASH="0" * 32, BOT_TOKEN="123:fixture",
                   OWNER_ID="123", LOGGER_ID="0", LOG_GROUP_ID="0",
                   MONGO_DB_URI="mongodb://127.0.0.1:27017", DISABLE_UPSTREAM_SYNC="1",
                   PERSIST_SESSION="0", PYTHONPATH=str(root))
        for suffix in ("", "2", "3", "4", "5"):
            env["STRING_SESSION" + suffix] = ""
        code = textwrap.dedent('''
            import asyncio, importlib, tempfile
            from contextlib import ExitStack
            from pathlib import Path
            from types import SimpleNamespace
            from unittest.mock import AsyncMock, patch
            import ShrutixMusic
            from strings import get_string

            async def check():
                play = importlib.import_module("ShrutixMusic.plugins.play.play")
                streaming = importlib.import_module("ShrutixMusic.utils.stream.stream")
                calls = importlib.import_module("ShrutixMusic.core.call")
                language = get_string("en")
                with tempfile.TemporaryDirectory() as folder:
                    source = Path(folder) / "silence.mp3"
                    process = await asyncio.create_subprocess_exec(
                        "ffmpeg", "-nostdin", "-loglevel", "error", "-f", "lavfi", "-i",
                        "anullsrc=r=16000:cl=mono", "-t", "0.2", "-c:a", "libmp3lame", str(source))
                    assert await process.wait() == 0
                    content = source.read_bytes()
                    final = Path(folder) / "download.mp3"
                    media = SimpleNamespace(file_size=len(content), duration=1,
                                            file_unique_id="fixture", file_name="fixture.mp3")
                    status = SimpleNamespace(id=1234, edit_text=AsyncMock(), chat=SimpleNamespace(id=-123))
                    message = SimpleNamespace(id=99, text="/playfile", command=["playfile"],
                        chat=SimpleNamespace(id=-123), from_user=SimpleNamespace(id=123, first_name="Fixture"),
                        link="https://t.me/c/123/99", reply_text=AsyncMock(return_value=status),
                        reply_to_message=SimpleNamespace(audio=media, voice=None, video=None, document=None))
                    events = []
                    mode = "ok"
                    async def download(reply, file_name, progress):
                        events.append("download-start")
                        Path(file_name).write_bytes(content[:10])
                        assert not final.exists()
                        await asyncio.sleep(0)
                        if mode == "fail":
                            raise OSError("fixture transfer failure")
                        if mode == "cancel":
                            raise asyncio.CancelledError()
                        Path(file_name).write_bytes(content if mode == "ok" else content[:10])
                        events.append("download-complete")
                        return file_name
                    async def voice_transport(assistant, chat_id, stream, strings):
                        assert final.read_bytes() == content
                        assert not list(Path(folder).glob("*.part"))
                        assert events == ["download-start", "download-complete"]
                        events.append("vc-play")
                    async def queue(*args, **kwargs):
                        streaming.db[-123] = [{}]
                    with ExitStack() as stack:
                        stack.enter_context(patch.object(ShrutixMusic.nand, "download_media", AsyncMock(side_effect=download)))
                        stack.enter_context(patch.object(ShrutixMusic.Telegram, "get_filepath", AsyncMock(return_value=str(final))))
                        stack.enter_context(patch.object(streaming, "is_active_chat", AsyncMock(return_value=False)))
                        stack.enter_context(patch.object(streaming, "put_queue", AsyncMock(side_effect=queue)))
                        stack.enter_context(patch.object(streaming, "send_now_playing_rich", AsyncMock(return_value=status)))
                        stack.enter_context(patch.object(streaming, "release_mystic", AsyncMock()))
                        stack.enter_context(patch.object(calls, "group_assistant", AsyncMock(return_value=object())))
                        stack.enter_context(patch.object(calls, "get_lang", AsyncMock(return_value="en")))
                        stack.enter_context(patch.object(calls, "add_active_chat", AsyncMock()))
                        stack.enter_context(patch.object(calls, "music_on", AsyncMock()))
                        stack.enter_context(patch.object(calls, "is_autoend", AsyncMock(return_value=False)))
                        transport = stack.enter_context(patch.object(calls.Shruti, "_assistant_join", AsyncMock(side_effect=voice_transport)))
                        await play._play_flow(None, message, language, -123, None, None, "Direct", None, None)
                        assert events == ["download-start", "download-complete", "vc-play"]
                        assert transport.await_count == 1
                        final.unlink()
                        for failure in ("fail", "short", "cancel"):
                            mode = failure
                            events.clear()
                            try:
                                await play._play_flow(None, message, language, -123, None, None, "Direct", None, None)
                            except asyncio.CancelledError:
                                assert failure == "cancel"
                            assert transport.await_count == 1
                            assert not final.exists()
                            assert not list(Path(folder).glob("*.part"))
                    print("PASS: download -> publish -> media validation -> VC transport; incomplete/failing/cancelled transfers never play")
            asyncio.get_event_loop().run_until_complete(check())
        ''')
        result = subprocess.run([sys.executable, "-c", code], cwd=root, env=env,
                                capture_output=True, text=True, timeout=45)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PASS: download -> publish", result.stdout)
