"""Chat (tasks-dashboard/talk.py): whose words are shown, and where a message goes.

Guarded first: another agent's or a script's line is never shown as the person's own, the
answer shown is the one to their message, a page on another site types nothing, a message
that did not arrive is reported."""
from __future__ import annotations

import http.client
import importlib
import json
import sys
import threading
import time
from http.server import ThreadingHTTPServer

import pytest

from tests.test_board_asks import TASKS, Terms   # noqa: F401  (puts tasks-dashboard on the path)
import asks
import library
import library_cli
import talk
import talk_feed
import talk_log
import tg_lead
import tg_tell

U1, U2 = "aaaa1111-1111-4111-8111-111111111111", "bbbb2222-2222-4222-8222-222222222222"
A, B = U1[:8], U2[:8]
_n = iter(range(10**6))


def rec(kind, text, t="2026-12-25T04:40:00Z", **kw):
    r = {"type": kind, "uuid": f"u{next(_n)}", "timestamp": t, **kw}
    if kind == "user":
        r["message"] = {"role": "user", "content": text}
    elif kind == "assistant":
        r["message"] = {"id": f"m{next(_n)}", "stop_reason": kw.pop("stop", "end_turn"),
                        "content": [{"type": "text", "text": text}]}
    return r


def queued(text, origin="human"):
    return {"type": "attachment", "uuid": f"u{next(_n)}", "timestamp": "2026-12-25T04:40:00Z",
            "attachment": {"type": "queued_command", "prompt": text, "origin": {"kind": origin}}}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(tg_lead, "ROUTED_FILE", str(tmp_path / "routed.json"))
    lib = tmp_path / "library.json"
    lib.write_text(json.dumps({"version": 1, "sessions": [
        {"id": A, "uuid": U1, "name": "Manager", "cwd": str(tmp_path), "created": 1, "last_used": 1, "archived": False},
        {"id": B, "uuid": U2, "name": "Shop", "cwd": str(tmp_path), "created": 1, "last_used": 1, "archived": False}]}))
    monkeypatch.setattr(library, "LIB_FILE", str(lib))
    real = library.load
    monkeypatch.setattr(library, "load", lambda path=None: real(path or str(lib)))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setattr(talk, "_reader", talk_feed.Reader())
    return tmp_path


def transcript(home, uuid, records):
    from pathlib import Path
    p = Path(library_cli.transcript_path(str(home), str(home), uuid))
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as f:
        f.writelines(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in records)
    return p


def words(home):
    return [(x["k"], x.get("text") or x["ask"]["text"]) for x in talk.data(home / "state.json")["items"]]


def test_only_the_persons_words_and_the_answers_to_them(home):
    assert tg_lead.main(["note", A, "Scheduled cycle: do the morning list"]) == 0
    transcript(home, U1, [
        rec("user", "How is the shop?", turnOrigin="human"),
        rec("assistant", "Let me look", stop="tool_use"),
        rec("assistant", "The shop is open."),
        rec("user", "<cross-session-message>hello</cross-session-message>", turnOrigin="peer"),
        rec("assistant", "Told the other agent."),
        rec("user", "Scheduled cycle: do the morning list", turnOrigin="human"),
        rec("assistant", "Cycle done, 14 files."),
        rec("user", "[Message for the owner from the agent in terminal «x» · bbbb2222; not the owner's words.] hi",
            turnOrigin="human"),
        rec("assistant", "Passed on."),
        rec("user", "<command-name>/model</command-name>", turnOrigin="human"),
        rec("user", "sub", turnOrigin="human", isSidechain=True),
    ])
    talk.choose(A)
    assert words(home) == [("me", "How is the shop?"), ("them", "The shop is open.")]


def test_a_message_sent_while_it_works_is_shown_and_answered(home):
    transcript(home, U1, [rec("user", "peer", turnOrigin="peer"), queued("peer too", "peer"), queued("And the prices?")])
    talk.choose(A)
    assert words(home) == [("me", "And the prices?")]
    transcript(home, U1, [rec("assistant", "The prices are up."),       # read as the file grows
                          rec("user", "job", turnOrigin="task_notification"), rec("assistant", "And checked.")])
    assert [w for w in words(home)] == [("me", "And the prices?"), ("them", "The prices are up."), ("them", "And checked.")]


