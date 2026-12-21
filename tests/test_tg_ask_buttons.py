"""Buttons under a board question in Telegram (owner 21.12.2026). A tap answers it: on the
board, and the same line the board types goes into the asking terminal. A second tap, or a
tap after the board was answered, gives no second answer."""
import asyncio

import pytest

from tests.test_board_asks_cli import A, CHAT, env, records, run  # noqa: F401  (fixture)
import asks              # noqa: E402  (on the path through the line above)
import tg_ask_buttons as ab  # noqa: E402
import tg_tell           # noqa: E402

OWNER = 4242


class Query:
    def __init__(self, data, user=OWNER, text="❓ Decision q: Ship?"):
        self.data = data
        self.from_user = type("U", (), {"id": user})()
        self.message = type("M", (), {"text": text})()
        self.answers, self.edits, self.markup_dropped = [], [], False

    async def answer(self, text=None, **k):
        self.answers.append(text)

    async def edit_message_text(self, text, reply_markup=None, **k):
        self.edits.append(text)
        self.markup_dropped = reply_markup is None

    async def edit_message_reply_markup(self, reply_markup=None, **k):
        self.markup_dropped = reply_markup is None


@pytest.fixture
def question(env):
    state, _ = env
    q = asks.create(state, "Ship the new prices?", aid=A, label="«CEO» · " + A,
                    options=["Yes", "No, wait"])
    typed = []

    async def deliver(aid, line):
        typed.append((aid, line))
        return True, ""
    return state, q, typed, deliver


def tap(q, data, deliver, state, user=OWNER):
    query = Query(data, user)
    got = asyncio.run(ab.on_tap(query, OWNER, deliver=deliver, state=state))
    return got, query


def test_a_tap_answers_on_the_board_and_in_the_terminal(question):
    state, q, typed, deliver = question
    got, query = tap(q, f"ask:{q['id']}:1", deliver, state)
    assert got == "answered"
    (r,) = records(state)
    assert r["status"] == "answered" and r["answer"] == "No, wait" and r["via"] == "telegram"
    assert typed == [(A, asks.typed_line(r, "No, wait"))]
    assert typed[0][1].startswith(f"Owner's answer to question {q['id']}")
    assert query.markup_dropped and query.edits[-1].endswith("✅ No, wait")


def test_a_second_tap_gives_no_second_answer(question):
    state, q, typed, deliver = question
    tap(q, f"ask:{q['id']}:0", deliver, state)
    got, query = tap(q, f"ask:{q['id']}:1", deliver, state)
    assert got == "taken" and len(typed) == 1
    assert records(state)[0]["answer"] == "Yes"
    assert query.markup_dropped


def test_a_tap_after_the_board_answered_gives_no_second_answer(question):
    state, q, typed, deliver = question
    code, _ = asks.claim(state, q["id"], "from the board", "board")
    asks.finish(state, q["id"], True)
    got, _ = tap(q, f"ask:{q['id']}:0", deliver, state)
    assert got == "taken" and typed == [] and records(state)[0]["answer"] == "from the board"


def test_someone_elses_tap_does_nothing(question):
    state, q, typed, deliver = question
    got, _ = tap(q, f"ask:{q['id']}:0", deliver, state, user=999)
    assert got == "not-owner" and typed == [] and records(state)[0]["status"] == "open"


def test_a_tap_that_is_not_delivered_says_so_and_can_be_retried(question):
    state, q, typed, _ = question

    async def down(aid, line):
        return False, "the terminal runs a shell, not Claude"
    got, query = tap(q, f"ask:{q['id']}:0", down, state)
    assert got == "undelivered" and records(state)[0]["status"] == "undelivered"
    assert "not delivered" in query.edits[-1]


def test_odd_data_and_gone_questions(question):
    state, q, typed, deliver = question
    for bad in ["ask:nope:0", f"ask:{q['id']}:9", "ask:x", "ask::"]:
        got, _ = tap(q, bad, deliver, state)
        assert got == "gone", bad
    assert typed == []


def test_markup_has_one_button_per_option():
    m = ab.markup("q1", ["Yes", "No"])
    assert [[b["callback_data"] for b in row] for row in m["inline_keyboard"]] == \
        [["ask:q1:0"], ["ask:q1:1"]]
    assert all(len(b["callback_data"].encode()) <= 64 for row in m["inline_keyboard"] for b in row)


def test_ask_tg_with_options_sends_buttons(env, capsys, monkeypatch):
    state, _ = env
    monkeypatch.setenv("TG_BRIDGE_TOKEN", "123:SECRET")
    monkeypatch.setenv("TG_BRIDGE_OWNER", str(CHAT))
    sent = []

    def sender(token, chat, text, api_base="", markup=None):
        sent.append((text, markup))
        return 900 + len(sent)
    monkeypatch.setattr(tg_tell, "send", sender)
    code, _, _ = run(["ask", "Ship?", "--from", A, "--options", "Yes|No", "--tg"], capsys)
    assert code == 0
    (q,) = records(state)
    (text, markup), = sent
    assert markup == ab.markup(q["id"], ["Yes", "No"])


def test_ask_tg_without_options_has_no_buttons(env, capsys, monkeypatch):
    monkeypatch.setenv("TG_BRIDGE_TOKEN", "123:SECRET")
    monkeypatch.setenv("TG_BRIDGE_OWNER", str(CHAT))
    sent = []

    def sender(token, chat, text, api_base="", markup=None):
        sent.append(markup)
        return 900
    monkeypatch.setattr(tg_tell, "send", sender)
    run(["ask", "Ship?", "--from", A, "--tg"], capsys)
    assert sent == [None]
