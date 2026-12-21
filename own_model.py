"""The model a terminal ended at, so it comes back on it (21.12.2026).

`/model` in Claude Code saves the pick as the default for new sessions in the shared
~/.claude/settings.json, and a bare `claude --resume` starts on that default. So one
terminal's /model moved every other terminal at its next load. The transcript says which
model the terminal ran on: a /model command's output ("Set model to `Fable 5.2`"), or the
model its last reply ran on. The newest wins; it is passed as --model only when it is not
the saved default's family. Anything unclear: no flag, a bare --resume as before."""
from __future__ import annotations

import json
import os
import re
import stat

FAMILIES = ("fable", "opus", "sonnet", "haiku")
_SAFE = re.compile(r"[a-z][a-z0-9.\-]{1,60}(\[1m\])?")
_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_SET = re.compile(r"Set model to\s+`?([^`<\n]+?)`?(?:\s+(?:and saved|with|for)\b|\s*$|\s*<)")
_STDOUT = "<local-command-stdout>"
CHUNK = 256 * 1024
MAX_LINE = 1024 * 1024
SCAN_LIMIT = 16 * 1024 * 1024        # bytes read back at most (transcripts reach 100+ MB)


def family(model: str | None) -> str | None:
    m = (model or "").lower()
    return next((f for f in FAMILIES if f in m), None)


def _from_command(text: str) -> tuple[str | None, bool] | None:
    """(alias or None for Default, 1M) from a /model command's output, or None."""
    m = _SET.search(_ANSI.sub("", text))
    if not m:
        return None
    shown = m.group(1).strip()
    return family(shown.split(" ")[0]), "1M" in shown


def _events(path: str):
    """("reply", model) and ("command", (alias, one_m)) from the end of the transcript."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | getattr(os, "O_CLOEXEC", 0))
    except OSError:
        return
    with os.fdopen(fd, "rb") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            return
        import library_cli                       # its backwards line reader
        read = 0
        for line in library_cli._lines_from_end(f, st.st_size, CHUNK):
            read += len(line) + 1
            if read > SCAN_LIMIT:
                return
            if b'"isSidechain":true' in line:
                continue
            if b'"assistant"' in line and b'"model"' in line:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                if d.get("type") == "assistant" and not d.get("isSidechain"):
                    model = (d.get("message") or {}).get("model")
                    if isinstance(model, str) and model and not model.startswith("<"):
                        yield "reply", model
            elif b"Set model to" in line:
                try:
                    d = json.loads(line)
                except ValueError:
                    continue
                c = (d.get("message") or {}).get("content")
                if d.get("type") == "user" and isinstance(c, str) and c.startswith(_STDOUT):
                    got = _from_command(c)
                    if got:
                        yield "command", got


def last_model(path: str) -> str | None:
    """The model to resume with ('claude-fable-5-2', 'fable', 'claude-opus-5-6[1m]'), or None."""
    reply = None
    for kind, what in _events(path):
        if kind == "command":
            alias, one_m = what
            if reply is None:                    # picked after the last reply: the pick
                return (alias + "[1m]" if one_m else alias) if alias else None
            # the reply is newer; a 1M pick of the same family still holds
            return reply + "[1m]" if one_m and family(reply) == alias else reply
        if reply is None:
            reply = what
    return reply


def saved_default(home: str) -> str | None:
    try:
        with open(os.path.join(home, ".claude", "settings.json")) as f:
            m = json.load(f).get("model")
    except (OSError, ValueError, AttributeError):
        return None
    return m if isinstance(m, str) else None


def model_flags(path: str, home: str) -> list[str]:
    """["--model", <the terminal's own>] when it differs from the saved default; else [].
    Never fails: reading must not stop a terminal from starting."""
    try:
        default = saved_default(home)
        if not default:
            return []
        own = last_model(path)
        if not own or not _SAFE.fullmatch(own) or family(own) is None:
            return []
        if family(own) == family(default) and own.endswith("[1m]") == default.endswith("[1m]"):
            return []
        return ["--model", own]
    except Exception:  # noqa: BLE001 — best effort by design
        return []
