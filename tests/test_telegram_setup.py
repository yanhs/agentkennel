"""TDD for the dashboard's Telegram-bot setup (status_server tg_* helpers).

The dashboard lets you configure the optional Telegram bridge from the browser:
enter a bot token + your Telegram user id -> the config is saved to the volume and
the bridge process is (re)started. On container restart it auto-starts if enabled.
These tests cover the config store, status, start, and autostart logic — without
actually spawning the bridge or talking to Telegram.
"""
from __future__ import annotations

import importlib
import re
import os
import sys
from pathlib import Path
from unittest.mock import patch, MagicMock

import pytest

TERMINAL_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TERMINAL_DIR))


def _load():
    sys.modules.pop("status_server", None)
    mod = importlib.import_module("status_server")
    # the real host runs the bridge as a systemd service; tests decide explicitly
    mod.tg_systemd_active = lambda: False
    return mod


def test_config_roundtrip(tmp_path, monkeypatch):
    mod = _load()
    monkeypatch.setattr(mod, "TG_CONF", str(tmp_path / "telegram.json"))
    assert mod.tg_load() == {}                       # nothing saved yet
    mod.tg_save({"token": "T", "owner": "1", "enabled": True})
    assert mod.tg_load() == {"token": "T", "owner": "1", "enabled": True}


def test_running_zero_without_pidfile(tmp_path, monkeypatch):
    mod = _load()
    monkeypatch.setattr(mod, "TG_PID", str(tmp_path / "tg.pid"))
    assert mod.tg_running() == 0


def test_render_shows_status_and_saved_values(tmp_path, monkeypatch):
    mod = _load()
    monkeypatch.setattr(mod, "TG_CONF", str(tmp_path / "telegram.json"))
    monkeypatch.setattr(mod, "TG_PID", str(tmp_path / "tg.pid"))
    mod.tg_save({"token": "123:ABCSECRET", "owner": "777", "enabled": True})
    html = mod.tg_render()
    assert "stopped" in html                         # no live pid -> stopped
    assert "777" in html and "123:" in html          # which bot, but never its token
    assert "ABCSECRET" not in html
    assert 'action="/telegram"' in html


def test_start_passes_token_and_owner_via_env(tmp_path, monkeypatch):
    mod = _load()
    monkeypatch.setattr(mod, "TG_PID", str(tmp_path / "tg.pid"))
    fake = MagicMock()
    fake.pid = os.getpid()                            # pretend the bridge = a live pid
    with patch.object(mod.subprocess, "Popen", return_value=fake) as pop, \
         patch.object(mod.os, "makedirs"):
        assert mod.tg_start("TOKEN", "777") is True
        env = pop.call_args.kwargs["env"]
        assert env["TG_BRIDGE_TOKEN"] == "TOKEN"
        assert env["TG_BRIDGE_OWNER"] == "777"
    assert (tmp_path / "tg.pid").read_text() == str(os.getpid())


def test_another_program_with_the_bridges_old_number_is_not_the_bridge(tmp_path, monkeypatch):
    """23.12.2026: the note of the process number outlived the sandbox; in the next one the number
    was another program's, so the bridge never started (and Stop would have ended that program)."""
    import subprocess
    mod = _load()
    monkeypatch.setattr(mod, "TG_PID", str(tmp_path / "tg.pid"))
    script = tmp_path / "tg_bridge.py"
    script.write_text("import time; print('up', flush=True); time.sleep(60)")
    other = subprocess.Popen(["sleep", "60"])
    bridge = subprocess.Popen([sys.executable, str(script)], stdout=subprocess.PIPE)
    try:
        bridge.stdout.readline()
        (tmp_path / "tg.pid").write_text(str(other.pid))
        assert mod.tg_running() == 0
        mod.tg_stop()
        assert other.poll() is None
        (tmp_path / "tg.pid").write_text(str(bridge.pid))
        assert mod.tg_running() == bridge.pid
    finally:
        other.kill(); bridge.kill(); other.wait(); bridge.wait()


