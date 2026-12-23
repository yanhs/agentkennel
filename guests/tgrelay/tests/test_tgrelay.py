"""Telegram turnstile: one real bot token on the host, each guest sandbox sees only
its own user's updates and may only write to its own chat."""

import http.client
import json
import sys
import threading
import time
import urllib.parse
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "turnstile"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import turnstile as ts  # noqa: E402

import tgrelay as tr  # noqa: E402
import texts  # noqa: E402

REAL = "8893376561:REAL-SECRET"
ANNA, BORIS = 1001, 2002


class FakeTelegram:
    """Stands in for api.telegram.org (records what the relay forwards)."""

    def __init__(self):
        self.calls = []
        self.downloads = []

    def call(self, method, params, files=None):
        self.calls.append((method, dict(params), dict(files or {})))
        if method == "getFile":
            return {"ok": True, "result": {"file_id": params["file_id"],
                                           "file_path": "photos/f1.jpg"}}
        if method == "getMe":
            return {"ok": True, "result": {"id": 1, "is_bot": True, "username": "gb"}}
        return {"ok": True, "result": {"message_id": 7}}

    def download(self, file_path):
        self.downloads.append(file_path)
        return b"JPEGDATA"


@pytest.fixture
def book(tmp_path):
    return ts.GuestBook(tmp_path / "guests.json")


@pytest.fixture
def passes(book):
    return {
        "anna": book.add("anna", week_limit=10, telegram_id=ANNA),
        "boris": book.add("boris", week_limit=10, telegram_id=BORIS),
    }


@pytest.fixture
def tg():
    return FakeTelegram()


@pytest.fixture
def relay(book, tg, passes):
    return tr.Relay(book, tg)


def msg(uid, text="hi", update_id=1, **extra):
    m = {"message_id": 5, "from": {"id": uid}, "chat": {"id": uid, "type": "private"},
         "text": text}
    m.update(extra)
    return {"update_id": update_id, "message": m}


# --------------------------------------------------------------------------- #
# routing updates
# --------------------------------------------------------------------------- #
class TestRouting:
    def test_each_guest_gets_only_own_updates(self, relay):
        relay.route(msg(ANNA, "for anna", 1))
        relay.route(msg(BORIS, "for boris", 2))
        anna = relay.get_updates("anna", offset=0, limit=100, timeout=0)
        boris = relay.get_updates("boris", offset=0, limit=100, timeout=0)
        assert [u["message"]["text"] for u in anna] == ["for anna"]
        assert [u["message"]["text"] for u in boris] == ["for boris"]

    def test_callback_queries_route_by_sender(self, relay):
        relay.route({"update_id": 3, "callback_query": {
            "id": "cb1", "from": {"id": ANNA}, "data": "use:1"}})
        assert relay.get_updates("anna", 0, 100, 0)[0]["callback_query"]["id"] == "cb1"
        assert relay.get_updates("boris", 0, 100, 0) == []

    def test_stranger_is_told_once_and_nothing_is_queued(self, relay, tg):
        relay.route(msg(999, "let me in", 1))
        relay.route(msg(999, "please", 2))
        assert relay.get_updates("anna", 0, 100, 0) == []
        notices = [c for c in tg.calls if c[0] == "sendMessage"]
        assert len(notices) == 1
        assert notices[0][1]["chat_id"] == 999

    def test_offset_confirms_and_drops_older_updates(self, relay):
        relay.route(msg(ANNA, "a", 10))
        relay.route(msg(ANNA, "b", 11))
        assert len(relay.get_updates("anna", 0, 100, 0)) == 2
        after = relay.get_updates("anna", offset=11, limit=100, timeout=0)
        assert [u["update_id"] for u in after] == [11]
        assert relay.get_updates("anna", offset=12, limit=100, timeout=0) == []

    def test_long_poll_wakes_up_on_a_new_update(self, relay):
        got = []
        t = threading.Thread(target=lambda: got.extend(
            relay.get_updates("anna", 0, 100, timeout=5)))
        t.start()
        time.sleep(0.1)
        relay.route(msg(ANNA, "late", 20))
        t.join(timeout=3)
        assert [u["update_id"] for u in got] == [20]

    def test_disabled_guest_gets_nothing(self, relay, book):
        book.set_enabled("anna", False)
        relay.route(msg(ANNA, "x", 1))
        assert relay.get_updates("anna", 0, 100, 0) == []


# --------------------------------------------------------------------------- #
# methods a guest may call
# --------------------------------------------------------------------------- #
class TestMethods:
    def test_send_to_own_chat_is_forwarded(self, relay, tg):
        res = relay.call("anna", "sendMessage", {"chat_id": str(ANNA), "text": "hi"})
        assert res["ok"] is True
        assert tg.calls[-1][0] == "sendMessage"

    def test_send_to_someone_else_is_refused(self, relay, tg):
        res = relay.call("anna", "sendMessage", {"chat_id": str(BORIS), "text": "hey"})
        assert res["ok"] is False and res["error_code"] == 403
        assert not any(c[0] == "sendMessage" for c in tg.calls)

    def test_edit_and_delete_are_chat_checked_too(self, relay, tg):
        ok = relay.call("anna", "editMessageText",
                        {"chat_id": ANNA, "message_id": 1, "text": "x"})
        bad = relay.call("anna", "deleteMessage", {"chat_id": BORIS, "message_id": 1})
        assert ok["ok"] is True and bad["ok"] is False

    def test_callback_answer_only_for_own_buttons(self, relay, tg):
        relay.route({"update_id": 3, "callback_query": {
            "id": "cb-anna", "from": {"id": ANNA}, "data": "x"}})
        assert relay.call("anna", "answerCallbackQuery",
                          {"callback_query_id": "cb-anna"})["ok"] is True
        assert relay.call("boris", "answerCallbackQuery",
                          {"callback_query_id": "cb-anna"})["ok"] is False

    def test_files_only_from_own_messages(self, relay, tg):
        relay.route(msg(ANNA, update_id=4, photo=[{"file_id": "F-anna", "width": 1}]))
        got = relay.call("anna", "getFile", {"file_id": "F-anna"})
        assert got["result"]["file_path"] == "photos/f1.jpg"
        assert relay.call("boris", "getFile", {"file_id": "F-anna"})["ok"] is False
        assert relay.download("anna", "photos/f1.jpg") == b"JPEGDATA"
        assert relay.download("boris", "photos/f1.jpg") is None

    def test_commands_are_set_for_the_guest_chat_only(self, relay, tg):
        cmds = json.dumps([{"command": "list", "description": "terminals"}])
        relay.call("anna", "setMyCommands", {"commands": cmds})
        method, params, _ = tg.calls[-1]
        assert method == "setMyCommands"
        assert json.loads(params["scope"]) == {"type": "chat", "chat_id": ANNA}

    def test_webhook_and_logout_are_harmless_no_ops(self, relay, tg):
        for method in ("deleteWebhook", "setWebhook", "logOut", "close"):
            assert relay.call("anna", method, {})["ok"] is True
        assert tg.calls == []

    def test_unknown_method_is_refused(self, relay, tg):
        res = relay.call("anna", "banChatMember", {"chat_id": ANNA, "user_id": 5})
        assert res["ok"] is False and res["error_code"] == 403
        assert tg.calls == []


