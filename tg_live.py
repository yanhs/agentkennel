"""One live reply window per terminal in Telegram.

03.12.2026 the owner sent a second message while a reply was streaming and got two Telegram
messages showing the same screen, edited in turns, each with its own final. Now each terminal
has at most one running stream: a new one takes over the old window's turn (same baseline,
so the final covers the whole turn) and the old window ends with "continued below"."""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

CONTINUED = "\n\n⤵️ continued below"
TYPING_GRACE = 15.0     # s: a message was just typed, its stream is about to start


@dataclass
class LiveEntry:
    task: asyncio.Task
    message: object
    baseline: set
    user_text: str           # "" for a turn the agent started by itself (the follower)
    last: str = ""           # what the window shows now
    head: str = ""           # the heading of a followed turn ("🔔 «name» continues:")


_live: dict[str, LiveEntry] = {}
_typing: dict[str, float] = {}


def running(session: str) -> LiveEntry | None:
    e = _live.get(session)
    return e if e is not None and not e.task.done() else None


def mark_typing(session: str) -> None:
    _typing[session] = time.monotonic()


def busy(session: str) -> bool:
    """A reply is streaming for this terminal, or a message was just typed into it."""
    return running(session) is not None or time.monotonic() - _typing.get(session, -1e9) < TYPING_GRACE


def note_shown(session: str, text: str) -> None:
    """The running stream of `session` now shows `text` (kept for its "continued" edit)."""
    e = _live.get(session)
    if e is not None and e.task is asyncio.current_task():
        e.last = text


def _register(session: str, task: asyncio.Task, message, baseline, user_text: str,
              head: str = "") -> LiveEntry:
    e = LiveEntry(task, message, set(baseline or ()), user_text, head=head)
    _live[session] = e

    def forget(_t, s=session, me=e):
        if _live.get(s) is me:
            _live.pop(s, None)
    task.add_done_callback(forget)
    return e


async def take_over(session: str, edit) -> LiveEntry | None:
    """Stop the terminal's running stream, if any; its window keeps what it showed plus
    "continued below" (edit: coroutine(message, text)). Returns the stopped entry."""
    e = running(session)
    if e is None:
        return None
    e.task.cancel()
    await asyncio.wait({e.task}, timeout=5)
    body = (e.last or "…")[-(4096 - len(CONTINUED)):]
    try:
        await edit(e.message, body + CONTINUED)
    except Exception:
        pass
    return e


async def move_below(session: str, send, edit) -> tuple[object, LiveEntry] | None:
    """18.12.2026 the owner: after /use on the same terminal the reply kept updating in the
    message ABOVE the re-read. If the terminal has a running stream, stop it (its window says
    "continued below") and send a new window under everything, opening with what the old one
    showed. Returns (new message, stopped entry) for the caller to stream the same turn into,
    or None when nothing was streaming."""
    e = running(session)
    if e is None:
        return None
    await take_over(session, edit)
    msg = await send((e.last or e.head or "…")[-4096:])
    return msg, e


async def run(session: str, message, baseline, user_text: str, coro, head: str = "") -> None:
    """Run a stream coroutine as the terminal's one live stream. Its being replaced by a
    newer one is a normal end, not an error."""
    task = asyncio.ensure_future(coro)
    _register(session, task, message, baseline, user_text, head)
    await asyncio.wait({task})
    if not task.cancelled():
        task.result()
