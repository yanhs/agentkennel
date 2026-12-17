"""Done tasks leave the board for an archive (owner 17.12.2026: 1041 of 1086 tasks were done,
2 MB on every page load). Nothing is deleted; the page reads the archive on request."""
from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import threading
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

TASKS_DIR = Path(__file__).resolve().parents[1] / "tasks-dashboard"
TRACKER = TASKS_DIR / "tracker.py"
sys.path.insert(0, str(TASKS_DIR))


def ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def task(tid, status, days, items=0):
    return {"id": tid, "title": f"task {tid}", "status": status, "updated": ago(days),
            "items": [{"title": f"step {i}", "status": "done", "note": ""} for i in range(items)]}


@pytest.fixture
def st(tmp_path):
    sp = tmp_path / "state.json"
    sp.write_text(json.dumps({"title": "T", "tasks": [
        task("old-done", "done", 10), task("new-done", "done", 2),
        task("old-open", "active", 30), task("old-paused", "paused", 40)]}))
    return sp


def tracker(sp, *args, **env):
    e = dict(os.environ, TRACKER_STATE=str(sp), **env)
    e.pop("CLAUDE_CODE_SESSION_ID", None)
    return subprocess.run([sys.executable, str(TRACKER), *args], capture_output=True, text=True,
                          env=e, timeout=30)


def ids(sp):
    return [t["id"] for t in json.loads(sp.read_text())["tasks"]]


def archived(sp):
    p = sp.with_name("state-archive.json")
    return [t["id"] for t in json.loads(p.read_text())["tasks"]] if p.exists() else []


def test_a_done_task_older_than_a_week_moves_to_the_archive_on_the_next_write(st):
    assert tracker(st, "add-task", "x", "--title", "X").returncode == 0
    assert "old-done" not in ids(st) and archived(st) == ["old-done"]
    # open tasks stay however old; done this week stays
    assert {"new-done", "old-open", "old-paused", "x"} <= set(ids(st))


def test_nothing_is_lost_the_archived_task_keeps_its_steps(tmp_path):
    sp = tmp_path / "state.json"
    sp.write_text(json.dumps({"tasks": [task("d", "done", 9, items=3)]}))
    tracker(sp, "add-task", "y")
    a = json.loads(sp.with_name("state-archive.json").read_text())["tasks"][0]
    assert a["id"] == "d" and len(a["items"]) == 3


def test_a_command_on_an_archived_task_brings_it_back(st):
    tracker(st, "add-task", "x")
    r = tracker(st, "set-task", "old-done", "active")
    assert r.returncode == 0, r.stderr
    assert "old-done" in ids(st) and "old-done" not in archived(st)


def test_a_failed_command_on_an_archived_task_loses_nothing(st):
    tracker(st, "add-task", "x")
    r = tracker(st, "set", "old-done", "9", "done")          # bad step index
    assert r.returncode != 0
    assert "old-done" in archived(st) and "old-done" not in ids(st)


def test_archive_done_moves_every_done_task_now(st):
    r = tracker(st, "archive-done")
    assert r.returncode == 0 and "archived 2" in r.stdout
    assert sorted(archived(st)) == ["new-done", "old-done"]
    assert sorted(ids(st)) == ["old-open", "old-paused"]


def test_rm_task_removes_it_from_the_archive_too(st):
    tracker(st, "archive-done")
    tracker(st, "rm-task", "old-done")
    assert "old-done" not in archived(st) and "old-done" not in ids(st)


def test_parallel_writers_lose_no_update(tmp_path):
    """Agents call tracker.py at the same moment; without a lock one of two writes was lost."""
    sp = tmp_path / "state.json"
    sp.write_text(json.dumps({"tasks": []}))
    procs = [subprocess.Popen([sys.executable, str(TRACKER), "add-task", f"t{i}"],
                              env=dict(os.environ, TRACKER_STATE=str(sp)),
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) for i in range(12)]
    for p in procs:
        p.wait(30)
    assert sorted(ids(sp)) == sorted(f"t{i}" for i in range(12))


# ---- the server ----

@pytest.fixture
def board(st, monkeypatch):
    monkeypatch.setenv("TRACKER_STATE", str(st))
    for m in ("server", "archive"):
        sys.modules.pop(m, None)
    srv = importlib.import_module("server").make_server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield st, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def get(url):
    return json.loads(urllib.request.urlopen(url).read())


def test_the_board_says_how_many_wait_in_the_archive_and_pages_them_newest_first(board):
    sp, url = board
    tracker(sp, "archive-done")
    assert get(url + "/state.json")["archived"] == 2
    p = get(url + "/archive.json?offset=0&limit=1")
    assert p["total"] == 2 and [t["id"] for t in p["tasks"]] == ["new-done"]
    assert [t["id"] for t in get(url + "/archive.json?offset=1&limit=1")["tasks"]] == ["old-done"]


def test_the_archive_is_searched_by_every_word(board):
    sp, url = board
    tracker(sp, "archive-done")
    p = get(url + "/archive.json?q=TASK+old-done")
    assert p["total"] == 1 and p["tasks"][0]["id"] == "old-done"


def post(url, origin, host=None):
    r = urllib.request.Request(url + "/archive-done", method="POST", data=b"",
                               headers={"Origin": origin, **({"Host": host} if host else {})})
    try:
        with urllib.request.urlopen(r) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return e.code, None


def test_the_archive_now_button_moves_every_done_task(board):
    sp, url = board
    code, body = post(url, url)
    assert code == 200 and body == {"archived": 2}
    assert sorted(ids(sp)) == ["old-open", "old-paused"]


def test_a_page_on_another_site_cannot_press_it(board):
    sp, url = board
    assert post(url, "https://evil.example")[0] == 403
    assert "new-done" in ids(sp)
