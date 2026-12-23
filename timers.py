"""Timers a terminal's Claude has set and that have not fired yet, read from its transcript.

They live in the claude process: unload the terminal and nothing wakes it (23.12.2026: agents
that had set a timer were unloaded after 2 h of silence and slept through it). The hook
hooks/hold_on_timer.py guards only where it is installed, and for 6 h; this needs no hook.
idle_reaper asks pending() every minute and keeps the terminal held while there is one.

Claude Code writes, per tool call: CronCreate's result {"id", "nextFireAt" (ms), "recurring",
...}; CronDelete's input {"id"}; ScheduleWakeup's input {"delaySeconds"} or {"stop": true}
(one wake-up at a time, the last one counts). A recurring job ends by itself after 30 days.
Only what was appended since the last look is read (`seen` keeps the offset per transcript)."""
from __future__ import annotations

import json
import os
from datetime import datetime

SLACK = 600                      # a timer may fire a little late: the terminal must be there
RECURRING_DAYS = 30
_WORDS = (b"nextFireAt", b"CronDelete", b"ScheduleWakeup")


def _time(d: dict) -> float | None:
    try:
        return datetime.fromisoformat(d["timestamp"].replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError, AttributeError):
        return None


def _calls(d: dict) -> list[dict]:
    c = (d.get("message") or {}).get("content") if isinstance(d.get("message"), dict) else None
    return [b for b in c if isinstance(b, dict) and b.get("type") == "tool_use"
            and isinstance(b.get("input"), dict)] if isinstance(c, list) else []


def _take(d: dict, jobs: dict) -> None:
    """Apply one transcript record to jobs {id: until when it can still fire}."""
    at = _time(d)
    if at is None or d.get("isSidechain"):
        return
    if d.get("type") == "user":
        r = d.get("toolUseResult")
        if isinstance(r, dict) and r.get("id") and isinstance(r.get("nextFireAt"), (int, float)):
            jobs[str(r["id"])] = at + RECURRING_DAYS * 86400 if r.get("recurring") else r["nextFireAt"] / 1000
    elif d.get("type") == "assistant":
        for b in _calls(d):
            if b.get("name") == "CronDelete":
                jobs.pop(str(b["input"].get("id")), None)
            elif b.get("name") == "ScheduleWakeup":
                delay = b["input"].get("delaySeconds")
                jobs.pop("wakeup", None)
                if not b["input"].get("stop") and isinstance(delay, (int, float)):
                    jobs["wakeup"] = at + min(max(delay, 60), 3600)


def pending(path: str, now: float, seen: dict) -> bool:
    """Is a timer of this transcript still to fire (or due within SLACK ago)? `seen` is
    updated in place; an unreadable transcript has none."""
    was = seen.get(path) or {}
    off, jobs = was.get("off", 0), dict(was.get("jobs") or {})
    try:
        with open(path, "rb") as f:
            if off > os.fstat(f.fileno()).st_size:       # rewritten: from the start
                off, jobs = 0, {}
            f.seek(off)
            for line in f:
                if not line.endswith(b"\n"):             # still being written
                    break
                off += len(line)
                if any(w in line for w in _WORDS):
                    try:
                        d = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(d, dict):
                        _take(d, jobs)
    except OSError:
        return False
    jobs = {k: t for k, t in jobs.items() if t + SLACK > now}
    seen[path] = {"off": off, "jobs": jobs}
    return bool(jobs)
