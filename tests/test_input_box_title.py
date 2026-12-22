"""The input box's borders never go to Telegram. Claude Code 2.1.356 writes the conversation's
title into the top one (owner 22.12.2026: "this gets into Telegram, and it is not needed").
The live window, the final (_screen_mirror), /use and /read (clean_pane) share the clean-up."""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("TG_BRIDGE_TOKEN", "test:token")
os.environ.setdefault("TG_BRIDGE_OWNER", "1")
os.environ["TG_CONVO_LOG"] = "/tmp/test_tg_convo.log"
import tg_bridge as tb  # noqa: E402

# the owner's line, Cyrillic, escaped: tracked files are English-only
CYRILLIC = ("\u0410\u043d\u0430\u043b\u043e\u0433 AccuWeather "
            "\u0431\u0435\u0437 \u0440\u0435\u043a\u043b\u0430\u043c\u044b")
PLAIN = "─" * 106
OWNERS = "─" * 73 + " " + CYRILLIC + " ─"
TOPS = [OWNERS, "─" * 80 + " Weather app without ads ─", "─── " + "a long title " * 7 + "end ─", PLAIN]
ANSWER = """● Here is the plan.

  ──────── Part two ────────
  ┌──────┬──────┐
  │ a    │ b    │
  ├──────┼──────┤
  │ 1 ── │ 2    │
  └──────┴──────┘
  The line ─── stays ─"""


def pane(top):
    return f"❯ make it\n\n{ANSWER}\n\n✻ Crunched for 5s\n\n{top}\n❯\xa0\n{PLAIN}\n  ⏵⏵ bypass permissions on\n"


@pytest.mark.parametrize("top", TOPS)
@pytest.mark.parametrize("look", [lambda p: tb._screen_mirror(p, "make it"), lambda p: tb._screen_mirror(p, ""),
                                  tb.clean_pane])
def test_no_input_box_border_and_the_answer_whole(top, look):
    out = look(pane(top))
    assert "AccuWeather" not in out and "Weather app" not in out and "long title" not in out
    assert PLAIN not in out
    for kept in ("Here is the plan.", "──────── Part two ────────", "│ 1 ── │ 2    │", "The line ─── stays ─"):
        assert kept in out


def test_the_owner_quoting_the_border_is_not_a_border():
    assert "AccuWeather" in tb._screen_mirror(pane(PLAIN).replace("Here is the plan.", OWNERS), "")
