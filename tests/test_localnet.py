"""The panel's own servers on sockets only its user can reach (23.12.2026: they sat on
127.0.0.1 ports without a login, open to any account on the machine)."""
import json
import re
import socket
import stat
import sys
import threading
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
import localnet  # noqa: E402


class H(BaseHTTPRequestHandler):
    def do_GET(self):
        code = 404 if self.path == "/no" else 200
        body = json.dumps({"path": self.path, "peer": self.client_address[0]}).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@pytest.fixture
def run(monkeypatch, tmp_path):
    d = tmp_path / "run"
    monkeypatch.setenv("AGENTKENNEL_RUN", str(d))
    return d


def serve(name):
    s = localnet.server(ThreadingHTTPServer, name, H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


def test_served_on_a_socket_nobody_else_can_reach(run):
    s = serve("api")
    try:
        assert stat.S_IMODE(run.stat().st_mode) == 0o700
        assert stat.S_IMODE((run / "api.sock").stat().st_mode) == 0o600
        r = json.load(localnet.urlopen("http://127.0.0.1:3011/api/quota?x=1", timeout=5))
        assert r == {"path": "/api/quota?x=1", "peer": "127.0.0.1"}      # the login's rate limit reads the peer
        with pytest.raises(urllib.error.HTTPError) as e:
            localnet.urlopen("http://127.0.0.1:3011/no", timeout=5)
        assert e.value.code == 404
    finally:
        s.shutdown(), s.server_close()


def test_a_socket_left_behind_does_not_stop_the_next_start(run):
    localnet.server(ThreadingHTTPServer, "tasks", H).server_close()
    assert (run / "tasks.sock").exists()
    s = serve("tasks")
    assert localnet.urlopen("http://127.0.0.1:9308/", timeout=5).status == 200
    s.shutdown(), s.server_close()


def test_an_open_folder_is_closed(run):
    run.mkdir(mode=0o755)
    localnet.server(ThreadingHTTPServer, "live", H).server_close()
    assert stat.S_IMODE(run.stat().st_mode) == 0o700


def test_nobody_there_is_an_ordinary_error(run):
    with pytest.raises(urllib.error.URLError):
        localnet.urlopen("http://127.0.0.1:3011/", timeout=2)


def test_without_the_setting_it_is_a_port(monkeypatch, tmp_path):
    monkeypatch.delenv("AGENTKENNEL_RUN", raising=False)
    monkeypatch.setattr(localnet, "DEFAULT_RUN", tmp_path)
    with socket.socket() as c:
        c.bind(("127.0.0.1", 0))
        port = c.getsockname()[1]
    s = localnet.server(ThreadingHTTPServer, "api", H, port)
    assert s.server_address == ("127.0.0.1", port)
    s.server_close()


def test_a_program_without_the_setting_finds_the_socket(run, monkeypatch):
    s = serve("api")
    monkeypatch.delenv("AGENTKENNEL_RUN")
    monkeypatch.setattr(localnet, "DEFAULT_RUN", run)
    assert localnet.urlopen("http://127.0.0.1:3011/", timeout=5).status == 200
    s.shutdown(), s.server_close()


def test_every_upstream_of_the_caddyfile_can_be_a_socket():
    """The old address stays the default: services from before the change keep working when the
    code moves under them; new services set the variables."""
    text = (REPO / "Caddyfile").read_text()
    ups = re.findall(r"^\s*(?:reverse_proxy|forward_auth)\s+(\S+)", text, re.M)
    assert ups
    for u in ups:
        m = re.fullmatch(r"\{\$AGENTKENNEL_UP_([A-Z]+):127\.0\.0\.1:(\d+)\}", u)
        assert m and localnet.PORTS[m[1].lower()] == int(m[2]), u
    assert re.search(r"^\s*admin \{\$AGENTKENNEL_CADDY_ADMIN:localhost:2019\}", text, re.M)


def test_a_second_copy_does_not_take_the_live_socket(run):
    """An agent's terminal has the setting too: a server it starts by hand must fail, as it
    would on a port in use, and not cut the panel off."""
    s = serve("api")
    with pytest.raises(OSError):
        localnet.server(ThreadingHTTPServer, "api", H)
    assert localnet.urlopen("http://127.0.0.1:3011/", timeout=5).status == 200
    s.shutdown(), s.server_close()


@pytest.mark.parametrize("where", ["socket", "port"])
def test_a_page_load_of_connections_at_once_is_not_refused(run, monkeypatch, where):
    """One page load opens dozens of connections at once: every file asks the login server first. A
    Unix socket with a full queue refuses at once (a port makes them wait): Caddy answered 502 and a
    new install's first page came up without some of its scripts (24.12.2026)."""
    if where == "port":
        monkeypatch.delenv("AGENTKENNEL_RUN")
    s = localnet.server(ThreadingHTTPServer, "login", H, 0)         # accepts nothing yet: all of them queue
    got = []
    try:
        for _ in range(100):
            c = socket.socket(s.socket.family, socket.SOCK_STREAM)
            got.append(c)
            c.settimeout(0.5)
            c.connect(s.socket.getsockname())
    finally:
        for c in got:
            c.close()
        s.server_close()
