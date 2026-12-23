"""A permission question in Telegram: what is allowed is shown, and a tap answers only the
question it stands under. Found 23.12.2026 on a real terminal with AGENTKENNEL_PERMISSIONS=ask:
the message said "Do you want to proceed?" and not one word about the command."""
import asyncio
import json
import os
import sys
from types import SimpleNamespace as N

import pytest

os.environ.setdefault("TG_BRIDGE_TOKEN", "1:x")
os.environ.setdefault("TG_BRIDGE_OWNER", "1")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import status_server as ss  # noqa: E402
import tg_bridge as tb  # noqa: E402

AID, SESSION = "aaaa1111", "cs-aaaa1111"
FULL = "T=/app/tracker.py\nrm -rf /work/old\n" + "\n".join(f"python3 $T add-item t step{i}" for i in range(20))

# the real screen: 24 lines, the top of the dialog (and of the command) is above it
CUT = """\
   │ python3 $T add-item t step17
   │ python3 $T add-item t step18
   │ python3 $T add-item t
   │ step19
   Set up the board

 This command requires approval

 Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and switch to auto mode · auto mode handles these prompts for you
   3. No

 Esc to cancel · Tab to amend
"""
WHOLE = """\
● Some earlier answer of the agent.

────────────────────────────────────────────────────────────────
 Bash command
 Tip: auto mode handles these prompts for you — choose "switch to auto mode"
 below

   │ rm /work/a.txt
   Delete the file

 This command requires approval

 Do you want to proceed?
 ❯ 1. Yes
   2. Yes, and switch to auto mode · auto mode handles these prompts for you
   3. No

 Esc to cancel · Tab to amend
"""


def transcript(tmp_path, *commands, answered=()):
    p = tmp_path / "t.jsonl"
    rows = []
    for i, c in enumerate(commands):
        rows.append({"type": "assistant", "uuid": f"u{i}", "message": {"content": [
            {"type": "tool_use", "id": f"id{i}", "name": "Bash", "input": {"command": c}}]}})
        if i in answered:
            rows.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"id{i}", "content": "ok"}]}})
    p.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return str(p)


@pytest.fixture
def term(monkeypatch):
    """term(pane, path): that terminal's screen and conversation; .keys = what was pressed."""
    keys = []

    def show(pane, path=None):
        for name, fake in (("session_for", lambda a: SESSION), ("has_session", lambda s: True),
                           ("visible", lambda s: pane), ("transcript_path", lambda a: path),
                           ("send_key", lambda s, k: keys.append(k)), ("OWNER_ID", 1),
                           ("target_label", lambda a: "«site»")):
            monkeypatch.setattr(tb, name, fake)
        tb._shown_menu.clear()
    show.keys = keys
    return show


def ask():
    text, kb = asyncio.run(tb.screen_menu(AID))
    return text, [b.callback_data for row in kb.inline_keyboard for b in row]


def tap(data, monkeypatch):
    said, sent = [], []

    async def nothing(*a, **k):
        return None

    async def answer(text="", **k):
        said.append(text)

    async def send(chat, text, **k):
        sent.append(text)
        return N(chat_id=1, message_id=9)
    monkeypatch.setattr(tb.tg_live, "run", lambda *a, **k: nothing())
    monkeypatch.setattr(tb, "stream_live", lambda *a, **k: None)
    monkeypatch.setattr(tb.asyncio, "sleep", nothing)
    q = N(data=data, message=N(chat_id=1), answer=answer, edit_message_text=nothing)
    asyncio.run(tb.on_menu_select_cb(N(callback_query=q, effective_user=N(id=1)), N(bot=N(send_message=send))))
    return said, sent


def test_the_whole_command_is_shown_though_the_screen_has_only_its_end(term, tmp_path):
    term(CUT, transcript(tmp_path, "ls", FULL, answered=(0,)))
    text, _ = ask()
    assert FULL in text and "3. No" in text


def test_a_part_of_a_command_is_said_to_be_a_part(term):
    """A subagent's command is not in this conversation: only the screen has it."""
    term(CUT)
    text, _ = ask()
    assert "step19" in text and "beginning is not on the screen" in text


def test_the_screen_alone_gives_the_command_and_nothing_of_the_answer_above(term):
    term(WHOLE)
    text, _ = ask()
    assert "rm /work/a.txt" in text
    assert "earlier answer" not in text and "Tip:" not in text and "not on the screen" not in text


def test_a_very_long_command_leaves_room_for_the_answers(term, tmp_path):
    long = "echo " + "x" * 9000 + "\n" + FULL
    term(CUT, transcript(tmp_path, long))
    text, _ = ask()
    assert "more characters" in text and "3. No" in text and len(text) < 4096


def test_two_commands_in_a_row_are_two_questions(term):
    """The same words, "Do you want to proceed?": the second must not pass for the first."""
    other = WHOLE.replace("a.txt", "b.txt")
    assert tb.menu_sig(tb.parse_menu(WHOLE)) != tb.menu_sig(tb.parse_menu(other))


def test_a_tap_answers_its_own_question(term, monkeypatch):
    term(WHOLE)
    _, datas = ask()
    assert all(len(d.encode()) <= 64 for d in datas)       # Telegram's limit
    tap(datas[2], monkeypatch)
    assert term.keys == ["Down", "Down", "Enter"]


def test_an_old_yes_does_not_allow_another_command(term, monkeypatch):
    term(WHOLE)
    _, datas = ask()
    term(WHOLE.replace("rm /work/a.txt", "rm -rf /work"))
    said, sent = tap(datas[0], monkeypatch)
    assert term.keys == []
    assert "another question" in said[0].lower() and "rm -rf /work" in sent[0]
    said, _ = tap(f"msel:{AID}:1", monkeypatch)            # a button from before this version
    assert term.keys == []


def test_the_bar_of_the_asking_mode_is_not_part_of_the_answer():
    bar = "  ⏸ manual mode on · ← for agents"
    assert ss.is_junk(bar)
    assert not ss.is_junk("  Turn manual mode on in the settings.")
