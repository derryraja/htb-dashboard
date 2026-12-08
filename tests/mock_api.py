#!/usr/bin/env python3
"""Tiny stand-in for the HTB API, serving the sample responses in tests/fixtures.

Lets you try the whole pipeline without a real token:

    python tests/mock_api.py &                       # serves on 127.0.0.1:8765
    HTB_TOKEN=test-token HTB_API_BASE=http://127.0.0.1:8765/api/v4 python scripts/fetch_htb.py
    python scripts/render.py --watermark "Preview - sample data"

The sample responses are a best guess at HTB's format; your first real run is the true test.
"""
import json
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

FIX = Path(__file__).resolve().parent / "fixtures"
UID = 1234567
ROUTES = {
    "/api/v4/user/info": "user_info.json",
    f"/api/v4/user/profile/basic/{UID}": "profile_basic.json",
    f"/api/v4/user/profile/progress/machines/os/{UID}": "machines_os.json",
    f"/api/v4/user/profile/progress/challenges/{UID}": "challenges.json",
    f"/api/v4/user/profile/progress/sherlocks/{UID}": "sherlocks.json",
    f"/api/v4/user/profile/activity/{UID}": "activity.json",
    f"/api/v5/user/profile/activity/{UID}?per_page=10": "activity.json",
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/storage/avatars/sample.png":
            return self.reply(200, (FIX / "avatar.png").read_bytes(), "image/png")
        if self.path == "/api/v4/redirect-elsewhere":  # used to check the cross-host redirect guard
            self.send_response(302)
            self.send_header("Location", "http://example.org/steal")
            self.end_headers()
            return None
        if self.headers.get("Authorization") != "Bearer test-token":
            return self.reply(401, b'{"message":"Unauthenticated."}')
        name = ROUTES.get(self.path)
        if not name:
            return self.reply(404, b'{"message":"Not found"}')
        return self.reply(200, (FIX / name).read_bytes())

    def reply(self, code, body, ctype="application/json"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
    print(f"Mock HTB API on http://127.0.0.1:{port}/api/v4")
    HTTPServer(("127.0.0.1", port), Handler).serve_forever()