def test_autostart_starts_only_when_enabled(tmp_path, monkeypatch):
    mod = _load()
    monkeypatch.setattr(mod, "TG_CONF", str(tmp_path / "telegram.json"))
    monkeypatch.setattr(mod, "tg_running", lambda: 0)

    # enabled -> tg_start called with the saved creds
    mod.tg_save({"token": "T", "owner": "1", "enabled": True})
    called = {}
    monkeypatch.setattr(mod, "tg_start", lambda t, o: called.update(t=t, o=o))
    mod.tg_autostart()
    assert called == {"t": "T", "o": "1"}

    # disabled -> tg_start must NOT be called
    mod.tg_save({"token": "T", "owner": "1", "enabled": False})
    monkeypatch.setattr(mod, "tg_start",
                        lambda *a: pytest.fail("must not start when disabled"))
    mod.tg_autostart()


# ── bridge managed by systemd (this server: claude-tg-bridge.service) ───────
def test_render_shows_running_when_systemd_bridge_is_active(tmp_path, monkeypatch):
    # the page only knew its own pidfile and said "stopped" while the real
    # bridge ran as a systemd user service (owner 2026-09-25)
    mod = _load()
    monkeypatch.setattr(mod, "TG_PID", str(tmp_path / "tg.pid"))
    monkeypatch.setattr(mod, "tg_systemd_active", lambda: True)
    html = mod.tg_render()
    assert "running" in html and "stopped" not in html
    assert "claude-tg-bridge" in html
    assert 'value="start"' not in html and 'value="stop"' not in html   # no duplicate-start buttons


def test_start_and_stop_refuse_when_systemd_bridge_is_active(tmp_path, monkeypatch):
    # a second bridge on the same token would fight the live one for updates
    mod = _load()
    monkeypatch.setattr(mod, "tg_systemd_active", lambda: True)
    monkeypatch.setattr(mod, "tg_start", lambda *a: pytest.fail("must not start a second bridge"))
    monkeypatch.setattr(mod, "tg_stop", lambda *a: pytest.fail("must not touch the systemd bridge"))
    assert "systemd" in mod.tg_action("start", "T", "1")
    assert "systemd" in mod.tg_action("stop", "", "")


def test_autostart_skips_when_systemd_bridge_is_active(tmp_path, monkeypatch):
    mod = _load()
    monkeypatch.setattr(mod, "TG_CONF", str(tmp_path / "telegram.json"))
    monkeypatch.setattr(mod, "tg_running", lambda: 0)
    monkeypatch.setattr(mod, "tg_systemd_active", lambda: True)
    mod.tg_save({"token": "T", "owner": "1", "enabled": True})
    monkeypatch.setattr(mod, "tg_start", lambda *a: pytest.fail("must not start a second bridge"))
    mod.tg_autostart()


# ── the three bots: main, questions, notifications ───────────────────────────
MAIN, ASK, NOTE = "1:MAIN-SECRET", "2:ASK-SECRET", "3:NOTE-SECRET"
ALL = dict(token=MAIN, owner="777", enabled=True, questions_token=ASK, notify_token=NOTE)


class _Page:
    """The page over a settings file of its own; .sent = what went to Telegram, .why = its refusal."""

    def __init__(self, mod):
        self.ss, self.sent, self.why = mod, [], ""

    def conf(self, **cfg):
        self.ss.tg_save(cfg)

    def press(self, bot, action, **fields):
        where, msg = self.ss.tg_post({"bot": bot, "action": action, **fields})
        assert where == bot
        return msg, self.ss.tg_render(msg, where)

    def call(self, token, method, data, base=""):
        self.sent.append((token, method, data.get("chat_id")))
        return not self.why, self.why


@pytest.fixture
def page(tmp_path, monkeypatch):
    mod = _load()
    monkeypatch.setattr(mod, "TG_CONF", str(tmp_path / "telegram.json"))
    monkeypatch.setattr(mod, "TG_PID", str(tmp_path / "tg.pid"))
    monkeypatch.setattr(mod, "tg_start", lambda *a: True)
    p = _Page(mod)
    monkeypatch.setattr(mod, "tg_call", p.call)
    return p


def refused(msg):
    import tg_bots
    return isinstance(msg, tg_bots.Refused)


EXTRAS = pytest.mark.parametrize("bot, key", [("questions", "questions_token"), ("notify", "notify_token")])


