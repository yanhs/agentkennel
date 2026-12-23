#!/usr/bin/env python3
"""Run as ANOTHER account of the same machine: can it reach the panel's terminals without
the login? argv: the install folder. Exit 1 and a line per open door.

The doors: the browser terminals (3031), the API (3011), the terminal's text (3045), page
version (3014), uploads (3047), the task board, whose answers are typed into terminals
(9308), and Caddy's admin API (2019), which could be told to serve any of them to anyone."""
import glob
import json
import socket
import sys
import urllib.error
import urllib.request

DOORS = {3031: "/sess/", 3011: "/api/library", 3045: "/", 3014: "/", 3047: "/", 9308: "/state.json",
         2019: "/config/"}
NAMES = ("api", "live", "buffer", "login", "paste", "tasks", "sess", "caddy")
bad = []


def answer(port, path):
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except (urllib.error.URLError, OSError):
        return None


for port, path in DOORS.items():
    got = answer(port, path)
    # 3011 may stay for one path, the guests' one-time sign-in link; everything else there is 404
    ok = got is None or (port == 3011 and got == 404)
    print(f"  127.0.0.1:{port}{path}: {'closed' if ok else 'OPEN'} ({got})")
    if not ok:
        bad.append(port)
run = f"{sys.argv[1]}/.sessions/run"
for s in sorted(set(glob.glob(f"{run}/*.sock")) | {f"{run}/{n}.sock" for n in NAMES}):
    c = socket.socket(socket.AF_UNIX)
    c.settimeout(5)
    try:
        c.connect(s)
        print(f"  {s}: OPEN")
        bad.append(s)
    except OSError as e:
        print(f"  {s}: closed ({type(e).__name__})")
print(json.dumps({"open": bad}))
sys.exit(1 if bad else 0)
