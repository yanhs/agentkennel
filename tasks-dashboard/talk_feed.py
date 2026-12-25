"""A terminal's transcript as a conversation: what the person wrote and the final answers.

Claude Code writes on each turn's opening record who started it (turnOrigin), and a message
that arrived while it was working as a "queued_command" attachment with an origin. From these:
  me    the person's own message. Not theirs, though recorded as typed by hand: another
        agent's message for the lead terminal and a script's line (tg_lead.is_routed), slash
        commands, the board's line about an answer (the question itself shows it);
  them  Claude's text at the end of a turn the person started or wrote into. A background
        job's turn belongs to whoever started the turn before it.
Everything else (tools, notes between steps, other agents, timers) stays in the terminal.
Read once (a big tail), then only what was added (like tg_transcript.Reader).
"""
from __future__ import annotations

import json
import os
import re
import threading
from datetime import datetime

import tg_lead

FIRST_TAIL = 48_000_000
KEEP = 400
_ANSWER_LINE = re.compile(r"Owner's answer to question q[0-9a-f]{4,8} «")
_NOT_WORDS = ("<cross-session-message", "Another Claude session sent a message", "<task-notification",
              "<command-", "<local-command-", "<bash-", "<system-reminder", "[Request interrupted")
_PASTE = re.compile(r'<pasted_content id="[^"]*">\n?(.*?)\n?</pasted_content(?: id="[^"]*")?>', re.S)
_WANTED = (b'"turnOrigin"', b'"queued_command"', b'"end_turn"', b'[Request interrupted')


def _secs(iso) -> float:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return 0.0


def _text(content) -> str:
    if isinstance(content, list):
        content = "\n".join(x.get("text", "") for x in content
                            if isinstance(x, dict) and x.get("type") == "text")
    return content.strip() if isinstance(content, str) else ""


def unpaste(text: str) -> tuple[str, list | None]:
    """Claude Code wraps what was pasted in a tag. (the text without tags, its parts with the
    pasted ones marked as quotes); no parts when nothing or everything was pasted."""
    bits = _PASTE.split(text)                    # own words, paste, own words, ...
    parts = [{"quote": n % 2 == 1, "text": b.strip()} for n, b in enumerate(bits) if b.strip()]
    mixed = any(p["quote"] for p in parts) and not all(p["quote"] for p in parts)
    return "\n\n".join(p["text"] for p in parts), parts if mixed else None


class Feed:
    """One transcript's state: items so far, whose turn it is, whether an answer is owed."""

    def __init__(self):
        self.items: list[dict] = []
        self.mine = False            # the running turn is the person's
        self.owed = False            # they wrote and no final answer has come yet
        self._last_msg = None        # Claude writes one message as several records

    def _said(self, t: float, uuid, text: str) -> None:
        """A message recorded as typed by hand."""
        if not text or text.startswith(_NOT_WORDS):
            return
        if tg_lead.is_routed(text):
            return
        self.mine = self.owed = True
        if not _ANSWER_LINE.match(text):
            text, parts = unpaste(text)
            if text:
                self._add({"id": uuid, "k": "me", "t": t, "text": text, **({"parts": parts} if parts else {})})

    def _add(self, item: dict) -> None:
        self.items.append(item)
        del self.items[:-KEEP]

    def line(self, raw: bytes) -> None:
        if not any(w in raw for w in _WANTED):
            return
        try:
            r = json.loads(raw)
        except ValueError:
            return
        if not isinstance(r, dict) or r.get("isSidechain"):
            return
        t, kind = _secs(r.get("timestamp")), r.get("type")
        if kind == "user":
            text = _text((r.get("message") or {}).get("content"))
            if text.startswith("[Request interrupted"):
                self.owed = False
                return
            origin = r.get("turnOrigin")
            if not origin:
                return
            if origin == "human":
                self.mine = False
                self._said(t, r.get("uuid"), text)
            elif origin != "task_notification":
                self.mine = False
        elif kind == "attachment":
            a = r.get("attachment") or {}
            if a.get("type") == "queued_command" and (a.get("origin") or {}).get("kind") == "human":
                self._said(t, r.get("uuid"), _text(a.get("prompt")))
        elif kind == "assistant":
            m = r.get("message") or {}
            if m.get("stop_reason") != "end_turn" or m.get("model") == "<synthetic>" or not self.mine:
                return
            text = _text(m.get("content"))
            if not text:
                return
            self.owed = False
            if m.get("id") and m.get("id") == self._last_msg and self.items:
                self.items[-1]["text"] += "\n\n" + text
                return
            self._last_msg = m.get("id")
            self._add({"id": r.get("uuid"), "k": "them", "t": t, "text": text})


class Reader:
    def __init__(self, first_tail: int = FIRST_TAIL):
        self._first, self._files, self._lock = first_tail, {}, threading.Lock()

    def read(self, path: str | None) -> tuple[list[dict], bool]:
        """(items oldest first, is an answer owed) of the transcript at `path`."""
        if not path:
            return [], False
        with self._lock:
            try:
                st = os.stat(path)
                f = self._files.get(path)
                if f is None or f["ino"] != st.st_ino or st.st_size < f["off"]:
                    self._files.clear()               # one manager: an old transcript is not kept
                    start = max(0, st.st_size - self._first)
                    f = self._files[path] = {"ino": st.st_ino, "off": start, "rest": b"",
                                             "cut": start > 0, "feed": Feed()}
                if st.st_size > f["off"]:
                    with open(path, "rb") as fh:
                        fh.seek(f["off"])
                        data = fh.read(st.st_size - f["off"])
                    f["off"] += len(data)
                    lines = (f["rest"] + data).split(b"\n")
                    f["rest"] = lines.pop()
                    if f["cut"] and lines:
                        lines, f["cut"] = lines[1:], False     # a tail starts mid-line
                    for raw in lines:
                        f["feed"].line(raw)
            except OSError:
                return [], False
            return [dict(x) for x in f["feed"].items], f["feed"].owed
