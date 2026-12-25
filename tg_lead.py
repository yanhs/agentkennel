"""Notices of the terminals the owner is NOT talking to: to a lead terminal, not to his chat.

Owner 22.12.2026, when questions of another terminal landed in the main bot's chat: "why do
things that are not from the picked agent come here at all?", then: "maybe that is what should
go to the CEO agent?". With TG_NOTICES_TO=<terminal id> (.env, off by default) tg_tell.py types
such a message into that terminal; its agent answers the asker or brings it to the owner. A
question stays on the board either way. The picked terminal, the lead itself and a terminal
with a bot of its own write to Telegram as before.

The lead cannot take it (a shell or a menu in its pane, Claude did not start) -> the message
goes to TG_NOTICES_FALLBACK_CMD, run with the text as its last argument (a script that sends it
to a notifications bot, say); without one, or when it fails, the sender gets exit 1 and why.

Claude Code records such a line as typed by hand ("turnOrigin": "human"), like the owner's own
words. ROUTED_FILE lists every line typed this way, exactly as typed: is_routed() tells them apart
(tg_follow), and so can anyone who looks up in a transcript what the owner said:
`tg_lead.py is-routed "<text>"` exits 0 for a routed line, 1 for any other. A script of yours that
types into a terminal (a timer, say) lists its line first with `tg_lead.py note <terminal id>
"<text>"`: then Chat does not show it as the person's own words."""
from __future__ import annotations

import fcntl
import json
import os
import re
import shlex
import subprocess
import sys
import time

import library

HERE = os.path.dirname(os.path.abspath(__file__))
STATE_FILE = os.path.join(HERE, ".tg_bridge_state.json")     # the bridge's: {"<chat>": "<picked id>"}
ROUTED_FILE = os.path.join(HERE, ".sessions", "tg_routed.json")
ROUTED_KEEP = 1000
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


FROM_AGENT = "for the owner from the agent in terminal"
_OPENING = re.compile(r"\s*\[(?:Message|Question q[0-9a-f]{4,8}) " + FROM_AGENT + " ")


def _routed() -> list:
    try:
        with open(ROUTED_FILE) as f:
            return [x for x in json.load(f) if isinstance(x, dict)]
    except (OSError, ValueError, TypeError):
        return []


def note_routed(lead: str, label: str, text: str, qid: str | None) -> None:
    """Listed BEFORE it is typed: the bridge may look at the new turn at once."""
    os.makedirs(os.path.dirname(ROUTED_FILE), exist_ok=True)
    with open(ROUTED_FILE + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        xs = _routed() + [{"t": int(time.time()), "to": lead, "from": label, "q": qid, "line": text}]
        tmp = f"{ROUTED_FILE}.{os.getpid()}.tmp"
        with open(tmp, "w") as f:
            json.dump(xs[-ROUTED_KEEP:], f, ensure_ascii=False)
        os.chmod(tmp, 0o600)
        os.replace(tmp, ROUTED_FILE)


def is_routed(text: str) -> bool:
    """Was this line typed here for another agent? By its opening, or by the list."""
    text = (text or "").strip()
    return bool(text) and (bool(_OPENING.match(text)) or any(x.get("line") == text for x in _routed()))


def _one_line(text: str) -> str:
    return " ".join("".join(c if c.isprintable() else " " for c in text).split())


def line(label: str, text: str, qid: str | None = None) -> str:
    """One line for the lead: whose words these are (an agent's, not the owner's), what to do."""
    text = _one_line(text)[:MAX_TEXT]
    if qid:
        return (f"[Question {qid} {FROM_AGENT} {label}; not the owner's "
                f"words. Answer that terminal yourself and run tracker.py ask-close {qid}, or bring "
                f"it to the owner; it is on the board too.] {text}")
    return (f"[Message {FROM_AGENT} {label}; not the owner's words. "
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
    said = line(label, text, qid)
    try:
        note_routed(lead, label, said, qid)
    except OSError as ex:                      # its opening words still tell it apart
        print(f"tg_lead: not listed: {type(ex).__name__}", file=sys.stderr)
    ok, why = (deliver or type_into)(lead, said)
    if ok:
        return 0, (f"another terminal is picked in Telegram, so this went to the lead terminal {lead} "
                   f"as {label}")
    board = f" Question {qid} is on the board." if qid else ""
    if _fallback(fallback_cmd, f"{label}: {_one_line(text)[:MAX_FALLBACK]}{board}"):
        return 0, f"the lead terminal {lead} did not take it ({why}); sent by TG_NOTICES_FALLBACK_CMD"
    return 1, f"not delivered: the lead terminal {lead} did not take it ({why}), and no fallback worked"


def main(argv: list[str]) -> int:
    if len(argv) == 2 and argv[0] == "is-routed":
        return 0 if is_routed(argv[1]) else 1
    if len(argv) == 3 and argv[0] == "note" and library.valid_id(argv[1]) and argv[2].strip():
        note_routed(argv[1], "script", argv[2].strip(), None)
        return 0
    print('usage: tg_lead.py is-routed "<text>" | note <terminal id> "<text>"', file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
