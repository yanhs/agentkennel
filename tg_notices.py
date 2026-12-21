"""Notices a terminal sends the owner (tg_tell.py), and where a reply to one goes.

An agent in a terminal runs `tg_tell.py "<text>"`: the bridge's bot sends the text to
the owner, and the message ids are kept here with the terminal that sent them. When the
owner replies to such a message in Telegram, the bridge types the reply into THAT
terminal — not into the one picked with /use, and without changing the pick (owner
21.12.2026: «чтобы я мог отвечать и чтобы к тебе это попадало именно из нотификэйшенов»).

The store is a small JSON file next to the library (.sessions/tg_notices.json):
{"<chat>:<message id>": {"aid": "<terminal>", "t": <unix time>}}. Entries older than
KEEP_DAYS go on every write. Writes are locked and atomic: tg_tell.py (any terminal)
writes, the bridge reads.
"""
from __future__ import annotations

import fcntl
import json
import os
import re
import time

HERE = os.path.dirname(os.path.abspath(__file__))
STORE = os.path.join(HERE, ".sessions", "tg_notices.json")
KEEP_DAYS = 30
HEAD = "📣 "                     # a notice's first line: 📣 «name» · id
_AID_RE = re.compile(r"[0-9a-z]{8}|\d{1,3}")   # a topic id, or an old slot number


def valid_aid(aid) -> bool:
    return bool(_AID_RE.fullmatch(str(aid or "")))


def _key(chat_id, message_id) -> str:
    return f"{int(chat_id)}:{int(message_id)}"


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


def record(chat_id, message_ids, aid: str, path: str | None = None, now: float | None = None) -> None:
    """Remember that these messages in `chat_id` came from terminal `aid`."""
    path = path or STORE
    if not valid_aid(aid):
        raise ValueError(f"not a terminal id: {aid!r}")
    now = time.time() if now is None else now
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = _prune(_load(path), now)
        for mid in message_ids:
            data[_key(chat_id, mid)] = {"aid": str(aid), "t": int(now)}
        tmp = f"{path}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(data, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)


def author(chat_id, message_id, path: str | None = None, now: float | None = None) -> str | None:
    """The terminal that sent this message, or None (not a notice, or older than KEEP_DAYS)."""
    path = path or STORE
    try:
        key = _key(chat_id, message_id)
    except (TypeError, ValueError):
        return None
    now = time.time() if now is None else now
    e = _prune(_load(path), now).get(key)
    aid = e.get("aid") if e else None
    return aid if valid_aid(aid) else None


def reply_target(msg, owner_id: int, path: str | None = None) -> str | None:
    """The terminal a message from Telegram goes to because it answers a notice: the
    notice's author when `msg` is the owner's reply to one, else None (the message goes
    to the terminal picked with /use, as before)."""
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
    return author(chat, mid, path)


def notice_text(label: str, text: str) -> str:
    """How a notice reads in the chat: who sent it, the text, and how to answer."""
    return f"{HEAD}{label}\n{text.strip()}\n\n↩️ Reply to this message to answer this terminal."
