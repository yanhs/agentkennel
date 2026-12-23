#!/usr/bin/env python3
"""Turn the task-board guard hooks on (or off) in a Claude Code settings file.

The set: guard_task_board.py + guard_dont_stop.py (the board), and hold_on_timer.py
(PostToolUse on ScheduleWakeup/CronCreate/Monitor: a terminal waiting on its own timer
stays loaded — idle_reaper skips it while the hold marker is fresh; the terminal is
identified by the conversation in the hook's payload, which is the terminal's number,
and $AGENTKENNEL_SESSION, exported in every cs-<id> pane, marks a library terminal).

The hooks block comes from hooks/settings.example.json (one source), with
/path/to/agentkennel replaced by the real repo path. The merge is idempotent and keeps
everything else in the file: other keys, and every hook that is not one of ours. A file
that is not valid JSON is left untouched (with a warning) — never overwritten.

~/.claude is read by every Claude Code session of the user, so each command first looks for
AGENTKENNEL_SESSION, which only the panel's terminals have: in any other session the hooks do
nothing. --everywhere leaves that check out (the Docker image uses it, it has no other sessions);
--panel-only puts it back. With neither, hooks that are already there keep the scope they have:
an update never takes a safety hook away from the sessions it acted in.

  install_guards.py                          install into ~/.claude/settings.json
  install_guards.py --remove                 take them out again; with --claude-md also the
                                             rules written there (remove_guards.py)
  install_guards.py --check                  exit 0 if installed, 1 if not
  --settings PATH        settings file (default ~/.claude/settings.json)
  --hooks-dir DIR        where the guard scripts live (default: this folder)
  --tracker-state PATH   bake TRACKER_STATE=PATH into the hook commands
  --claude-md PATH       also write a short default CLAUDE.md there, only if none exists
                         (the board, where agents run, the safety rules); a CLAUDE.md
                         AgentKennel wrote earlier gets the newer blocks once, by their mark
  --tracker PATH         tracker.py path shown in that CLAUDE.md
  --services-dir PATH    with --claude-md: the services rule (programs that outlive a
                         terminal go there); appended once to an existing CLAUDE.md too

  --backup-dir DIR       keep the files as they were before the first install there, and with
                         --remove put them back byte for byte when nothing else changed
  --everywhere           the hooks act in every session, not only in the panel's terminals
  --panel-only           the hooks act only in the panel's terminals (a fresh install's default)
  --workdir DIR          the agents' work folder (default: the parent of --services-dir)

The safety guards (2.0.1): guard_kill.py (signals only to your own process tree),
guard_email.py (mail to people only with a visible SEND_APPROVED=1), guard_secrets.py
(no keys, tokens or this machine's IP in a git commit or push).

A guard the work folder's own .claude/settings.json or settings.local.json already runs
(a hook command with the same file name) is left out: the agents run there and would get
both, and one command blocked twice. --check counts it as installed.

The Docker entrypoint runs this on every start (opt-out: AGENTKENNEL_GUARDS=0).
"""
import argparse
import json
import os
import shlex
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
from claude_md import CLAUDE_MD, OWN_BLOCKS, OWN_HEADERS, SERVICES_MARK, SERVICES_MD, has_mark  # noqa: E402
from remove_guards import (backup_once, is_ours, remove_rules, same_settings, strip_ours,  # noqa: E402,F401
                           take_out)
from retired_rules import refreshed  # noqa: E402

REPO = os.path.dirname(HERE)
GUARDS = ("guard_task_board.py", "guard_dont_stop.py", "hold_on_timer.py",
          "guard_kill.py", "guard_email.py", "guard_secrets.py")

PLACEHOLDER = "/path/to/agentkennel/hooks"     # in settings.example.json
ONLY_OURS = '[ -z "$AGENTKENNEL_SESSION" ] || '     # another session: nothing runs, exit 0


def present(hooks: dict, hooks_dir: str) -> list:
    """The commands of ours that the settings already run."""
    return [c for event in hooks for c in _commands(hooks, event) if is_ours(c, hooks_dir, GUARDS)]


