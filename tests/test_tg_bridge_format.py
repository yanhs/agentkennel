"""The bridge's new look is per terminal (tg_format.on). Off — plain text; on — HTML, and markup Telegram refuses goes again as plain text."""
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
    on.write_text("[]")                    # off (no file at all = on)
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


SIGNED = SCREEN + "\n\n— " + AID      # AID is in no list: the signature is its code alone


def test_off_is_plain_text_with_the_signature(screen):
    m = Msg()
    run(m)
    live, final = m.calls[0], m.calls[-1]
    assert live == (SIGNED, (), {})
    assert final == (SIGNED, (), {"reply_markup": None})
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
    assert m.calls and m.calls[-1][0] == SIGNED                  # the answer still arrives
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
    on.write_text("[]")                    # off (no file at all = on)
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
    want = ("📺 «CEO» · " + AID + "\n" + SIGNED) if cmd is use else SIGNED
    assert s.got == [(want, {})]


@pytest.mark.parametrize("cmd", [use, read])
def test_use_and_read_refused_markup_goes_as_text(reread, cmd):
    reread.write_text(json.dumps([AID]))
    s = Sink(refuse_markup=True)
    cmd(s)
    assert s.got and all("parse_mode" not in k for _, k in s.got)
    assert SCREEN in "\n".join(t for t, _ in s.got)


# ── the signature (owner 22.12.2026: "sign the terminal at the bottom, it is not always clear") ──

@pytest.fixture
def android(monkeypatch):
    monkeypatch.setattr(tb, "topic_entry", lambda key, include_archived=False: {"id": key, "name": "R&D <Android>"})
    return "— R&D <Android> · " + AID, "<i>— R&amp;D &lt;Android&gt; · " + AID + "</i>"


@pytest.mark.parametrize("on", [True, False])
@pytest.mark.parametrize("head", ["", "🔔 «x» continues:"])
def test_every_live_and_final_message_ends_with_the_signature(screen, android, monkeypatch, on, head):
    plain, html = android
    long = "\n".join("line " + "x" * 90 for _ in range(150)) + "\n\nDone."
    monkeypatch.setattr(tb, "_screen_mirror", lambda pane, ut="": long)
    monkeypatch.setattr(tb, "turn_state", lambda p, b: (long, long, False))
    screen.write_text(json.dumps([AID] if on else []))
    m = Msg()
    asyncio.run(tb.stream_live(m, "cs-" + AID, None, set(), aid=AID, user_text="hi", head=head))
    texts = [t for t, _, _ in m.calls + m.sent]
    assert len(m.sent) >= 2                                       # a long final, in parts
    for t in texts:
        assert t.endswith("\n" + (html if on else plain)) and t.count("— R&") == 1
        assert tg_format.visible_len(t) <= 4096
    assert "sign" not in tb._last_final.get("cs-" + AID, "") and plain not in tb._last_final["cs-" + AID]


@pytest.mark.parametrize("on", [True, False])
@pytest.mark.parametrize("cmd", [use, read])
def test_use_and_read_end_with_the_signature(reread, android, cmd, on):
    reread.write_text(json.dumps([AID] if on else []))
    s = Sink()
    cmd(s)
    assert s.got and all(t.endswith("\n" + android[1 if on else 0]) for t, _ in s.got)


@pytest.mark.parametrize("on", [True, False])
def test_a_continued_window_is_signed_and_fits(screen, android, on):
    screen.write_text(json.dumps([AID] if on else []))
    m = Msg()
    asyncio.run(tb._keep_look(AID)(m, "a & b\n" * 800 + "continued below"))
    text = m.calls[-1][0]
    assert text.endswith("continued below\n\n" + android[1 if on else 0])
    assert tg_format.visible_len(text) <= 4096


def test_no_terminal_no_signature():
    assert tb._sign("") == "" == tb._sign(None)


# ── the answer's own markdown (tests/test_tg_markdown.py has the conversion) ────────────

def _say(monkeypatch, *texts):
    recs = [{"uuid": str(i), "note": "", "text": t, "tools": "", "stop": None}
            for i, t in enumerate(texts)]
    monkeypatch.setattr(tb, "_records", lambda path, tail_bytes=None: recs)
    monkeypatch.setattr(tb, "_screen_mirror", lambda pane, ut="": "Bash(ls)\n\nDone: all of it works now")


def test_the_live_view_and_the_final_carry_the_answers_look(screen, monkeypatch):
    screen.write_text('["*"]')
    _say(monkeypatch, "**Done:** all of `it` works now")
    m = Msg()
    run(m)
    for text, _, k in (m.calls[0], m.calls[-1]):
        assert k["parse_mode"] == "HTML"
        assert "<b>Done:</b> all of <code>it</code> works now" in text


def test_refused_the_same_words_go_out_plain(screen, monkeypatch):
    screen.write_text('["*"]')
    _say(monkeypatch, "**Done:** all of `it` works now")
    m = Msg()
    m.refuse = True
    run(m)
    text, _, k = m.calls[-1]
    assert not k.get("parse_mode")
    assert "Done: all of it works now" in text and "<b>" not in text and "**" not in text
