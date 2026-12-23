"""Claude Code's permission questions in Telegram (AGENTKENNEL_PERMISSIONS=ask, and its own rm check).

On the terminal the question is "Do you want to proceed?" with the command above it. In
Telegram two things have to hold before a tap may count as an answer:

  * the person sees what they allow. The command comes whole from the conversation's file
    (the unanswered tool call); the screen, 24 lines high, often shows only its end. When the
    file has no call that matches the screen (a subagent's), the screen's part is shown and said
    to be a part;
  * the tap answers that very question. Buttons carry `key`; if another question is open by
    then, the tap is refused (every one of them reads "1. Yes").

tg_bridge.parse_menu adds "screen" to such a menu, enrich_menu calls `add`.
"""
from __future__ import annotations

import hashlib
import json
import os
import re

LIMIT = 2600                      # characters of the command; the options must fit after it
TAIL_BYTES = 2_000_000
_BORDER = set("─━═")
_CUT = "… (the beginning is not on the screen: open the terminal before you say yes)\n"


def is_prompt(menu: dict | None) -> bool:
    return bool(menu) and (menu.get("question") or "").lower().startswith("do you want to")


def on_screen(lines: list, question_at: int) -> str:
    """What stands above the question: up to the dialog's top border, or, when that has
    scrolled away, all there is, marked as cut."""
    got = []
    for line in reversed(lines[:question_at]):
        s = line.strip()
        if len(s) > 10 and set(s) <= _BORDER:
            break
        got.append(re.sub(r"^\s*│ ?", "", line).rstrip())
    else:
        got.append(_CUT.rstrip("\n"))
    got.reverse()
    text = "\n".join(got)
    text = re.sub(r"(?m)^ *Tip:.*\n(?:^ *below\n)?", "", text)
    text = re.sub(r"(?m)^ *This command requires approval *$", "", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip("\n")


def _unanswered(path: str | None) -> list:
    """The conversation's tool calls that have no result yet: [{id, name, input}]."""
    if not path:
        return []
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - TAIL_BYTES))
            data = f.read()
    except OSError:
        return []
    calls: dict = {}
    for raw in data.splitlines():
        if b"tool_use" not in raw and b"tool_result" not in raw:
            continue
        try:
            content = (json.loads(raw).get("message") or {}).get("content")
        except (ValueError, AttributeError):
            continue                                  # the first line of the tail is cut
        for b in content if isinstance(content, list) else []:
            if not isinstance(b, dict):
                continue
            if b.get("type") == "tool_use":
                calls[b.get("id")] = b
            elif b.get("type") == "tool_result":
                calls.pop(b.get("tool_use_id"), None)
    return list(calls.values())


def _describe(call: dict) -> str:
    inp = call.get("input") or {}
    if call.get("name") == "Bash":
        return str(inp.get("command") or "")
    path = inp.get("file_path") or inp.get("notebook_path")
    if path:
        new = inp.get("content", inp.get("new_string", inp.get("new_source")))
        old = inp.get("old_string")
        return (f"{call.get('name')} {path}"
                + (f"\n- {old}" if old else "") + (f"\n+ {new}" if new else ""))
    return f"{call.get('name')} {json.dumps(inp, ensure_ascii=False)}"


def _squeeze(s: str) -> str:
    return re.sub(r"[\s│]+", "", s)


def _matches(call: dict, screen: str) -> bool:
    """The call is the one on the screen: its last words (a file's name) stand there."""
    inp = call.get("input") or {}
    path = inp.get("file_path") or inp.get("notebook_path")
    want = os.path.basename(path) if path else _squeeze(str(inp.get("command") or ""))[-40:]
    return bool(want) and _squeeze(want) in _squeeze(screen)


def _clip(text: str) -> str:
    if len(text) <= LIMIT:
        return text
    half = LIMIT // 2
    return (f"{text[:half]}\n… ({len(text) - 2 * half} more characters: read them in the terminal "
            f"before you say yes) …\n{text[-half:]}")


def add(menu: dict, path: str | None) -> dict:
    """The menu with "detail" (what is being allowed) and "key" (which question this is)."""
    screen = menu.get("screen") or ""
    call = next((c for c in _unanswered(path) if _matches(c, screen)), None)
    ident = str(call.get("id")) if call else f"{screen}|{menu['options']}"
    return {**menu, "detail": _clip(_describe(call) if call else screen),
            "key": hashlib.sha256(ident.encode()).hexdigest()[:8]}
