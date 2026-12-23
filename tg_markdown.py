"""Claude's answer as it wrote it, for Telegram: bold, italics, code, links, headings, lists.

An answer is markdown. The terminal draws it, but the bridge reads the screen as bare text, so
the look was lost, and so was the top of an answer longer than the screen (Claude Code draws
on the alternate screen: nothing scrolls into tmux's history). The transcript has the whole
answer; weave() finds each of its texts on the screen and puts the original there.

Every line is marked up by itself, so a message can be cut between any two lines, and markup
that is not closed (an answer still being written) stays as the characters it is. Telegram has
no tables: a table is preformatted text with its columns lined up.

lines(md) -> [(kind, line)], the kinds tg_format._render knows: md, head, quote (a line of
markdown), code (monospace, as is), '' (blank)."""
from __future__ import annotations

import html as _html
import re
import unicodedata

KINDS = ("md", "head", "quote", "code")

_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_HEAD = re.compile(r"^\s{0,3}#{1,6}\s+(.*?)\s*#*$")
_RULE = re.compile(r"^\s{0,3}([-*_])(\s*\1){2,}\s*$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(?=\S)")
_QUOTE = re.compile(r"^\s{0,3}>\s?")
_TABLE_SEP = re.compile(r"^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$")

_INLINE = re.compile(
    r"(?P<esc>\\[\\`*_~\[\]()#|>])"
    r"|(?P<tick>`+)(?P<code>.+?)(?<!`)(?P=tick)(?!`)"
    r"|\[(?P<label>[^\[\]]+)\]\(<?(?P<url>[^()\s<>]+(?:\([^()\s]*\)[^()\s<>]*)?)>?\)"
    r"|\*\*(?=\S)(?P<b1>.+?)(?<=\S)\*\*(?!\*)"
    r"|(?<!\w)__(?=\S)(?P<b2>.+?)(?<=\S)__(?!\w)"
    r"|~~(?=\S)(?P<s>.+?)(?<=\S)~~"
    r"|(?<![\w*])\*(?=[^\s*])(?P<i1>[^*]+?)(?<=\S)\*(?![\w*])"
    r"|(?<!\w)_(?=[^\s_])(?P<i2>[^_]+?)(?<=\S)_(?!\w)")
_TAGS = (("b1", "b"), ("b2", "b"), ("s", "s"), ("i1", "i"), ("i2", "i"))


def _inline(s: str, markup: bool) -> str:
    esc = (lambda t: _html.escape(t, quote=False)) if markup else (lambda t: t)
    out, at = [], 0
    for m in _INLINE.finditer(s):
        out.append(esc(s[at:m.start()]))
        at = m.end()
        if m["esc"]:
            out.append(esc(m["esc"][1]))
        elif m["code"] is not None:
            code = m["code"]
            if code.startswith(" ") and code.endswith(" ") and code.strip():
                code = code[1:-1]                  # `` `x` `` : the spaces only keep them apart
            out.append(f"<code>{esc(code)}</code>" if markup else code)
        elif m["url"]:
            label, url = _inline(m["label"], markup), m["url"]
            if markup and re.match(r"(?i)(https?|tg)://", url):
                out.append(f'<a href="{_html.escape(url)}">{label}</a>')
            else:                                  # a path on the server: no link to tap
                out.append(label if m["label"].strip("`") == url else f"{label} ({esc(url)})")
        else:
            for group, tag in _TAGS:
                if m[group] is not None:
                    inner = _inline(m[group], markup)
                    out.append(f"<{tag}>{inner}</{tag}>" if markup else inner)
                    break
    out.append(esc(s[at:]))
    return "".join(out)


def html(line: str) -> str:
    """One line of markdown as Telegram HTML; always well-formed."""
    return _inline(line, True)


def plain(line: str) -> str:
    """The same line without its marks."""
    return _inline(line, False)


def _width(s: str) -> int:
    return sum(0 if unicodedata.combining(c) else 2 if unicodedata.east_asian_width(c) in "WF" else 1
               for c in s)


def _cells(row: str) -> list[str]:
    row = row.strip()
    row = row[1:] if row.startswith("|") else row
    row = row[:-1] if row.endswith("|") and not row.endswith("\\|") else row
    return [plain(c.strip()) for c in re.split(r"(?<!\\)\|", row)]


