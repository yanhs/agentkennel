"""TDD: the task-board server must read state from TRACKER_STATE (the env the tracker
CLI already uses), so the entrypoint can point it at the persistent volume instead of the
hardcoded tasks-dashboard/state.json — which otherwise bakes the author's tasks into the
image and resets on every container recreate.
"""
from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

import pytest

TASKS_DIR = Path(__file__).resolve().parents[1] / "tasks-dashboard"
sys.path.insert(0, str(TASKS_DIR))


def _load_server():
    sys.modules.pop("server", None)
    return importlib.import_module("server")


def test_server_honors_tracker_state(tmp_path, monkeypatch):
    sp = tmp_path / "tasks-state.json"
    monkeypatch.setenv("TRACKER_STATE", str(sp))
    assert str(_load_server().STATE) == str(sp)


def test_server_reads_state_from_configured_path(tmp_path, monkeypatch):
    sp = tmp_path / "tasks-state.json"
    sp.write_text(json.dumps({"title": "T", "tasks": [{"id": "x", "title": "Hi"}]}))
    monkeypatch.setenv("TRACKER_STATE", str(sp))
    line = _load_server().state_text()
    assert '"id":"x"' in line and '"Hi"' in line


def test_server_missing_state_is_empty_not_error(tmp_path, monkeypatch):
    monkeypatch.setenv("TRACKER_STATE", str(tmp_path / "nope.json"))
    assert _load_server().state_text() == '{"tasks":[]}'   # graceful empty board


def test_server_defaults_next_to_module(monkeypatch):
    monkeypatch.delenv("TRACKER_STATE", raising=False)
    srv = _load_server()
    assert srv.STATE.name == "state.json"
    assert "tasks-dashboard" in str(srv.STATE)   # host behaviour unchanged


# 17.12.2026: the owner opened the board and it stayed empty. The state had grown to 1085 tasks
# (2 MB); the page fetched it plain AND got it again, whole, as the first live update - his
# browser never finished either. Now the file goes gzipped and the live channel only says "changed".
import gzip
import threading
import time
import urllib.request


@pytest.fixture
def board(tmp_path, monkeypatch):
    sp = tmp_path / "state.json"
    tasks = [{"id": f"t{i}", "title": "a task about something " * 3, "items": []} for i in range(2000)]
    sp.write_text(json.dumps({"title": "T", "tasks": tasks}))
    monkeypatch.setenv("TRACKER_STATE", str(sp))
    srv = _load_server().make_server(0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield sp, f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_the_board_data_goes_gzipped_to_a_browser_that_takes_it(board):
    sp, url = board
    r = urllib.request.urlopen(urllib.request.Request(url + "/state.json",
                                                      headers={"Accept-Encoding": "gzip, br"}))
    body = r.read()
    assert r.headers["Content-Encoding"] == "gzip"
    assert len(body) < sp.stat().st_size / 5
    assert json.loads(gzip.decompress(body))["tasks"][0]["id"] == "t0"


def test_a_client_without_gzip_still_gets_plain_json(board):
    _, url = board
    body = urllib.request.urlopen(url + "/state.json").read()
    assert len(json.loads(body)["tasks"]) == 2000


def _events(url, n, out):
    r = urllib.request.urlopen(url + "/events", timeout=10)
    while len(out) < n:
        line = r.readline().decode()
        if line.startswith("data: "):
            out.append(line[6:].strip())
    r.close()


def test_the_live_channel_says_changed_instead_of_sending_the_whole_board(board):
    sp, url = board
    got = []
    t = threading.Thread(target=_events, args=(url, 2, got), daemon=True)
    t.start()
    time.sleep(1.5)
    sp.write_text(json.dumps({"title": "T", "tasks": [{"id": "new", "title": "x", "items": []}]}))
    t.join(10)
    assert len(got) == 2 and got[0] != got[1]
    assert all(len(m) < 100 and not m.startswith("{") for m in got)
