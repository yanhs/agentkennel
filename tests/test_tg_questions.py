"""The questions bot inside the bridge (tg_questions.py), against a made-up Telegram on this
machine: it polls by itself, its buttons answer, only the owner is heard, and the terminal's
reply goes to the main bot."""
import asyncio
import json
import logging
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace as N
from urllib.parse import parse_qs

import pytest

from tests.test_board_asks_cli import A, env, records  # noqa: F401  (fixture)
from tests.test_tg_permission import AID, WHOLE, term  # noqa: F401  (fixture)
import asks              # noqa: E402
import tg_ask_buttons    # noqa: E402
import tg_bots           # noqa: E402
import tg_bridge as tb   # noqa: E402
import tg_notices        # noqa: E402
import tg_pins           # noqa: E402
import tg_questions      # noqa: E402

OWNER, ASK = 1, "2:ASK-SECRET"


class Telegram(ThreadingHTTPServer):
    """getUpdates hands out .updates; everything else is recorded in .calls: (token, method, data)."""
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), _Api)
        self.updates, self.calls, self.polled, self.refuse, self.n = [], [], [], set(), 1000
        self.url = f"http://127.0.0.1:{self.server_port}"

    def of(self, method):
        return [d for _, m, d in self.calls if m == method]

    def push(self, **update):
        self.n += 1
        self.updates.append({"update_id": self.n, **update})


