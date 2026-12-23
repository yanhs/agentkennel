"""Where a terminal's notice goes when the owner has picked another one (tg_lead.py)."""
from __future__ import annotations

import json
import sys

import pytest

import tests.test_tg_notices as base
import tg_bridge as tb
import tg_follow
import tg_lead
import tg_notices
import tg_tell
from tests.test_tg_bridge import CHAT

A, B = base.A, base.B
store, world = base.store, base.world        # fixtures; B is the picked terminal
LEAD = "cccc3333"


@pytest.fixture
def tell(world, monkeypatch, tmp_path):
    world.add("Lead", uuid="cccc3333-0000-4000-8000-000000000003")
    for k, v in {"TG_BRIDGE_TOKEN": "123:X", "TG_BRIDGE_OWNER": str(CHAT), "TG_NOTICES_TO": LEAD,
                 "TG_NOTICES_FALLBACK_CMD": ""}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.setattr(tg_lead, "STATE_FILE", tb.STATE_FILE)
    monkeypatch.setattr(tg_lead, "ROUTED_FILE", str(tmp_path / "s" / "routed.json"))

    def run(aid, text="hello", ok=True, **kw):
        s, typed = base._Sender(), []

        def deliver(to, line):
            typed.append((to, line))
            return ok, "" if ok else "a menu is open"
        code, msg = tg_tell.tell(aid, text, sender=s, lib_file=world.lib, registry="/nonexistent",
                                 deliver=deliver, **kw)
        return code, msg, s.sent, typed
    return run


def test_a_terminal_that_is_not_picked_goes_to_the_lead_only(tell):
    code, _, sent, typed = tell(A, "Publish?\nToday", qid="qabc1")
    assert code == 0 and sent == []
    (to, line), = typed
    assert to == LEAD and "\n" not in line
    for part in (A, "qabc1", "Publish? Today", "not the owner's words"):
        assert part in line


def test_the_picked_terminal_and_the_lead_write_to_the_chat(tell):
    for aid in (B, LEAD):
        code, _, sent, typed = tell(aid)
        assert code == 0 and len(sent) == 1 and typed == []


def test_the_lead_cannot_take_it_and_there_is_no_fallback(tell):
    code, msg, sent, _ = tell(A, ok=False)
    assert code == 1 and sent == [] and "a menu is open" in msg


def test_the_lead_cannot_take_it_so_the_fallback_gets_the_text(tell, monkeypatch, tmp_path):
    out = tmp_path / "out"
    script = tmp_path / "say.py"
    script.write_text(f"import sys; open({str(out)!r}, 'w').write(sys.argv[-1])")
    monkeypatch.setenv("TG_NOTICES_FALLBACK_CMD", f"{sys.executable} {script} notify")
    code, _, sent, _ = tell(A, "Publish; $(id) now?", ok=False, qid="qabc1")
    said = out.read_text()
    assert code == 0 and sent == []
    assert A in said and "Publish; $(id) now?" in said and "qabc1" in said
    script.write_text("raise SystemExit(1)")
    assert tell(A, ok=False)[0] == 1


def test_off_or_pointing_nowhere_means_the_chat_as_before(tell, monkeypatch):
    for value in ("", "dddd4444"):
        monkeypatch.setenv("TG_NOTICES_TO", value)
        code, _, sent, typed = tell(A)
        assert code == 0 and len(sent) == 1 and typed == []


def test_every_part_of_a_notice_ends_with_its_terminal(tell):
    _, _, sent, _ = tell(B, "x" * (tg_tell.PART + 50))
    assert len(sent) == 2
    for _, text in sent:
        assert text.startswith(tg_notices.HEAD) and text.endswith(f"— Shop · {B}")
        assert "Reply to this message" not in text


def test_a_routed_line_is_told_from_the_owners_words(tell, monkeypatch, tmp_path):
    line = tell(A, "Publish?", qid="qabc1")[3][0][1]
    assert tg_lead._routed()[-1]["line"] == line and tg_lead._routed()[-1]["to"] == LEAD
    assert tg_lead.is_routed(line)
    assert not tg_lead.is_routed("Publish? yes") and not tg_lead.is_routed("")
    monkeypatch.setattr(tg_lead, "ROUTED_FILE", str(tmp_path / "gone.json"))
    assert tg_lead.is_routed(line)                       # the list lost: by its opening


def test_a_turn_a_routed_line_started_is_not_the_owners(tell, tmp_path):
    line = tell(A, "Publish?")[3][0][1]
    p = tmp_path / "t.jsonl"

    def last(text):
        p.write_text(json.dumps({"type": "user", "turnOrigin": "human",
                                 "message": {"content": text}}, separators=(",", ":")) + "\n")
        return tg_follow.owner_started(str(p))
    assert last(line) is False
    assert last("Publish it") is True