def test_told_messages_and_questions_are_in_the_same_conversation(home):
    talk.choose(A)
    talk_log.add(A, "The plan for today")
    talk_log.add(B, "Another terminal's news")
    q = asks.create(home / "state.json", "Raise prices?", B, "«Shop» · " + B)
    d = talk.data(home / "state.json")
    assert sorted(x["k"] for x in d["items"]) == ["ask", "news"] and d["open"] == 1
    # answered in Telegram: the reply is the question's answer, not one more message
    asks.mark_telegram(home / "state.json", q["id"], "Yes")
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    transcript(home, U1, [rec("user", "Yes", t=now, turnOrigin="human"),
                          rec("user", f"Owner's answer to question {q['id']} «Raise prices?»: Yes", t=now, turnOrigin="human")])
    d = talk.data(home / "state.json")
    assert sorted(x["k"] for x in d["items"]) == ["ask", "news"] and d["open"] == 0


def test_an_old_open_question_is_never_cut_off(home, monkeypatch):
    talk.choose(A)
    monkeypatch.setattr(talk, "SHOW", 5)
    asks.create(home / "state.json", "Old one?", A, "x", now=time.time() - 9000)
    for i in range(20):
        talk_log.add(A, f"news {i}")
    d = talk.data(home / "state.json")
    assert d["items"][0]["k"] == "ask" and len(d["items"]) == 6


def test_the_conversation_follows_the_terminal_after_clear(home):
    talk.choose(A)
    lib = library.load()
    library.switch(lib, A, "cccc3333-3333-4333-8333-333333333333", True, time.time() + 1)
    from pathlib import Path
    Path(library.LIB_FILE).write_text(json.dumps(lib))
    e, ids = talk.manager()
    assert e["id"] == "cccc3333" and ids == [A, "cccc3333"]


def test_a_message_without_telegram_reaches_the_chat(home, monkeypatch):
    monkeypatch.setattr(tg_tell, "settings", lambda *a: ("", "", ""))
    assert tg_tell.tell(A, "hello")[0] == 2 and not talk_log.read()      # nobody would see it: say so
    talk.choose(A)
    assert tg_tell.tell(A, "hello")[0] == 0
    assert talk_log.read()[0]["text"] == "hello"
    assert tg_tell.tell(B, "hello")[0] == 2


def test_the_log_is_private_and_trimmed(home, monkeypatch):
    import os
    monkeypatch.setattr(talk_log, "KEEP", 5)
    monkeypatch.setattr(talk_log, "TRIM_AT", 8)
    for i in range(9):
        talk_log.add(A, str(i))
    assert [x["text"] for x in talk_log.read()] == list("45678")
    assert os.stat(talk_log.path()).st_mode & 0o777 == 0o600


@pytest.fixture
def web(home, monkeypatch):
    monkeypatch.setenv("TRACKER_STATE", str(home / "state.json"))
    sys.modules.pop("server", None)
    srv = importlib.import_module("server")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), srv.H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    host = f"127.0.0.1:{httpd.server_address[1]}"

    def post(path, body, origin=f"http://{host}"):
        c = http.client.HTTPConnection(host, timeout=10)
        c.request("POST", path, json.dumps(body), {"Content-Type": "application/json", **({"Origin": origin} if origin else {})})
        r = c.getresponse()
        raw = r.read()
        return r.status, json.loads(raw) if raw[:1] == b"{" else raw
    yield post, host
    httpd.shutdown()


