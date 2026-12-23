"""How a terminal's screen reads in Telegram: what came into the terminal, Claude's answer and
the tools it ran look different (owner 21.12.2026: "a command is one kind, an answer another").

Telegram bots have no colours: the means are bold, italics, monospace, quotes and folded
quotes. The answer looks as Claude wrote it (tg_markdown); a tool line is monospace under 🔧; its output is a quote,
folded when long so the answer does not drown; what came in (a finished background job, a
followed turn's heading) is 📥 italics; the spinner and timing lines are italics.

Everything is escaped first, so an answer with < > & or half-written markup is shown as
text, never read as tags. The caller still sends plain text if Telegram refuses the markup.

Which terminals get it: `.sessions/tg_format_on.json`, a list of terminal ids, or ["*"] for
all; read on every message, so turning it on or off needs no restart. No file: everyone gets
it (on by default); an empty list ([]) or a broken file: the old plain look."""
from __future__ import annotations

import html as _html
import json
import os
import re

import tg_markdown

ON_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), ".sessions", "tg_format_on.json")

FOLD_LINES = 3          # an output longer than this folds away
FOLD_CHARS = 300

# Bash(…), Update(file), Web Search("…"), CronCreate(…) — a tool call
_TOOL = re.compile(r"^[A-Z][A-Za-z0-9_]*(?: [A-Z][A-Za-z0-9_]*)?\(")
# the folded summary of several calls: "Ran 1 shell command", "Searched for 1 pattern, read 2 files"
_SUMMARY = re.compile(r"^(Ran|Read|Searched|Listed|Wrote|Edited|Updated|Fetched|Called|Created|"
                      r"Made|Used|Did not run|Found|Loaded)\b.*\d")
_STATUS = tuple("✻✶✳✢✽·⏳")
_CAME = re.compile(r"^(Background command .* (completed|failed|was stopped)|"
                   r"(Agent|Task|Workflow) .* (completed|finished|failed)|🔔 |➡️ |↩️ )")
_OUT = ("⎿", "│")


def on(aid: str, path: str | None = None) -> bool:
    try:
        with open(path or ON_FILE) as f:
            ids = json.load(f)
    except FileNotFoundError:
        return True
    except (OSError, ValueError):
        return False
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        return False
    return "*" in ids or bool(aid) and aid in ids


def kinds(text: str) -> list[tuple[str, str]]:
    """Each screen line with its kind: tool, out, came, status, text ('' for a blank line)."""
    res, block = [], ""            # block: inside a tool call ("tool") or its output ("out")
    for line in text.split("\n"):
        s = line.strip()
        if not s:
            res.append(("", line))
            block = ""
            continue
        if s.startswith(_OUT) and block:
            block = "out"
        elif s.startswith(_OUT):
            block = "out"
        elif _TOOL.match(s) or _SUMMARY.match(s):
            block = "tool"
        elif block:
            pass                   # a wrapped command, or more output, until a blank line
        elif s.startswith(_STATUS):
            res.append(("status", line))
            continue
        elif _CAME.match(s):
            res.append(("came", line))
            continue
        else:
            res.append(("text", line))
            continue
        res.append((block, line))
    return res


def _out_line(line: str) -> str:
    s = line.lstrip()
    if s.startswith("⎿"):
        s = s[1:].lstrip(" \xa0")
    return s


def _render(lines: list[tuple[str, str]]) -> str:
    out, i = [], 0
    while i < len(lines):
        kind, line = lines[i]
        e = _html.escape(line, quote=False)
        if kind == "tool":                         # one 🔧 for a call and its wrapped lines
            j = i
            while j < len(lines) and lines[j][0] == "tool":
                j += 1
            body = "\n".join(l for _, l in lines[i:j])
            out.append(f"🔧 <code>{_html.escape(body, quote=False)}</code>")
            i = j
            continue
        if kind == "out":
            j = i
            while j < len(lines) and lines[j][0] == "out":
                j += 1
            body = [_out_line(l) for _, l in lines[i:j]]
            fold = len(body) > FOLD_LINES or sum(map(len, body)) > FOLD_CHARS
            tag = "blockquote expandable" if fold else "blockquote"
            out.append(f"<{tag}>" + _html.escape("\n".join(body), quote=False) + "</blockquote>")
            i = j
            continue
        if kind in ("code", "quote"):               # lines in a row are one block
            j = i
            while j < len(lines) and lines[j][0] == kind:
                j += 1
            tag, show = (("pre", lambda l: _html.escape(l, quote=False)) if kind == "code"
                         else ("blockquote", tg_markdown.html))
            out.append(f"<{tag}>" + "\n".join(show(l) for _, l in lines[i:j]) + f"</{tag}>")
            i = j
            continue
        if kind in ("md", "head"):
            out.append(tg_markdown.html(line) if kind == "md"
                       else f"<b>{_html.escape(tg_markdown.plain(line), quote=False)}</b>")
        elif kind == "status":
            out.append(f"<i>{e}</i>")
        elif kind == "came":
            out.append(f"📥 <i>{e}</i>")
        else:
            out.append(e)
        i += 1
    return "\n".join(out)


def html(text: str) -> str:
    return _render(kinds(text))


def visible_len(h: str) -> int:
    return len(_html.unescape(re.sub(r"<[^>]+>", "", h)))


def _lines(text: str, texts: list[str] | None) -> list[tuple[str, str]]:
    return tg_markdown.weave(kinds(text), texts or [])


def fit(text: str, limit: int = 4096, texts: list[str] | None = None) -> str:
    """The tail of `text` as markup that Telegram shows within `limit` characters.
    texts: what Claude wrote in it (markdown, from the transcript)."""
    lines = _lines(text, texts)
    h = _render(lines)
    while visible_len(h) > limit and len(lines) > 1:
        drop = max(1, len(lines) // 20)
        lines = lines[drop:]
        h = _render(lines)
    if visible_len(h) > limit:                      # one enormous line
        return _html.escape(tg_markdown.plain_line(*lines[0])[-(limit - 10):], quote=False)
    return h


def parts(text: str, limit: int = 3900, texts: list[str] | None = None) -> list[tuple[str, str]]:
    """Telegram-sized (plain, markup) pairs on line boundaries; a quote or a code block cut
    between two parts closes in the first and opens again in the second."""
    return _split(_lines(text, texts), limit)


def answer(md: str, limit: int = 3900) -> list[tuple[str, str]]:
    """Claude's text alone (markdown), as (plain, markup) messages."""
    return _split(tg_markdown.lines(md.strip()), limit)


def _split(lines: list[tuple[str, str]], limit: int) -> list[tuple[str, str]]:
    res, cur, size = [], [], 0
    for kind, line in lines:
        while len(line) > limit - 10:               # a single very long line
            cut = line.rfind(" ", limit // 2, limit - 10) + 1 or limit - 10
            head, line = line[:cut], line[cut:]
            if cur:
                res.append(cur)
            res.append([(kind, head)])
            cur, size = [], 0
        add = len(line) + 4                         # + the line break and a mark
        if cur and size + add > limit:
            res.append(cur)
            cur, size = [], 0
        cur.append((kind, line))
        size += add
    if cur:
        res.append(cur)
    return [("\n".join(tg_markdown.plain_line(k, l) for k, l in p), _render(p))
            for p in res if any(l.strip() for _, l in p)] or [("", "")]
