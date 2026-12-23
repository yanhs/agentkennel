"""Follow the chat's terminal between replies: a turn the agent starts by itself.

03.12.2026 the owner: a reply in Telegram stopped and nothing more came, though the terminal
went on working. The bridge followed only a reply a Telegram message had started; an agent
that ends a turn with "running it in the background, I'll answer when it is done" answers in
a new turn of its own, which nobody watched. step() decides, from the transcript, when such a
turn has started; the bridge then posts it like any reply."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

import tg_lead

# after a stream ends, the transcript may still be catching up with the turn it posted
# (a stream can finish from the screen first): records this soon after are that turn's
# tail unless they say something the posted final did not
AFTER_STREAM = 20.0


@dataclass
class Mem:
    aid: str | None = None
    seen: set = field(default_factory=set)
    stream_seen_at: float = -1e9      # last time a stream (or typing) was running


def _norm(s: str) -> str:
    return re.sub(r"[\W_]+", "", (s or "").lower())


def _posted(text: str, final: str) -> bool:
    t = _norm(text)
    return not t or t[:60] in _norm(final)


def step(mem: Mem, aid: str, busy: bool, records: list[tuple[str, str]],
         last_final: str, now: float) -> set | None:
    """records: [(uuid, text)] of the terminal's transcript. Returns the baseline of a new
    turn the agent started by itself (post it from there), else None. Updates mem."""
    uuids = {u for u, _ in records if u}
    if aid != mem.aid:                       # a newly picked terminal: start quietly
        mem.aid, mem.seen, mem.stream_seen_at = aid, uuids, -1e9
        return None
    if busy:                                 # a stream shows it
        mem.seen, mem.stream_seen_at = uuids, now
        return None
    new = [(u, t) for u, t in records if u and u not in mem.seen]
    if not new:
        return None
    if now - mem.stream_seen_at < AFTER_STREAM and all(_posted(t, last_final) for _, t in new):
        mem.seen = uuids                     # the tail of the turn the stream already posted
        return None
    base, mem.seen = set(mem.seen), uuids
    return base


# ── who started the turn (owner 21.12.2026: retell only the owner's turns) ─────────────
# Claude Code writes on each turn's opening record where it came from (turnOrigin):
# "human" (typed into the terminal: from Telegram through the bridge, or in the panel),
# "peer" (another session's message), "task_notification" (a background job finished),
# "scheduled" (a timer), "system". A job's turn belongs to whoever started the job: the
# turn before it (03.12.2026 the owner waited for "I'll answer when it is done").
ORIGIN_TAIL = 8 * 1024 * 1024
_ORIGIN = re.compile(rb'"turnOrigin":"([a-z_]+)"')


def _text_of(line: bytes) -> str:
    """What a user record says, "" when it says nothing readable."""
    try:
        c = (json.loads(line).get("message") or {}).get("content")
    except (ValueError, AttributeError):
        return ""
    if isinstance(c, list):
        c = " ".join(x.get("text", "") for x in c if isinstance(x, dict))
    return c if isinstance(c, str) else ""


def opener_text(path: str | None) -> str:
    """The text of the latest main-thread turn opener typed by the owner, or ""."""
    if not path:
        return ""
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - ORIGIN_TAIL))
            data = f.read()
    except OSError:
        return ""
    for line in reversed(data.splitlines()):
        if b'"turnOrigin":"human"' in line and b'"isSidechain":true' not in line:
            return _text_of(line)
    return ""


def owner_started(path: str | None) -> bool | None:
    """True: the terminal's latest turn traces back to the owner; False: to someone else;
    None: the transcript does not say (then the caller keeps its old way)."""
    if not path:
        return None
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - ORIGIN_TAIL))
            data = f.read()
    except OSError:
        return None
    for line in reversed(data.splitlines()):
        if b'"turnOrigin"' not in line or b'"isSidechain":true' in line:
            continue
        m = _ORIGIN.search(line)
        if not m:
            continue
        origin = m.group(1).decode()
        if origin == "task_notification":
            continue                         # whose job? the turn before says
        # another agent's message for the owner, typed into the lead terminal (tg_lead), is
        # recorded as typed by hand too: not the owner's
        return origin == "human" and not tg_lead.is_routed(_text_of(line))
    return None
