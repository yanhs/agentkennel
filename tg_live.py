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


def _register(session: str, task: asyncio.Task, message, baseline, user_text: str) -> LiveEntry:
    e = LiveEntry(task, message, set(baseline or ()), user_text)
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


async def run(session: str, message, baseline, user_text: str, coro) -> None:
    """Run a stream coroutine as the terminal's one live stream. Its being replaced by a
    newer one is a normal end, not an error."""
    task = asyncio.ensure_future(coro)
    _register(session, task, message, baseline, user_text)
    await asyncio.wait({task})
    if not task.cancelled():
        task.result()
