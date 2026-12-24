"""The person's three Telegram bots, and which of them a message goes to.

  main       the bridge's bot: /use and the picked terminal (tg_bridge.py)
  questions  optional: what waits for the person's answer, with its buttons (tg_questions.py)
  notify     optional: what the person only has to know

One rule decides (docs/telegram.md, "Which bot gets what"): AgentKennel or an agent waits for an
answer -> questions; nobody waits and nothing has to be done -> notify; all else -> main. A bot
that isn't set, or doesn't answer, is stood in for by the main one, so nothing is lost.

The two extra tokens live next to the main one in .sessions/telegram.json (mode 600), written by
the dashboard's Telegram page, also when systemd runs the bridge with the main token from .env.
Tokens are never printed or logged; `mask` is all a page may show.
"""
from __future__ import annotations

import json
import os
import re
import time

import envcompat
import tg_pins

HERE = os.path.dirname(os.path.abspath(__file__))
KEYS = {"main": "token", "questions": "questions_token", "notify": "notify_token"}
NAMES = {"main": "main bot", "questions": "questions bot", "notify": "notifications bot"}
LOG_MAX = 256 * 1024                    # bytes; then the older half goes
POLLED = ("main", "questions")          # these read their updates: one reader per bot
TOKEN_RE = re.compile(r"\d+:[A-Za-z0-9_-]+")


class Refused(str):
    """A message of the Telegram page that says no."""


def conf_path() -> str:
    return envcompat.get("TG_CONF") or os.path.join(HERE, ".sessions", "telegram.json")


def load(path: str | None = None) -> dict:
    try:
        with open(path or conf_path()) as f:
            cfg = json.load(f)
        return cfg if isinstance(cfg, dict) else {}
    except (OSError, ValueError):
        return {}


def save(cfg: dict, path: str) -> None:
    """Whole or not at all: the bridge reads this file while the page writes it."""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(cfg, f)
    os.replace(tmp, path)


def _state_path() -> str:
    return conf_path() + ".state"


def answered(role: str, ok: bool) -> None:
    """Remember that an extra bot did not take a message, until it does: the page says it."""
    try:
        state = load(_state_path())
        if ok == (role not in state):
            return
        if ok:
            state.pop(role)
        else:
            state[role] = int(time.time())
        save(state, _state_path())
    except OSError:                    # a sender that may not write here: the message matters more
        pass


def log_path() -> str:
    return conf_path() + ".log"


def sent(bot: str, sender: str, ok: bool) -> None:
    """One line about a message: when, which bot, who sent it, whether Telegram took it. Never its text."""
    try:
        path = log_path()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a+b") as f:
            f.write(f"{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())} {NAMES.get(bot, bot)} | {sender} | "
                    f"{'sent' if ok else 'NOT sent'}\n".encode())
            f.flush()
            if f.tell() > LOG_MAX:
                f.seek(-(LOG_MAX // 2), os.SEEK_END)
                rest = f.read().split(b"\n", 1)[-1]
                f.truncate(0)
                f.write(rest)
    except OSError:                    # the message matters more than its line
        pass


def silent_since(role: str) -> int:
    """When this bot stopped taking messages (the main one stands in for it); 0 = it is fine."""
    since = load(_state_path()).get(role)
    return since if isinstance(since, int) else 0


def mask(token: str) -> str:
    """The bot's number, which is no secret; nothing of the secret part."""
    number, colon, _ = (token or "").partition(":")
    return f"{number}:••••••" if colon and number.isdigit() else "••••••" if token else ""


def same_bot(a: str, b: str) -> bool:
    """The number before the colon is the bot: an older token of it is the same bot."""
    return bool(a) and bool(b) and a.partition(":")[0] == b.partition(":")[0]


def _guest_bot() -> str:
    return tg_pins._env_value(os.path.join(HERE, "guests", ".env"), "GUEST_BOT_TOKEN")


def clash(role: str, token: str, cfg: dict, main_token: str = "") -> str:
    """Why `token` can't be the `role` bot: it is another of the person's bots. "" = it can."""
    taken = {r: cfg.get(k) or "" for r, k in KEYS.items()}
    if role != "main" and main_token:
        taken["main"] = main_token
    for other, tok in taken.items():
        if other != role and same_bot(token, tok):
            return (f"That is your {NAMES[other]} already. Each of the three needs a bot of its own: "
                    "make another one in @BotFather with /newbot.")
    if role in POLLED:
        if any(same_bot(token, t) for t in tg_pins.tokens()):
            return "That bot already belongs to one of your terminals. Make another one in @BotFather."
        if same_bot(token, _guest_bot()):
            return "That is your guests' bot. Make another one in @BotFather."
    return ""


def extra(role: str, main_token: str = "", cfg: dict | None = None) -> str:
    """The questions or notifications bot's token, "" when the main bot stands in for it."""
    cfg = load() if cfg is None else cfg
    tok = cfg.get(KEYS[role]) or ""
    if not isinstance(tok, str) or not TOKEN_RE.fullmatch(tok) or clash(role, tok, cfg, main_token):
        return ""
    return tok
