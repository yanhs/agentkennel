"""Buttons under a board question sent to Telegram (owner 21.12.2026: "when you ask me there,
make buttons with the answers").

`tracker.py ask … --options "Yes|No" --tg` sends the question with one button per option.
A tap is the answer: the question is claimed on the board (asks.claim, under its lock, so a
second tap or a tap after an answer on the board does nothing), the same line the board
types ("Owner's answer to question <id> …") goes into the asking terminal, the question is
marked, the buttons come off the message and it says what was chosen. Answering in words
(a reply, or any message to a terminal's own bot) still works, for "something else"."""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
PATTERN = r"^ask:"
LABEL_MAX = 60


def markup(qid: str, options: list[str]) -> dict:
    """Bot API reply_markup: one button per option, in a row each."""
    return {"inline_keyboard": [[{"text": o[:LABEL_MAX], "callback_data": f"ask:{qid}:{i}"}]
                                for i, o in enumerate(options)]}


def parse(data: str) -> tuple[str, int] | None:
    parts = (data or "").split(":")
    if len(parts) != 3 or parts[0] != "ask" or not parts[2].isdigit():
        return None
    return parts[1], int(parts[2])


def _asks():
    sys.path.insert(0, os.path.join(HERE, "tasks-dashboard"))
    import asks
    return asks


def _default_deliver(aid: str, line: str) -> tuple[bool, str]:
    sys.path.insert(0, os.path.join(HERE, "tasks-dashboard"))
    import asks_deliver
    return asks_deliver.deliver(aid, line)


async def on_tap(query, owner_id: int, deliver=None, state: Path | None = None) -> str:
    """Handle one tap; returns what happened: answered / undelivered / taken / gone / not-owner.
    deliver: async (aid, line) -> (ok, why); default: the board's way of typing."""
    if getattr(getattr(query, "from_user", None), "id", None) != owner_id:
        await query.answer()
        return "not-owner"
    asks = _asks()
    state = state or asks.STATE
    got = parse(query.data)
    q = asks.get(state, got[0]) if got else None
    opts = (q or {}).get("options") or []
    if q is None or got[1] >= len(opts):
        await query.answer("This question is no longer on the board.")
        await _drop_buttons(query, "")
        return "gone"
    choice = opts[got[1]]
    code, claimed = await asyncio.to_thread(asks.claim, state, q["id"], choice, "telegram")
    if code != 200:
        said = claimed.get("answer") or ""
        await query.answer(f"Already answered: {said}"[:190] if said else "Already answered.")
        await _drop_buttons(query, f"✅ {said}" if said else "")
        return "taken"
    line = asks.typed_line(claimed, claimed["answer"])
    if deliver is None:
        ok, why = await asyncio.to_thread(_default_deliver, q["aid"], line)
    else:
        ok, why = await deliver(q["aid"], line)
    await asyncio.to_thread(asks.finish, state, q["id"], ok, why)
    if ok:
        await query.answer("✅")
        await _drop_buttons(query, f"✅ {choice}")
        return "answered"
    await query.answer("Not delivered — Retry on the board.")
    await _drop_buttons(query, f"⚠️ {choice} — not delivered ({why}); Retry on the board")
    return "undelivered"


async def _drop_buttons(query, note: str) -> None:
    """Take the buttons off and, if there is a note, add it under the question."""
    msg = getattr(query, "message", None)
    text = getattr(msg, "text", None) or ""
    try:
        if note and text:
            await query.edit_message_text(f"{text}\n\n{note}", reply_markup=None)
        else:
            await query.edit_message_reply_markup(reply_markup=None)
    except Exception:          # an old message, or unchanged: the answer stands anyway
        pass
