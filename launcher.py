"""Serve a non-sensitive setup health page if configuration is incomplete."""
import os
import re
import signal
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json

REQUIRED = ("BOT_TOKEN", "API_ID", "API_HASH", "STRING_SESSION", "MONGO_DB_URI", "OWNER_ID")

def missing_config(env):
    missing = [key for key in REQUIRED if not env.get(key, "").strip()]
    if env.get("BOT_TOKEN") and not re.fullmatch(r"\d+:[A-Za-z0-9_-]+", env["BOT_TOKEN"]): missing.append("BOT_TOKEN")
    for key in ("API_ID", "OWNER_ID"):
        if env.get(key) and not re.fullmatch(r"[1-9]\d*", env[key]): missing.append(key)
    if env.get("MONGO_DB_URI") and not env["MONGO_DB_URI"].startswith(("mongodb://", "mongodb+srv://")): missing.append("MONGO_DB_URI")
    return sorted(set(missing))

def setup_server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path not in ("/", "/health"):
                self.send_error(404)
                return
            body = json.dumps({"service":"YASH MUSIC", "brand":"YASH PROJECT", "version":"1.0.2",
                               "status":"awaiting_configuration", "bot":False, "assistant":False}).encode()
            self.send_response(200)
            self.send_header("Content-Type","application/json")
            self.send_header("Cache-Control","no-store")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        def log_message(self, format, *args): pass
    print("YASH MUSIC: configure required variables in the Render Environment panel.", flush=True)
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT","10000"))), Handler).serve_forever()

if __name__ == "__main__":
    if missing_config(os.environ):
        setup_server()
    else:
        # One Telegram process at a time; recover crashes with capped backoff.
        def shutdown(signum, frame):
            raise KeyboardInterrupt
        signal.signal(signal.SIGTERM, shutdown)
        failures = 0
        while True:
            started = time.monotonic()
            child = subprocess.Popen([sys.executable, "-u", "app.py"])
            try:
                code = child.wait()
            except KeyboardInterrupt:
                child.terminate()
                try:
                    child.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait()
                break
            if code == 0:
                break
            failures = 1 if time.monotonic() - started >= 300 else failures + 1
            delay = min(300, 5 * 2 ** min(failures - 1, 6))
            print("YASH MUSIC: process exited; retrying in %ss." % delay, flush=True)
            time.sleep(delay)