# --------------------------------------------------------------------------- #
# HTTP layer (what python-telegram-bot inside the sandbox talks to)
# --------------------------------------------------------------------------- #
@pytest.fixture
def server(relay):
    srv = tr.make_server("127.0.0.1", 0, relay)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv
    srv.shutdown()


def post(server, path, body=b"", ctype="application/x-www-form-urlencoded"):
    c = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
    c.request("POST", path, body=body, headers={"content-type": ctype})
    r = c.getresponse()
    return r.status, r.read()


class TestHttp:
    def test_bad_pass_is_401(self, server):
        status, body = post(server, "/botsbx-wrong/getMe")
        assert status == 401 and json.loads(body)["ok"] is False

    def test_form_encoded_send_message(self, server, passes, tg):
        form = urllib.parse.urlencode({"chat_id": ANNA, "text": "γεια σου"}).encode()
        status, body = post(server, f"/bot{passes['anna']}/sendMessage", form)
        assert status == 200 and json.loads(body)["ok"] is True
        assert tg.calls[-1][1]["text"] == "γεια σου"

    def test_json_body_get_updates(self, server, passes, relay):
        relay.route(msg(ANNA, "x", 9))
        status, body = post(server, f"/bot{passes['anna']}/getUpdates",
                            json.dumps({"offset": 0, "timeout": 0}).encode(),
                            "application/json")
        assert [u["update_id"] for u in json.loads(body)["result"]] == [9]

    def test_multipart_upload_is_chat_checked_and_forwarded(self, server, passes, tg):
        boundary = "XyZ"
        parts = (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"chat_id\"\r\n\r\n"
            f"{ANNA}\r\n"
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"document\"; "
            f"filename=\"a.txt\"\r\nContent-Type: text/plain\r\n\r\nhello\r\n"
            f"--{boundary}--\r\n"
        ).encode()
        status, _ = post(server, f"/bot{passes['anna']}/sendDocument", parts,
                         f"multipart/form-data; boundary={boundary}")
        assert status == 200
        method, params, files = tg.calls[-1]
        assert method == "sendDocument" and params["chat_id"] == str(ANNA)
        assert files["document"][0] == "a.txt" and files["document"][1] == b"hello"

    def test_file_download_route(self, server, passes, relay):
        relay.route(msg(ANNA, update_id=4, document={"file_id": "D1"}))
        relay.call("anna", "getFile", {"file_id": "D1"})
        c = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=5)
        c.request("GET", f"/file/bot{passes['anna']}/photos/f1.jpg")
        r = c.getresponse()
        assert r.status == 200 and r.read() == b"JPEGDATA"

    def test_real_token_never_leaks(self, server, passes):
        status, body = post(server, f"/bot{passes['anna']}/getMe")
        assert REAL.encode() not in body


# --------------------------------------------------------------------------- #
# /start and /web: the guest learns its web address and password in Telegram
# --------------------------------------------------------------------------- #
INFO = {"anna": {"url": "https://sb-anna.example.test", "password": "pw-ANNA-1"}}


@pytest.fixture
def info_relay(book, tg, passes):
    return tr.Relay(book, tg, info_for=INFO.get)


def _sent(tg):
    return [c for c in tg.calls if c[0] == "sendMessage"]


@pytest.mark.parametrize("cmd", ["/start", "/web", "/web@my_guest_bot"])
def test_start_and_web_answer_with_address_and_password(info_relay, tg, cmd):
    info_relay.route(msg(ANNA, cmd, 30))
    assert info_relay.get_updates("anna", 0, 100, 0) == []   # handled here, not by the sandbox
    (method, params, _), = _sent(tg)
    assert params["chat_id"] == ANNA
    assert "https://sb-anna.example.test" in params["text"]
    assert "pw-ANNA-1" in params["text"]
    assert "https://sb-anna.example.test/change-password" in params["text"]


def test_other_messages_still_go_to_the_sandbox(info_relay, tg):
    info_relay.route(msg(ANNA, "make a site", 31))
    assert [u["message"]["text"] for u in info_relay.get_updates("anna", 0, 100, 0)] == ["make a site"]
    assert _sent(tg) == []


def test_guest_without_web_info_gets_a_plain_answer(info_relay, tg):
    info_relay.route(msg(BORIS, "/web", 32))
    (_, params, _), = _sent(tg)
    assert params["chat_id"] == BORIS and "not ready yet" in params["text"]


def test_web_is_added_to_the_menu_the_sandbox_sets(info_relay, tg):
    cmds = json.dumps([{"command": "list", "description": "terminals"}])
    info_relay.call("anna", "setMyCommands", {"commands": cmds})
    sent = json.loads(tg.calls[-1][1]["commands"])
    assert [c["command"] for c in sent][:2] == ["list", "web"]


