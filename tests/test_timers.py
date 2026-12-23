"""A terminal with a timer still to fire is not unloaded, hook or no hook (timers.py)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

import idle_reaper as reaper
import timers

T0 = 1_798_000_000
DAY = 86400
U = "aaaaaaaa-1111-4111-8111-111111111111"


def _iso(t):
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def _created(jid, fires, at=T0, recurring=False):
    return {"type": "user", "timestamp": _iso(at), "message": {"role": "user", "content": []},
            "toolUseResult": {"id": jid, "nextFireAt": fires * 1000, "recurring": recurring}}


def _call(name, at=T0, **inp):
    return {"type": "assistant", "timestamp": _iso(at),
            "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}}


def _file(tmp_path, *records):
    p = tmp_path / f"{U}.jsonl"
    with open(p, "a") as f:
        f.writelines(json.dumps(r) + "\n" for r in records)
    return str(p)


def test_a_one_shot_is_pending_until_it_fires(tmp_path):
    p, seen = _file(tmp_path, _created("j1", T0 + 2 * DAY)), {}
    assert timers.pending(p, T0 + DAY, seen)
    assert not timers.pending(p, T0 + 2 * DAY + timers.SLACK + 1, seen)


def test_deleted_later_is_seen_from_the_appended_part(tmp_path):
    seen = {}
    p = _file(tmp_path, _created("j1", T0 + DAY), _created("j2", T0 + DAY))
    assert timers.pending(p, T0, seen)
    _file(tmp_path, _call("CronDelete", id="j1"))
    assert timers.pending(p, T0, seen)
    _file(tmp_path, _call("CronDelete", id="j2"))
    assert not timers.pending(p, T0, seen)


def test_a_recurring_job_stays_for_its_thirty_days(tmp_path):
    p, seen = _file(tmp_path, _created("j1", T0 + 60, recurring=True)), {}
    assert timers.pending(p, T0 + 29 * DAY, seen)
    assert not timers.pending(p, T0 + 31 * DAY, seen)


def test_a_wakeup_counts_until_stopped(tmp_path):
    p, seen = _file(tmp_path, _call("ScheduleWakeup", delaySeconds=1800)), {}
    assert timers.pending(p, T0 + 1000, seen)
    _file(tmp_path, _call("ScheduleWakeup", at=T0 + 1100, stop=True))
    assert not timers.pending(p, T0 + 1200, seen)


def test_words_in_a_conversation_are_not_a_timer(tmp_path):
    talk = {"type": "user", "timestamp": _iso(T0),
            "message": {"content": json.dumps(_created("j1", T0 + DAY))}}
    p = _file(tmp_path, talk)
    with open(p, "a") as f:
        f.write('{"nextFireAt": broken\n{"nextFireAt": "half a li')
    assert not timers.pending(p, T0, {})
    assert not timers.pending(str(tmp_path / "none.jsonl"), T0, {})


def test_the_reaper_keeps_a_terminal_with_a_timer_then_lets_it_go(monkeypatch, tmp_path):
    lib, projects = str(tmp_path / "library.json"), tmp_path / "projects"
    monkeypatch.setenv("AGENTKENNEL_LIBRARY", lib)
    monkeypatch.setenv("AGENTKENNEL_CLAUDE_PROJECTS", str(projects))
    monkeypatch.setattr(reaper.library, "LIB_FILE", lib)
    monkeypatch.setattr(reaper, "STATE_FILE", str(tmp_path / "state.json"))
    with reaper.library.update(lib) as L:
        reaper.library.create(L, "a", cwd="/w", now=1, uuid=U)
    (projects / "-w").mkdir(parents=True)
    fires = T0 + 3 * DAY
    _file(projects / "-w", _created("j1", fires))
    killed = []
    monkeypatch.setattr(reaper, "sync_conversations", lambda *a: None)
    monkeypatch.setattr(reaper, "watched_sessions", lambda: ["cs-aaaaaaaa"])
    monkeypatch.setattr(reaper, "session_exists", lambda s: True)
    monkeypatch.setattr(reaper, "session_attached", lambda s: False)
    monkeypatch.setattr(reaper, "session_activity", lambda s: T0)
    monkeypatch.setattr(reaper, "session_screen", lambda s: "idle")
    monkeypatch.setattr(reaper, "session_has_bg_jobs", lambda s: False)
    monkeypatch.setattr(reaper, "unload", lambda s: killed.append(s) or True)
    for t in (T0 + 60, T0 + DAY, fires - 1):
        assert reaper.sweep(now=t) == []
        assert reaper.library.held("aaaaaaaa", t + 60)      # the eviction at the limit sees it too
    late = fires + 2 * reaper.IDLE_SECONDS
    reaper.sweep(now=late)
    reaper.sweep(now=late + reaper.IDLE_SECONDS + 60)
    assert killed and set(killed) == {"cs-aaaaaaaa"}