def _table(rows: list[str]) -> list[str]:
    grid = [_cells(r) for r in rows]
    n = max(map(len, grid))
    grid = [r + [""] * (n - len(r)) for r in grid]
    w = [max(_width(r[c]) for r in grid) for c in range(n)]
    out = [" │ ".join(v + " " * (w[c] - _width(v)) for c, v in enumerate(r)).rstrip() for r in grid]
    return [out[0], "─┼─".join("─" * x for x in w), *out[1:]]


def lines(md: str) -> list[tuple[str, str]]:
    src = md.replace("\r\n", "\n").split("\n")
    res, i, fence = [], 0, ""
    while i < len(src):
        line = src[i].rstrip()
        i += 1
        m = _FENCE.match(line)
        if fence:
            if m and m[1].startswith(fence) and not line.strip().strip(fence[0]):
                fence = ""
                if i < len(src) and src[i].strip():
                    res.append(("", ""))           # two blocks in a row stay two
            else:
                res.append(("code", line))
        elif m:
            fence = m[1]
        elif not line.strip():
            res.append(("", ""))
        elif "|" in line and i < len(src) and "|" in src[i] and _TABLE_SEP.match(src[i]):
            rows = [line]
            i += 1
            while i < len(src) and "|" in src[i]:
                rows.append(src[i])
                i += 1
            res += [("code", r) for r in _table(rows)]
        elif _RULE.match(line):
            res.append(("md", "──────"))
        elif _HEAD.match(line):
            res.append(("head", _HEAD.match(line)[1]))
        elif _QUOTE.match(line):
            res.append(("quote", _QUOTE.sub("", line)))
        else:
            res.append(("md", _BULLET.sub(r"\1• ", line)))
    return res


def plain_line(kind: str, line: str) -> str:
    return plain(line) if kind in ("md", "head", "quote") else line


# ── the answer's text in place of its picture on the screen ─────────────────

_KEY = 40               # so many letters of its start (or end) identify a text


def _norm(s: str) -> str:
    return "".join(re.findall(r"\w+", s)).replace("_", "").lower()


def weave(screen: list[tuple[str, str]], texts: list[str]) -> list[tuple[str, str]]:
    """The screen's lines with every text of Claude's found among them replaced by lines(text).
    Compared by letters and digits only: the screen wraps lines and draws no marks. A text
    whose top is above the screen is found by the line the screen starts with, and comes back
    whole. What is not found stays as the screen has it."""
    norms = [_norm(l) for _, l in screen]
    out, pos, found = [], 0, False
    for text in texts:
        md = lines(text.strip())
        body = _norm("\n".join(plain_line(k, l) for k, l in md))
        if not body:
            continue
        at = next((i for i in range(pos, len(screen)) if norms[i] and _starts(norms, i, body)), None)
        if at is None and not found:               # its top scrolled away
            first = next((i for i, n in enumerate(norms) if n), None)
            if first is not None and len(norms[first]) >= 12 and norms[first] in body:
                at = first
        if at is None:
            continue
        end = _end(screen, norms, at, body)
        out += screen[pos:at] + md
        pos, found = end, True
    return out + screen[pos:]


def _starts(norms: list[str], i: int, body: str) -> bool:
    got = ""
    for n in norms[i:]:
        got += n
        if len(got) >= min(_KEY, len(body)):
            break
    if len(body) <= _KEY:                          # a short text: whole lines, nothing more
        return got == body
    return body.startswith(got[:_KEY]) and len(got) >= _KEY


def _end(screen, norms: list[str], at: int, body: str) -> int:
    """The line after the text that starts at `at`: where its last letters are, else (a table
    at the end wraps its cells) the next line that is not an answer's."""
    tail, got = body[-_KEY:], ""
    for j in range(at, len(screen)):
        got += norms[j]
        if got.endswith(tail):
            return j + 1
        if len(got) > len(body) + 200:
            break
    last = at + 1
    for j in range(at, len(screen)):
        if j > at and screen[j][0] in ("tool", "status", "came"):
            break
        if norms[j]:
            last = j + 1
    return last
