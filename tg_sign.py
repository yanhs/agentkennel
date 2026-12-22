"""The last line of every message with a terminal's text in the main bot: whose text it is.

Owner 22.12.2026: "it would be handy if the terminal were signed at the bottom, because it is
not always clear" — a long message scrolls its header away. The name is the panel's, not the
conversation's title: "— Android · de36ebcc". Italics in the new look, plain when it is off."""
from __future__ import annotations

import html

NAME_MAX = 40


def line(name: str | None, aid: str) -> str:
    """The signature, "" when there is no terminal."""
    aid = str(aid or "")
    if not aid:
        return ""
    code = f"#{aid}" if aid.isdigit() and len(aid) < 4 else aid
    name = " ".join((name or "").split())
    if len(name) > NAME_MAX:
        name = name[:NAME_MAX - 1] + "…"
    return f"— {name} · {code}" if name else f"— {code}"


def room(sign: str) -> int:
    """How many characters the signature takes in a message."""
    return len(sign) + 2 if sign else 0


def plain(text: str, sign: str) -> str:
    return f"{text}\n\n{sign}" if sign else text


def markup(text: str, sign: str) -> str:
    return f"{text}\n\n<i>{html.escape(sign, quote=False)}</i>" if sign else text
