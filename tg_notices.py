"""Notices a terminal sends the owner (tg_tell.py), and where a reply to one goes.

An agent in a terminal runs `tg_tell.py "<text>"`: the bridge's bot sends the text to
the owner, and the message ids are kept here with the terminal that sent them. When the
owner replies to such a message in Telegram, the bridge types the reply into THAT
terminal — not into the one picked with /use, and without changing the pick (owner
21.12.2026: "let me answer it, and let that reach you straight from the notifications").

The store is a small JSON file next to the library (.sessions/tg_notices.json):
{"<chat>:<message id>": {"aid": "<terminal>", "t": <unix time>[, "q": "<question id>"]}};
"q" when the notice is a question of the board's "For you" section (`tracker.py ask --tg`). Entries older than
KEEP_DAYS go on every write. Writes are locked and atomic: tg_tell.py (any terminal)
writes, the bridge reads.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import time

import tg_sign

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, ".sessions", "tg_notices.json")
KEEP_DAYS = 30
HEAD = "📣 "                     # what a notice starts with; its last line: — name · id
_AID_RE = re.compile(r"[0-9a-z]{8}|\d{1,3}")   # a topic id, or an old slot number
_QID_RE = re.compile(r"q[0-9a-f]{4,8}")          # a question of the board (asks.py)


def valid_aid(aid) -> bool:
    return bool(_AID_RE.fullmatch(str(aid or "")))


def _key(chat_id, message_id, bot: str = "") -> str:
    """A private chat's id is the user's id for EVERY bot, and each bot counts its own
    message ids: a terminal's own bot (tg_pins) keys its notices under its name."""
    base = f"{int(chat_id)}:{int(message_id)}"
    return f"{bot}:{base}" if bot else base


def _load(path: str) -> dict:
    try:
        with open(path) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _prune(data: dict, now: float) -> dict:
    cut = now - KEEP_DAYS * 86400
    return {k: v for k, v in data.items()
            if isinstance(v, dict) and isinstance(v.get("t"), (int, float)) and v["t"] >= cut}


def record(chat_id, message_ids, aid: str, path: str | None = None, now: float | None = None,
           qid: str | None = None, bot: str = "") -> None:
    """Remember that these messages in `chat_id` came from terminal `aid` (and, for a
    board question, which question they carry)."""
    path = path or STORE
    if not valid_aid(aid):
        raise ValueError(f"not a terminal id: {aid!r}")
    if qid is not None and not _QID_RE.fullmatch(str(qid)):
        raise ValueError(f"not a question id: {qid!r}")
    now = time.time() if now is None else now
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = _prune(_load(path), now)
        for mid in message_ids:
            data[_key(chat_id, mid, bot)] = {"aid": str(aid), "t": int(now), **({"q": qid} if qid else {})}
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)


def _entry(chat_id, message_id, path: str | None, now: float | None,
           bot: str = "") -> dict | None:
    try:
        key = _key(chat_id, message_id, bot)
    except (TypeError, ValueError):
        return None
    now = time.time() if now is None else now
    return _prune(_load(path or STORE), now).get(key)


def author(chat_id, message_id, path: str | None = None, now: float | None = None,
           bot: str = "") -> str | None:
    """The terminal that sent this message, or None (not a notice, or older than KEEP_DAYS)."""
    e = _entry(chat_id, message_id, path, now, bot)
    aid = e.get("aid") if e else None
    return aid if valid_aid(aid) else None


def question(chat_id, message_id, path: str | None = None, now: float | None = None,
             bot: str = "") -> str | None:
    """The board question this message carries (`tracker.py ask --tg`), or None."""
    e = _entry(chat_id, message_id, path, now, bot)
    q = e.get("q") if e else None
    return q if isinstance(q, str) and _QID_RE.fullmatch(q) and valid_aid(e.get("aid")) else None


def _replied(msg, owner_id: int) -> tuple | None:
    """(chat, message id) of the message `msg` replies to, when the owner sent `msg`."""
    user = getattr(msg, "from_user", None)
    if user is not None and getattr(user, "id", None) != owner_id:
        return None
    rt = getattr(msg, "reply_to_message", None)
    if rt is None:
        return None
    chat = getattr(msg, "chat_id", None)
    if chat is None:
        chat = getattr(getattr(msg, "chat", None), "id", None)
    mid = getattr(rt, "message_id", None)
    if chat is None or mid is None:
        return None
    return chat, mid


def reply_target(msg, owner_id: int, path: str | None = None, bot: str = "") -> str | None:
    """The terminal a message from Telegram goes to because it answers a notice: the
    notice's author when `msg` is the owner's reply to one, else None (the message goes
    to the terminal picked with /use, as before)."""
    r = _replied(msg, owner_id)
    return author(*r, path, bot=bot) if r else None


def reply_question(msg, owner_id: int, path: str | None = None, bot: str = "") -> str | None:
    """The board question `msg` answers: the owner's reply to a question's notice."""
    r = _replied(msg, owner_id)
    return question(*r, path, bot=bot) if r else None


def notice_text(sign: str, text: str) -> str:
    """How a notice reads in the chat: the text, then who sent it (tg_sign), as every other
    message there. No "reply to answer" line (owner 22.12.2026: "nobody needs it")."""
    return tg_sign.plain(HEAD + text.strip(), sign)
