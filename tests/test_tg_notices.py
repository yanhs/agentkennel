"""A terminal's notice to the owner (tg_tell.py) and where his Telegram reply goes.

Owner 21.12.2026: "when a notification from you comes to Telegram, let me answer it too,
and let that reach you straight from the notifications". A reply to a notice is input into a terminal, so the route is tested
first: A's notice answered while B is picked → typed into A, the pick stays B; a reply
to anything else → the picked terminal, as before; someone else's reply → no route; a
notice from a terminal that is gone → a clear refusal, nothing typed."""
from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("TG_BRIDGE_TOKEN", "test:token")
os.environ.setdefault("TG_BRIDGE_OWNER", "1")
os.environ["TG_CONVO_LOG"] = "/tmp/test_tg_convo.log"

import tg_bridge as tb        # noqa: E402
import tg_notices             # noqa: E402
import tg_tell                # noqa: E402
from tests.test_tg_bridge import CHAT, World, _deliver   # noqa: E402

A, B = "aaaa1111", "bbbb2222"
UA, UB = "aaaa1111-0000-4000-8000-000000000001", "bbbb2222-0000-4000-8000-000000000002"


@pytest.fixture
def store(tmp_path, monkeypatch):
    path = str(tmp_path / "notices" / "tg_notices.json")
    monkeypatch.setattr(tg_notices, "STORE", path)
    return path


@pytest.fixture
def world(tmp_path, monkeypatch, store):
    w = World(tmp_path, monkeypatch)
    w.add("CEO", uuid=UA)
    w.add("Shop", uuid=UB)
    w.loaded += [A, B]
    tb.set_current(CHAT, B)
    return w


class _Quoted:
    def __init__(self, message_id, text="📣 Need your decision\n\n— CEO · aaaa1111"):
        self.message_id, self.text, self.caption = message_id, text, None
        self.forward_origin = None


def _reply(world, monkeypatch, quoted, text="yes, go ahead"):
    """on_text for the owner's reply to `quoted`; → (sink, streamed)."""
    orig = tb.on_text

    async def on_text(upd, ctx):
        upd.message.reply_to_message = quoted
        await orig(upd, ctx)
    monkeypatch.setattr(tb, "on_text", on_text)
    return _deliver(world, monkeypatch, text)


def _typed(world):
    return [(a[1], a[2]) for a in world.log if a[0] == "send"]


# --- the store -------------------------------------------------------------

def test_a_recorded_notice_names_its_terminal(store):
    tg_notices.record(CHAT, [501, 502], A, now=1000)
    assert tg_notices.author(CHAT, 501, now=1000) == A
    assert tg_notices.author(CHAT, 502, now=1000) == A
    assert tg_notices.author(CHAT, 503, now=1000) is None
    assert tg_notices.author(CHAT + 1, 501, now=1000) is None      # another chat
    assert stat.S_IMODE(os.stat(store).st_mode) == 0o600


def test_old_notices_are_forgotten(store):
    day = 86400
    tg_notices.record(CHAT, [1], A, now=0)
    tg_notices.record(CHAT, [2], B, now=(tg_notices.KEEP_DAYS + 1) * day)
    assert tg_notices.author(CHAT, 1, now=(tg_notices.KEEP_DAYS + 1) * day) is None
    assert set(json.load(open(store))) == {f"{CHAT}:2"}            # pruned on write


def test_a_broken_store_routes_nothing(store):
    os.makedirs(os.path.dirname(store), exist_ok=True)
    Path(store).write_text("{not json")
    assert tg_notices.author(CHAT, 1) is None
    tg_notices.record(CHAT, [7], A)                                 # and heals on write
    assert tg_notices.author(CHAT, 7) == A


def test_a_bad_terminal_id_is_not_recorded(store):
    for bad in ["", "AAAA1111", "../x", "$(id)", "aaaa11112"]:
        with pytest.raises(ValueError):
            tg_notices.record(CHAT, [1], bad)


# --- the route ---------------------------------------------------------------

def test_a_reply_to_a_notice_goes_to_its_terminal_and_the_pick_stays(world, monkeypatch):
    tg_notices.record(CHAT, [900], A)
    sink, streamed = _reply(world, monkeypatch, _Quoted(900))
    typed = _typed(world)
    assert [s for s, _ in typed] == [f"cs-{A}"], typed
    assert "yes, go ahead" in typed[0][1]
    assert streamed["aid"] == A
    assert tb.get_current(CHAT) == B                                # /use unchanged
    assert any(t.startswith("↩️ → ") and A in t for t, _ in sink), sink