def tracker_state_in(commands: list) -> str:
    """The board's file those commands name, "" when none does."""
    for c in commands:
        for word in shlex.split(c):
            if word.startswith("TRACKER_STATE="):
                return word.split("=", 1)[1]
    return ""


def template(hooks_dir: str, tracker_state: str, skip=(), everywhere=False) -> dict:
    """The example's hooks with real paths; guards named in `skip` left out."""
    with open(os.path.join(HERE, "settings.example.json")) as f:
        hooks = json.load(f)["hooks"]
    prefix = f"TRACKER_STATE={shlex.quote(tracker_state)} " if tracker_state else ""
    if not everywhere:
        prefix = ONLY_OURS + prefix
    out = {}
    for event, groups in hooks.items():
        for g in groups:
            hs = []
            for h in g["hooks"]:
                if os.path.basename(h["command"].split()[-1]) in skip:
                    continue
                cmd = h["command"].replace(PLACEHOLDER, hooks_dir)
                hs.append(dict(h, command=prefix + cmd))
            if hs:
                out.setdefault(event, []).append(dict(g, hooks=hs))
    return out


def present_in_project(workdir: str, hooks_dir: str) -> set:
    """Our guard names that the work folder's own Claude settings already run."""
    found = set()
    for name in ("settings.json", "settings.local.json"):
        data, ok = load(os.path.join(workdir, ".claude", name)) if workdir else ({}, True)
        hooks = (data or {}).get("hooks") if ok else None
        if not isinstance(hooks, dict):
            continue
        for event in hooks:
            for cmd in _commands(hooks, event):
                for g in GUARDS:
                    if g in cmd and os.path.join(hooks_dir, g) not in cmd:
                        found.add(g)
    return found


def load(path: str):
    """(settings dict, ok). Missing file -> ({}, True); unreadable/invalid -> (None, False)."""
    if not os.path.exists(path):
        return {}, True
    try:
        with open(path) as f:
            data = json.load(f)
    except Exception:
        return None, False
    return (data, True) if isinstance(data, dict) else (None, False)


def _commands(hooks: dict, event: str) -> list:
    groups = hooks.get(event)
    return [h.get("command", "") or ""
            for g in (groups if isinstance(groups, list) else []) if isinstance(g, dict)
            for h in (g.get("hooks") or []) if isinstance(h, dict)]


def installed(data: dict, hooks_dir: str, skip=()) -> bool:
    """True only when every hook of the set is present under its event — an older
    install missing one (e.g. hold_on_timer) reads as not installed."""
    have = data.get("hooks") or {}
    want = template(hooks_dir, "", skip)
    for event, groups in want.items():
        cmds = _commands(have, event)
        for g in groups:
            for h in g["hooks"]:
                script = next(os.path.join(hooks_dir, n) for n in GUARDS if n in h["command"])
                if not any(script in c for c in cmds):
                    return False
    return True


def _text(path: str) -> str:
    with open(path, encoding="utf-8", newline="") as f:
        return f.read()


def write_json(path: str, data: dict) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    path = os.path.realpath(path)                  # a link (dotfiles) stays a link
    tmp = path + ".agentkennel-tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write("\n")
    if os.path.exists(path):
        shutil.copymode(path, tmp)
    os.replace(tmp, path)


