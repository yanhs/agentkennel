#!/usr/bin/env python3
"""CLI to mutate the shared task tracker (state.json) with atomic writes, so the SSE
server never reads a half-written file. Any Claude agent can call this to move the
shared dashboard.

  tracker.py add-task <id> --title "..." [--agent name] [--status active]
  tracker.py add-item <task_id> "item title"
  tracker.py set <task_id> <item_index> <todo|active|done|blocked> [--note "..."]
  tracker.py set-task <task_id> <active|done|paused>
  tracker.py rm-task <task_id>
  tracker.py archive-done [--days N]   # done tasks to the archive now (default: all of them)
  tracker.py seed <file.json>     # replace the whole state from a JSON file
  tracker.py show
  tracker.py ask "<text>" [--kind decision|errand] [--options "yes|no"] [--task <id>]
                          [--from <terminal id>] [--tg]   # ask the owner (the board's For you)
  tracker.py asks                 # open and answered questions
  tracker.py ask-close <id> [--note "..."]                # withdraw a question
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archive  # noqa: E402
import asks_cli  # noqa: E402

STATE = Path(os.getenv("TRACKER_STATE", str(Path(__file__).resolve().parent / "state.json")))
ITEM_STATUSES = ["todo", "active", "done", "blocked"]


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load():
    try:
        return json.loads(STATE.read_text())
    except FileNotFoundError:
        return {"title": "Claude Task Tracker", "tasks": [], "updated": now()}


def save(s):
    s["updated"] = now()
    archive.write_json(STATE, s)


def session_code():
    """The first 8 hex of this Claude session's uuid (CLAUDE_CODE_SESSION_ID), the
    same code the dashboard shows for a terminal; None outside Claude."""
    sid = os.getenv("CLAUDE_CODE_SESSION_ID", "")
    return sid[:8] if re.fullmatch(r"[0-9a-f]{8}-[0-9a-f-]{27}", sid) else None


def stamp(t, take_over=False):
    """add-task takes the task over; later commands only fill a missing code."""
    code = session_code()
    if code and (take_over or not t.get("session")):
        t["session"] = code


BACK = set()          # ids brought back from the archive (or removed) by this command


def find(s, tid):
    """The task on the board, or brought back from the archive (a command touched it)."""
    t = next((t for t in s["tasks"] if t["id"] == tid), None)
    if t is None:
        t = archive.peek(STATE, tid)
        if t is not None:
            s["tasks"].append(t)
            BACK.add(tid)
    return t


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("add-task")
    p.add_argument("id")
    p.add_argument("--title", default=None)
    p.add_argument("--agent", default=os.getenv("TRACKER_AGENT", "claude"))
    p.add_argument("--status", default="active")

    p = sub.add_parser("add-item")
    p.add_argument("task_id")
    p.add_argument("title")
    p.add_argument("--status", default="todo", choices=ITEM_STATUSES)

    p = sub.add_parser("set")
    p.add_argument("task_id")
    p.add_argument("index", type=int)
    p.add_argument("status", choices=ITEM_STATUSES)
    p.add_argument("--note", default=None)

    p = sub.add_parser("set-task")
    p.add_argument("task_id")
    p.add_argument("status")

    p = sub.add_parser("state")  # agent activity: am I working, stopped, or blocked on this task
    p.add_argument("task_id")
    p.add_argument("activity", choices=["working", "stopped", "blocked"])
    p.add_argument("--note", default=None)

    p = sub.add_parser("rm-task")
    p.add_argument("task_id")

    p = sub.add_parser("archive-done")
    p.add_argument("--days", type=float, default=0)

    p = sub.add_parser("seed")
    p.add_argument("file")

    sub.add_parser("show")
    asks_cli.add_parsers(sub)

    a = ap.parse_args(argv)
    if a.cmd in asks_cli.COMMANDS:       # questions live in their own file, with their own lock
        sys.exit(asks_cli.run(a, STATE))
    if a.cmd == "show":
        print(json.dumps(load(), indent=2, ensure_ascii=False))
        return
    with archive.locked(STATE):
        run(a, load())


def run(a, s):

    if a.cmd == "add-task":
        t = find(s, a.id)
        if not t:
            t = {"id": a.id, "items": [], "created": now()}
            s["tasks"].append(t)
        t["title"] = a.title or t.get("title") or a.id
        t["agent"] = a.agent
        stamp(t, take_over=True)
        t["status"] = a.status
        t["updated"] = now()

    elif a.cmd == "add-item":
        t = find(s, a.task_id) or sys.exit(f"no task {a.task_id}")
        stamp(t)
        t["items"].append({"title": a.title, "status": a.status, "note": "", "updated": now()})
        t["updated"] = now()
        print(f"item index {len(t['items']) - 1}")

    elif a.cmd == "set":
        t = find(s, a.task_id) or sys.exit(f"no task {a.task_id}")
        if not (0 <= a.index < len(t["items"])):
            sys.exit(f"bad index {a.index} (0..{len(t['items']) - 1})")
        stamp(t)
        it = t["items"][a.index]
        it["status"] = a.status
        if a.note is not None:
            it["note"] = a.note
        it["updated"] = now()
        t["updated"] = now()

    elif a.cmd == "set-task":
        t = find(s, a.task_id) or sys.exit(f"no task {a.task_id}")
        stamp(t)
        t["status"] = a.status
        t["updated"] = now()

    elif a.cmd == "state":
        t = find(s, a.task_id) or sys.exit(f"no task {a.task_id}")
        stamp(t)
        t["activity"] = a.activity
        if a.note is not None:
            t["activity_note"] = a.note
        t["updated"] = now()

    elif a.cmd == "rm-task":
        s["tasks"] = [t for t in s["tasks"] if t["id"] != a.task_id]
        BACK.add(a.task_id)

    elif a.cmd == "archive-done":
        print(f"archived {archive.move_done(STATE, s, a.days)}")

    elif a.cmd == "seed":
        s = json.loads(Path(a.file).read_text())

    if a.cmd != "seed":
        archive.move_done(STATE, s)        # archive first: a crash here leaves a copy, not a loss
    save(s)
    on_board = {t["id"] for t in s["tasks"]}     # (one moved straight back stays archived)
    archive.drop(STATE, BACK if a.cmd == "rm-task" else BACK & on_board)


if __name__ == "__main__":
    main()