def test_a_reply_to_an_unloaded_terminals_notice_loads_it_first(world, monkeypatch):
    world.loaded.remove(A)
    tg_notices.record(CHAT, [901], A)
    _reply(world, monkeypatch, _Quoted(901))
    assert A in world.ensured()
    assert [s for s, _ in _typed(world)] == [f"cs-{A}"]


def test_a_reply_to_an_ordinary_message_goes_to_the_picked_terminal(world, monkeypatch):
    tg_notices.record(CHAT, [902], A)
    _reply(world, monkeypatch, _Quoted(555, "some live window text"))
    assert [s for s, _ in _typed(world)] == [f"cs-{B}"]


def test_a_plain_message_goes_to_the_picked_terminal(world, monkeypatch):
    tg_notices.record(CHAT, [903], A)
    _deliver(world, monkeypatch, "just a message")
    assert [s for s, _ in _typed(world)] == [f"cs-{B}"]


def test_a_notice_from_a_terminal_that_is_gone_is_refused(world, monkeypatch):
    tg_notices.record(CHAT, [904], "cccc3333")
    sink, _ = _reply(world, monkeypatch, _Quoted(904))
    assert _typed(world) == []
    assert any("no longer on the dashboard" in t for t, _ in sink), sink
    assert tb.get_current(CHAT) == B


def test_someone_elses_reply_has_no_route(store):
    tg_notices.record(CHAT, [905], A)

    class Msg:
        chat_id = CHAT
        reply_to_message = _Quoted(905)
        from_user = type("U", (), {"id": 12345})()
    assert tg_notices.reply_target(Msg(), owner_id=1) is None
    Msg.from_user = type("U", (), {"id": 1})()
    assert tg_notices.reply_target(Msg(), owner_id=1) == A


def test_the_bridge_listens_to_the_owner_only():
    app = tb.build_app()
    for group in app.handlers.values():
        for h in group:
            if getattr(h, "callback", None) is tb.on_text:
                assert f"{tb.OWNER_ID}" in repr(h.filters)
                return
    pytest.fail("no text handler")


# --- tg_tell.py -------------------------------------------------------------

class _Sender:
    def __init__(self, fail_at=None):
        self.sent, self.fail_at, self.next = [], fail_at, 700

    def __call__(self, token, chat, text, api_base=""):
        if self.fail_at is not None and len(self.sent) == self.fail_at:
            return None
        self.sent.append((chat, text))
        self.next += 1
        return self.next


@pytest.fixture
def tell(world, monkeypatch, store):
    monkeypatch.setenv("TG_BRIDGE_TOKEN", "123:SECRET-TOKEN")
    monkeypatch.setenv("TG_BRIDGE_OWNER", str(CHAT))
    monkeypatch.setenv("AGENTKENNEL_SESSION", A)
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)

    def run(argv, sender=None):
        s = sender or _Sender()
        return tg_tell.main(argv, sender=s, lib_file=world.lib), s
    return run


def test_tell_from_a_terminal_names_it_and_records_the_route(tell, capsys):
    code, s = tell(["Need your decision on prices"])
    assert code == 0
    (chat, text), = s.sent
    assert chat == str(CHAT) and text.endswith("— CEO · aaaa1111") and "Need your decision" in text
    assert tg_notices.author(CHAT, 701) == A
    out = capsys.readouterr()
    assert "SECRET-TOKEN" not in out.out + out.err


def test_tell_from_cron_names_the_terminal(tell, monkeypatch):
    monkeypatch.delenv("AGENTKENNEL_SESSION")
    code, s = tell(["--from", B, "from cron"])
    assert code == 0 and s.sent[0][1].endswith("— Shop · bbbb2222")
    assert tg_notices.author(CHAT, 701) == B


def test_tell_outside_a_terminal_without_from_refuses(tell, monkeypatch):
    monkeypatch.delenv("AGENTKENNEL_SESSION")
    code, s = tell(["some text"])
    assert code == 2 and s.sent == []


def test_tell_from_an_unknown_terminal_refuses(tell):
    code, s = tell(["--from", "cccc3333", "some text"])
    assert code == 2 and s.sent == []


def test_tell_reports_a_refusal_and_keeps_what_arrived(tell):
    long = "x" * (tg_tell.PART * 2)
    code, s = tell([long], sender=_Sender(fail_at=1))
    assert code == 1
    assert tg_notices.author(CHAT, 701) == A          # the first part can still be answered


def test_a_long_tell_arrives_in_parts_each_answerable(tell):
    code, s = tell(["y" * (tg_tell.PART * 2 + 10)])
    assert code == 0 and len(s.sent) == 3
    assert all(len(t) <= 4096 for _, t in s.sent)
    assert [tg_notices.author(CHAT, m) for m in (701, 702, 703)] == [A, A, A]