def scope_line(everywhere: bool, settings: str) -> str:
    """Where the hooks act and how to change it: the installer and the panel show it."""
    cmd = f"python3 {shlex.quote(os.path.join(HERE, 'install_guards.py'))}"
    if os.path.abspath(settings) != os.path.expanduser("~/.claude/settings.json"):
        cmd += f" --settings {shlex.quote(settings)}"
    if everywhere:
        return ("The safety hooks act in every Claude Code session of this user. "
                f"Only in the panel's terminals: {cmd} --panel-only")
    return ("The safety hooks act only in the panel's terminals. "
            f"In every Claude Code session of this user: {cmd} --everywhere")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--settings", default=os.path.expanduser("~/.claude/settings.json"))
    ap.add_argument("--hooks-dir", default=HERE)
    ap.add_argument("--tracker-state", default="")
    ap.add_argument("--claude-md", default="")
    ap.add_argument("--tracker", default=os.path.join(REPO, "tasks-dashboard", "tracker.py"))
    ap.add_argument("--services-dir", default="")
    ap.add_argument("--workdir", default="")
    ap.add_argument("--backup-dir", default="")
    scope = ap.add_mutually_exclusive_group()
    scope.add_argument("--everywhere", action="store_true")
    scope.add_argument("--panel-only", action="store_true")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--remove", action="store_true")
    mode.add_argument("--check", action="store_true")
    a = ap.parse_args(argv)
    hooks_dir = os.path.abspath(a.hooks_dir)
    workdir = a.workdir or (os.path.dirname(a.services_dir.rstrip("/")) if a.services_dir else "")
    skip = present_in_project(workdir, hooks_dir)

    if a.remove:
        return take_out(a.settings, a.claude_md, hooks_dir, GUARDS, a.backup_dir)
    data, ok = load(a.settings)
    if a.check:
        return 0 if ok and installed(data, hooks_dir, skip) else 1
    if not ok:
        print(f"[agentkennel] {a.settings} is not valid JSON; guard hooks left unchanged",
              file=sys.stderr)
        return 0

    if a.backup_dir:
        backup_once(a.backup_dir, a.settings, a.claude_md, hooks_dir, GUARDS)
    had_file = os.path.exists(a.settings)
    have = data.get("hooks") if isinstance(data.get("hooks"), dict) else {}
    old = present(have, hooks_dir)
    everywhere = a.everywhere or (not a.panel_only and any("AGENTKENNEL_SESSION" not in c for c in old))
    if old and not workdir and (a.everywhere or a.panel_only):      # only the scope is changed
        skip |= {g for g in GUARDS if not any(g in c for c in old)}
    hooks = strip_ours(have, hooks_dir, GUARDS)
    for event, groups in template(hooks_dir, a.tracker_state or tracker_state_in(old), skip, everywhere).items():
        hooks.setdefault(event, []).extend(groups)
    print(scope_line(everywhere, a.settings))     # first: an update keeps only the start of the output
    for g in sorted(skip & present_in_project(workdir, hooks_dir)):
        print(f"[agentkennel] {g}: {workdir}/.claude already runs one; not added again")
    new = dict(data)
    if hooks:
        new["hooks"] = hooks
    else:
        new.pop("hooks", None)
    if new != data or not had_file:
        write_json(a.settings, new)

    if a.claude_md and not os.path.exists(a.claude_md):
        os.makedirs(os.path.dirname(a.claude_md) or ".", exist_ok=True)
        with open(a.claude_md, "w", encoding="utf-8", newline="") as f:
            f.write(CLAUDE_MD.format(tracker=a.tracker))
    if a.claude_md and os.path.exists(a.claude_md):
        # once, and only into the file AgentKennel wrote — a person's own CLAUDE.md is theirs
        text = _text(a.claude_md)
        if text.startswith(OWN_HEADERS):
            fixed = refreshed(text, narrow=not everywhere)
            if fixed != text:
                with open(a.claude_md, "w", encoding="utf-8", newline="") as f:
                    f.write(fixed)
        for mark, block in OWN_BLOCKS:
            text = _text(a.claude_md)
            if text.startswith(OWN_HEADERS) and not has_mark(text, mark):
                with open(a.claude_md, "a", encoding="utf-8", newline="") as f:
                    f.write(("\n" if not text.endswith("\n\n") else "")
                            + block.format(mark=mark))
    if a.claude_md and a.services_dir:
        # once, also into the user's own CLAUDE.md (keep the mark line to opt out)
        text = _text(a.claude_md) if os.path.exists(a.claude_md) else ""
        if not has_mark(text, SERVICES_MARK):
            block = SERVICES_MD.format(mark=SERVICES_MARK, dir=a.services_dir.rstrip("/"))
            with open(a.claude_md, "a", encoding="utf-8", newline="") as f:
                f.write(("\n" if text and not text.endswith("\n\n") else "") + block)
    return 0


if __name__ == "__main__":
    sys.exit(main())
