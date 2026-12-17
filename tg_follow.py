"""Follow the chat's terminal between replies: a turn the agent starts by itself.

03.12.2026 the owner: a reply in Telegram stopped and nothing more came, though the terminal
went on working. The bridge followed only a reply a Telegram message had started; an agent
that ends a turn with "running it in the background, I'll answer when it is done" answers in
a new turn of its own, which nobody watched. step() decides, from the transcript, when such a
turn has started; the bridge then posts it like any reply."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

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
