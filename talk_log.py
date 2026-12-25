"""What agents told the person (tg_tell.py), kept in words for the panel's Chat page.

Telegram's own records keep only message ids. Chat (tasks-dashboard/talk.py) shows the
messages themselves, also when Telegram is down or was never set up, so every message is
written here before it is sent: .sessions/talk_log.jsonl next to the library, one JSON object
a line: {"t": <unix time>, "aid": "<terminal>", "kind": "tell"|"notify", "text": "..."}.

    talk_log.py --from <terminal id> "<text>"     a message a script sent by some other way

The file is private (0600) and trimmed to the newest KEEP lines. Writing never raises: a
message must reach the person even when this file cannot be written.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import time

import library

KEEP = 1000
TRIM_AT = KEEP + 200
MAX_TEXT = 20_000


def folder(lib_file: str | None = None) -> str:
    return os.path.dirname(os.path.abspath(lib_file or library.LIB_FILE))


def path(lib_file: str | None = None) -> str:
    return os.path.join(folder(lib_file), "talk_log.jsonl")


def read(lib_file: str | None = None) -> list[dict]:
    out = []
    try:
        with open(path(lib_file), encoding="utf-8") as f:
            for line in f:
                try:
                    x = json.loads(line)
                except ValueError:
                    continue
                if isinstance(x, dict) and isinstance(x.get("text"), str) \
                        and isinstance(x.get("t"), (int, float)):
                    out.append(x)
    except OSError:
        pass
    return out


def add(aid: str, text: str, kind: str = "tell", lib_file: str | None = None,
        now: float | None = None) -> bool:
    """Keep one message; False when it could not be written."""
    text = (text or "").strip()[:MAX_TEXT]
    if not text:
        return False
    row = {"t": round(time.time() if now is None else now, 3), "aid": str(aid), "kind": kind, "text": text}
    p = path(lib_file)
    try:
        with open(os.open(p + ".lock", os.O_CREAT | os.O_WRONLY, 0o600), "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            fd = os.open(p, os.O_CREAT | os.O_WRONLY | os.O_APPEND, 0o600)
            with open(fd, "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            rows = read(lib_file)
            if len(rows) > TRIM_AT:
                tmp = f"{p}.{os.getpid()}.tmp"
                with open(os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w",
                          encoding="utf-8") as f:
                    f.writelines(json.dumps(x, ensure_ascii=False) + "\n" for x in rows[-KEEP:])
                os.replace(tmp, p)
    except OSError:
        return False
    return True


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Show a message in the panel's Chat (nothing is sent).")
    ap.add_argument("--from", dest="aid", required=True, help="the terminal that says it")
    ap.add_argument("text", help='the message, or "-" for stdin')
    a = ap.parse_args(argv)
    if not library.valid_id(a.aid):
        print(f"talk_log: {a.aid!r} is not a terminal id", file=sys.stderr)
        return 2
    return 0 if add(a.aid, sys.stdin.read() if a.text == "-" else a.text, "notify") else 1


if __name__ == "__main__":
    sys.exit(main())