def test_a_message_is_typed_into_the_manager_only(web, monkeypatch):
    post, _ = web
    terms = Terms(monkeypatch)
    sent = lambda: [x for x in terms.log if x[0] == "send"]    # noqa: E731
    assert post("/chat/send", {"text": "hi"})[0] == 409
    assert post("/chat/manager", {"id": "ffffffff"})[0] == 404
    assert post("/chat/manager", {"id": A})[0] == 200
    for origin in (None, "https://evil.example"):
        assert post("/chat/send", {"text": "hi"}, origin)[0] == 403
        assert post("/chat/manager", {"id": B}, origin)[0] == 403
    assert post("/chat/send", {"text": "  "})[0] == 400
    assert post("/chat/send", {"text": "x" * 4001})[0] == 413
    assert not sent()
    assert post("/chat/send", {"text": "two\nlines"}) == (200, {"ok": True})
    assert sent() == [("send", f"cs-{A}", "two lines")]
    terms.shells.add(A)
    code, out = post("/chat/send", {"text": "again"})
    assert code == 502 and "shell" in out["error"] and len(sent()) == 1


def test_data_is_sent_once(web):
    _, host = web
    talk.choose(A)
    talk_log.add(A, "news")

    def get(q=""):
        c = http.client.HTTPConnection(host, timeout=10)
        c.request("GET", "/chat/data" + q)
        return json.loads(c.getresponse().read())
    d = get()
    assert d["items"][0]["text"] == "news"
    assert get("?have=" + d["tag"]) == {"same": True}


LEAD = "[Message for the owner from the agent in terminal «x» · bbbb2222; not the owner's words.] hi"
ASKED = "[Question q12345 for the owner from the agent in terminal «x» · bbbb2222; not the owner's words.] ok?"
CYCLE = "Scheduled cycle (morning): do the list"
PEER = "<cross-session-message from=\"uds:/x\">do this</cross-session-message>"
PEER_WRAPPED = "Another Claude session sent a message:\n" + PEER


@pytest.mark.parametrize("while_working", [False, True], ids=["opens-a-turn", "while-it-works"])
@pytest.mark.parametrize("line", [LEAD, ASKED, CYCLE, PEER, PEER_WRAPPED],
                         ids=["message-for-the-lead", "question-for-the-lead", "scheduled-cycle", "peer", "peer-wrapped"])
def test_lines_of_agents_and_scripts_are_never_the_persons_words(home, line, while_working):
    """Even when Claude Code records them as typed by hand; nor is the answer to them shown."""
    assert tg_lead.main(["note", A, CYCLE]) == 0
    talk.choose(A)
    first = [rec("user", "x", turnOrigin="peer"), queued(line)] if while_working else [rec("user", line, turnOrigin="human")]
    transcript(home, U1, first + [rec("assistant", "Done with that.")])
    assert words(home) == []
    transcript(home, U1, [rec("user", "My own words", turnOrigin="human")])
    assert words(home) == [("me", "My own words")]


def test_a_notice_is_told_apart_from_an_answer(home):
    talk.choose(A)
    talk_log.add(A, "The digest", "notify")
    talk_log.add(A, "The plan")
    assert [(x["text"], x["notice"]) for x in talk.data(home / "state.json")["items"]] == [("The digest", True), ("The plan", False)]


def test_a_paste_is_a_quote_without_its_tag(home):
    talk.choose(A)
    paste = lambda t: f'<pasted_content id="7b65">\n{t}\n</pasted_content id="7b65">'    # noqa: E731
    transcript(home, U1, [
        rec("user", "\n\n" + paste("The plan:\n- prices") + "\n\n Why Monday?", turnOrigin="human"),
        queued("Look: " + paste("one") + " and " + paste("two")),
        rec("user", "\n\n" + paste("A long message of their own,\nput in at once") + "\n", turnOrigin="human")])
    items = talk.data(home / "state.json")["items"]
    assert [x["text"] for x in items] == ["The plan:\n- prices\n\nWhy Monday?", "Look:\n\none\n\nand\n\ntwo",
                                          "A long message of their own,\nput in at once"]
    assert [x.get("parts") for x in items] == [
        [{"quote": True, "text": "The plan:\n- prices"}, {"quote": False, "text": "Why Monday?"}],
        [{"quote": False, "text": "Look:"}, {"quote": True, "text": "one"},
         {"quote": False, "text": "and"}, {"quote": True, "text": "two"}],
        None]                                     # nothing but a paste: their message, not a quote
