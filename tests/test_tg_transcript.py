"""18.12.2026 the owner: in Telegram much less arrived than in the terminal. The agent looked at
screenshots; their images filled the transcript, the bridge read only its last 1 MB, and the
turn's final reply kept just the last text."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("TG_BRIDGE_TOKEN", "test:token")
os.environ.setdefault("TG_BRIDGE_OWNER", "1")
os.environ["TG_CONVO_LOG"] = "/tmp/test_tg_convo.log"

import tg_bridge as tb  # noqa: E402
import tg_transcript  # noqa: E402


def say(uuid, text, stop="tool_use"):
    return json.dumps({"type": "assistant", "uuid": uuid, "message": {
        "model": "claude-opus-5-5", "stop_reason": stop,
        "content": [{"type": "text", "text": text}]}}) + "\n"


def asked(uuid):
    return json.dumps({"type": "user", "uuid": uuid, "message": {"content": "check the button"}}) + "\n"


def screenshot(uuid, mb=1.5):
    data = "A" * int(mb * 1_000_000)
    return json.dumps({"type": "user", "uuid": uuid, "message": {"content": [
        {"type": "tool_result", "content": [{"type": "image", "source": {"data": data}}]}]}}) + "\n"


def test_a_turn_full_of_screenshots_keeps_all_its_texts(tmp_path):
    p = tmp_path / "t.jsonl"
    p.write_text(asked("u0") + say("a1", "Got it: the button must open the form."))
    base = tb.baseline_uuids(str(p)) - {"a1"}          # the turn starts before a1
    with open(p, "a") as f:
        for i in range(4):
            f.write(screenshot(f"s{i}"))
        f.write(say("a2", "Comparing the new button with the original one."))
        f.write(screenshot("s9"))
        f.write(say("a3", "All on dev; live on your word.", stop="end_turn"))
    live, final, done = tb.turn_state(str(p), base)
    assert done
    for text in ("Got it: the button must open the form.",
                 "Comparing the new button with the original one.",
                 "All on dev; live on your word."):
        assert text in final


def test_the_reader_picks_up_what_is_written_later(tmp_path):
    p = tmp_path / "t.jsonl"
    r = tg_transcript.Reader(tb._parse_record)
    p.write_text(say("a1", "one"))
    assert [x["text"] for x in r.records(str(p))] == ["one"]
    line = say("a2", "two")
    with open(p, "a") as f:
        f.write(line[:20])                            # half a line: not a record yet
    assert [x["text"] for x in r.records(str(p))] == ["one"]
    with open(p, "a") as f:
        f.write(line[20:])
    assert [x["text"] for x in r.records(str(p))] == ["one", "two"]


def test_a_replaced_transcript_is_read_again(tmp_path):
    p = tmp_path / "t.jsonl"
    r = tg_transcript.Reader(tb._parse_record)
    p.write_text(say("a1", "a long first answer"))
    assert r.records(str(p))[0]["text"] == "a long first answer"
    p.write_text(say("b1", "new"))                     # shorter: a new file
    assert [x["text"] for x in r.records(str(p))] == ["new"]


def test_a_tail_read_starts_at_a_whole_line(tmp_path):
    p = tmp_path / "t.jsonl"
    p.write_text(say("a1", "x" * 500) + say("a2", "kept"))
    r = tg_transcript.Reader(tb._parse_record, first_tail=len(say("a2", "kept")) + 10)
    assert [x["uuid"] for x in r.records(str(p))] == ["a2"]


def test_a_missing_transcript_has_no_records(tmp_path):
    assert tb._records(str(tmp_path / "none.jsonl")) == []
    assert tb._records(None) == []


def _rec(uuid, stop, *blocks):
    return json.dumps({"type": "assistant", "uuid": uuid,
                       "message": {"stop_reason": stop, "content": list(blocks)}}) + "\n"


def test_the_notes_shown_on_screen_come_in_the_same_message(tmp_path):
    """Claude Code shows a short note between tool calls ("... · summary"); the transcript
    keeps it as the text of a thinking block. Owner 22.12.2026: "this line did not reach
    Telegram". It stands in the turn's one message, in order, above the answer."""
    p = tmp_path / "t.jsonl"
    tool = {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}
    p.write_text(_rec("n0", "tool_use", {"type": "thinking", "thinking": "", "signature": "x"})
                 + _rec("n1", "tool_use", {"type": "thinking", "thinking": "Putting it back.\n\n"})
                 + _rec("n2", "tool_use", tool)
                 + _rec("n3", "end_turn", {"type": "text", "text": "Done: it is back."}))
    live, final, done = tb.turn_state(str(p), set())
    assert done and final == "Putting it back.\n\nDone: it is back."
    assert live.index("Putting it back.") < live.index("🔧") < live.index("Done: it is back.")
    assert tb.last_reply(str(p)) == "Done: it is back."          # /read of an unloaded one: the answer
    assert tb._parse_record(_rec("n1", "tool_use", {"type": "thinking", "thinking": "Note"})
                            .encode())["text"] == ""              # not the answer: own bot, follow
