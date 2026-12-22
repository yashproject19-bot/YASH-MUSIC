"""Bounded Telegram liveness probes; no credentials in failure messages."""
import asyncio
import time

class ConnectionWatchdog:
    def __init__(self, clients, timeout=20, threshold=3):
        self.clients = clients
        self.timeout = timeout
        self.threshold = threshold
        self.failures = 0
        self.last_success = time.monotonic()

    async def check(self):
        try:
            for client in self.clients:
                if not client.is_connected:
                    raise ConnectionError("Telegram disconnected")
                await asyncio.wait_for(client.get_me(), timeout=self.timeout)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.failures += 1
            if self.failures >= self.threshold:
                raise ConnectionError("Repeated Telegram liveness failure") from None
            return False
        self.failures = 0
        self.last_success = time.monotonic()
        return True

    async def run(self, runtime, interval=60):
        while True:
            await asyncio.sleep(interval)
            runtime.last_probe_ok = await self.check()
            runtime.last_probe_at = time.monotonic()
