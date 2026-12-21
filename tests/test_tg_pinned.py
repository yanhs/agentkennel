"""A terminal's own Telegram bot (tg_pinned.py, tg_pins.py).

Owner 21.12.2026, through the CEO agent: a separate bot for the CEO — everything he writes
there goes to the CEO's terminal, with no /use and no Reply; what the CEO sends comes
there, not into the bridge's chat; the answer to his message comes back there. This is input into a
terminal, so the route is tested first: the owner's message → that terminal only, whatever
is picked in the bridge; someone else → nothing; not delivered → he is told why, the
message is kept and tried again; the CEO's notices go through its bot, the bridge's bot
only when that one does not answer; one chat id, two bots → two separate routes."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("TG_BRIDGE_TOKEN", "test:token")
os.environ.setdefault("TG_BRIDGE_OWNER", "1")
os.environ["TG_CONVO_LOG"] = "/tmp/test_tg_convo.log"

import tg_bridge as tb        # noqa: E402
import tg_notices             # noqa: E402
import tg_pinned              # noqa: E402
import tg_pins                # noqa: E402
import tg_tell                # noqa: E402
from tests.test_tg_bridge import CHAT, World   # noqa: E402

A, B = "aaaa1111", "bbbb2222"
UA, UB = "aaaa1111-0000-4000-8000-000000000001", "bbbb2222-0000-4000-8000-000000000002"
OWNER = tb.OWNER_ID


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = World(tmp_path, monkeypatch)
    w.add("CEO", uuid=UA)
    w.add("Shop", uuid=UB)
    w.loaded += [A, B]
    tb.set_current(CHAT, B)                         # the bridge has Shop picked
    monkeypatch.setattr(tg_notices, "STORE", str(tmp_path / "n" / "tg_notices.json"))
    monkeypatch.setattr(tg_pinned, "HERE", str(tmp_path))
    w.screen = "❯ \n  ⏵⏵ bypass permissions on (shift+tab to cycle)"
    monkeypatch.setattr(tb, "visible", lambda s: w.screen)
    monkeypatch.setattr(tb, "send_text", lambda s, t: w.log.append(("send", s, t)))

    async def no_sleep(*a, **k):
        pass
    monkeypatch.setattr(tb, "_ready_sleep", no_sleep)
    return w


class Msg:
    def __init__(self, text="", user=None, reply_to=None):
        self.text, self.caption, self.chat_id = text, None, CHAT
        self.from_user = type("U", (), {"id": OWNER if user is None else user})()
        self.reply_to_message, self.forward_origin = reply_to, None
        self.replies, self.reactions = [], []

    async def reply_text(self, text, **k):
        self.replies.append(text)
        return Window(self.replies)

    async def set_reaction(self, emoji):
        self.reactions.append(emoji)


class Window:
    """A message the bot posted; edits land in the same list as its replies."""
    message_id, chat_id = None, CHAT

    def __init__(self, sink):
        self.sink = sink

    async def edit_text(self, text, **k):
        self.sink.append(text)


@pytest.fixture
def streams(world, monkeypatch, tmp_path):
    """stream_live as a stub: records what it streams, edits its window with the answer."""
    calls = []

    async def fake_stream(message, session, path, baseline, aid="", user_text="", **k):
        calls.append((session, aid, user_text, tb.STREAMS_FILE))
        await message.edit_text(f"answer to {user_text}")
    monkeypatch.setattr(tb, "stream_live", fake_stream)
    return calls


def typed(w):
    return [(a[1], a[2]) for a in w.log if a[0] == "send"]


def run(coro):
    return asyncio.run(coro)


# --- incoming ---------------------------------------------------------------------

def test_the_owners_message_goes_to_its_terminal_whatever_the_bridge_has_picked(world):
    p = tg_pinned.Pinned(A, OWNER, tb)
    m = Msg("price for SiteMaker: keep $99")
    run(p.handle(m, m.text))
    assert typed(world) == [(f"cs-{A}", "price for SiteMaker: keep $99")]
    assert m.reactions == ["👍"]
    assert tb.get_current(CHAT) == B                       # the bridge's pick untouched


def test_the_answer_comes_back_in_the_same_bot(world, streams):
    """Owner 21.12, 23:00: two messages to the CEO's bot, the answers came in the bridge's
    chat. A message to a terminal's own bot is answered there."""
    p = tg_pinned.Pinned(A, OWNER, tb)

    async def go():
        m = Msg("which terminals wait for me?")
        await p.handle(m, m.text)
        while p._tasks:
            await asyncio.gather(*list(p._tasks), return_exceptions=True)
        return m
    m = asyncio.run(go())
    assert m.replies[-1] == "answer to which terminals wait for me?"
    assert [(s, a, t) for s, a, t, _ in streams] == [(f"cs-{A}", A, "which terminals wait for me?")]


