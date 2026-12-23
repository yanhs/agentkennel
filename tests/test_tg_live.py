"""Telegram bridge, owner 03.12.2026 (board task tg-bridge-ux):
1. a question on the screen (a permission prompt) reached Telegram as a fragment, without buttons;
2. a reply stopped updating while the terminal went on working (a turn the agent started itself);
3. a second message while a reply streamed gave two Telegram windows showing the same thing."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("TG_BRIDGE_TOKEN", "test:token")
os.environ.setdefault("TG_BRIDGE_OWNER", "1")
os.environ["TG_CONVO_LOG"] = "/tmp/test_tg_convo.log"

import pytest  # noqa: E402

import status_server as ss  # noqa: E402
import tg_bridge as tb  # noqa: E402
import tg_follow  # noqa: E402
import tg_live  # noqa: E402

# Claude Code's own rm check, as it stood on a terminal's screen on 03.12.2026 (the owner got
# "... Do you want to proceed? / 2. No / Esc to cancel" and guessed /enter).
RM_PANE = """\
 Bash command

   rm -f $F/*.png
   Remove the old screenshots

 Dangerous rm operation on possibly-empty variable path: $F/*.png

 Do you want to proceed?
 ❯ 1. Yes
   2. No

 Esc to cancel · Tab to amend · ctrl+x ctrl+k twice to kill agents
"""


@pytest.fixture(autouse=True)
def _clean_registries():
    tg_live._live.clear()
    tg_live._typing.clear()
    tb._shown_menu.clear()
    tb._last_final.clear()
    tb._follow_mem.clear()
    yield
    tg_live._live.clear()


# --- 1. the question reaches Telegram, with buttons --------------------------

def test_the_highlighted_option_is_not_thrown_away_as_the_input_box():
    assert not ss.is_junk(" ❯ 1. Yes")
    assert ss.is_junk("❯ ")                       # the empty input box still is
    text = tb.clean_pane(RM_PANE)
    assert "1. Yes" in text and "2. No" in text


def test_the_rm_check_is_read_as_a_menu():
    m = tb.parse_menu(RM_PANE)
    assert m["question"] == "Do you want to proceed?"
    assert m["options"] == [(1, "Yes"), (2, "No")]


def _screen_with(monkeypatch, pane, aid="6", session="claude-terminal-6"):
    monkeypatch.setattr(tb, "session_for", lambda a: session if str(a) == aid else None)
    monkeypatch.setattr(tb, "has_session", lambda s: s == session)
    monkeypatch.setattr(tb, "visible", lambda s: pane)
    monkeypatch.setattr(tb, "transcript_path", lambda a: None)


def test_read_sends_the_question_as_buttons(monkeypatch):
    _screen_with(monkeypatch, RM_PANE)
    monkeypatch.setattr(tb, "resolve_current", lambda c: "6")

    async def fake_view(aid, **k):
        return ["the screen"]
    monkeypatch.setattr(tb, "read_view", fake_view)
    sent = []

    class Msg:
        async def reply_text(self, text, reply_markup=None):
            sent.append((text, reply_markup))

    class Upd:
        message = Msg()
        effective_chat = type("C", (), {"id": 5})()

    asyncio.run(tb.cmd_read(Upd(), None))
    assert sent[0] == ("the screen\n\n— #6", None)
    text, kb = sent[-1]
    assert "Do you want to proceed?" in text
    datas = [b.callback_data for row in kb.inline_keyboard for b in row]
    assert [d.rsplit(":", 1)[0] for d in datas] == ["msel:6:1", "msel:6:2"]
    assert "rm -f $F/*.png" in text                        # what the Yes allows


def test_the_reread_after_a_pick_sends_the_question_as_buttons(monkeypatch):
    _screen_with(monkeypatch, RM_PANE)
    monkeypatch.setattr(tb, "get_current", lambda c: "6")
    monkeypatch.setattr(tb, "target_label", lambda a: "«site»")

    async def fake_view(aid, **k):
        return ["the screen"]
    monkeypatch.setattr(tb, "read_view", fake_view)
    sent = []

    async def send(text, reply_markup=None):
        sent.append((text, reply_markup))

    asyncio.run(tb.auto_read(send, "6", 5))
    assert sent[0][1] is None and sent[-1][1] is not None
    assert "Do you want to proceed?" in sent[-1][0]


def test_no_buttons_when_the_screen_has_no_question(monkeypatch):
    _screen_with(monkeypatch, "just some text\n❯ \n")
    assert asyncio.run(tb.screen_menu("6")) is None


# --- 2. a turn the agent starts by itself is followed -------------------------

def test_following_starts_quietly_on_a_terminal():
    mem = tg_follow.Mem()
    assert tg_follow.step(mem, "6", False, [("a", "old")], "", 100.0) is None


def test_new_records_with_no_stream_running_are_a_new_turn():
    mem = tg_follow.Mem()
    tg_follow.step(mem, "6", False, [("a", "old")], "", 100.0)
    base = tg_follow.step(mem, "6", False, [("a", "old"), ("b", "the background job finished")], "", 200.0)
    assert base == {"a"}
    assert tg_follow.step(mem, "6", False, [("a", "old"), ("b", "x")], "", 205.0) is None


def test_nothing_is_followed_while_a_stream_runs():
    mem = tg_follow.Mem()
    tg_follow.step(mem, "6", False, [("a", "")], "", 100.0)
    assert tg_follow.step(mem, "6", True, [("a", ""), ("b", "reply")], "", 101.0) is None


def test_the_end_of_a_turn_a_stream_already_posted_is_not_posted_again():
    mem = tg_follow.Mem()
    tg_follow.step(mem, "6", False, [("a", "")], "", 100.0)
    tg_follow.step(mem, "6", True, [("a", "")], "", 101.0)
    # the transcript catches up after the stream finished from the screen
    recs = [("a", ""), ("b", ""), ("c", "**Done.** The site is up.")]
    assert tg_follow.step(mem, "6", False, recs, "Done. The site\nis up.", 106.0) is None


def test_a_later_turn_after_a_stream_is_followed():
    mem = tg_follow.Mem()
    tg_follow.step(mem, "6", False, [("a", "")], "", 100.0)
    tg_follow.step(mem, "6", True, [("a", "")], "", 101.0)
    base = tg_follow.step(mem, "6", False, [("a", ""), ("b", "Checked the prices: $12")],
                          "Checking the prices, I'll answer when it is done", 300.0)
    assert base == {"a"}


def test_picking_another_terminal_starts_quietly_there():
    mem = tg_follow.Mem()
    tg_follow.step(mem, "6", False, [("a", "")], "", 100.0)
    assert tg_follow.step(mem, "7", False, [("x", "its old reply")], "", 200.0) is None


def _follow_setup(monkeypatch, records, pane=""):
    _screen_with(monkeypatch, pane)
    monkeypatch.setattr(tb, "get_current", lambda c: "6")
    monkeypatch.setattr(tb, "target_label", lambda a: "«site»")
    monkeypatch.setattr(tb, "_records", lambda p: [{"uuid": u, "text": t, "tools": "", "stop": None}
                                                   for u, t in records])
    streams = []

    async def fake_stream(message, session, path, baseline, aid="", user_text="", head=""):
        streams.append((message.text, baseline, head))
    monkeypatch.setattr(tb, "stream_live", fake_stream)
    sent = []

    class Sent:
        def __init__(self, text):
            self.text, self.chat_id, self.message_id = text, 5, len(sent) + 1

    class Bot:
        async def send_message(self, chat_id, text, reply_markup=None):
            sent.append((text, reply_markup))
            return Sent(text)
    return Bot(), sent, streams


def test_the_follower_posts_a_turn_the_agent_started_by_itself(monkeypatch):
    records = [("a", "Running it in the background, I'll answer when it is done")]
    bot, sent, streams = _follow_setup(monkeypatch, records)

    async def go():
        await tb._follow_tick(bot, 5)                     # starts quietly
        records.append(("b", "The job finished: 3 errors"))
        await tb._follow_tick(bot, 5)
        await asyncio.sleep(0.05)
    asyncio.run(go())
    assert len(sent) == 1 and "continues" in sent[0][0] and "«site»" in sent[0][0]
    assert streams and streams[0][1] == {"a"} and "continues" in streams[0][2]


def test_the_follower_shows_a_question_once(monkeypatch):
    bot, sent, _ = _follow_setup(monkeypatch, [("a", "")], pane=RM_PANE)

    async def go():
        for _ in range(3):
            await tb._follow_tick(bot, 5)
    asyncio.run(go())
    menus = [s for s in sent if s[1] is not None]
    assert len(menus) == 1 and "Do you want to proceed?" in menus[0][0]


def test_a_question_already_shown_by_the_reply_is_not_sent_again(monkeypatch):
    bot, sent, _ = _follow_setup(monkeypatch, [("a", "")], pane=RM_PANE)
    tb._shown_menu["claude-terminal-6"] = tb.menu_sig(tb.parse_menu(RM_PANE))
    asyncio.run(tb._follow_tick(bot, 5))
    assert not [s for s in sent if s[1] is not None]


# --- 3. one live stream per terminal -------------------------------------------

def test_a_second_message_continues_the_first_reply_in_one_window(monkeypatch, tmp_path):
    session = "claude-terminal-6"
    monkeypatch.setattr(tb, "STATE_FILE", str(tmp_path / "state.json"))
    monkeypatch.setattr(tb, "migrated_topic", lambda slot: None)
    monkeypatch.setattr(tb, "get_current", lambda c: "6")
    monkeypatch.setattr(tb, "SESSIONS", {**tb.SESSIONS, "6": session})
    monkeypatch.setattr(tb, "has_session", lambda s: True)
    monkeypatch.setattr(tb, "visible", lambda s: "")
    monkeypatch.setattr(tb, "parse_menu", lambda v: None)
    monkeypatch.setattr(tb, "transcript_path", lambda a: "/tmp/x.jsonl")
    monkeypatch.setattr(tb, "legacy_pane_command", lambda s: "claude")
    monkeypatch.setattr(tb, "send_text", lambda s, t: None)
    bases = iter([{"first"}, {"first", "second"}])
    monkeypatch.setattr(tb, "baseline_uuids", lambda p: next(bases))
    streams = []

    async def fake_stream(message, s, path, baseline, aid="", user_text="", head=""):
        streams.append({"msg": message, "baseline": baseline, "user_text": user_text})
        tg_live.note_shown(s, f"working on: {user_text}")
        await asyncio.Event().wait()                  # runs until it is replaced
    monkeypatch.setattr(tb, "stream_live", fake_stream)

    class Placeholder:
        def __init__(self):
            self.edits = []

        async def edit_text(self, text, **k):
            self.edits.append(text)

    placeholders = []

    def message(text):
        class Message:
            caption = None
            reply_to_message = None

            async def reply_text(self, *a, **k):
                p = Placeholder()
                placeholders.append(p)
                return p
        m = Message()
        m.text = text
        return m

    def upd(text):
        class Upd:
            effective_chat = type("C", (), {"id": 999})()
            effective_user = type("U", (), {"id": 1})()
        u = Upd()
        u.message = message(text)
        return u

    async def go():
        first = asyncio.create_task(tb.on_text(upd("check the site"), None))
        await asyncio.sleep(0.2)
        second = asyncio.create_task(tb.on_text(upd("and the prices too"), None))
        await asyncio.sleep(0.3)
        assert first.done() and not first.cancelled()        # the first handler ends cleanly
        live = [e for e in tg_live._live.values() if not e.task.done()]
        assert len(live) == 1                                 # one live window per terminal
        second.cancel()
    asyncio.run(go())
    assert len(streams) == 2
    assert streams[1]["msg"] is placeholders[1]
    assert streams[1]["baseline"] == {"first"}               # the whole turn, from the first message
    assert streams[1]["user_text"] == "check the site"
    assert placeholders[0].edits[-1].endswith("⤵️ continued below\n\n— #6")
    assert "working on: check the site" in placeholders[0].edits[-1]


def test_registry_forgets_a_finished_stream():
    async def go():
        async def quick():
            return None
        await tg_live.run("s", object(), set(), "u", quick())
        return tg_live.running("s")
    assert asyncio.run(go()) is None


def test_picking_the_same_terminal_moves_the_live_window_below(monkeypatch):
    """18.12.2026 the owner: /use on the terminal that was working sent a still screen, and
    the reply went on updating in the message above it. Now the live window moves below:
    the old one says "continued below", the newest message is the one that keeps updating,
    and the turn is the same (its baseline, question and heading)."""
    session = "claude-terminal-6"
    monkeypatch.setattr(tb, "get_current", lambda c: "6")
    monkeypatch.setattr(tb, "target_label", lambda a: "«site»")
    monkeypatch.setattr(tb, "session_for", lambda a: session)
    monkeypatch.setattr(tb, "transcript_path", lambda a: "/tmp/x.jsonl")
    monkeypatch.setattr(tb, "visible", lambda s: "")
    views = []

    async def fake_view(aid, **k):
        views.append(aid)
        return ["the still screen"]
    monkeypatch.setattr(tb, "read_view", fake_view)
    streams = []

    async def fake_stream(message, s, path, baseline, aid="", user_text="", head=""):
        streams.append({"msg": message, "baseline": baseline, "user_text": user_text, "head": head})
        tg_live.note_shown(s, f"{head} working")
        await asyncio.Event().wait()
    monkeypatch.setattr(tb, "stream_live", fake_stream)

    class Msg:
        def __init__(self, text):
            self.edits = [text]

        async def edit_text(self, text, **k):
            self.edits.append(text)

    sent = []

    async def send(text, reply_markup=None):
        m = Msg(text)
        sent.append(m)
        return m

    async def go():
        old = Msg("🔔 site continues:")
        first = asyncio.ensure_future(tb.tg_live.run(
            session, old, {"a"}, "", fake_stream(old, session, "/tmp/x.jsonl", {"a"}, head="🔔 site continues:"),
            head="🔔 site continues:"))
        await asyncio.sleep(0.1)
        await tb.auto_read(send, "6", 5)
        await asyncio.sleep(0.1)
        live = [e for e in tg_live._live.values() if not e.task.done()]
        assert len(live) == 1 and live[0].message is sent[-1]     # the newest message is live
        assert old.edits[-1].endswith("⤵️ continued below\n\n— #6")
        assert first.done()
        live[0].task.cancel()
    asyncio.run(go())
    assert streams[-1]["msg"] is sent[-1]
    assert streams[-1]["baseline"] == {"a"} and streams[-1]["head"] == "🔔 site continues:"
    assert "🔔 site continues: working" in sent[-1].edits[0]      # opens with what the old one showed


def test_picking_an_idle_terminal_still_sends_its_screen(monkeypatch):
    monkeypatch.setattr(tb, "get_current", lambda c: "6")
    monkeypatch.setattr(tb, "target_label", lambda a: "«site»")
    monkeypatch.setattr(tb, "session_for", lambda a: "claude-terminal-6")
    monkeypatch.setattr(tb, "visible", lambda s: "")

    async def fake_view(aid, **k):
        return ["the last reply"]
    monkeypatch.setattr(tb, "read_view", fake_view)
    sent = []

    async def send(text, reply_markup=None):
        sent.append(text)
    asyncio.run(tb.auto_read(send, "6", 5))
    assert sent and "the last reply" in sent[0]


# ── only the owner's turns are retold (owner 21.12: ~285 of ~345 messages a week were retold
#    turns of peers, timers and jobs) ─────────────────────────────────────────────────────
def _opener(origin, sidechain=False):
    return json.dumps({"type": "user", "isSidechain": sidechain, "turnOrigin": origin,
                       "message": {"role": "user", "content": "x"}}, separators=(",", ":"))


def _transcript(tmp_path, origins):
    p = tmp_path / "t.jsonl"
    p.write_text("\n".join(_opener(o) for o in origins) + "\n")
    return str(p)


def test_who_started_the_turn(tmp_path):
    f = lambda *o: tg_follow.owner_started(_transcript(tmp_path, list(o)))   # noqa: E731
    assert f("peer", "human") is True
    assert f("human", "peer") is False
    assert f("human", "scheduled") is False and f("human", "system") is False
    assert f("human", "task_notification", "task_notification") is True     # his job's answer
    assert f("peer", "task_notification") is False                          # a peer's job
    assert tg_follow.owner_started(str(tmp_path / "none.jsonl")) is None    # unknown


def test_a_sidechain_opener_is_not_the_terminals(tmp_path):
    p = tmp_path / "t.jsonl"
    p.write_text(_opener("human") + "\n" + _opener("peer", sidechain=True) + "\n")
    assert tg_follow.owner_started(str(p)) is True


def _follow_with_origin(monkeypatch, tmp_path, origin):
    records = [("a", "earlier")]
    bot, sent, streams = _follow_setup(monkeypatch, records)
    path = _transcript(tmp_path, ["human", origin])
    monkeypatch.setattr(tb, "transcript_path", lambda a: path)

    async def go():
        await tb._follow_tick(bot, 5)                     # starts quietly
        records.append(("b", "a new turn"))
        await tb._follow_tick(bot, 5)
        await asyncio.sleep(0.05)
    asyncio.run(go())
    return sent


def test_a_turn_a_peer_started_is_not_retold(monkeypatch, tmp_path):
    assert _follow_with_origin(monkeypatch, tmp_path, "peer") == []
    assert tb.get_current(5) == "6"                         # the pick stays


def test_a_timers_turn_is_not_retold(monkeypatch, tmp_path):
    assert _follow_with_origin(monkeypatch, tmp_path, "scheduled") == []


def test_the_owners_turn_is_retold(monkeypatch, tmp_path):
    sent = _follow_with_origin(monkeypatch, tmp_path, "human")
    assert len(sent) == 1 and "continues" in sent[0][0]
