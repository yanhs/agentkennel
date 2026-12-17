"""Done tasks leave the board for an archive file next to it (owner 17.12.2026).

The board had grown to 1086 tasks, 1041 of them done: 2 MB on every page load, while the open
ones were 83 KB. A done task now moves to <state>-archive.json once it has been done for
ARCHIVE_DAYS; nothing is deleted. The page shows the archive on request, 50 at a time, and
its search looks there too. A command on an archived task brings it back to the board.

All writes go through locked(): agents call tracker.py at the same time, and a read-modify-write
without a lock loses one of two updates.
"""
import contextlib
import fcntl
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

ARCHIVE_DAYS = float(os.getenv("TRACKER_ARCHIVE_DAYS", "7"))


def archive_path(state: Path) -> Path:
    return state.with_name(state.stem + "-archive.json")


@contextlib.contextmanager
def locked(state: Path):
    with open(state.with_name("." + state.name + ".lock"), "a") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(f, fcntl.LOCK_UN)


def write_json(path: Path, data, indent=2) -> None:
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=indent, ensure_ascii=False)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def load_archive(state: Path) -> list:
    try:
        return json.loads(archive_path(state).read_text()).get("tasks") or []
    except (FileNotFoundError, ValueError, AttributeError):
        return []


def _when(t) -> datetime | None:
    try:
        d = datetime.fromisoformat(t.get("updated") or "")
    except ValueError:
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def move_done(state: Path, s: dict, days: float = ARCHIVE_DAYS, now: datetime | None = None) -> int:
    """Moves done tasks untouched for `days` (0 = every done task) from s into the archive.
    Call under locked(); the caller saves s. Returns how many moved."""
    cut = (now or datetime.now(timezone.utc)) - timedelta(days=days)
    old = [t for t in s.get("tasks", []) if t.get("status") == "done"
           and (days <= 0 or ((_when(t) or cut) <= cut))]
    if not old:
        return 0
    ids = {t["id"] for t in old}
    arch = [t for t in load_archive(state) if t.get("id") not in ids] + old
    write_json(archive_path(state), {"tasks": arch}, indent=None)
    s["tasks"] = [t for t in s["tasks"] if t["id"] not in ids]
    return len(old)


def peek(state: Path, tid: str) -> dict | None:
    """The archived task with this id, or None. Nothing is written: the caller puts it on the
    board, saves the board, then drop()s it here - a failed command loses nothing."""
    return next((x for x in load_archive(state) if x.get("id") == tid), None)


def drop(state: Path, ids) -> None:
    """Removes these ids from the archive (they are back on the board, or deleted)."""
    ids = set(ids)
    if not ids or not archive_path(state).exists():
        return
    arch = load_archive(state)
    kept = [x for x in arch if x.get("id") not in ids]
    if len(kept) != len(arch):
        write_json(archive_path(state), {"tasks": kept}, indent=None)


def page(state: Path, offset: int = 0, limit: int = 50, q: str = "") -> dict:
    """Newest first; q: every word must appear in the task (title, id, agent, steps, notes)."""
    arch = sorted(load_archive(state), key=lambda t: t.get("updated") or "", reverse=True)
    words = q.lower().split()
    if words:
        arch = [t for t in arch if all(w in json.dumps(t, ensure_ascii=False).lower() for w in words)]
    return {"total": len(arch), "offset": offset, "tasks": arch[offset:offset + max(0, limit)]}
