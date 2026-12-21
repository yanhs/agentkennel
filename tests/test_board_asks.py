"""The board's "For you" section: an agent asks the owner, he answers on the board, and the
answer is typed into the asking terminal (owner 21.12.2026: "I don't see the section in the
tasks yet, something like questions for my approval"; "a separate section, and I answer right
there in it"; "I'll be your legs in the real world").

An answer is typed into a terminal, so these tests guard access first: a page on another site
is refused and nothing is typed; A's answer reaches A and only A; a second answer is never
typed twice; an unknown question is refused; an unloaded terminal is loaded first; a shell
is never typed into (the question stays, undelivered, with the reason). Terminals are faked
at the edge (library_cli, tmux keys); one test types into a real private tmux server."""
from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TASKS = ROOT / "tasks-dashboard"
for p in (str(TASKS), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

import asks            # noqa: E402
import asks_deliver    # noqa: E402

A, B = "aaaa1111", "bbbb2222"
READY = "❯ \n  ⏵⏵ bypass permissions on (shift+tab to cycle)"


class _Proc:
    def __init__(self, code, out="", err=""):
        self.returncode, self.stdout, self.stderr = code, out, err


class Terms:
    """Fake terminals: what library_cli and tmux would say, and every key typed."""

    def __init__(self, monkeypatch):
        self.loaded, self.shells, self.log = {A, B}, set(), []
        self.codes = {}                 # id -> (exit code, stderr) of ensure
        self.screens = {}               # session -> visible screen
        monkeypatch.setattr(asks_deliver, "run_cli", self.cli)
        monkeypatch.setattr(asks_deliver, "has_session", lambda s: s[3:] in self.loaded)
        monkeypatch.setattr(asks_deliver, "screen", lambda s: self.screens.get(s, READY))
        monkeypatch.setattr(asks_deliver, "send_keys", lambda s, t: self.log.append(("send", s, t)))
        monkeypatch.setattr(asks_deliver, "_sleep", lambda s: None)

    def cli(self, *args, timeout=60):
        self.log.append(args)
        if args[0] == "ensure":
            code, err = self.codes.get(args[1], (0, ""))
            if code:
                return _Proc(code, "", err)
            self.loaded.add(args[1])
            return _Proc(0, f"cs-{args[1]}\n")
        if args[0] == "pane-is-claude":
            ok = args[1] in self.loaded and args[1] not in self.shells
            return _Proc(0 if ok else 1)
        return _Proc(1, "", "usage")

    def typed(self):
        return [(e[1], e[2]) for e in self.log if e[0] == "send"]

    def ensured(self):
        return [e[1] for e in self.log if e[0] == "ensure"]


@pytest.fixture
def state(tmp_path):
    s = tmp_path / "state.json"
    s.write_text(json.dumps({"tasks": []}))
    return s


@pytest.fixture
def terms(monkeypatch):
    return Terms(monkeypatch)


def ask(state, aid=A, text="Ship the new prices?", **kw):
    return asks.create(state, text, aid=aid, label=f"«name» · {aid}", **kw)


# --- the store ---------------------------------------------------------------

def test_a_question_is_its_own_record_next_to_the_board(state):
    q = ask(state, kind="errand", options=["Done"], task="mb-ads")
    assert asks.valid_qid(q["id"])
    data = json.loads((state.parent / "asks.json").read_text())
    (rec,) = data["asks"]
    assert rec["id"] == q["id"] and rec["status"] == "open" and rec["kind"] == "errand"
    assert rec["aid"] == A and rec["task"] == "mb-ads" and rec["options"] == ["Done"]
    assert rec["created"]
    assert json.loads(state.read_text()) == {"tasks": []}          # the board is untouched


def test_ids_differ_and_a_bad_kind_or_empty_text_is_refused(state):
    ids = {ask(state)["id"] for _ in range(30)}
    assert len(ids) == 30
    with pytest.raises(ValueError):
        ask(state, kind="whim")
    with pytest.raises(ValueError):
        ask(state, text="   ")


def test_an_answer_becomes_one_bounded_line():
    line = asks.one_line("yes\nbut\r\x1b[31mlater\x00\t " + "x" * 2000)
    assert "\n" not in line and "\r" not in line and "\x1b" not in line and "\x00" not in line
    assert line.startswith("yes but [31mlater")
    assert len(line) <= asks.MAX_ANSWER


def test_the_typed_line_names_the_question():
    q = {"id": "q1a2b", "text": "Ship the new prices to every customer on the list today, "
                                "or wait until Monday when the owner is back?"}
    line = asks.typed_line(q, "wait")
    assert line.startswith("Owner's answer to question q1a2b «Ship the new prices")
    assert line.endswith("»: wait")
    head = line.split("«", 1)[1].split("»", 1)[0]
    assert len(head) <= asks.HEAD_CHARS + 1


# --- delivery ------------------------------------------------------------------

def test_an_answer_to_As_question_is_typed_into_A_only(state, terms):
    qa, qb = ask(state, A), ask(state, B)
    code, out = asks.answer(state, qa["id"], "yes, ship")
    assert code == 200 and out["status"] == "answered"
    ((session, text),) = terms.typed()
    assert session == f"cs-{A}" and "yes, ship" in text and qa["id"] in text
    assert asks.get(state, qb["id"])["status"] == "open"
    rec = asks.get(state, qa["id"])
    assert rec["answer"] == "yes, ship" and rec["via"] == "board" and rec["answered_at"]


def test_a_second_answer_is_not_typed_again(state, terms):
    q = ask(state)
    assert asks.answer(state, q["id"], "yes")[0] == 200
    code, _ = asks.answer(state, q["id"], "no")
    assert code == 409
    assert len(terms.typed()) == 1
    assert asks.get(state, q["id"])["answer"] == "yes"


def test_two_answers_at_once_type_one(state, terms, monkeypatch):
    q = ask(state)
    gate = threading.Event()
    slow = terms.log.append

    def send(s, t):
        gate.wait(2)
        slow(("send", s, t))
    monkeypatch.setattr(asks_deliver, "send_keys", send)
    codes = []
    th = [threading.Thread(target=lambda: codes.append(asks.answer(state, q["id"], "yes")[0]))
          for _ in range(2)]
    for t in th:
        t.start()
    time.sleep(0.3)
    gate.set()
    for t in th:
        t.join()
    assert sorted(codes) == [200, 409]
    assert len(terms.typed()) == 1


def test_an_unknown_question_is_refused(state, terms):
    assert asks.answer(state, "q0000", "yes")[0] == 404
    assert asks.answer(state, "../x", "yes")[0] == 404
    assert terms.typed() == []


def test_an_empty_answer_is_refused(state, terms):
    q = ask(state)
    assert asks.answer(state, q["id"], " \n ")[0] == 400
    assert terms.typed() == [] and asks.get(state, q["id"])["status"] == "open"


def test_a_withdrawn_question_takes_no_answer(state, terms):
    q = ask(state)
    asks.close(state, q["id"], "solved it myself")
    assert asks.answer(state, q["id"], "yes")[0] == 409
    assert terms.typed() == []


def test_an_unloaded_terminal_is_loaded_first(state, terms):
    terms.loaded.discard(A)
    q = ask(state)
    assert asks.answer(state, q["id"], "yes")[0] == 200
    assert terms.ensured() == [A]
    ens = terms.log.index(("ensure", A))
    send = next(i for i, e in enumerate(terms.log) if e[0] == "send")
    assert ens < send


def test_a_terminal_that_cannot_load_leaves_the_question_undelivered(state, terms):
    terms.loaded.discard(A)
    terms.codes[A] = (3, "All 12 loaded topics are busy")
    q = ask(state)
    code, out = asks.answer(state, q["id"], "yes")
    assert code == 502 and out["status"] == "undelivered"
    assert "busy" in out["error"]
    assert terms.typed() == []
    assert asks.get(state, q["id"])["answer"] == "yes"              # kept for Retry


def test_a_shell_is_never_typed_into(state, terms):
    terms.shells.add(A)
    q = ask(state)
    code, out = asks.answer(state, q["id"], "rm -rf /")
    assert code == 502 and out["status"] == "undelivered"
    assert "not Claude" in out["error"]
    assert terms.typed() == []


def test_an_open_menu_is_not_typed_into(state, terms):
    terms.screens[f"cs-{A}"] = "Which one?\n❯ 1. Red\n  2. Blue\nEnter to select · ↑/↓ to navigate · Esc to cancel"
    q = ask(state)
    code, out = asks.answer(state, q["id"], "1")
    assert code == 502 and "menu" in out["error"]
    assert terms.typed() == []


def test_claude_that_never_comes_up_is_not_typed_into(state, terms):
    terms.loaded.discard(A)
    terms.screens[f"cs-{A}"] = "$ "
    q = ask(state)
    code, out = asks.answer(state, q["id"], "yes")
    assert code == 502 and terms.typed() == []


def test_retry_after_undelivered_types_once(state, terms):
    terms.shells.add(A)
    q = ask(state)
    assert asks.answer(state, q["id"], "yes")[0] == 502
    terms.shells.clear()
    code, out = asks.answer(state, q["id"], "yes")
    assert code == 200 and out["status"] == "answered" and out["error"] == ""
    assert len(terms.typed()) == 1


def test_a_delivery_that_never_finished_can_be_retried(state, terms):
    q = ask(state)
    assert asks.claim(state, q["id"], "yes")[0] == 200            # the board died mid-typing
    assert asks.answer(state, q["id"], "yes")[0] == 409            # still in flight: no second
    old = time.time() + asks.SENDING_STALE + 5
    assert asks.answer(state, q["id"], "yes", now=old)[0] == 200


def test_the_page_gets_open_ones_and_recent_answers(state, terms):
    q1, q2, q3 = ask(state), ask(state, B), ask(state)
    asks.answer(state, q2["id"], "no")
    asks.close(state, q3["id"])
    page = {q["id"]: q["status"] for q in asks.for_page(state)}
    assert page == {q1["id"]: "open", q2["id"]: "answered"}


# --- the server --------------------------------------------------------------

@pytest.fixture
def board(state, monkeypatch):
    monkeypatch.setenv("TRACKER_STATE", str(state))
    sys.modules.pop("server", None)
    srv = importlib.import_module("server")
    httpd = srv.make_server(0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield srv, f"http://127.0.0.1:{httpd.server_address[1]}"
    httpd.shutdown()


def post(url, path, body, origin="same"):
    host = url.split("//", 1)[1]
    headers = {"Content-Type": "application/json"}
    if origin == "same":
        headers["Origin"] = f"http://{host}"
    elif origin:
        headers["Origin"] = origin
    req = urllib.request.Request(url + path, data=json.dumps(body).encode(), headers=headers,
                                 method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, r.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


@pytest.mark.parametrize("origin", [None, "https://evil.example", "http://127.0.0.1:1"])
def test_a_page_on_another_site_is_refused_and_nothing_is_typed(board, state, terms, origin):
    _, url = board
    q = ask(state)
    code, _ = post(url, f"/asks/{q['id']}/answer", {"answer": "yes"}, origin=origin)
    assert code == 403
    assert terms.typed() == [] and asks.get(state, q["id"])["status"] == "open"


def test_the_board_answers_through_the_server(board, state, terms):
    _, url = board
    q = ask(state)
    code, body = post(url, f"/asks/{q['id']}/answer", {"answer": "yes\nplease"})
    assert code == 200 and json.loads(body)["status"] == "answered"
    assert [s for s, _ in terms.typed()] == [f"cs-{A}"]
    assert "yes please" in terms.typed()[0][1]
    code, _ = post(url, f"/asks/{q['id']}/answer", {"answer": "again"})
    assert code == 409 and len(terms.typed()) == 1


def test_the_server_refuses_unknown_ids_and_bad_bodies(board, state, terms):
    _, url = board
    q = ask(state)
    assert post(url, "/asks/q9999/answer", {"answer": "yes"})[0] == 404
    assert post(url, f"/asks/{q['id']}/answer", {"nope": 1})[0] == 400
    assert post(url, f"/asks/{q['id']}/answer", ["yes"])[0] == 400
    assert post(url, f"/asks/{q['id']}/nope", {"answer": "yes"})[0] == 404
    assert terms.typed() == []


def test_the_page_data_carries_the_questions_and_the_live_stamp_moves(board, state):
    srv, url = board
    before = srv.state_stamp()
    q = ask(state)
    assert srv.state_stamp() != before
    with urllib.request.urlopen(url + "/state.json") as r:
        s = json.load(r)
    assert [x["id"] for x in s["asks"]] == [q["id"]]


def test_the_section_files_are_served(board):
    _, url = board
    for name, ctype in (("asks.js", "javascript"), ("asks.css", "text/css")):
        with urllib.request.urlopen(f"{url}/{name}") as r:
            assert ctype in r.headers["Content-Type"] and r.read()


# --- a real (private) tmux server: the keys arrive as one line ---------------

@pytest.mark.skipif(not shutil.which("tmux"), reason="no tmux")
def test_keys_reach_a_real_pane_as_one_submitted_line(tmp_path, monkeypatch):
    sock = f"asks-test-{os.getpid()}"
    monkeypatch.setenv("AGENTKENNEL_TMUX_SOCKET", sock)
    out = tmp_path / "typed.txt"
    import library_cli
    run = lambda *a: subprocess.run(library_cli.tmux_argv(*a), capture_output=True, text=True,  # noqa: E731
                                    timeout=15)
    run("new-session", "-d", "-s", f"cs-{A}", f"sh -c 'cat > {out}'")
    try:
        asks_deliver.send_keys(f"cs-{A}", "-n Owner's answer «x»: yes; $(id) `id`")
        deadline = time.time() + 5
        while time.time() < deadline and not out.read_text().strip():
            time.sleep(0.1)
        assert out.read_text() == "-n Owner's answer «x»: yes; $(id) `id`\n"
        assert asks_deliver.has_session(f"cs-{A}")
        assert not asks_deliver.has_session(f"cs-{A}x")            # exact names only
    finally:
        run("kill-server")


def test_a_restart_turns_a_hung_delivery_into_undelivered(state, terms):
    q = ask(state)
    asks.claim(state, q["id"], "yes")                               # the board stopped here
    assert asks.recover(state) == 1
    rec = asks.get(state, q["id"])
    assert rec["status"] == "undelivered" and rec["answer"] == "yes" and rec["error"]
    assert asks.answer(state, q["id"], "yes")[0] == 200
    assert len(terms.typed()) == 1