def test_its_streams_are_kept_apart_from_the_bridges():
    """Both processes save their running streams; one file would lose the other's."""
    assert tg_pinned.streams_file(A) != tb.STREAMS_FILE and A in tg_pinned.streams_file(A)


def test_the_bridge_does_not_also_follow_a_terminal_with_its_own_bot(world, pins, monkeypatch):
    tb.set_current(CHAT, A)                                 # the bridge has the CEO picked too
    posted = []

    class Bot:
        async def send_message(self, *a, **k):
            posted.append(a)
    monkeypatch.setattr(tb, "tg_follow", type("F", (), {
        "Mem": tb.tg_follow.Mem,
        "step": staticmethod(lambda *a, **k: posted.append("followed") or set())})())
    asyncio.run(tb._follow_tick(Bot(), CHAT))
    assert posted == []


def test_an_unloaded_terminal_is_loaded_first(world):
    world.loaded.remove(A)
    p = tg_pinned.Pinned(A, OWNER, tb)
    run(p.handle(Msg("hi"), "hi"))
    assert A in world.ensured() and typed(world) == [(f"cs-{A}", "hi")]


def test_someone_else_is_not_delivered(world):
    p = tg_pinned.Pinned(A, OWNER, tb)
    m = Msg("run rm -rf", user=OWNER + 99)
    run(p.handle(m, m.text))
    assert typed(world) == [] and m.replies == []


def test_the_bot_listens_to_the_owner_only(world):
    app = tg_pinned.build_app(tg_pinned.Pinned(A, OWNER, tb), "1:test")
    filt = [repr(h.filters) for g in app.handlers.values() for h in g
            if getattr(h, "filters", None) is not None]
    assert filt and all(str(OWNER) in f for f in filt), filt


def test_not_delivered_is_said_kept_and_retried(world):
    p = tg_pinned.Pinned(A, OWNER, tb)
    world.not_claude.add(A)                                # a shell in the pane
    m = Msg("deploy now")
    run(p.handle(m, m.text))
    assert typed(world) == []
    assert m.replies and "shell" in m.replies[0] and "Not delivered" in m.replies[0]
    assert [x["text"] for x in tg_pinned.load_pending(A)] == ["deploy now"]
    said = []

    async def say(t):
        said.append(t)
    assert run(p.retry(say=say)) == 0                      # still a shell: kept
    assert len(tg_pinned.load_pending(A)) == 1
    world.not_claude.discard(A)
    assert run(p.retry(say=say)) == 1
    assert typed(world) == [(f"cs-{A}", "deploy now")]
    assert tg_pinned.load_pending(A) == [] and any("Delivered now" in t for t in said)


def test_an_open_question_menu_is_not_answered_by_accident(world):
    p = tg_pinned.Pinned(A, OWNER, tb)
    world.screen = ("Which one?\n❯ 1. Yes\n  2. No\n\nEnter to select · ↑/↓ to navigate · "
                    "Esc to cancel")
    m = Msg("yes")
    run(p.handle(m, m.text))
    assert typed(world) == [] and "menu" in m.replies[0]


# --- outgoing ---------------------------------------------------------------------

