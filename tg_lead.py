"""Notices of the terminals the owner is NOT talking to: to a lead terminal, not to his chat.

Owner 22.12.2026, when questions of another terminal landed in the main bot's chat: "why do
things that are not from the picked agent come here at all?", then: "maybe that is what should
go to the CEO agent?". With TG_NOTICES_TO=<terminal id> (.env, off by default) tg_tell.py types
such a message into that terminal; its agent answers the asker or brings it to the owner. A
question stays on the board either way. The picked terminal, the lead itself and a terminal
with a bot of its own write to Telegram as before.

The lead cannot take it (a shell or a menu in its pane, Claude did not start) -> the message
goes to TG_NOTICES_FALLBACK_CMD, run with the text as its last argument (a script that sends it
to a notifications bot, say); without one, or when it fails, the sender gets exit 1 and why."""
from __future__ import annotations

import json
import os
import shlex
import subprocess
import sys

import library

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(HERE, ".tg_bridge_state.json")     # the bridge's: {"<chat>": "<picked id>"}
MAX_TEXT = 4000
MAX_FALLBACK = 1000
FALLBACK_TIMEOUT = 90


def picked(owner: str, state_file: str | None = None) -> str:
    """The terminal picked with /use in the owner's private chat, "" when none."""
    try:
        with open(state_file or STATE_FILE) as f:
            return str(json.load(f).get(str(owner)) or "")
    except (OSError, ValueError, AttributeError):
        return ""


def _real(aid: str, lib_file: str | None) -> str:
    """The id an old number or id leads to now; "" for a terminal that is not there."""
    try:
        e = library.find_or_alias(library.load(lib_file or library.LIB_FILE), aid)
    except (OSError, ValueError, library.CorruptRegistry):
        return ""
    return "" if e is None or library.is_trashed(e) else e["id"]


def lead_for(aid: str, owner: str, lead: str, lib_file: str | None = None,
             state_file: str | None = None) -> str:
    """The terminal that gets `aid`'s message instead of the owner's chat, "" = send it there."""
    lead = _real(lead.strip(), lib_file) if lead.strip() else ""
    if not lead:
        return ""
    now = picked(owner, state_file)
    me = _real(aid, lib_file) or aid
    return "" if me in (lead, now, _real(now, lib_file) if now else "") else lead


def _one_line(text: str) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def line(label: str, text: str, qid: str | None = None) -> str:
    """One line for the lead: whose words these are (an agent's, not the owner's), what to do."""
    text = _one_line(text)[:MAX_TEXT]
    if qid:
        return (f"[Question {qid} for the owner from the agent in terminal {label}; not the owner's "
                f"words. Answer that terminal yourself and run tracker.py ask-close {qid}, or bring "
                f"it to the owner; it is on the board too.] {text}")
    return (f"[Message for the owner from the agent in terminal {label}; not the owner's words. "
            f"Bring it to the owner only if it needs them.] {text}")


def type_into(aid: str, text: str) -> tuple[bool, str]:
    """Typed the way the board types an answer (asks_deliver): never into a shell or a menu."""
    path = os.path.join(HERE, "tasks-dashboard")
    if path not in sys.path:
        sys.path.append(path)
    import asks_deliver
    return asks_deliver.deliver(aid, text)


def _fallback(cmd: str, text: str) -> bool:
    try:
        argv = shlex.split(cmd)
        return bool(argv) and subprocess.run([*argv, text], stdout=subprocess.DEVNULL,
                                             stderr=subprocess.DEVNULL,
                                             timeout=FALLBACK_TIMEOUT).returncode == 0
    except (OSError, ValueError, subprocess.SubprocessError):
        return False


def pass_on(lead: str, label: str, text: str, qid: str | None = None, fallback_cmd: str = "",
            deliver=None) -> tuple[int, str]:
    """Hand the message to the lead terminal, or to the fallback. (exit code, what happened)"""
    ok, why = (deliver or type_into)(lead, line(label, text, qid))
    if ok:
        return 0, (f"another terminal is picked in Telegram, so this went to the lead terminal {lead} "
                   f"as {label}")
    board = f" Question {qid} is on the board." if qid else ""
    if _fallback(fallback_cmd, f"{label}: {_one_line(text)[:MAX_FALLBACK]}{board}"):
        return 0, f"the lead terminal {lead} did not take it ({why}); sent by TG_NOTICES_FALLBACK_CMD"
    return 1, f"not delivered: the lead terminal {lead} did not take it ({why}), and no fallback worked"