@EXTRAS
def test_an_extra_bot_is_saved_after_it_wrote_to_you(page, bot, key):
    page.conf(token=MAIN, owner="777", enabled=True)
    msg, _ = page.press(bot, "save", token=" 5:NEW ")
    assert not refused(msg) and page.sent == [("5:NEW", "sendMessage", "777")]
    assert page.ss.tg_load() == {"token": MAIN, "owner": "777", "enabled": True, key: "5:NEW"}


@EXTRAS
@pytest.mark.parametrize("why, says", [
    ("Forbidden: bot can't initiate conversation with a user", "press Start"),
    ("Unauthorized", "Copy it again"), ("Not Found", "Copy it again"),
    ("<urlopen error timed out>", "Try again in a minute")])
def test_an_extra_bot_that_cannot_write_is_not_saved_and_it_says_why(page, bot, key, why, says):
    page.conf(token=MAIN, owner="777", enabled=True)
    page.why = why
    msg, html = page.press(bot, "save", token="5:NEW")
    assert refused(msg) and says in msg and key not in page.ss.tg_load()
    assert "<urlopen" not in html                       # Telegram's words are escaped


@EXTRAS
def test_an_extra_bot_needs_the_main_one_a_token_and_the_shape_of_one(page, bot, key):
    page.conf()
    assert "main bot first" in page.press(bot, "save", token="5:NEW")[0]
    page.conf(token=MAIN, owner="777")
    assert refused(page.press(bot, "save", token="")[0])
    assert refused(page.press(bot, "save", token="not a token")[0])
    assert page.sent == [] and page.ss.tg_load() == {"token": MAIN, "owner": "777"}


@pytest.mark.parametrize("bot, token, names", [
    ("questions", MAIN, "main bot"), ("questions", NOTE, "notifications bot"),
    ("notify", MAIN, "main bot"), ("notify", ASK, "questions bot"),
    ("main", ASK, "questions bot"), ("main", NOTE, "notifications bot"),
    ("questions", "1:ANOTHER-TOKEN-OF-THE-SAME-BOT", "main bot")])
def test_one_bot_cannot_be_two_of_the_three(page, bot, token, names):
    page.conf(**ALL)
    msg, _ = page.press(bot, "start" if bot == "main" else "save", token=token, owner="777")
    assert refused(msg) and names in msg
    assert page.sent == [] and page.ss.tg_load() == ALL


def test_the_same_bot_can_be_saved_again_with_a_new_token(page):
    page.conf(**ALL)
    assert not refused(page.press("questions", "save", token="2:NEWER")[0])
    assert page.ss.tg_load()["questions_token"] == "2:NEWER"


@pytest.mark.parametrize("bot", ["main", "questions"])
def test_a_terminals_own_bot_and_the_guests_bot_are_taken(page, bot, monkeypatch, tmp_path):
    import tg_bots
    import tg_pins
    (tmp_path / "pin.env").write_text("PIN=8:PINNED\n")
    (tmp_path / "pins.json").write_text('{"aaaa1111": {"env_file": "%s", "token_var": "PIN"}}'
                                        % (tmp_path / "pin.env"))
    monkeypatch.setattr(tg_pins, "REGISTRY", str(tmp_path / "pins.json"))
    monkeypatch.setattr(tg_bots, "HERE", str(tmp_path))
    (tmp_path / "guests").mkdir()
    (tmp_path / "guests" / ".env").write_text("GUEST_BOT_TOKEN=9:GUEST\n")
    page.conf(token=MAIN, owner="777")
    for token in ("8:PINNED", "9:GUEST"):
        assert refused(page.press(bot, "start" if bot == "main" else "save", token=token)[0])
    assert page.ss.tg_load()["token"] == MAIN and page.sent == []


@EXTRAS
def test_removing_an_extra_bot_leaves_the_rest(page, bot, key):
    page.conf(**ALL)
    msg, _ = page.press(bot, "remove")
    assert "main bot" in msg and page.ss.tg_load() == {k: v for k, v in ALL.items() if k != key}