# --------------------------------------------------------------------------- #
# the real-Telegram client keeps its connection (no new DNS + TLS per call) and
# logs how long each call took
# --------------------------------------------------------------------------- #
def test_telegram_client_reuses_one_connection(tmp_path):
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    peers = []

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_POST(self):
            peers.append(self.client_address[1])
            n = int(self.headers.get("content-length") or 0)
            self.rfile.read(n)
            body = b'{"ok": true, "result": {"message_id": 1}}'
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    lines = []
    api = tr.TelegramAPI("T", base=f"http://127.0.0.1:{srv.server_address[1]}",
                         log=lines.append)
    for _ in range(3):
        assert api.call("sendMessage", {"chat_id": 1, "text": "x"})["ok"] is True
    srv.shutdown()
    assert len(set(peers)) == 1            # one TCP connection for all three
    assert any("sendMessage" in l and "ms" in l for l in lines)


# --------------------------------------------------------------------------- #
# /services: the guest sees what runs in the sandbox without a terminal and can
# restart / stop / start it with buttons (answered here, the keeper does the work)
# --------------------------------------------------------------------------- #
class FakeServices:
    def __init__(self):
        now = time.time()
        self.state = {
            "anna": {
                "tailscale": {"state": "running", "pid": 10, "since": now - 3 * 3600,
                              "restarts": 0, "last_exit": None},
                "site": {"state": "waiting", "pid": None, "since": now - 60,
                         "restarts": 3, "last_exit": 1},
                "bot": {"state": "stopped", "pid": None, "since": None,
                        "restarts": 0, "last_exit": None},
            },
            "boris": {},
        }
        self.actions = []

    def status(self, guest):
        return self.state.get(guest)          # None = the keeper can't be reached

    def act(self, guest, action, svc):
        self.actions.append((guest, action, svc))
        return svc in (self.state.get(guest) or {})


@pytest.fixture
def services():
    return FakeServices()


@pytest.fixture
def svc_relay(book, tg, passes, services):
    # synchronous and without the pause before the redraw, so the tests can look at once
    return tr.Relay(book, tg, services=services, background=False, settle=0)


def _buttons(params):
    markup = params["reply_markup"]
    markup = json.loads(markup) if isinstance(markup, str) else markup
    return [b["callback_data"] for row in markup["inline_keyboard"] for b in row]


def press(uid, data, update_id=50, cb_id="cb1"):
    return {"update_id": update_id, "callback_query": {
        "id": cb_id, "from": {"id": uid}, "data": data,
        "message": {"message_id": 9, "chat": {"id": uid, "type": "private"}}}}


def test_services_command_lists_them_with_buttons(svc_relay, tg):
    svc_relay.route(msg(ANNA, "/services", 40))
    assert svc_relay.get_updates("anna", 0, 100, 0) == []     # not the sandbox's business
    (_, params, _), = _sent(tg)
    text = params["text"]
    assert params["chat_id"] == ANNA
    assert "tailscale" in text and "running" in text
    assert "site" in text and "crashed" in text
    assert "bot" in text and "stopped" in text
    buttons = _buttons(params)
    assert "svc:restart:tailscale" in buttons and "svc:stop:tailscale" in buttons
    assert "svc:start:bot" in buttons and "svc:stop:bot" not in buttons
    assert "svc:refresh:" in buttons


def test_service_button_acts_and_refreshes_the_message(svc_relay, tg, services):
    svc_relay.route(press(ANNA, "svc:restart:tailscale"))
    assert services.actions == [("anna", "restart", "tailscale")]
    assert svc_relay.get_updates("anna", 0, 100, 0) == []
    methods = [c[0] for c in tg.calls]
    assert "answerCallbackQuery" in methods
    (_, edit, _), = [c for c in tg.calls if c[0] == "editMessageText"]
    assert edit["chat_id"] == ANNA and edit["message_id"] == 9
    assert "tailscale" in edit["text"]


def test_a_button_acts_only_on_the_pressers_own_sandbox(svc_relay, services):
    svc_relay.route(press(BORIS, "svc:stop:tailscale"))
    assert services.actions == [("boris", "stop", "tailscale")]


@pytest.mark.parametrize("data", ["svc:rm:tailscale", "svc:stop:../x", "svc:stop:Bad Name"])
def test_a_bad_button_does_nothing(svc_relay, tg, services, data):
    svc_relay.route(press(ANNA, data))
    assert services.actions == []
    assert "answerCallbackQuery" in [c[0] for c in tg.calls]      # spinner stops anyway


def test_other_buttons_still_go_to_the_sandbox(svc_relay):
    svc_relay.route(press(ANNA, "lib:open:abcd1234"))
    assert [u["callback_query"]["data"] for u in svc_relay.get_updates("anna", 0, 100, 0)] \
        == ["lib:open:abcd1234"]


def test_no_services_explains_what_they_are(svc_relay, tg):
    svc_relay.route(msg(BORIS, "/services", 41))
    (_, params, _), = _sent(tg)
    assert "No services yet" in params["text"]


def test_keeper_out_of_reach_is_said_plainly(book, tg, passes):
    class Down(FakeServices):
        def status(self, guest):
            return None
    relay = tr.Relay(book, tg, services=Down(), background=False, settle=0)
    relay.route(msg(ANNA, "/services", 42))
    (_, params, _), = _sent(tg)
    assert "not available" in params["text"]


def test_services_is_added_to_the_menu(svc_relay, tg):
    cmds = json.dumps([{"command": "list", "description": "terminals"}])
    svc_relay.call("anna", "setMyCommands", {"commands": cmds})
    sent = json.loads(tg.calls[-1][1]["commands"])
    assert [c["command"] for c in sent] == ["list", "web", "newpassword", "claude", "services"]


def test_welcome_mentions_services():
    assert "/services" in tr.web_text({"url": "https://x"}, welcome=True)


