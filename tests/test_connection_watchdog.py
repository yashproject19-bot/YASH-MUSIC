import asyncio
import sys
import types
import unittest
from unittest.mock import patch
from connection_watchdog import ConnectionWatchdog, health_state, telegram_probe

class Fake:
    is_connected = True
    fail = False
    async def ping(self):
        if self.fail: raise RuntimeError("RPC_CALL_FAIL private detail")

async def probe(c):
    await c.ping()

class WatchdogTests(unittest.IsolatedAsyncioTestCase):
    async def test_transient_failure_recovers_without_restart(self):
        c=Fake(); w=ConnectionWatchdog([c],probe=probe)
        c.fail=True
        for _ in range(5): self.assertFalse(await w.check())
        c.fail=False
        self.assertTrue(await w.check())
        self.assertEqual(w.failures,0)

    async def test_repeated_transport_failure_requests_restart(self):
        c=Fake(); c.is_connected=False; w=ConnectionWatchdog([c],probe=probe)
        for _ in range(5): self.assertFalse(await w.check())
        with self.assertRaisesRegex(ConnectionError,"Repeated Telegram transport"):
            await w.check()

    async def test_assistant_failure_counts_too(self):
        a,b=Fake(),Fake(); b.fail=True
        with self.assertRaises(ConnectionError):
            await ConnectionWatchdog([a,b],threshold=1,probe=probe).check()

    async def test_timeout_is_bounded(self):
        async def stall(c): await asyncio.sleep(10)
        with self.assertRaises(ConnectionError):
            await ConnectionWatchdog([Fake()],timeout=0.01,threshold=1,probe=stall).check()

    async def test_cancel_does_not_count_as_failure(self):
        async def cancel(c): raise asyncio.CancelledError()
        w=ConnectionWatchdog([Fake()],probe=cancel)
        with self.assertRaises(asyncio.CancelledError): await w.check()
        self.assertEqual(w.failures,0)

    async def test_real_probe_uses_ping_not_user_profile(self):
        class Ping:
            def __init__(self,ping_id): self.ping_id=ping_id
        class C:
            async def invoke(self,query):
                self.query=query
            async def get_me(self): raise AssertionError("Profile probe is forbidden")
        m=types.ModuleType("pyrogram.raw.functions"); m.Ping=Ping
        c=C()
        with patch.dict(sys.modules,{"pyrogram.raw.functions":m}):
            await telegram_probe(c)
        self.assertIsInstance(c.query,Ping)

    async def test_retry_budget_keeps_health_live(self):
        c=Fake(); c.fail=True
        rt=types.SimpleNamespace(bot_ready=True,assistant_ready=True,
                                 last_probe_ok=True,last_probe_at=0)
        w=ConnectionWatchdog([c],probe=probe,threshold=2)
        task=asyncio.create_task(w.run(rt,interval=0.01))
        await asyncio.sleep(0.015)
        self.assertTrue(rt.last_probe_ok)
        self.assertTrue(rt.probe_degraded)
        live,ready=health_state(rt,True,True)
        self.assertTrue(live);self.assertFalse(ready)
        with self.assertRaises(ConnectionError): await task
        self.assertFalse(rt.last_probe_ok)
        self.assertFalse(health_state(rt,True,True)[0])

class HealthTests(unittest.TestCase):
    def state(self,**kw):
        r=types.SimpleNamespace(bot_ready=True,assistant_ready=True,
                               last_probe_ok=True,last_probe_at=100,probe_degraded=False)
        for k,v in kw.items():setattr(r,k,v)
        return r
    def test_ready(self):
        self.assertEqual(health_state(self.state(),True,True,now=110),(True,True))
    def test_transient_disconnect_gets_grace(self):
        self.assertEqual(health_state(self.state(probe_degraded=True),False,False,now=110),(True,False))
    def test_stalled_loop_unhealthy(self):
        self.assertEqual(health_state(self.state(),True,True,now=221),(False,False))
    def test_failed_budget_unhealthy(self):
        self.assertEqual(health_state(self.state(last_probe_ok=False),True,True,now=110),(False,False))
    def test_bot_not_started_unhealthy(self):
        self.assertEqual(health_state(self.state(bot_ready=False),True,True,now=110),(False,False))