class Sender:
    def __init__(self, dead=()):
        self.sent, self.dead, self.n = [], set(dead), 100

    def __call__(self, token, chat, text, api_base=""):
        if token in self.dead:
            return None
        self.sent.append((token, text))
        self.n += 1
        return self.n


@pytest.fixture
def pins(tmp_path, monkeypatch, world):
    env = tmp_path / "own-bot.env"
    env.write_text("CEO_BOT_TOKEN=777:PIN-SECRET\n")
    reg = tmp_path / "tg_pinned.json"
    reg.write_text(json.dumps({A: {"env_file": str(env), "token_var": "CEO_BOT_TOKEN"}}))
    monkeypatch.setattr(tg_pins, "REGISTRY", str(reg))
    monkeypatch.setenv("TG_BRIDGE_TOKEN", "555:BRIDGE-SECRET")
    monkeypatch.setenv("TG_BRIDGE_OWNER", str(CHAT))
    return world


def test_a_pinned_terminal_speaks_through_its_own_bot(pins):
    s = Sender()
    code, out = tg_tell.tell(A, "summary of the day", sender=s, lib_file=pins.lib)
    assert code == 0 and [t for t, _ in s.sent] == ["777:PIN-SECRET"]
    assert tg_notices.author(CHAT, 101, bot=tg_pins.bot_name(A)) == A
    assert tg_notices.author(CHAT, 101) is None              # not a bridge-chat route
    assert "SECRET" not in out


def test_its_own_bot_says_just_the_text(pins):
    """The bot belongs to one terminal: any message to it reaches that terminal, so no
    "reply to answer" line and no terminal header (owner 21.12: "what is the point?")."""
    s = Sender()
    tg_tell.tell(A, "summary of the day", sender=s, lib_file=pins.lib)
    assert s.sent[0][1] == "summary of the day"


def test_the_bridge_bot_still_says_who_and_how_to_answer(pins):
    s = Sender()
    tg_tell.tell(B, "hello", sender=s, lib_file=pins.lib)
    assert s.sent[0][1].startswith(tg_notices.HEAD) and "Reply to this message" in s.sent[0][1]


def test_a_long_message_fits_telegram_even_when_it_falls_back(pins):
    s = Sender(dead={"777:PIN-SECRET"})
    code, _ = tg_tell.tell(A, "x" * 9000, sender=s, lib_file=pins.lib)
    assert code == 0 and all(len(t.encode("utf-16-le")) // 2 <= 4096 for _, t in s.sent)
    assert "".join(t for _, t in s.sent).count("x") == 9000


def test_other_terminals_keep_the_bridge_bot(pins):
    s = Sender()
    code, _ = tg_tell.tell(B, "hello", sender=s, lib_file=pins.lib)
    assert code == 0 and [t for t, _ in s.sent] == ["555:BRIDGE-SECRET"]
    assert tg_notices.author(CHAT, 101) == B


def test_when_its_bot_is_down_the_bridge_bot_carries_it_marked(pins):
    s = Sender(dead={"777:PIN-SECRET"})
    code, out = tg_tell.tell(A, "urgent", sender=s, lib_file=pins.lib)
    assert code == 0 and [t for t, _ in s.sent] == ["555:BRIDGE-SECRET"]
    assert "own bot did not answer" in s.sent[0][1]
    assert "Reply to this message" in s.sent[0][1]           # in the shared chat, it says who
    assert tg_notices.author(CHAT, 101) == A                 # answerable in the bridge chat


def test_one_chat_two_bots_two_routes(world):
    tg_notices.record(CHAT, [5], A, bot=tg_pins.bot_name(A))
    tg_notices.record(CHAT, [5], B)
    assert tg_notices.author(CHAT, 5, bot=tg_pins.bot_name(A)) == A
    assert tg_notices.author(CHAT, 5) == B


def test_a_broken_registry_means_no_own_bot(tmp_path, monkeypatch):
    reg = tmp_path / "r.json"
    for bad in ["{", json.dumps({A: {"env_file": "/x", "token_var": "bad var"}}), "[]"]:
        reg.write_text(bad)
        assert tg_pins.token(A, str(reg)) == ""