@pytest.mark.parametrize("bot, token", [("main", MAIN), ("questions", ASK), ("notify", NOTE)])
def test_send_test_writes_through_that_bot(page, bot, token):
    page.conf(**ALL)
    assert not refused(page.press(bot, "test")[0])
    assert page.sent == [(token, "sendMessage", "777")]
    page.why = "Forbidden: bot was blocked by the user"
    assert "press Start" in page.press(bot, "test")[0]
    page.conf()
    assert refused(page.press(bot, "test")[0])


def test_starting_the_main_bot_checks_its_token_and_keeps_the_others(page):
    old = {**ALL, "token": "1:OLD", "enabled": False}
    page.conf(**old)
    page.why = "Unauthorized"
    assert "Copy it again" in page.press("main", "start", token=MAIN, owner="777")[0]
    assert page.ss.tg_load() == old
    page.why = ""
    assert not refused(page.press("main", "start", token=MAIN, owner="777")[0])
    assert page.ss.tg_load() == ALL


def test_the_saved_main_token_is_used_when_the_field_is_left_empty(page):
    page.conf(**{**ALL, "enabled": False})
    assert not refused(page.press("main", "start", token="", owner="888")[0])
    assert page.ss.tg_load() == {**ALL, "owner": "888"}


def test_telegram_not_reachable_does_not_stop_the_main_bot(page):
    page.why = "<urlopen error timed out>"
    msg, _ = page.press("main", "start", token=MAIN, owner="777")
    assert not refused(msg) and "not checked" in msg and page.ss.tg_load()["token"] == MAIN


def test_a_user_name_is_not_a_user_id(page):
    assert "number" in page.press("main", "start", token=MAIN, owner="@me")[0]
    assert page.ss.tg_load() == {}


def test_no_token_ever_comes_back_in_the_page(page):
    page.conf(**ALL)
    pages = [page.ss.tg_render()]
    for bot in ("main", "questions", "notify"):
        pages.append(page.press(bot, "test")[1])
        pages.append(page.press(bot, "start" if bot == "main" else "save", token="1:x y")[1])
    page.why = "Unauthorized"
    pages += [page.press(bot, "test")[1] for bot in ("main", "questions", "notify")]
    pages.append(page.press("notify", "save", token="4:TYPED-SECRET")[1])
    assert not [s for html in pages for s in ("SECRET", MAIN, ASK, NOTE) if s in html]


def test_a_failed_call_does_not_carry_the_token(monkeypatch):
    mod = _load()

    def urlopen(req, timeout):
        raise OSError(f"cannot open {req.full_url}")
    monkeypatch.setattr(mod.urllib.request, "urlopen", urlopen)
    ok, why = mod.tg_send(ASK, "777", "hi")
    assert not ok and "SECRET" not in why


def test_the_settings_file_is_for_its_user_only(page):
    page.conf(**ALL)
    assert os.stat(page.ss.TG_CONF).st_mode & 0o777 == 0o600


def test_under_systemd_the_bridges_own_settings_are_the_main_bot(page, monkeypatch, tmp_path):
    """The main token is in .env; the two others are still set on the page, for the same person."""
    monkeypatch.setattr(page.ss, "tg_systemd_active", lambda: True)
    monkeypatch.setenv("TG_BRIDGE_TOKEN", "6:SERVICE")
    monkeypatch.setenv("TG_BRIDGE_OWNER", "4242")
    assert "main bot" in page.press("questions", "save", token="6:SERVICE")[0]
    assert not refused(page.press("questions", "save", token=ASK)[0])
    assert not refused(page.press("notify", "save", token=NOTE)[0])
    assert {c for _, _, c in page.sent} == {"4242"}
    assert page.ss.tg_load() == {"owner": "4242", "questions_token": ASK, "notify_token": NOTE}


def test_each_bot_has_a_form_of_its_own(page):
    """Enter submits a form with its first button: in the notifications field that must save
    that bot, not restart the main one."""
    page.conf(**ALL)
    forms = re.findall(r"<form.*?</form>", page.ss.tg_render(), re.S)
    first = {re.search(r'name="bot" value="(\w+)"', f)[1]: re.search(r'<button[^>]*value="(\w+)"', f)[1]
             for f in forms}
    assert first == {"main": "start", "questions": "save", "notify": "save"}
