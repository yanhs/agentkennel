"""Nothing behind a guest's address (the sandbox is switched off): a bare 502 told a person
nothing (seen 24.12.2026). A real Caddy with a dead port must say it in words, naming nobody."""
import http.server
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import caddyconf as cc  # noqa: E402
from test_caddyconf import ENTRY, HOST, NO_CADDY, caddy_bin  # noqa: E402

pytestmark = pytest.mark.skipif(not caddy_bin(), reason=NO_CADDY)
PERSON = "text/html,application/xhtml+xml,*/*;q=0.8"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def serve(tmp_path):
    """serve(upstream port, **render_site's arguments) -> ask(path, accept)."""
    running = []

    def start(upstream, **kw):
        port = free_port()
        text = cc.render_site(HOST, "127.0.0.1", upstream, **kw)
        assert f"\n{HOST} {{" in text
        conf = tmp_path / "Caddyfile"
        conf.write_text("{\n\tadmin off\n}\n" + text.replace(f"\n{HOST} {{", f"\nhttp://127.0.0.1:{port} {{"))
        p = subprocess.Popen([caddy_bin(), "run", "--config", str(conf), "--adapter", "caddyfile"],
                             stdout=subprocess.DEVNULL, stderr=(tmp_path / "log").open("w"))
        running.append(p)
        for _ in range(100):
            with socket.socket() as c:
                if c.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.1)
        else:
            raise AssertionError((tmp_path / "log").read_text()[-800:])

        def ask(path="/", accept=PERSON):
            req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", headers={"Accept": accept})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status, r.read().decode(), r.headers
            except urllib.error.HTTPError as e:
                return e.code, e.read().decode(), e.headers
        return ask

    yield start
    for p in running:
        p.terminate()
        p.wait(10)


@pytest.mark.parametrize("entry, words", [(ENTRY, "sandbox is switched off"), (None, "site is not running")],
                         ids=["dashboard", "published site"])
def test_a_person_reads_that_it_is_off(serve, entry, words):
    ask = serve(free_port(), entry=entry)
    for path in ("/", "/login", "/any/page?x=1"):
        code, body, h = ask(path)
        assert code == 502 and words in body, (path, code, body[:80])
        assert h["Content-Type"].startswith("text/html") and h["Cache-Control"] == "no-store"
        assert 'http-equiv="refresh"' in body              # comes back by itself once it is on


def test_the_page_names_nobody(serve):
    _, body, _ = serve(free_port(), entry=ENTRY)()
    words = re.sub(r"<[^>]+>", " ", body).lower()
    for told in ("anna", "example", "agentkennel", "guest", "owner", "127.0.0.1"):
        assert told not in words, told


def test_programs_still_get_a_bare_error(serve):
    code, body, _ = serve(free_port(), entry=ENTRY)("/api/library", "*/*")
    assert code == 502 and body == ""


def test_the_sandboxs_own_502_is_passed_on_as_it_is(serve):
    class App(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(502)
            self.end_headers()
            self.wfile.write(b"the app's own words")

        def log_message(self, *a):
            pass
    app = http.server.ThreadingHTTPServer(("127.0.0.1", 0), App)
    threading.Thread(target=app.serve_forever, daemon=True).start()
    try:
        code, body, _ = serve(app.server_address[1], entry=ENTRY)()
        assert code == 502 and body == "the app's own words"
    finally:
        app.shutdown()
