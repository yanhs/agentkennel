"""Asking the owner from a terminal: `tracker.py ask / asks / ask-close`, and `--tg`.

The question carries the terminal its answer will be typed into, so who asks is checked:
inside a terminal of the dashboard it is that terminal; outside one, --from names it; with
neither the question is refused (an answer with nowhere to go would be lost). With --tg the
owner gets it in Telegram too, and his reply there marks it answered on the board."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import os

import pytest

os.environ.setdefault("TG_BRIDGE_TOKEN", "test:token")
os.environ.setdefault("TG_BRIDGE_OWNER", "1")
os.environ["TG_CONVO_LOG"] = "/tmp/test_tg_convo.log"

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "tasks-dashboard"
for p in (str(TASKS), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

import asks            # noqa: E402
import library         # noqa: E402
import tg_notices      # noqa: E402
import tg_tell         # noqa: E402
import tracker         # noqa: E402
import tg_bridge as tb    # noqa: E402
from tests.test_tg_bridge import CHAT, World, _deliver   # noqa: E402

A, B = "aaaa1111", "bbbb2222"
UA, UB = "aaaa1111-0000-4000-8000-000000000001", "bbbb2222-0000-4000-8000-000000000002"


@pytest.fixture
def env(tmp_path, monkeypatch):
    state = tmp_path / "board" / "state.json"
    state.parent.mkdir()
    monkeypatch.setattr(tracker, "STATE", state)
    monkeypatch.setattr(asks, "STATE", state)
    store = str(tmp_path / "notices" / "tg_notices.json")
    monkeypatch.setattr(tg_notices, "STORE", store)
    w = World(tmp_path, monkeypatch)
    w.add("CEO", uuid=UA)
    w.add("Shop", uuid=UB)
    w.loaded += [A, B]
    monkeypatch.setattr(library, "LIB_FILE", w.lib)
    for k in ("AGENTKENNEL_SESSION", "AGENTDECK_SESSION", "CLAUDE_CODE_SESSION_ID"):
        monkeypatch.delenv(k, raising=False)
    return state, w


def run(argv, capsys):
    try:
        tracker.main(argv)
        code = 0
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    out = capsys.readouterr()
    return code, out.out, out.err


def records(state):
    return json.loads((state.parent / "asks.json").read_text())["asks"]


def test_ask_inside_a_terminal_names_that_terminal(env, capsys, monkeypatch):
    state, _ = env
    monkeypatch.setenv("AGENTKENNEL_SESSION", A)
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", UA)
    code, out, _ = run(["ask", "Ship the new prices?", "--options", "yes|no|later",
                        "--task", "mb-pricing"], capsys)
    assert code == 0
    (q,) = records(state)
    assert out.split()[0] == q["id"]
    assert q["aid"] == A and "CEO" in q["label"] and A in q["label"]
    assert q["kind"] == "decision" and q["options"] == ["yes", "no", "later"]
    assert q["task"] == "mb-pricing" and q["status"] == "open"


def test_ask_from_outside_a_terminal_takes_from(env, capsys):
    state, _ = env
    code, out, _ = run(["ask", "Bring the parcel from the post office", "--kind", "errand",
                        "--from", B], capsys)
    assert code == 0
    (q,) = records(state)
    assert q["aid"] == B and q["kind"] == "errand"


def test_ask_without_a_terminal_is_refused(env, capsys):
    state, _ = env
    code, _, err = run(["ask", "Anyone?"], capsys)
    assert code != 0 and "--from" in err
    assert not (state.parent / "asks.json").exists()


@pytest.mark.parametrize("bad", ["cccc3333", "AAAA1111", "../x"])
def test_ask_from_a_terminal_that_is_not_there_is_refused(env, capsys, bad):
    state, _ = env
    code, _, err = run(["ask", "Anyone?", "--from", bad], capsys)
    assert code != 0 and err
    assert not (state.parent / "asks.json").exists()


def test_asks_lists_open_and_answered_and_ask_close_withdraws(env, capsys):
    state, _ = env
    run(["ask", "First?", "--from", A], capsys)
    run(["ask", "Second?", "--from", B], capsys)
    q1, q2 = (q["id"] for q in records(state))
    code, out, _ = run(["ask-close", q1, "--note", "found it myself"], capsys)
    assert code == 0
    code, out, _ = run(["asks"], capsys)
    assert q2 in out and q1 not in out
    rec = next(q for q in records(state) if q["id"] == q1)
    assert rec["status"] == "closed" and rec["note"] == "found it myself"
    code, _, err = run(["ask-close", "q0000"], capsys)
    assert code != 0 and "q0000" in err


# --- Telegram -------------------------------------------------------------------

class _Sender:
    def __init__(self):
        self.sent, self.next = [], 800

    def __call__(self, token, chat, text, api_base=""):
        self.sent.append((chat, text))
        self.next += 1
        return self.next


@pytest.fixture
def tg(env, monkeypatch):
    monkeypatch.setenv("TG_BRIDGE_TOKEN", "123:SECRET")
    monkeypatch.setenv("TG_BRIDGE_OWNER", str(CHAT))
    s = _Sender()
    monkeypatch.setattr(tg_tell, "send", s)
    return s


def test_ask_tg_sends_it_and_records_the_question(env, tg, capsys):
    state, _ = env
    code, out, _ = run(["ask", "Ship the new prices?", "--from", A, "--tg"], capsys)
    assert code == 0
    (q,) = records(state)
    ((chat, text),) = tg.sent
    assert chat == str(CHAT) and "Ship the new prices?" in text and q["id"] in text
    assert tg_notices.author(CHAT, 801) == A
    assert tg_notices.question(CHAT, 801) == q["id"]
    assert tg_notices.question(CHAT, 802) is None


def test_a_failed_telegram_send_still_keeps_the_question(env, monkeypatch, capsys):
    state, _ = env
    monkeypatch.setenv("TG_BRIDGE_TOKEN", "123:SECRET")
    monkeypatch.setenv("TG_BRIDGE_OWNER", str(CHAT))
    monkeypatch.setattr(tg_tell, "send", lambda *a, **k: None)
    code, _, err = run(["ask", "Ship?", "--from", A, "--tg"], capsys)
    assert code != 0 and "Telegram" in err
    assert records(state)[0]["status"] == "open"                    # on the board anyway


class _Quoted:
    def __init__(self, message_id):
        self.message_id, self.text, self.caption = message_id, "notice", None
        self.forward_origin = None


def _reply(world, monkeypatch, mid, text):
    orig = tb.on_text

    async def on_text(upd, ctx):
        upd.message.reply_to_message = _Quoted(mid)
        await orig(upd, ctx)
    monkeypatch.setattr(tb, "on_text", on_text)
    return _deliver(world, monkeypatch, text)


def test_a_telegram_reply_marks_the_question_answered(env, tg, capsys, monkeypatch):
    state, w = env
    tb.set_current(CHAT, B)
    run(["ask", "Ship the new prices?", "--from", A, "--tg"], capsys)
    (q,) = records(state)
    _reply(w, monkeypatch, 801, "ναι, ship it")
    typed = [(a[1], a[2]) for a in w.log if a[0] == "send"]
    assert [s for s, _ in typed] == [f"cs-{A}"]
    rec = asks.get(state, q["id"])
    assert rec["status"] == "answered" and rec["via"] == "telegram"
    assert rec["answer"] == "ναι, ship it"


def test_a_telegram_reply_to_an_answered_question_keeps_the_first_answer(env, tg, capsys,
                                                                         monkeypatch):
    state, w = env
    run(["ask", "Ship?", "--from", A, "--tg"], capsys)
    (q,) = records(state)
    assert asks.mark_telegram(state, q["id"], "yes")
    _reply(w, monkeypatch, 801, "no")
    rec = asks.get(state, q["id"])
    assert rec["answer"] == "yes" and rec["via"] == "telegram"


def test_a_plain_notice_reply_touches_no_question(env, tg, capsys, monkeypatch):
    state, w = env
    run(["ask", "Ship?", "--from", A], capsys)                      # no --tg
    tg_notices.record(CHAT, [900], A)                               # a tg_tell notice
    _reply(w, monkeypatch, 900, "ok")
    assert records(state)[0]["status"] == "open"
