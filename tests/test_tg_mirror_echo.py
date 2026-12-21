"""The final of a reply in Telegram is the terminal's screen for this turn, without the
owner's question echoed back. Only the question's own lines are dropped: an answer line
that happens to appear inside the question stays (found 21.12.2026 on a test terminal:
asked to "write the line «Step 1.»", the agent's "Step 1." vanished from the final)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("TG_BRIDGE_TOKEN", "test:token")
os.environ.setdefault("TG_BRIDGE_OWNER", "1")
os.environ["TG_CONVO_LOG"] = "/tmp/test_tg_convo.log"

import tg_bridge as tb  # noqa: E402

BAR = "─" * 120
QUESTION = ("Bridge test. Do exactly this: write the line «Step 1.», then run `sleep 12` with "
            "Bash, then write the line «Step 2.», then write «Step 3. Done.»")


def screen(answer_lines, question=QUESTION, width=100):
    wrapped = [question[i:i + width] for i in range(0, len(question), width)]
    head = ["❯ " + wrapped[0]] + ["  " + w for w in wrapped[1:]]
    return "\n".join(["older turn", "● older answer", ""] + head + [""] + answer_lines + [
        "", "✻ Cooked for 28s", "", BAR, "❯ ", BAR,
        "  ⏵⏵ bypass permissions on (shift+tab to cycle)"])


ANSWER = ["● Step 1.", "", "  Ran 1 shell command", "", "● Step 2.", "", "● Step 3. Done."]


def test_answer_lines_found_in_the_question_stay():
    out = tb._screen_mirror(screen(ANSWER), QUESTION)
    for line in ("Step 1.", "Step 2.", "Step 3. Done."):
        assert line in out.splitlines(), out


def test_the_question_itself_is_not_echoed():
    out = tb._screen_mirror(screen(ANSWER), QUESTION)
    assert "Bridge test" not in out and "then run" not in out, out
    assert "older answer" not in out                       # only this turn


def test_the_question_is_not_echoed_when_the_screen_drops_its_backticks():
    shown = QUESTION.replace("`", "")                      # Claude Code renders `code` plain
    out = tb._screen_mirror(screen(ANSWER, question=shown), QUESTION)
    assert "Bridge test" not in out and "then run" not in out, out
    assert "Step 1." in out.splitlines()


def test_a_short_yes_to_a_question_that_says_yes_stays():
    q = "Should I deploy? Answer Yes or No."
    out = tb._screen_mirror(screen(["● Yes."], question=q), q)
    assert out.splitlines()[0] == "Yes.", out
