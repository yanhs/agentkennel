"""Typing the owner's answer from the board into the asking terminal (see asks.py).

The same way the Telegram bridge types (tg_bridge.send_text, _load_topic, pane_is_claude):
  1. `library_cli.py ensure <id>` loads an unloaded terminal and prints its tmux session
     (cs-<id>, or the terminal's number now when its conversation changed);
  2. a terminal loaded just now gets up to READY_TIMEOUT s to draw Claude's screen;
  3. the last look before typing: `library_cli.py pane-is-claude <id>` (never into a shell)
     and no question menu open (Enter would pick an option);
  4. keys: C-u, the line literally (`-l --`), a short pause, Enter. A busy Claude takes it
     as its next message. Never Escape, never Ctrl-C: nothing is interrupted.
tmux targets are exact (`=name`, `=name:`) through library_cli.tmux_argv, which honours
AGENTKENNEL_TMUX_SOCKET (tests use their own server). No `display-message`.
Every failure is a reason in words; the question then stays, undelivered, with it.
"""
from __future__ import annotations

import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
import library        # noqa: E402
import library_cli    # noqa: E402

LIBRARY_CLI = str(ROOT / "library_cli.py")
READY_TIMEOUT = 45
TMUX_TIMEOUT = 15
TUI_MARKERS = ("bypass permissions", "manual mode on", "shift+tab", "esc to interrupt", "? for shortcuts")
MENU_MARKERS = ("to navigate", "to select", "esc to cancel")
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _sleep(s: float) -> None:
    time.sleep(s)


def run_cli(*args, timeout: int = 60):
    return subprocess.run([sys.executable, LIBRARY_CLI, *args], capture_output=True, text=True,
                          timeout=timeout, env=library_cli._clean_env())


def _tmux(*args):
    return subprocess.run(library_cli.tmux_argv(*args), capture_output=True, text=True,
                          timeout=TMUX_TIMEOUT, env=library_cli._clean_env())


def has_session(name: str) -> bool:
    return _tmux("has-session", "-t", f"={name}").returncode == 0


def screen(session: str) -> str:
    """The visible screen only (an open menu and Claude's status bar live there)."""
    r = _tmux("capture-pane", "-p", "-t", f"={session}:")
    return r.stdout if r.returncode == 0 else ""


def send_keys(session: str, text: str) -> None:
    pane = f"={session}:"
    _tmux("send-keys", "-t", pane, "C-u")        # an old line left in the box is not glued on
    _sleep(0.1)
    _tmux("send-keys", "-t", pane, "-l", "--", text)
    _sleep(0.4)                                  # the TUI debounces a paste; Enter after it
    _tmux("send-keys", "-t", pane, "Enter")


def _lock(session: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(session, threading.Lock())


def _clip(s, n: int = 200) -> str:
    return " ".join(str(s or "").split())[:n]


def _wait_ready(session: str) -> bool:
    for _ in range(int(READY_TIMEOUT / 0.5)):
        low = screen(session).lower()
        if any(m in low for m in TUI_MARKERS + MENU_MARKERS):
            return True
        _sleep(0.5)
    return False


def deliver(aid: str, line: str) -> tuple[bool, str]:
    """Type `line` into terminal `aid`: (True, "") or (False, why not)."""
    if not library.valid_id(aid):
        return False, f"{aid!r} is not a terminal of the dashboard"
    try:
        was = has_session(library.tmux_name(aid))
        r = run_cli("ensure", aid)
        if r.returncode != 0:
            return False, (f"could not load the terminal: {_clip(r.stderr)}" if _clip(r.stderr)
                           else f"could not load the terminal (exit {r.returncode})")
        out = (r.stdout or "").split()
        session = out[-1] if out and library.id_from_tmux(out[-1]) else library.tmux_name(aid)
        sid = library.id_from_tmux(session)
        if not was and not _wait_ready(session):
            return False, f"Claude did not come up in the terminal in {READY_TIMEOUT} s; not typed"
        with _lock(session):
            if run_cli("pane-is-claude", sid, timeout=15).returncode != 0:
                return False, "the terminal runs a shell, not Claude; not typed"
            low = screen(session).lower()
            if any(m in low for m in MENU_MARKERS):
                return False, ("the terminal shows a question menu (Enter would pick an option); "
                               "answer it there, then Retry")
            send_keys(session, line)
    except (OSError, subprocess.SubprocessError) as ex:
        return False, f"tmux or library_cli failed: {type(ex).__name__}"
    return True, ""
