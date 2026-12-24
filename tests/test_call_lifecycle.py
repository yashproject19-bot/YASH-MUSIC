import ast
import asyncio
from pathlib import Path
import types
import unittest
from unittest.mock import AsyncMock, Mock
import music_queue as q
from call_lifecycle import detach_local_call, install_terminal_status_cleanup, terminal_call_error

class Cache(dict):
    def pop(self,key): return super().pop(key,None)

def engine(result="OK"):
    return types.SimpleNamespace(_call_holder=types.SimpleNamespace(remove_call=Mock()),
        _cache_user_peer=Cache({1:object(),2:object()}),
        _binding=types.SimpleNamespace(send=AsyncMock()),
        _set_video_call_status=AsyncMock(return_value={"result":result}))

class LifecycleTests(unittest.IsolatedAsyncioTestCase):
    async def test_ended_remote_call_stops_native_pipe_without_remote_lookup(self):
        e=engine()
        await detach_local_call(e,1)
        e._call_holder.remove_call.assert_called_once_with(1)
        self.assertNotIn(1,e._cache_user_peer)
        self.assertIn(2,e._cache_user_peer)
        e._binding.send.assert_awaited_once_with(
            {"action":"leave_call","chat_id":1,"type":"closed_voice_chat"})

    async def test_terminal_status_starts_cleanup(self):
        e=engine("Telegram says: [400 GROUPCALL_FORBIDDEN]")
        done=AsyncMock()
        install_terminal_status_cleanup(e,done)
        result=await e._set_video_call_status({"chat_id":"1"})
        await asyncio.gather(*e._yash_cleanup_tasks)
        done.assert_awaited_once_with(1)
        self.assertIn("GROUPCALL_FORBIDDEN",result["result"])

    async def test_duplicate_errors_coalesce(self):
        e=engine("PARTICIPANT_JOIN_MISSING")
        gate=asyncio.Event()
        async def finish(cid): await gate.wait()
        done=AsyncMock(side_effect=finish)
        install_terminal_status_cleanup(e,done)
        for _ in range(10): await e._set_video_call_status({"chat_id":1})
        await asyncio.sleep(0)
        self.assertEqual(done.await_count,1)
        gate.set()
        await asyncio.gather(*e._yash_cleanup_tasks)

    async def test_transient_provider_error_does_not_stop_music(self):
        for value in ["OK","RPC_CALL_FAIL","FLOOD_WAIT_30"]:
            e=engine(value);done=AsyncMock()
            install_terminal_status_cleanup(e,done)
            await e._set_video_call_status({"chat_id":1})
            self.assertFalse(e._yash_cleanup_tasks)
            done.assert_not_called()

    async def test_real_chat_cleanup_is_scoped_and_releases_queue(self):
        source=ast.parse(Path("play.py").read_text())
        node=next(n for n in source.body if isinstance(n,ast.AsyncFunctionDef) and n.name=="_finish_closed_chat")
        progress=types.SimpleNamespace(clear=Mock())
        detach=AsyncMock()
        sleepers={1:Mock(),2:Mock()}
        cards={1:123,2:456}
        ns={"asyncio":asyncio,"_chat_locks":{},"q":q,"progress":progress,
            "_active_cards":cards,"_sleep_tasks":sleepers,
            "detach_local_call":detach,"call_py":object(),"LOGGER":Mock()}
        exec(compile(ast.Module(body=[node],type_ignores=[]),"play.py","exec"),ns)
        q.set_now_playing(1,{"id":"first"})
        q.push(1,{"id":"next"})
        q.toggle_loop(1)
        q.set_now_playing(2,{"id":"other"})
        timer=sleepers[1]
        await ns["_finish_closed_chat"](1)
        self.assertFalse(q.is_playing(1))
        self.assertEqual(q.get_queue(1),[])
        self.assertFalse(q.is_looping(1))
        self.assertEqual(q.get_now_playing(2)["id"],"other")
        self.assertNotIn(1,cards)
        self.assertEqual(cards[2],456)
        progress.clear.assert_called_once_with(1)
        timer.cancel.assert_called_once()
        detach.assert_awaited_once()
        q.clear(2)

    async def test_all_close_leave_kick_hooks_registered(self):
        source=ast.parse(Path("play.py").read_text())
        names=set()
        for n in source.body:
            if isinstance(n,ast.AsyncFunctionDef):
                for d in n.decorator_list:
                    if isinstance(d,ast.Call) and isinstance(d.func,ast.Attribute):
                        if isinstance(d.func.value,ast.Name) and d.func.value.id=="call_py":
                            names.add(d.func.attr)
        self.assertTrue({"on_closed_voice_chat","on_left","on_kicked"}.issubset(names))

    async def test_stream_threads_bounded_without_changing_source(self):
        source=ast.parse(Path("play.py").read_text())
        node=next(n for n in source.body if isinstance(n,ast.FunctionDef) and n.name=="_stream")
        factory=Mock()
        ns={"AudioPiped":factory,"AudioVideoPiped":factory}
        exec(compile(ast.Module(body=[node],type_ignores=[]),"play.py","exec"),ns)
        ns["_stream"]({"stream_url":"https://example.test/authorized-file"})
        factory.assert_called_with("https://example.test/authorized-file",
                                  additional_ffmpeg_parameters="-threads 1 -filter_threads 1")

    def test_terminal_error_labels(self):
        self.assertTrue(terminal_call_error("GROUPCALL_FORBIDDEN"))
        self.assertTrue(terminal_call_error("PARTICIPANT_JOIN_MISSING"))
        self.assertFalse(terminal_call_error("NETWORK_TIMEOUT"))