def test_keeper_client_talks_to_the_sandbox_keeper():
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    hits = []

    class H(BaseHTTPRequestHandler):
        def _send(self, code, payload):
            body = json.dumps(payload).encode()
            self.send_response(code)
            self.send_header("content-length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            hits.append(("GET", self.path))
            self._send(200, {"max": 5, "services": {"web": {"state": "running"}}})

        def do_POST(self):
            hits.append(("POST", self.path))
            self._send(200 if self.path == "/restart/web" else 404, {})

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_address[1]
    try:
        client = tr.KeeperClient(lambda guest: f"http://127.0.0.1:{port}" if guest == "anna" else None)
        assert client.status("anna") == {"web": {"state": "running"}}
        assert client.act("anna", "restart", "web") is True
        assert client.act("anna", "restart", "nope") is False
        assert client.status("boris") is None                    # no address known
        dead = tr.KeeperClient(lambda guest: "http://127.0.0.1:1")
        assert dead.status("anna") is None and dead.act("anna", "stop", "web") is False
    finally:
        srv.shutdown()
    assert ("POST", "/restart/web") in hits


def test_a_slow_keeper_does_not_hold_up_other_guests(book, tg, passes):
    """Updates for everyone come through one polling loop: /services must not block it."""
    class Slow(FakeServices):
        def status(self, guest):
            time.sleep(1.5)
            return {}
    relay = tr.Relay(book, tg, services=Slow())
    started = time.time()
    relay.route(msg(ANNA, "/services", 60))
    relay.route(press(ANNA, "svc:restart:web", 61))
    relay.route(msg(BORIS, "hello", 62))
    assert time.time() - started < 0.5
    assert [u["message"]["text"] for u in relay.get_updates("boris", 0, 100, 0)] == ["hello"]


def test_a_skipped_service_names_the_limit():
    text, _ = tr.services_view({"extra": {"state": "skipped", "limit": 20}})
    assert "extra" in text and "20" in text


# --------------------------------------------------------------------------- #
# configuration: guests/.env
# --------------------------------------------------------------------------- #
def test_welcome_names_the_configured_domain_for_sites():
    text = tr.web_text({"url": "https://x"}, welcome=True)
    assert "<site>-<your name>.example.test" in text


def test_dashboard_info_needs_the_web_address(tmp_path):
    sites, data = tmp_path / "sites", tmp_path / "data"
    sites.mkdir()
    data.mkdir()
    assert tr.dashboard_info("anna", data, sites) is None
    (sites / "sb-anna.example.test.conf").write_text("x")
    assert tr.dashboard_info("anna", data, sites) == {"url": "https://sb-anna.example.test",
                                                       "password": None}
    (data / "anna.dashboard-password").write_text("pw-1\n")
    assert tr.dashboard_info("anna", data, sites)["password"] == "pw-1"


def test_bot_token_comes_from_the_settings(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text("GUEST_BOT_TOKEN=1:T\n")
    monkeypatch.setenv("GUESTS_ENV_FILE", str(env))
    assert tr._bot_token() == "1:T"
    monkeypatch.setenv("GUESTS_ENV_FILE", str(tmp_path / "none.env"))
    with pytest.raises(SystemExit) as exc:
        tr._bot_token()
    assert "GUEST_BOT_TOKEN" in str(exc.value)


def test_menu_items_added_to_the_sandbox_menu_are_in_its_language(svc_relay, tg):
    """The sandbox's own menu is English; what the relay adds to it is English too, even
    in another GUESTS_LANG (the answers to /web and /services stay in GUESTS_LANG)."""
    cmds = json.dumps([{"command": "list", "description": "terminals"}])
    svc_relay.call("anna", "setMyCommands", {"commands": cmds})
    sent = {c["command"]: c["description"] for c in json.loads(tg.calls[-1][1]["commands"])}
    assert sent["web"] == texts.EN["cmd_web"] and sent["services"] == texts.EN["cmd_services"]


# ── /web changes nothing; /newpassword sets a new one (owner, 06.11.2026) ────
def test_dashboard_info_asks_whose_password_is_in_force(tmp_path):
    data, sites = tmp_path / "data", tmp_path / "sites"
    data.mkdir(); sites.mkdir()
    (sites / "sb-anna.example.test.conf").write_text("server {}")
    (data / "anna.dashboard-password").write_text("pw-1\n")
    seen = []

    def own(name, d):
        seen.append((name, d))
        return None, True
    assert tr.dashboard_info("anna", data, sites, status=own) == {
        "url": "https://sb-anna.example.test", "password": None, "own": True}
    assert seen == [("anna", data)]
    assert tr.dashboard_info("anna", data, sites, status=lambda n, d: ("pw-1", False)) == {
        "url": "https://sb-anna.example.test", "password": "pw-1"}


def test_web_text_for_an_own_password_names_newpassword():
    text = tr.web_text({"url": "https://sb-anna.example.test", "password": None, "own": True},
                       welcome=False)
    assert "https://sb-anna.example.test" in text
    assert "your own" in text and "/newpassword" in text
    assert "pw-" not in text                           # no password to show


def test_web_text_with_the_bots_password_mentions_newpassword():
    text = tr.web_text({"url": "https://sb-anna.example.test", "password": "pw-1"}, welcome=False)
    assert "pw-1" in text and "/newpassword" in text
    assert "you set your own" not in text


RESET = {"anna": {"url": "https://sb-anna.example.test", "password": "pw-NEW-2", "changed": True}}


def test_newpassword_sends_the_new_one(book, tg, passes):
    resets = []
    relay = tr.Relay(book, tg, info_for=INFO.get,
                     reset_for=lambda name: (resets.append(name), RESET.get(name))[1])
    relay.route(msg(ANNA, "/newpassword", 40))
    assert relay.get_updates("anna", 0, 100, 0) == []    # answered here, not by the sandbox
    assert resets == ["anna"]
    (_, params, _), = _sent(tg)
    assert params["chat_id"] == ANNA
    assert "pw-NEW-2" in params["text"] and "the previous password no longer works" in params["text"]


def test_web_never_resets(book, tg, passes):
    resets = []
    relay = tr.Relay(book, tg, info_for=INFO.get, reset_for=lambda n: resets.append(n))
    relay.route(msg(ANNA, "/web", 41))
    assert resets == []


def test_a_failed_newpassword_says_so(book, tg, passes):
    relay = tr.Relay(book, tg, info_for=INFO.get, reset_for=lambda name: None)
    relay.route(msg(ANNA, "/newpassword", 42))
    (_, params, _), = _sent(tg)
    assert "Could not" in params["text"]
    assert "pw-ANNA-1" not in params["text"]


def test_newpassword_is_in_the_menu(info_relay, tg):
    cmds = json.dumps([{"command": "list", "description": "terminals"}])
    info_relay.call("anna", "setMyCommands", {"commands": cmds})
    sent = json.loads(tg.calls[-1][1]["commands"])
    assert [c["command"] for c in sent] == ["list", "web", "newpassword", "claude"]


# ── a guest without web access: no /web, no /newpassword, not even in the menu
#    (owner, 07.11.2026: a guest comes back "limited, without web access") ─────────────
@pytest.fixture
def noweb_relay(book, tg, passes):
    book.set_web("anna", False)
    return tr.Relay(book, tg, info_for=INFO.get,
                    reset_for=lambda name: pytest.fail("no /newpassword without web"))


def test_the_guest_book_keeps_web_on_unless_turned_off(book, passes):
    assert book.get("boris").web is True
    book.set_web("boris", False)
    assert book.get("boris").web is False
    book.set_web("boris", True)
    assert book.get("boris").web is True


def test_no_web_menu_has_neither_web_nor_newpassword(noweb_relay, tg):
    cmds = json.dumps([{"command": "list", "description": "terminals"},
                       {"command": "web", "description": "sneaked in"}])
    noweb_relay.call("anna", "setMyCommands", {"commands": cmds})
    sent = json.loads(tg.calls[-1][1]["commands"])
    assert [c["command"] for c in sent] == ["list", "claude"]


def test_no_web_start_greets_without_address_password_or_web_commands(noweb_relay, tg):
    noweb_relay.route(msg(ANNA, "/start", 60))
    (_, params, _), = _sent(tg)
    text = params["text"]
    assert params["chat_id"] == ANNA
    assert "/new" in text                                   # the welcome is still there
    for gone in ("https://sb-anna", "pw-ANNA-1", "/web", "/newpassword", "change-password",
                 "Password"):
        assert gone not in text, gone
    assert "\n\n\n" not in text                               # one blank line, not two


@pytest.mark.parametrize("cmd", ["/web", "/newpassword"])
def test_no_web_commands_are_not_answered_by_the_bot(noweb_relay, tg, cmd):
    """Not a command of this guest's at all: nothing about an address, the text goes on
    to the sandbox like any other."""
    noweb_relay.route(msg(ANNA, cmd, 61))
    assert _sent(tg) == []
    assert [u["message"]["text"] for u in noweb_relay.get_updates("anna", 0, 100, 0)] == [cmd]


def test_the_other_guests_keep_web(noweb_relay, tg):
    noweb_relay.route(msg(BORIS, "/web", 62))
    (_, params, _), = _sent(tg)
    assert params["chat_id"] == BORIS                       # INFO has none: "not ready"


class MenuTelegram(FakeTelegram):
    """getMyCommands answers with what was set for that chat."""

    def __init__(self, menus):
        super().__init__()
        self.menus = menus                                  # chat id -> [command names]

    def call(self, method, params, files=None):
        if method == "getMyCommands":
            self.calls.append((method, dict(params), {}))
            chat = json.loads(params["scope"])["chat_id"]
            return {"ok": True, "result": [{"command": c, "description": c}
                                           for c in self.menus.get(chat, [])]}
        if method == "setMyCommands":
            chat = json.loads(params["scope"])["chat_id"]
            self.menus[chat] = [c["command"] for c in json.loads(params["commands"])]
        return super().call(method, params, files)


def test_turning_web_off_takes_it_out_of_a_menu_already_shown(book, passes):
    """The sandbox set its menu long ago; the owner turns web off now: the menu loses
    /web and /newpassword without waiting for the sandbox to set it again."""
    tg = MenuTelegram({ANNA: ["list", "web", "newpassword", "claude", "services"],
                       BORIS: ["list", "web", "newpassword", "claude"]})
    relay = tr.Relay(book, tg)
    relay.sync_menus()
    assert tg.menus == {ANNA: ["list", "web", "newpassword", "claude", "services"],
                        BORIS: ["list", "web", "newpassword", "claude"]}      # nothing to change
    book.set_web("anna", False)
    relay.sync_menus()
    assert tg.menus[ANNA] == ["list", "claude", "services"]
    assert tg.menus[BORIS] == ["list", "web", "newpassword", "claude"]
    calls = len(tg.calls)
    relay.sync_menus()                                       # already in step: no calls
    assert len(tg.calls) == calls


def test_turning_web_back_on_puts_it_back(book, passes):
    tg = MenuTelegram({ANNA: ["list", "claude", "services"]})
    book.set_web("anna", False)
    relay = tr.Relay(book, tg)
    relay.sync_menus()
    book.set_web("anna", True)
    relay.sync_menus()
    assert tg.menus[ANNA] == ["list", "claude", "services", "web", "newpassword"]


def test_a_menu_never_set_is_left_alone(book, passes):
    tg = MenuTelegram({})
    book.set_web("anna", False)
    tr.Relay(book, tg).sync_menus()
    assert [c for c in tg.calls if c[0] == "setMyCommands"] == []


def test_a_disabled_guest_without_web_loses_it_from_the_menu_too(book, passes):
    """A guest is off now and comes back without web: the menu is clean before he does."""
    tg = MenuTelegram({ANNA: ["list", "web", "newpassword", "claude"]})
    book.set_enabled("anna", False)
    book.set_web("anna", False)
    tr.Relay(book, tg).sync_menus()
    assert tg.menus[ANNA] == ["list", "claude"]


# --------------------------------------------------------------------------- #
# /claude: what the guest's Claude runs on; a pasted key never reaches the sandbox
# --------------------------------------------------------------------------- #
import claudekeys  # noqa: E402

KEY = "sk-ant-api03-" + "A1b2C3d4E5" * 4          # 40 characters after the prefix
OAUTH = "sk-ant-oat01-" + "Z9y8X7w6V5" * 4


@pytest.fixture
def keys(tmp_path):
    return claudekeys.KeyStore(tmp_path)


@pytest.fixture
def told():
    return []


@pytest.fixture
def cl_relay(book, tg, passes, keys, tmp_path, told):
    ledger = ts.Ledger(tmp_path / "usage.db")
    seen = []
    ok = lambda kind, secret: (True, "")                     # noqa: E731
    r = tr.Relay(book, tg, keys=keys, ledger=ledger, background=False,
                 claude_check=lambda kind, secret: (seen.append((kind, secret)) or ok(kind, secret)),
                 notify=told.append)
    r.seen = seen
    return r


def said(tg, chat=None):
    return [c[1] for c in tg.calls if c[0] == "sendMessage"
            and (chat is None or c[1]["chat_id"] == chat)]


def test_the_menu_has_claude_with_web_on_and_off(book, passes):
    cmds = json.dumps([{"command": "list", "description": "terminals"}])
    for web in (True, False):
        names = [c["command"] for c in tr._menu_for(cmds, web)]
        assert "claude" in names
        assert tr.claude_command() == {"command": "claude",
                                       "description": texts.EN["cmd_claude"]}


def test_claude_command_is_in_the_menu_the_sandbox_sets(relay, tg):
    relay.call("anna", "setMyCommands", {"commands": "[]"})
    assert "claude" in [c["command"] for c in json.loads(tg.calls[-1][1]["commands"])]


def test_claude_shows_the_mode_and_the_two_buttons(cl_relay, tg, book):
    book.set_claude("anna", mode="owner_key")
    cl_relay.route(msg(ANNA, "/claude", 50))
    sent = said(tg, ANNA)[-1]
    assert "$0.00" in sent["text"] and "$20.00" in sent["text"]
    kb = json.loads(sent["reply_markup"])["inline_keyboard"]
    assert [b["callback_data"] for row in kb for b in row] == ["cl:own_key", "cl:own_sub"]
    assert cl_relay.get_updates("anna", 0, 100, 0) == []          # not for the sandbox


def test_claude_for_the_owners_subscription(cl_relay, tg):
    cl_relay.route(msg(ANNA, "/claude", 51))
    assert texts.t("cl_now_owner_sub") in said(tg, ANNA)[-1]["text"]


def test_claude_on_own_key_names_the_end_and_offers_back_only_with_an_owner_mode(
        cl_relay, tg, book, keys):
    keys.put("anna", "api", KEY)
    book.set_claude("anna", mode="own")
    cl_relay.route(msg(ANNA, "/claude", 52))
    sent = said(tg, ANNA)[-1]
    assert KEY[-4:] in sent["text"] and KEY not in sent["text"]
    datas = [b["callback_data"] for row in json.loads(sent["reply_markup"])["inline_keyboard"]
             for b in row]
    assert ("cl:back" in datas) == (book.get("anna").claude.get("owner_mode") is not None)


def test_a_broken_block_says_so_and_has_no_buttons(cl_relay, tg, book):
    import json as j
    raw = j.loads(book.path.read_text())
    raw["guests"]["anna"]["claude"] = {"mode": "nonsense"}
    book.path.write_text(j.dumps(raw))
    book._seen = None
    cl_relay.route(msg(ANNA, "/claude", 53))
    sent = said(tg, ANNA)[-1]
    assert sent["text"] == texts.t("own_settings_broken")
    assert "reply_markup" not in sent


def test_buttons_explain_what_to_send(cl_relay, tg):
    for data, key in (("cl:own_key", "cl_send_key"), ("cl:own_sub", "cl_send_token")):
        cl_relay.route({"update_id": 60, "callback_query": {
            "id": "c1", "from": {"id": ANNA}, "data": data,
            "message": {"message_id": 9, "chat": {"id": ANNA}}}})
        assert said(tg, ANNA)[-1]["text"] == texts.t(key)
    assert "setup-token" in texts.t("cl_send_token")
    assert cl_relay.get_updates("anna", 0, 100, 0) == []


@pytest.mark.parametrize("text,extra", [
    (f"here it is: {KEY} ", {}),
    ("", {"caption": f"my key {KEY}", "photo": [{"file_id": "F"}]}),
])
def test_a_key_is_deleted_and_never_reaches_the_sandbox(cl_relay, tg, text, extra, keys, book):
    m = msg(ANNA, text, 70, **extra)
    m["message"]["message_id"] = 77
    if not text:
        del m["message"]["text"]
    cl_relay.route(m)
    assert cl_relay.get_updates("anna", 0, 100, 0) == []
    assert ("deleteMessage", {"chat_id": ANNA, "message_id": 77}, {}) in tg.calls
    assert cl_relay.seen == [("api", KEY)]
    assert keys.get("anna") == ("api", KEY) and book.get("anna").claude["mode"] == "own"
    assert KEY[-4:] in said(tg, ANNA)[-1]["text"]


def test_an_edited_message_with_a_key_is_caught_too(cl_relay, tg):
    m = msg(ANNA, f"oops {OAUTH}", 71)
    cl_relay.route({"update_id": 71, "edited_message": m["message"]})
    assert cl_relay.get_updates("anna", 0, 100, 0) == []
    assert any(c[0] == "deleteMessage" for c in tg.calls)
    assert cl_relay.seen == [("oauth", OAUTH)]


def test_the_key_is_never_logged(book, tg, passes, keys, tmp_path):
    lines = []
    r = tr.Relay(book, tg, keys=keys, ledger=ts.Ledger(tmp_path / "u.db"), background=False,
                 claude_check=lambda k, s: (True, ""), notify=lambda t: None, log=lines.append)
    r.route(msg(ANNA, f"{KEY}", 72))
    assert lines and all(KEY not in l and KEY[-12:] not in l for l in lines)
    assert any(l == "KEY guest=anna ok=True" for l in lines)


def test_a_refused_key_answers_why_and_changes_nothing(book, tg, passes, keys, tmp_path):
    r = tr.Relay(book, tg, keys=keys, ledger=ts.Ledger(tmp_path / "u.db"), background=False,
                 claude_check=lambda k, s: (False, "invalid x-api-key"), notify=lambda t: None)
    r.route(msg(ANNA, KEY, 73))
    assert "invalid x-api-key" in said(tg, ANNA)[-1]["text"]
    assert keys.get("anna") is None and book.get("anna").claude["mode"] != "own"
    assert any(c[0] == "deleteMessage" for c in tg.calls)


def test_when_delete_fails_the_key_is_still_not_forwarded_and_the_guest_is_told(
        book, passes, keys, tmp_path):
    class NoDelete(FakeTelegram):
        def call(self, method, params, files=None):
            if method == "deleteMessage":
                super().call(method, params, files)
                return {"ok": False, "description": "can't delete"}
            return super().call(method, params, files)
    tg2 = NoDelete()
    r = tr.Relay(book, tg2, keys=keys, ledger=ts.Ledger(tmp_path / "u.db"), background=False,
                 claude_check=lambda k, s: (True, ""), notify=lambda t: None)
    r.route(msg(ANNA, KEY, 74))
    assert r.get_updates("anna", 0, 100, 0) == []
    assert any(s["text"] == texts.t("cl_delete_it") for s in said(tg2, ANNA))


def test_a_stranger_pasting_a_key_is_handled_as_a_stranger(cl_relay, tg, keys):
    cl_relay.route(msg(999, KEY, 75))
    assert cl_relay.seen == [] and keys.get("999") is None
    assert not any(c[0] == "deleteMessage" for c in tg.calls)
    assert said(tg, 999)


def test_back_goes_to_the_owners_setup_and_deletes_the_key(cl_relay, tg, book, keys, told):
    keys.put("anna", "api", KEY)
    book.set_claude("anna", mode="own", owner_mode="owner_key")
    cl_relay.route({"update_id": 80, "callback_query": {
        "id": "c9", "from": {"id": ANNA}, "data": "cl:back",
        "message": {"message_id": 9, "chat": {"id": ANNA}}}})
    assert book.get("anna").claude["mode"] == "owner_key" and keys.get("anna") is None
    assert said(tg, ANNA)[-1]["text"] == texts.t("own_back")
    assert told


def test_a_guest_cannot_press_for_another(cl_relay, tg, book, keys):
    keys.put("anna", "api", KEY)
    book.set_claude("anna", mode="own", owner_mode="owner_key")
    anna_record = book.get("anna")
    cl_relay.route({"update_id": 81, "callback_query": {
        "id": "c8", "from": {"id": BORIS}, "data": "cl:back",
        "message": {"message_id": 9, "chat": {"id": BORIS}}}})
    assert book.get("anna") == anna_record
    assert book.get("anna").claude["mode"] == "own" and keys.get("anna") == ("api", KEY)
    to_boris = said(tg, BORIS)
    assert to_boris and not said(tg, ANNA)
    assert to_boris[-1]["text"] == texts.t("own_back_not_allowed")   # Boris is not on a key
    assert book.get("boris").claude["mode"] != "own"


def _cb(uid, data):
    return {"update_id": 90, "callback_query": {
        "id": "c", "from": {"id": uid}, "data": data,
        "message": {"message_id": 9, "chat": {"id": uid}}}}


def _claude_buttons(tg):
    sent = said(tg, ANNA)[-1]
    return [b["callback_data"] for row in json.loads(sent["reply_markup"])["inline_keyboard"]
            for b in row]


def test_back_button_is_there_for_own_with_an_owner_mode(cl_relay, tg, book, keys):
    keys.put("anna", "api", KEY)
    book.set_claude("anna", mode="own", owner_mode="owner_key")
    cl_relay.route(msg(ANNA, "/claude", 100))
    assert "cl:back" in _claude_buttons(tg)


@pytest.mark.parametrize("mode", ["owner_key", "owner_sub"])
def test_back_button_is_absent_when_not_on_own(cl_relay, tg, book, mode):
    book.set_claude("anna", mode=mode)
    cl_relay.route(msg(ANNA, "/claude", 101))
    assert "cl:back" not in _claude_buttons(tg)


def test_a_key_on_its_own_line(cl_relay, tg):
    cl_relay.route(msg(ANNA, "text\n" + KEY + "\n", 102))
    assert cl_relay.get_updates("anna", 0, 100, 0) == []
    assert cl_relay.seen == [("api", KEY)]


def test_a_reply_quoting_a_key_is_withheld_and_deleted_but_not_switched(cl_relay, tg):
    m = msg(ANNA, "what is this?", 103,
            reply_to_message={"message_id": 2, "chat": {"id": ANNA}, "text": f"k {KEY}"})
    cl_relay.route(m)
    assert cl_relay.get_updates("anna", 0, 100, 0) == []
    assert cl_relay.seen == []
    assert ("deleteMessage", {"chat_id": ANNA, "message_id": 5}, {}) in tg.calls


def test_an_inline_query_with_a_key_is_withheld(cl_relay, tg):
    cl_relay.route({"update_id": 104, "inline_query": {
        "id": "q", "from": {"id": ANNA}, "query": KEY, "offset": ""}})
    assert cl_relay.get_updates("anna", 0, 100, 0) == []
    assert cl_relay.seen == [("api", KEY)]


def test_a_partial_key_is_withheld_and_deleted(cl_relay, tg):
    cl_relay.route(msg(ANNA, "sk-ant-api03-short", 105))
    assert cl_relay.get_updates("anna", 0, 100, 0) == []
    assert cl_relay.seen == []
    assert any(c[0] == "deleteMessage" for c in tg.calls)


def test_a_key_split_by_a_line_break_is_withheld(cl_relay, tg):
    cl_relay.route(msg(ANNA, "sk-ant-api03-" + "A1b2C3d4E5" * 2 + "\n" + "A1b2C3d4E5" * 2, 106))
    assert cl_relay.get_updates("anna", 0, 100, 0) == []


def test_the_group_chat_the_message_came_from_is_used(cl_relay, tg):
    GROUP = -100555
    m = msg(ANNA, KEY, 107)
    m["message"]["chat"] = {"id": GROUP, "type": "supergroup"}
    cl_relay.route(m)
    assert ("deleteMessage", {"chat_id": GROUP, "message_id": 5}, {}) in tg.calls
    assert said(tg, GROUP) and not said(tg, ANNA)


def test_a_disabled_guests_key_is_deleted_but_not_switched(cl_relay, tg, book, keys):
    book.set_enabled("anna", False)
    cl_relay.route(msg(ANNA, KEY, 108))
    assert any(c[0] == "deleteMessage" for c in tg.calls)
    assert cl_relay.seen == [] and keys.get("anna") is None
    assert cl_relay.get_updates("anna", 0, 100, 0) == []


def test_a_failed_delete_is_logged_by_class_only(book, passes, keys, tmp_path):
    class Boom(FakeTelegram):
        def call(self, method, params, files=None):
            if method == "deleteMessage":
                raise RuntimeError(KEY)
            return super().call(method, params, files)
    lines = []
    r = tr.Relay(book, Boom(), keys=keys, ledger=ts.Ledger(tmp_path / "u.db"),
                 background=False, claude_check=lambda k, s: (True, ""),
                 notify=lambda t: None, log=lines.append)
    r.route(msg(ANNA, KEY, 109))
    assert "KEY-DELETE-FAILED guest=anna RuntimeError" in lines
    assert all(KEY not in l for l in lines)


def test_owner_key_without_usd_keeps_the_owner_key_wording(cl_relay, tg, monkeypatch):
    real = ts.claude_view
    monkeypatch.setattr(ts, "claude_view", lambda *a, **k: {**real(*a, **k), "mode": "owner_key",
                                                           "usd": None})
    cl_relay.route(msg(ANNA, "/claude", 110))
    text = said(tg, ANNA)[-1]["text"]
    assert text == texts.t("cl_now_owner_key_plain")
    assert text != texts.t("cl_now_owner_sub")


def test_only_the_exact_claude_buttons_are_ours(cl_relay, tg):
    cl_relay.route(_cb(ANNA, "cl:back:anna"))
    cl_relay.route(_cb(ANNA, "cl:other"))
    assert len(cl_relay.get_updates("anna", 0, 100, 0)) == 2
    assert not said(tg, ANNA)


def test_a_withheld_message_without_a_switch_tells_the_guest_once_a_minute(cl_relay, tg):
    cl_relay.route(msg(ANNA, "sk-ant-api03-short", 120))
    cl_relay.route(msg(ANNA, "sk-ant-api03-short again", 121))
    told = [s for s in said(tg, ANNA) if s["text"] == texts.t("cl_withheld")]
    assert len(told) == 1
    assert "sk-ant-" not in texts.t("cl_withheld")


def test_a_reply_quoting_a_key_tells_the_guest_in_that_chat(cl_relay, tg):
    GROUP = -100777
    m = msg(ANNA, "what is this?", 122,
            reply_to_message={"message_id": 2, "chat": {"id": GROUP}, "text": f"k {KEY}"})
    m["message"]["chat"] = {"id": GROUP, "type": "supergroup"}
    cl_relay.route(m)
    assert any(s["text"] == texts.t("cl_withheld") for s in said(tg, GROUP))


def test_a_disabled_guest_is_told_too(cl_relay, tg, book):
    book.set_enabled("anna", False)
    cl_relay.route(msg(ANNA, KEY, 123))
    assert any(s["text"] == texts.t("cl_withheld") for s in said(tg, ANNA))


def test_an_inline_query_tells_the_guest_in_the_private_chat(cl_relay, tg):
    cl_relay.route({"update_id": 124, "inline_query": {
        "id": "q", "from": {"id": ANNA}, "query": "sk-ant-api03-short", "offset": ""}})
    assert any(s["text"] == texts.t("cl_withheld") for s in said(tg, ANNA))


def test_a_full_key_switch_is_not_also_called_withheld(cl_relay, tg):
    cl_relay.route(msg(ANNA, KEY, 125))
    assert not any(s["text"] == texts.t("cl_withheld") for s in said(tg, ANNA))


def test_a_withheld_callback_press_stops_the_spinner(cl_relay, tg):
    cl_relay.route(_cb(ANNA, "x sk-ant-api03-short"))
    assert cl_relay.get_updates("anna", 0, 100, 0) == []
    assert ("answerCallbackQuery", {"callback_query_id": "c"}, {}) in tg.calls


# -- final review: /claude in the guest's language; own without a key says so ------------- #
def _claude_keyboard(tg):
    return {b["callback_data"]: b["text"]
            for row in json.loads(said(tg, ANNA)[-1]["reply_markup"])["inline_keyboard"]
            for b in row}


def test_claude_on_own_without_a_saved_key_says_none_is_saved(cl_relay, tg, book):
    book.set_claude("anna", mode="own")
    cl_relay.route(msg(ANNA, "/claude", 110))
    text = said(tg, ANNA)[-1]["text"]
    assert text == texts.t("cl_now_own_none")
    assert "…" not in text and "{last4}" not in texts.EN["cl_now_own_none"]


def test_claude_buttons_follow_the_guests_language(cl_relay, tg, book, keys, monkeypatch,
                                                  tmp_path):
    """In another language (a synthetic one, tests/pseudo_locale.py) the buttons are in it too."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
    import pseudo_locale as px
    px.use(monkeypatch, tmp_path, texts.EN, "xx")
    keys.put("anna", "api", KEY)
    book.set_claude("anna", mode="own", owner_mode="owner_key")
    cl_relay.route(msg(ANNA, "/claude", 111))
    kb = _claude_keyboard(tg)
    assert kb == {"cl:own_key": px.pseudo(texts.EN["btn_cl_own_key"]),
                  "cl:own_sub": px.pseudo(texts.EN["btn_cl_own_sub"]),
                  "cl:back": px.pseudo(texts.EN["btn_cl_back_key"])}


@pytest.mark.parametrize("owner_mode,key", [("owner_key", "btn_cl_back_key"),
                                            ("owner_sub", "btn_cl_back_sub")])
def test_back_button_names_where_it_goes(cl_relay, tg, book, keys, owner_mode, key):
    keys.put("anna", "api", KEY)
    book.set_claude("anna", mode="own", owner_mode=owner_mode)
    cl_relay.route(msg(ANNA, "/claude", 112))
    assert _claude_keyboard(tg)["cl:back"] == texts.t(key)


def test_back_button_labels():
    assert texts.EN["btn_cl_back_key"] == "Back to the owner's key"
    assert texts.EN["btn_cl_back_sub"] == "Back to the owner's subscription"
    labels = [texts.EN[k] for k in ("btn_cl_back_key", "btn_cl_back_sub", "btn_cl_own_key",
                                    "btn_cl_own_sub")]
    assert len(set(labels)) == 4
