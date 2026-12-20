"""Serve a non-sensitive setup health page if configuration is incomplete."""
import os
import re
import runpy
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
            body = json.dumps({"service":"YASH MUSIC", "brand":"YASH PROJECT", "version":"1.0.1",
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
        runpy.run_module("app", run_name="__main__")
