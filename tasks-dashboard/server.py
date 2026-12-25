#!/usr/bin/env python3
"""Tiny shared task-tracker server (stdlib only).

Serves a live dashboard + an SSE stream of state.json. ALL Claude agents share one
state.json (mutated via tracker.py); every browser tab on /events is pushed the new
state instantly, so one dashboard shows every agent's progress at once.

Run: TASKS_PORT=9308 python3 server.py   (proxied by nginx at /tasks/)
"""
import gzip
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))
import archive  # noqa: E402
sys.path.insert(1, str(BASE.parent))
import localnet  # noqa: E402
import asks  # noqa: E402  (the "For you" section: agents' questions to the owner)
import talk  # noqa: E402  (Chat: the conversation with the manager agent)
# Same env var as tracker.py so the CLI and the server share one state file. The
# entrypoint points this at the persistent volume so the board survives a recreate.
STATE = Path(os.getenv("TRACKER_STATE", str(BASE / "state.json")))
INDEX = BASE / "static" / "index.html"
# the "For you" section's own files (the page links them; nothing else is served from static/)
ASSETS = {"/asks.js": ("asks.js", "application/javascript; charset=utf-8"),
          "/asks.css": ("asks.css", "text/css; charset=utf-8"),
          "/chat": ("talk.html", "text/html; charset=utf-8"),
          "/talk.js": ("talk.js", "application/javascript; charset=utf-8"),
          "/talk-text.js": ("talk-text.js", "application/javascript; charset=utf-8"),
          "/talk.css": ("talk.css", "text/css; charset=utf-8")}
MAX_BODY = 16384
PORT = int(os.getenv("TASKS_PORT", "9308"))


def state_text():
    """state.json as one compact line, with "archived": how many done tasks wait in the archive."""
    try:
        s = json.loads(STATE.read_text())
    except Exception:
        return '{"tasks":[]}'
    s["archived"] = archived_count()
    if asks.exists(STATE):
        s["asks"] = asks.for_page(STATE)
    return json.dumps(s, separators=(",", ":"))


_count = {"stamp": None, "n": 0}


def archived_count():
    try:
        st = archive.archive_path(STATE).stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        return 0
    if _count["stamp"] != stamp:
        _count["n"], _count["stamp"] = len(archive.load_archive(STATE)), stamp
    return _count["n"]


def state_stamp():
    """Short, changes whenever state.json or asks.json does (the live channel sends this,
    not the board)."""
    try:
        st = STATE.stat()
        own = f"{st.st_mtime_ns}-{st.st_size}"
    except OSError:
        own = "none"
    return own + "." + asks.stamp(STATE)


# 17.12.2026: 1085 tasks = 2 MB. The page loaded it plain and got it again, whole, as the first
# live update; the owner's browser finished neither and the board stayed empty. Gzip cuts it ~10x.
_gz = {"stamp": None, "body": b""}


def state_gzip():
    stamp = state_stamp()
    if _gz["stamp"] != stamp:
        _gz["body"], _gz["stamp"] = gzip.compress(state_text().encode(), 6), stamp
    return _gz["body"]


