"""Step 1 of docs/guests-off-root.md: a new sandbox's root has 8 powers instead of Docker's 14,
and an existing guest never changes by a plain `recreate`."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import guestctl as gc  # noqa: E402

NEEDED = {"CHOWN", "DAC_OVERRIDE", "FOWNER", "FSETID", "KILL", "SETGID", "SETUID", "NET_BIND_SERVICE"}


def pairs(argv, flag):
    return [argv[i + 1] for i, a in enumerate(argv) if a == flag]


def container(**kw):
    return gc.container_args("anna", port=1, secret="s", password="p", image="i", public_key="k",
                             public_ips="", **kw)


@pytest.fixture
def recreate(monkeypatch):
    """recreate(**registry fields) -> the `docker run` that guestctl recreate makes."""
    def go(powers=None, **info):
        entry = {"port": 18101, "telegram_id": 2, "public_key": "anna-k3y", "image": "i",
                 "ip": "172.31.250.11", **info}
        calls = []

        class R:
            stdout = json.dumps(["ANTHROPIC_AUTH_TOKEN=s", "AGENTKENNEL_PASSWORD=p"])
        for name, fake in (("_registry", lambda: {"anna": entry}), ("_save_registry", lambda reg: None),
                           ("live_terminals", lambda n: []), ("_public_folder", lambda k: None),
                           ("_wait_running", lambda n: None), ("host_public_ips", lambda: ""),
                           ("public_base_url", lambda: "https://sbx.example.test/f"),
                           ("refresh_web", lambda *a: None), ("sync_rules_lock", lambda *a, **k: ""),
                           ("_docker", lambda *argv, **k: calls.append(argv) or R())):
            monkeypatch.setattr(gc, name, fake)
        monkeypatch.setattr(gc.time, "sleep", lambda s: None)
        monkeypatch.setattr(gc.subprocess, "run", lambda *a, **k: None)
        assert gc.cmd_recreate(type("A", (), {"name": "anna", "image": None, "force": False,
                                             "powers": powers, "fresh": True})()) == 0
        go.saved = entry
        return list(next(a for a in calls if a[:1] == ("run",)))
    return go


def test_a_new_sandbox_has_only_the_powers_it_needs():
    argv = container(short_caps=True)
    assert pairs(argv, "--cap-drop") == ["ALL"]
    assert set(pairs(argv, "--cap-add")) == NEEDED
    assert "no-new-privileges:true" in pairs(argv, "--security-opt")


def test_recreate_keeps_the_short_list(recreate):
    assert pairs(recreate(short_caps=True), "--cap-drop") == ["ALL"]


def test_recreate_leaves_an_older_guest_as_it_is(recreate):
    """Green today and must stay so: existing guests change only when somebody decides it."""
    argv = recreate()
    assert "--cap-drop" not in argv and "--cap-add" not in argv


def test_nothing_adds_a_power_docker_does_not_give():
    argv = container()
    assert "--privileged" not in argv
    assert not set(pairs(argv, "--cap-add")) - NEEDED


def test_one_guest_can_be_switched_and_stays_so(recreate):
    assert "--cap-drop" not in recreate(powers="docker", short_caps=True)
    assert recreate.saved["short_caps"] is False            # the next plain recreate keeps it
    assert pairs(recreate(powers="short"), "--cap-drop") == ["ALL"]
    assert recreate.saved["short_caps"] is True
