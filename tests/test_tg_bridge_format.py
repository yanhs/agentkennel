"""The bridge's new look is per terminal (tg_format.on). Off — the sending is what v2.8.7
sent, call for call; on — HTML, and markup Telegram refuses goes again as plain text."""
import asyncio
import json
import os
import sys
from pathlib import Path

import pytest
from telegram.error import BadRequest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("TG_BRIDGE_TOKEN", "test:token")
os.environ.setdefault("TG_BRIDGE_OWNER", "1")
os.environ["TG_CONVO_LOG"] = "/tmp/test_tg_convo.log"
import tg_bridge as tb  # noqa: E402
import tg_format  # noqa: E402

AID = "aaaa1111"
SCREEN = "Bash(ls)\n⎿ \xa0a\n\nif a < b && c > d: <b>half"


class Msg:
    message_id = None          # no stream registry on disk
    chat_id = None

    def __init__(self, refuse_markup=False):
        self.calls, self.sent, self.refuse = [], [], refuse_markup

    async def edit_text(self, text, *a, **k):
        if self.refuse and k.get("parse_mode"):
            raise BadRequest("Can't parse entities: unsupported start tag")
        self.calls.append((text, a, k))

    def get_bot(self):
        msg = self

        class Bot:
            async def send_chat_action(self, *a, **k):
                pass

            async def send_message(self, chat_id, text, *a, **k):
                if msg.refuse and k.get("parse_mode"):
                    raise BadRequest("Can't parse entities")
                msg.sent.append((text, a, k))
                return object()
        return Bot()


@pytest.fixture
def screen(monkeypatch, tmp_path):
    on = tmp_path / "on.json"
    monkeypatch.setattr(tg_format, "ON_FILE", str(on))
    monkeypatch.setattr(tb, "visible", lambda s: "")
    monkeypatch.setattr(tb, "is_working", lambda v: False)
    monkeypatch.setattr(tb, "parse_menu", lambda v: None)
    monkeypatch.setattr(tb, "turn_state", lambda p, b: ("", "", False))
    monkeypatch.setattr(tb, "capture", lambda s, lines=200: "")
    monkeypatch.setattr(tb, "_screen_mirror", lambda pane, ut="": SCREEN)
    monkeypatch.setattr(tb, "_live_edit_interval", lambda t: 0)
    monkeypatch.setattr(tb, "_convo", lambda *a, **k: None)
    real_sleep = asyncio.sleep
    monkeypatch.setattr(tb.asyncio, "sleep", lambda t: real_sleep(0))
    return on


def run(msg):
    asyncio.run(tb.stream_live(msg, "cs-" + AID, None, set(), aid=AID, user_text="hi"))


def test_off_sends_exactly_what_it_sent_before(screen):
    m = Msg()
    run(m)
    live, final = m.calls[0], m.calls[-1]
    assert live == (SCREEN, (), {})                              # v2.8.7: edit_text(shown)
    assert final == (SCREEN, (), {"reply_markup": None})         # v2.8.7: _safe_edit
    assert all("parse_mode" not in k for _, _, k in m.calls)


def test_an_empty_list_is_off(screen):
    screen.write_text("[]")
    m = Msg()
    run(m)
    assert all("parse_mode" not in k for _, _, k in m.calls)


def test_on_for_its_terminal_only(screen):
    screen.write_text(json.dumps([AID]))
    m = Msg()
    run(m)
    text, _, k = m.calls[-1]
    assert k.get("parse_mode") == "HTML" and "🔧 <code>Bash(ls)</code>" in text
    assert "&lt;b&gt;half" in text                               # the answer's < > & are text
    screen.write_text(json.dumps(["bbbb2222"]))
    m = Msg()
    run(m)
    assert all("parse_mode" not in k for _, _, k in m.calls)


def test_refused_markup_goes_as_text(screen):
    screen.write_text(json.dumps([AID]))
    m = Msg(refuse_markup=True)
    run(m)
    assert m.calls and m.calls[-1][0] == SCREEN                  # the answer still arrives
    assert all("parse_mode" not in k for _, _, k in m.calls)


def test_a_long_final_in_parts_each_in_the_look(screen, monkeypatch):
    long = "Bash(make)\n⎿ \xa0" + "\n".join("line " + "x" * 90 for _ in range(150)) + "\n\nDone."
    monkeypatch.setattr(tb, "_screen_mirror", lambda pane, ut="": long)
    screen.write_text(json.dumps([AID]))
    m = Msg()
    run(m)
    assert m.sent and all(k.get("parse_mode") == "HTML" for _, _, k in m.sent)
    assert all(tg_format.visible_len(t) <= 4096 for t, _, _ in [m.calls[-1]] + m.sent)


# ── /use and /read (owner 22.12.2026: "I did /use and /read, and there they did not change") ──

class Sink:
    """A `send` / reply_text: records (text, kwargs); refuses markup when told to."""
    def __init__(self, refuse_markup=False):
        self.got, self.refuse = [], refuse_markup

    async def __call__(self, text, *a, **k):
        if self.refuse and k.get("parse_mode"):
            raise BadRequest("Can't parse entities: unsupported start tag")
        self.got.append((text, k))


@pytest.fixture
def reread(monkeypatch, tmp_path):
    on = tmp_path / "on.json"
    monkeypatch.setattr(tg_format, "ON_FILE", str(on))
    monkeypatch.setattr(tb, "session_for", lambda aid: None)       # nothing streaming
    async def view(aid, wait=False, new=False):
        return [SCREEN]
    async def no_menu(aid):
        return None
    monkeypatch.setattr(tb, "read_view", view)
    monkeypatch.setattr(tb, "screen_menu", no_menu)
    monkeypatch.setattr(tb, "target_label", lambda aid: "«CEO» · " + aid)
    monkeypatch.setattr(tb, "get_current", lambda chat: AID)
    monkeypatch.setattr(tb, "resolve_current", lambda chat: AID)
    return on


def use(sink):
    asyncio.run(tb.auto_read(sink, AID, 7))


def read(sink):
    class U:
        class effective_chat:
            id = 7
        class message:
            reply_text = sink
    asyncio.run(tb.cmd_read(U, None))


@pytest.mark.parametrize("cmd", [use, read])
def test_use_and_read_come_in_the_look(reread, cmd):
    reread.write_text(json.dumps([AID]))
    s = Sink()
    cmd(s)
    assert s.got and all(k.get("parse_mode") == "HTML" for _, k in s.got)
    text = "\n".join(t for t, _ in s.got)
    assert "🔧 <code>Bash(ls)</code>" in text and "<blockquote>" in text
    assert "&lt;b&gt;half" in text                               # the screen's < > & are text


@pytest.mark.parametrize("cmd", [use, read])
def test_use_and_read_off_send_what_they_sent(reread, cmd):
    s = Sink()
    cmd(s)
    want = ("📺 «CEO» · " + AID + "\n" + SCREEN) if cmd is use else SCREEN
    assert s.got == [(want, {})]


@pytest.mark.parametrize("cmd", [use, read])
def test_use_and_read_refused_markup_goes_as_text(reread, cmd):
    reread.write_text(json.dumps([AID]))
    s = Sink(refuse_markup=True)
    cmd(s)
    assert s.got and all("parse_mode" not in k for _, k in s.got)
    assert SCREEN in "\n".join(t for t, _ in s.got)