class H(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype, extra=None):
        b = body.encode() if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def do_GET(self):
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path == "/":
            try:
                self._send(200, INDEX.read_text(), "text/html; charset=utf-8")
            except FileNotFoundError:
                self._send(404, "no index", "text/plain")
        elif path == "/state.json":
            if "gzip" in (self.headers.get("Accept-Encoding") or ""):
                self._send(200, state_gzip(), "application/json", {"Content-Encoding": "gzip"})
            else:
                self._send(200, state_text(), "application/json")
        elif path == "/archive.json":
            qs = parse_qs(urlsplit(self.path).query)
            num = lambda k, d: int(qs[k][0]) if qs.get(k, [""])[0].isdigit() else d  # noqa: E731
            body = json.dumps(archive.page(STATE, num("offset", 0), min(num("limit", 50), 200),
                                           (qs.get("q") or [""])[0]), separators=(",", ":"))
            if "gzip" in (self.headers.get("Accept-Encoding") or ""):
                self._send(200, gzip.compress(body.encode(), 6), "application/json",
                           {"Content-Encoding": "gzip"})
            else:
                self._send(200, body, "application/json")
        elif path in ASSETS:
            name, ctype = ASSETS[path]
            try:
                self._send(200, (BASE / "static" / name).read_bytes(), ctype)
            except FileNotFoundError:
                self._send(404, "not found", "text/plain")
        elif path == "/chat/data":
            self._chat_data()
        elif path == "/healthz":
            self._send(200, "ok", "text/plain")
        elif path == "/events":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Accel-Buffering", "no")  # tell nginx not to buffer
            self.end_headers()
            last, ticks = None, 0
            try:
                while True:
                    cur = state_stamp()             # the page fetches state.json on a new one
                    if cur != last:
                        self.wfile.write(("data: " + cur + "\n\n").encode())
                        self.wfile.flush()
                        last = cur
                    else:
                        ticks += 1
                        if ticks % 12 == 0:               # keepalive comment ~every 12s
                            self.wfile.write(b": ping\n\n")
                            self.wfile.flush()
                    time.sleep(1.0)
            except (BrokenPipeError, ConnectionResetError, OSError):
                return
        else:
            self._send(404, "not found", "text/plain")

    def _chat_data(self):
        """The conversation; {"same": true} when it is what the page has already (?have=<tag>)."""
        try:
            d = talk.data(STATE)
        except Exception as e:           # noqa: BLE001 — the page says it and keeps asking
            return self._send(500, json.dumps({"error": f"{type(e).__name__}"}), "application/json")
        body = json.dumps(d, ensure_ascii=False, separators=(",", ":")).encode()
        tag = hashlib.sha256(body).hexdigest()[:16]
        if (parse_qs(urlsplit(self.path).query).get("have") or [""])[0] == tag:
            return self._send(200, '{"same":true}', "application/json")
        body = b'{"tag":"' + tag.encode() + b'",' + body[1:]
        gz = "gzip" in (self.headers.get("Accept-Encoding") or "")
        self._send(200, gzip.compress(body, 5) if gz else body, "application/json; charset=utf-8",
                   {"Content-Encoding": "gzip"} if gz else None)

    def _same_site(self):
        """A POST only from the board's own page: Origin must name this host."""
        origin, host = self.headers.get("Origin") or "", self.headers.get("Host") or ""
        return bool(origin) and urlsplit(origin).netloc == host

    def do_POST(self):
        """POST /archive-done: every done task to the archive now (the board's button).
        POST /asks/<id>/answer {"answer": "..."}: the owner's answer, typed into the asker.
        POST /chat/send {"text"}, /chat/manager {"id"}, /chat/explain {}: the Chat page."""
        path = self.path.split("?", 1)[0].rstrip("/")
        parts = path.split("/")
        chat = parts[2] if len(parts) == 3 and parts[1] == "chat" else ""
        if chat not in ("send", "manager", "explain") and path != "/archive-done" and not (len(parts) == 4 and parts[1] == "asks"
                                            and parts[3] == "answer"):
            return self._send(404, "not found", "text/plain")
        if not self._same_site():                              # a page on another site
            return self._send(403, "forbidden", "text/plain")
        if chat:
            return self._chat_post(chat)
        if path != "/archive-done":
            return self._answer(parts[2])
        with archive.locked(STATE):
            try:
                s = json.loads(STATE.read_text())
            except FileNotFoundError:
                s = {"tasks": []}
            n = archive.move_done(STATE, s, 0)
            if n:
                s["updated"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
                archive.write_json(STATE, s)
        self._send(200, json.dumps({"archived": n}), "application/json")

    def _json_body(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = -1
        if not 0 < n <= MAX_BODY:
            return None
        try:
            return json.loads(self.rfile.read(n))
        except ValueError:
            return None

    def _chat_post(self, what):
        body = self._json_body()
        if not isinstance(body, dict):
            return self._send(400, json.dumps({"error": "bad body"}), "application/json")
        code, out = (talk.send(body.get("text")) if what == "send" else
                     talk.choose(body.get("id")) if what == "manager" else talk.explain())
        self._send(code, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")

    def _answer(self, qid):
        body = self._json_body()
        if not isinstance(body, dict) or not isinstance(body.get("answer"), str):
            return self._send(400, json.dumps({"error": 'send {"answer": "..."}'}), "application/json")
        code, out = asks.answer(STATE, qid, body["answer"])
        self._send(code, json.dumps(out, ensure_ascii=False), "application/json; charset=utf-8")

    def log_message(self, *a):
        pass


def make_server(port=PORT):
    s = localnet.server(ThreadingHTTPServer, "tasks", H, port)
    s.daemon_threads = True
    return s


if __name__ == "__main__":
    asks.recover(STATE)        # nothing is being typed at the start
    print(f"[tracker] serving on {localnet.run_dir() or f'127.0.0.1:{PORT}'}", flush=True)
    make_server().serve_forever()
