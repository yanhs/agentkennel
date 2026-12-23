"""Terminals that have a Telegram bot of their own (a "pinned" bot, tg_pinned.py).

The owner may give one terminal its own bot, so that what this terminal sends does not
drown in the bridge's live windows, and whatever he writes to that bot goes straight to
that terminal — no /use, no Reply (owner 21.12.2026, a bot for the CEO agent).

The registry is .sessions/tg_pinned.json next to the library, with no secrets in it:

    {"aaaa1111": {"env_file": "/home/you/.my-bot.env", "token_var": "MY_BOT_TOKEN"}}

The token stays in the env file the owner saved (mode 600); it is read when needed and
never printed or logged. tg_tell.py sends a pinned terminal's notices through its bot
(the bridge's bot only when that one does not answer); tg_pinned.py runs the bot.
"""
from __future__ import annotations

import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
REGISTRY = os.path.join(HERE, ".sessions", "tg_pinned.json")
TYPED_DIR = os.path.join(HERE, ".sessions")    # what each own bot typed, for the bridge
TYPED_KEEP = 30
TYPED_WITHIN = 6 * 3600
_AID_RE = re.compile(r"[0-9a-z]{8}")
_VAR_RE = re.compile(r"[A-Z_][A-Z0-9_]*")


def bot_name(aid: str) -> str:
    """The key its notices are kept under in tg_notices (one chat id, two bots)."""
    return f"pin-{aid}"


def _env_value(path: str, var: str) -> str:
    try:
        with open(path) as f:
            for line in f:
                line = line.strip()
                if line.startswith("export "):
                    line = line[7:].strip()
                k, eq, v = line.partition("=")
                if eq and k.strip() == var:
                    return v.strip().strip("'\"")
    except OSError:
        pass
    return ""


def entry(aid: str, registry: str | None = None) -> dict | None:
    """The registry entry of `aid`, or None (no bot of its own)."""
    if not _AID_RE.fullmatch(str(aid or "")):
        return None
    try:
        with open(registry or REGISTRY) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    e = data.get(aid) if isinstance(data, dict) else None
    if not isinstance(e, dict):
        return None
    if not isinstance(e.get("env_file"), str) or not _VAR_RE.fullmatch(str(e.get("token_var", ""))):
        return None
    return e


def token(aid: str, registry: str | None = None) -> str:
    """The pinned bot's token for `aid`, or "" (no bot, or its env file is unreadable)."""
    e = entry(aid, registry)
    return _env_value(os.path.expanduser(e["env_file"]), e["token_var"]) if e else ""


def tokens(registry: str | None = None) -> list[str]:
    """Every pinned bot's token: another bot may not read the same updates (tg_bots.clash)."""
    try:
        with open(registry or REGISTRY) as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    return [t for t in (token(aid, registry) for aid in data) if t] if isinstance(data, dict) else []


# -- what came through a terminal's own bot (the bridge does not repeat those turns) -------

def _typed_file(aid: str) -> str:
    return os.path.join(TYPED_DIR, f"tg_pinned-{aid}-typed.json")


def _norm(s: str) -> str:
    return " ".join((s or "").split())[:200]


def note_typed(aid: str, text: str, now: float | None = None) -> None:
    import time
    now = time.time() if now is None else now
    try:
        with open(_typed_file(aid)) as f:
            xs = [x for x in json.load(f) if isinstance(x, dict)]
    except (OSError, ValueError, TypeError):
        xs = []
    xs = (xs + [{"t": now, "text": _norm(text)}])[-TYPED_KEEP:]
    try:
        tmp = _typed_file(aid) + ".tmp"
        with open(tmp, "w") as f:
            json.dump(xs, f)
        os.replace(tmp, _typed_file(aid))
    except OSError:
        pass                                   # the bridge may repeat it; never a lost message


def typed_here(aid: str, text: str, now: float | None = None) -> bool:
    import time
    now = time.time() if now is None else now
    want = _norm(text)
    try:
        with open(_typed_file(aid)) as f:
            xs = json.load(f)
    except (OSError, ValueError):
        return False
    return any(isinstance(x, dict) and x.get("text") == want
               and now - float(x.get("t", 0)) < TYPED_WITHIN for x in xs)
