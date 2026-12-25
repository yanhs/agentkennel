"""Chat: talking with one "manager" agent in plain words, without reading its terminal.

The person picks the terminal they talk to (kept in .sessions/talk.json). The page then shows,
in one conversation: what that agent told them (talk_log, written by tg_tell.py), agents'
questions with their answer buttons (asks.py, the same records as "For you" on the board and
in Telegram), and their own messages with the agent's final answers (talk_feed).
A message goes the way an answer on the board does (asks_deliver): the terminal is loaded if
needed, a busy agent takes it as its next message, nothing is interrupted, a shell or an open
menu is never typed into.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
import asks            # noqa: E402
import asks_deliver    # noqa: E402
import library         # noqa: E402
import library_cli     # noqa: E402
import talk_feed       # noqa: E402
import talk_log        # noqa: E402

BRIEF = Path(__file__).resolve().parent / "manager-brief.md"
MAX_TEXT = 4000
SHOW = 150                  # newest items the page gets
SAME_WITHIN = 600           # s: an answer typed in Telegram is a message and an answer: once
_reader = talk_feed.Reader()
_names = re.compile(r"\s+")


def _conf_path() -> str:
    return os.path.join(talk_log.folder(), "talk.json")


def _conf() -> dict:
    try:
        with open(_conf_path()) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _lib() -> dict:
    try:
        return library.load()
    except (OSError, ValueError, library.CorruptRegistry):
        return {"sessions": []}


def _usable(e) -> bool:
    return e is not None and not library.is_trashed(e)


def _follow(lib: dict, aid: str, since: float) -> tuple[dict | None, list[str]]:
    """The terminal chosen as `aid` at `since`, now, and every number it has had. After /clear
    it carries on under a new number (convo_sync), and the old one stays as "(earlier)"."""
    e, ids = library.find_or_alias(lib, aid), [aid]
    while e is not None:
        if e["id"] not in ids:
            ids.append(e["id"])
        nxt = [x for x in lib["sessions"] if x.get("prev_id") == e["id"] and x["id"] not in ids
               and (x.get("switched_at") or 0) >= since]
        if not nxt:
            break
        e = max(nxt, key=lambda x: x.get("switched_at") or 0)
    return (e if _usable(e) else None), ids


def manager(lib: dict | None = None) -> tuple[dict | None, list[str]]:
    c = _conf()
    aid = c.get("manager")
    if not library.valid_id(aid):
        return None, []
    return _follow(lib or _lib(), aid, float(c.get("since") or 0))


def suggested(lib: dict) -> str:
    """The terminal that already talks for the others: the lead one, else one with its own bot."""
    import tg_pins
    import tg_tell
    e = library.find_or_alias(lib, tg_tell.setting("TG_NOTICES_TO").strip())
    if _usable(e):
        return e["id"]
    return next((x["id"] for x in lib["sessions"] if _usable(x) and tg_pins.entry(x["id"])), "")


def _brief(e: dict) -> dict:
    return {"id": e["id"], "name": _names.sub(" ", str(e.get("name") or "")).strip()[:80] or e["id"]}


def choose(aid) -> tuple[int, dict]:
    lib = _lib()
    e = library.find(lib, aid) if library.valid_id(aid) else None
    if not _usable(e) or e.get("archived"):
        return 404, {"error": "no such terminal"}
    p = _conf_path()
    tmp = f"{p}.{os.getpid()}.tmp"
    with open(os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600), "w") as f:
        json.dump({"manager": aid, "since": time.time()}, f)
    os.replace(tmp, p)
    return 200, {"manager": _brief(e)}


def _transcript(e: dict) -> str | None:
    try:
        _, u = library_cli.checked_entry(e)
    except ValueError:
        return None
    return library_cli.transcript_path(os.path.expanduser("~"), library_cli.effective_cwd(e), u)


def _working(aid: str) -> bool:
    try:
        return "esc to interrupt" in asks_deliver.screen(library.tmux_name(aid)).lower()
    except Exception:            # tmux is gone or slow: the page only loses its "working" line
        return False


def data(state: Path) -> dict:
    lib = _lib()
    e, ids = manager(lib)
    if e is None:
        rows = [_brief(x) for x in lib["sessions"] if _usable(x) and not x.get("archived")]
        return {"manager": None, "suggested": suggested(lib), "terminals": rows}
    items, owed = _reader.read(_transcript(e))
    for n, x in enumerate(talk_log.read()):
        if x.get("aid") in ids:
            items.append({"id": f"n{n}-{x['t']}", "k": "news", "t": x["t"], "text": x["text"],
                          "notice": x.get("kind") == "notify"})
    qs = asks.for_page(state)
    said = [(asks.one_line(q["answer"]), asks._secs(q["answered_at"]) or 0) for q in qs
            if q["status"] == "answered" and q["via"] == "telegram"]
    items = [x for x in items if not (x["k"] == "me" and any(
        asks.one_line(x["text"]) == a and abs(x["t"] - t) < SAME_WITHIN for a, t in said))]
    for q in qs:
        items.append({"id": q["id"], "k": "ask", "t": asks._secs(q["created"]) or 0, "ask": q,
                      "own": q["aid"] in ids})
    items.sort(key=lambda x: x["t"])
    waiting = [x for x in items if x["k"] == "ask" and x["ask"]["status"] in asks.OPEN]
    newest = items[-SHOW:]
    lost = [x for x in waiting if x not in newest]         # an old open question is never cut off
    return {"manager": _brief(e), "items": lost + newest, "open": len(waiting),
            "working": owed and _working(e["id"])}


def send(text) -> tuple[int, dict]:
    """The person's message, typed into the manager's terminal."""
    line = asks.one_line(text if isinstance(text, str) else "", MAX_TEXT + 1)
    if not line:
        return 400, {"error": "the message is empty"}
    if len(line) > MAX_TEXT:
        return 413, {"error": f"the message is longer than {MAX_TEXT} characters"}
    e, _ = manager()
    if e is None:
        return 409, {"error": "choose who you talk to first"}
    ok, why = asks_deliver.deliver(e["id"], line)
    return (200, {"ok": True}) if ok else (502, {"error": why.replace(", then Retry", ", then send again")})


def explain() -> tuple[int, dict]:
    """Point the chosen agent to its job as a manager (manager-brief.md)."""
    return send(f"Please read {BRIEF} and work that way from now on. Then greet me in one or two plain sentences.")
