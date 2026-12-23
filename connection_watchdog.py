"""Transport liveness with a grace period for transient Telegram errors."""
import asyncio
import time

async def telegram_probe(client):
    # A transport Ping avoids users.GetFullUser and profile RPC failures.
    from pyrogram.raw.functions import Ping
    await client.invoke(Ping(ping_id=time.monotonic_ns() & ((1 << 63) - 1)))

def health_state(runtime, bot_connected, assistant_connected, now=None):
    now = time.monotonic() if now is None else now
    fresh = now - runtime.last_probe_at < 120
    live = bool(runtime.bot_ready and fresh and runtime.last_probe_ok)
    ready = bool(live and bot_connected and runtime.assistant_ready
                 and assistant_connected and not getattr(runtime, "probe_degraded", False))
    return live, ready

class ConnectionWatchdog:
    def __init__(self, clients, timeout=10, threshold=6, probe=None):
        self.clients = clients
        self.timeout = timeout
        self.threshold = threshold
        self.probe = probe or telegram_probe
        self.failures = 0
        self.last_success = time.monotonic()

    async def check(self):
        try:
            for client in self.clients:
                if not client.is_connected:
                    raise ConnectionError("Telegram disconnected")
                await asyncio.wait_for(self.probe(client), timeout=self.timeout)
        except asyncio.CancelledError:
            raise
        except Exception:
            self.failures += 1
            if self.failures >= self.threshold:
                raise ConnectionError("Repeated Telegram transport failure") from None
            return False
        self.failures = 0
        self.last_success = time.monotonic()
        return True

    async def run(self, runtime, interval=30):
        while True:
            await asyncio.sleep(interval)
            runtime.last_probe_at = time.monotonic()
            try:
                ok = await self.check()
            except asyncio.CancelledError:
                raise
            except Exception:
                runtime.last_probe_ok = False
                runtime.probe_degraded = True
                runtime.last_probe_at = time.monotonic()
                raise
            # During the retry budget, Telegram can reconnect without a restart.
            runtime.last_probe_ok = True
            runtime.probe_degraded = not ok
            runtime.last_probe_at = time.monotonic()
