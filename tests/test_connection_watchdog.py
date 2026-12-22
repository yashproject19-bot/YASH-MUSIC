import asyncio
import unittest
from connection_watchdog import ConnectionWatchdog

class Fake:
    is_connected = True
    fail = False
    async def get_me(self):
        if self.fail: raise RuntimeError("sensitive provider detail")
        return object()

class WatchdogTests(unittest.IsolatedAsyncioTestCase):
    async def test_transient_failure_recovers(self):
        c=Fake(); w=ConnectionWatchdog([c])
        c.fail=True
        self.assertFalse(await w.check())
        c.fail=False
        self.assertTrue(await w.check())
        self.assertEqual(w.failures,0)
    async def test_repeated_failure_requests_restart(self):
        c=Fake(); c.is_connected=False; w=ConnectionWatchdog([c])
        self.assertFalse(await w.check())
        self.assertFalse(await w.check())
        with self.assertRaisesRegex(ConnectionError,"Repeated Telegram"):
            await w.check()
    async def test_assistant_failure_counts_too(self):
        a,b=Fake(),Fake(); b.fail=True
        w=ConnectionWatchdog([a,b],threshold=1)
        with self.assertRaises(ConnectionError): await w.check()
    async def test_timeout_is_bounded(self):
        c=Fake()
        async def stall(): await asyncio.sleep(10)
        c.get_me=stall
        w=ConnectionWatchdog([c],timeout=0.01,threshold=1)
        with self.assertRaises(ConnectionError): await w.check()
    async def test_cancel_does_not_count_as_failure(self):
        c=Fake()
        async def cancel(): raise asyncio.CancelledError()
        c.get_me=cancel
        w=ConnectionWatchdog([c])
        with self.assertRaises(asyncio.CancelledError): await w.check()
        self.assertEqual(w.failures,0)