class _Api(BaseHTTPRequestHandler):
    def do_POST(self):
        srv = self.server
        _, bot, method = self.path.split("/")
        token = bot[3:]
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode()
        data = {k: v[0] for k, v in parse_qs(body).items()}
        code, result = 200, True
        if token in srv.refuse:
            code, result = 401, None
        elif method == "getMe":
            result = {"id": 2, "is_bot": True, "first_name": "Q", "username": "q_bot"}
        elif method == "getUpdates":
            srv.polled.append(token)
            result, srv.updates = srv.updates, []
            if not result:
                threading.Event().wait(0.02)
        else:
            srv.calls.append((token, method, data))
            if method in ("sendMessage", "editMessageText"):
                result = message(500 + len(srv.calls), data.get("text", ""))
        out = json.dumps({"ok": code == 200, "result": result, "description": "Unauthorized",
                          "error_code": code}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def log_message(self, *a):
        pass


def user(uid):
    return {"id": uid, "is_bot": False, "first_name": "U"}


def message(mid, text, uid=OWNER, **more):
    return {"message_id": mid, "date": 1, "chat": {"id": uid, "type": "private"}, "from": user(uid),
            "text": text, **more}


def tap(data, shown="a question", uid=OWNER):
    return dict(callback_query={"id": "7", "from": user(uid), "chat_instance": "1", "data": data,
                                "message": message(501, shown)})


@pytest.fixture
def api(monkeypatch):
    srv = Telegram()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(tg_questions, "API", srv.url)
    yield srv
    srv.shutdown()
    srv.server_close()


@pytest.fixture
def qs(api, monkeypatch, tmp_path):
    """Questions over the made-up Telegram; .main_sent = what the main bot said; .conf(...) = settings."""
    path = str(tmp_path / "telegram.json")
    monkeypatch.setenv("AGENTKENNEL_TG_CONF", path)
    monkeypatch.setattr(tg_pins, "REGISTRY", str(tmp_path / "pins.json"))
    monkeypatch.setattr(tb, "OWNER_ID", OWNER)
    monkeypatch.setattr(tb, "TOKEN", "1:MAIN-SECRET")
    monkeypatch.setattr(tg_notices, "STORE", str(tmp_path / "n" / "notices.json"))
    sent = []

    async def send_message(chat, text, **k):
        sent.append((chat, text, k.get("reply_markup")))
        return N(chat_id=chat, message_id=900)
    q = tg_questions.Questions(tb, N(send_message=send_message))
    q.main_sent = sent
    q.conf = lambda **cfg: tg_bots.save(cfg, path)
    q.conf(questions_token=ASK)
    return q


async def until(what, secs=5):
    for _ in range(int(secs / 0.02)):
        if what():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("it did not happen")


def live(qs, story):
    """Run `story` while the questions bot runs."""
    async def go():
        await qs.sync()
        assert qs.app is not None
        try:
            await story()
        finally:
            await qs.close()
    asyncio.run(go())


# --- running ------------------------------------------------------------------------

def test_it_starts_changes_and_stops_with_the_settings_without_a_restart(qs, api):
    async def go():
        qs.conf()
        await qs.sync()
        assert qs.app is None and api.polled == []        # one bot: nothing here runs
        for tok in (ASK, "5:OTHER"):
            qs.conf(questions_token=tok)
            await qs.sync()
            await until(lambda: api.polled[-1:] == [tok])
        qs.conf()
        await qs.sync()
        n = len(api.polled)
        await asyncio.sleep(0.2)
        assert qs.app is None and len(api.polled) == n
    asyncio.run(go())


def test_it_never_polls_the_main_bots_token(qs, api):
    qs.conf(questions_token="1:MAIN-SECRET")
    asyncio.run(qs.sync())
    assert qs.app is None and api.polled == []


def test_a_refused_token_stops_nothing_and_is_not_in_the_log(qs, api, caplog):
    caplog.set_level(logging.INFO)
    logging.getLogger("httpx").setLevel(logging.WARNING)      # as the bridge runs: its root level
    api.refuse.add(ASK)
    asyncio.run(qs.sync())
    assert qs.app is None and asyncio.run(qs.send("hi")) is None
    assert "did not start" in caplog.text and "SECRET" not in caplog.text


# --- where a question goes ------------------------------------------------------------

def test_a_guests_request_goes_there_or_to_the_main_bot(qs, api):
    async def story():
        assert await qs.or_main().send_message(OWNER, "Let them in?", reply_markup=None)
    live(qs, story)
    assert [d["text"] for d in api.of("sendMessage")] == ["Let them in?"] and qs.main_sent == []
    asyncio.run(qs.or_main().send_message(OWNER, "Let them in?", reply_markup=None))    # stopped
    assert [t for _, t, _ in qs.main_sent] == ["Let them in?"]


class Window:
    message_id, chat_id = 77, OWNER

    def __init__(self):
        self.shown = []

    async def edit_text(self, text, reply_markup=None, **k):
        self.shown.append((text, reply_markup))


@pytest.fixture
def quick(monkeypatch, tmp_path):
    monkeypatch.setattr(tb, "STREAMS_FILE", str(tmp_path / "streams.json"))
    monkeypatch.setattr(tb, "capture", lambda s, lines=200: "")


def stream(w):
    return tb.stream_live(w, "cs-" + AID, None, set(), aid=AID, user_text="hi")


def test_a_question_in_a_running_reply_goes_to_the_questions_bot(qs, api, term, quick, monkeypatch):
    term(WHOLE)
    monkeypatch.setattr(tb, "_questions", qs)
    w = Window()
    live(qs, lambda: stream(w))
    [d] = api.of("sendMessage")
    assert "rm /work/a.txt" in d["text"] and "«site»" in d["text"] and "msel:" in d["reply_markup"]
    [(text, kb)] = w.shown
    assert "questions bot" in text and kb is None                       # the main chat says where


@pytest.mark.parametrize("state", ["none set", "not answering"])
def test_without_it_the_question_stays_in_the_reply_as_before(qs, api, term, quick, monkeypatch, state):
    term(WHOLE)
    monkeypatch.setattr(tb, "_questions", None if state == "none set" else qs)
    w = Window()
    asyncio.run(stream(w))
    [(text, kb)] = w.shown
    assert "rm /work/a.txt" in text and kb is not None and api.calls == []


def test_the_follower_asks_there_once_and_in_the_main_chat_without_it(monkeypatch):
    from tests.test_tg_live import RM_PANE, _follow_setup
    asked = []

    class Fake:
        answers = True

        async def ask_menu(self, aid, text, kb, chat_id=None):
            asked.append((text, chat_id))
            return self.answers
    fake = Fake()
    for left in (tb._shown_menu, tb._follow_mem, tb.tg_live._typing, tb.tg_live._live):
        left.clear()                                  # by a test before this one, for the same terminal
    monkeypatch.setattr(tb, "_questions", fake)
    bot, sent, _ = _follow_setup(monkeypatch, [("a", "")], pane=RM_PANE)

    async def look():
        await tb._follow_tick(bot, 5)
        await tb._follow_tick(bot, 5)
    asyncio.run(look())
    assert len(asked) == 1 and asked[0][1] == 5 and sent == []
    fake.answers = False
    tb._shown_menu.clear()
    asyncio.run(look())
    assert len(sent) == 1 and sent[0][1] is not None


def test_the_bridge_brings_it_up_and_down_with_itself(qs, api, monkeypatch, tmp_path):
    async def nothing(*a, **k):
        return None
    monkeypatch.setattr(tb, "STREAMS_FILE", str(tmp_path / "streams.json"))
    monkeypatch.setattr(tb, "invites_loop", nothing)
    monkeypatch.setattr(tb, "follow_loop", nothing)
    monkeypatch.setattr(tb, "_questions", None)
    app = N(bot=N(set_my_commands=nothing), post_stop=None)

    async def go():
        await tb._post_init(app)
        await until(lambda: api.polled)
        await app.post_stop(app)
        assert tb._questions.app is None
    asyncio.run(go())
    assert set(api.polled) == {ASK}


# --- taps and replies --------------------------------------------------------------------

@pytest.fixture
def pressed(term, monkeypatch):
    """The terminal's question is open; the reply after a tap is not streamed."""
    term(WHOLE)

    async def nothing(*a, **k):
        return None
    monkeypatch.setattr(tb.tg_live, "run", lambda *a, **k: nothing())
    monkeypatch.setattr(tb, "stream_live", lambda *a, **k: None)
    return term


def shown_menu(api):
    d = [d for d in api.of("sendMessage") if d.get("reply_markup")][-1]
    return d["text"], [b[0]["callback_data"] for b in json.loads(d["reply_markup"])["inline_keyboard"]]


def test_a_tap_presses_the_key_and_the_reply_goes_to_the_main_chat(qs, api, pressed):
    async def story():
        await qs.ask_menu(AID, *await tb.screen_menu(AID), chat_id=-55)
        text, datas = shown_menu(api)
        api.push(**tap(datas[2], text))
        await until(lambda: qs.main_sent, 8)
    live(qs, story)
    assert pressed.keys == ["Down", "Down", "Enter"]
    assert qs.main_sent[0][0] == -55 and len(api.of("sendMessage")) == 1


def test_a_tap_under_an_old_question_answers_nothing(qs, api, pressed):
    async def story():
        await qs.ask_menu(AID, *await tb.screen_menu(AID))
        text, datas = shown_menu(api)
        pressed(WHOLE.replace("rm /work/a.txt", "rm -rf /work"))
        api.push(**tap(datas[0], text))
        await until(lambda: len(api.of("sendMessage")) == 2)
        assert "rm -rf /work" in shown_menu(api)[0]                    # the open one is shown
        pressed("nothing open here")
        api.push(**tap(datas[0], text))
        await until(lambda: len(api.of("answerCallbackQuery")) == 2)
    live(qs, story)
    assert pressed.keys == []


@pytest.fixture
def question(env):
    state, w = env
    q = asks.create(state, "Ship?", aid=A, label="«CEO» · " + A, options=["Yes", "No"])
    return state, q, w


def test_only_the_owner_is_heard(question, qs, api, pressed, monkeypatch):
    state, q, _ = question
    done = []
    monkeypatch.setattr(tb, "guests_desk", lambda: done.append("guests"))
    monkeypatch.setattr(tg_ask_buttons, "_default_deliver", lambda *a: done.append(a) or (True, ""))

    async def story():
        await qs.ask_menu(AID, *await tb.screen_menu(AID))
        text, datas = shown_menu(api)
        said = len(api.of("sendMessage"))
        for data in (datas[0], f"mchat:{AID}", f"ask:{q['id']}:0", "ginv:ok:5"):
            api.push(**tap(data, text, uid=666))
        await until(lambda: len(api.of("answerCallbackQuery")) == 4)
        api.push(message=message(9, "yes", uid=666, reply_to_message=message(501, text)))
        api.push(message=message(10, "/start", uid=666,
                                 entities=[{"type": "bot_command", "offset": 0, "length": 6}]))
        await until(lambda: not api.updates)
        await asyncio.sleep(0.2)
        assert len(api.of("sendMessage")) == said                     # a stranger gets no word
    live(qs, story)
    assert pressed.keys == [] and done == [] and records(state)[0]["status"] == "open"


def test_a_board_questions_button_answers_it(question, qs, api, monkeypatch):
    state, q, _ = question
    typed = []
    monkeypatch.setattr(tg_ask_buttons, "_default_deliver",
                        lambda aid, line: typed.append((aid, line)) or (True, ""))

    async def story():
        api.push(**tap(f"ask:{q['id']}:1", "Ship?"))
        await until(lambda: api.of("editMessageText"))
    live(qs, story)
    assert records(state)[0]["answer"] == "No" and typed[0][0] == A


def test_a_reply_in_words_answers_a_board_question(question, qs, api, monkeypatch, tmp_path):
    state, q, _ = question
    tg_notices.record(OWNER, [501], A, qid=q["id"], bot="questions")
    typed = []
    monkeypatch.setattr(tb, "visible", lambda s: "❯ \n  ⏵⏵ bypass permissions on (shift+tab to cycle)")
    monkeypatch.setattr(tb, "send_text", lambda s, t: typed.append((s, t)))
    monkeypatch.setattr(tg_pins, "TYPED_DIR", str(tmp_path))

    async def story():
        api.push(message=message(9, "on Monday", reply_to_message=message(501, "Ship?")))
        await until(lambda: records(state)[0]["status"] == "answered")
    live(qs, story)
    assert records(state)[0]["answer"] == "on Monday"
    assert typed[0][0] == f"cs-{A}" and "on Monday" in typed[0][1]


PICK = """\
────────────────────────────────────────────────────────────────
 Which colour?
 ❯ 1. Red
   2. Blue
   3. Type something.

 Enter to select · Esc to cancel
"""


def test_a_reply_in_words_answers_the_question_on_the_screen_and_no_other(qs, api, pressed, monkeypatch):
    typed = []
    monkeypatch.setattr(tb, "send_text", lambda s, t: typed.append(t))
    pressed(PICK)

    async def story():
        await qs.ask_menu(AID, *await tb.screen_menu(AID))
        text, _ = shown_menu(api)
        mid = 500 + len(api.calls)
        assert "reply to this message" in text
        pressed(PICK.replace("colour", "size"))
        api.push(message=message(9, "green", reply_to_message=message(mid, text)))
        await until(lambda: any("Not sent" in d["text"] for d in api.of("sendMessage")))
        assert typed == []
        pressed(PICK)
        api.push(message=message(10, "green", reply_to_message=message(mid, text)))
        await until(lambda: typed)
    live(qs, story)
    assert typed == ["green"] and pressed.keys == ["Escape"]


def test_words_that_answer_nothing_go_nowhere(qs, api, monkeypatch):
    monkeypatch.setattr(tb, "send_text", lambda s, t: pytest.fail("typed"))

    async def story():
        api.push(message=message(9, "deploy now"))
        await until(lambda: api.of("sendMessage"))
    live(qs, story)
    assert "main bot" in api.of("sendMessage")[0]["text"]
