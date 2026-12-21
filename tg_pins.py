"""Terminals that have a Telegram bot of their own (a "pinned" bot, tg_pinned.py).

The owner may give one terminal its own bot, so that what this terminal sends does not
drown in the bridge's live windows, and whatever he writes to that bot goes straight to
that terminal — no /use, no Reply (owner 21.12.2026, a bot for the CEO agent).

The registry is .sessions/tg_pinned.json next to the library, with no secrets in it:

    {"0a0b0c0d": {"env_file": "/home/ubuntu/.own-bot.env", "token_var": "CEO_BOT_TOKEN"}}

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
