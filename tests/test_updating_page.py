"""While the panel is down for an update (up to 90 s before a rollback), a page opened anew was
an empty 502 (seen 23.12.2026). A real Caddy with nothing behind it has to say what is going on."""
import os
import shutil
import socket
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
CADDY = shutil.which("caddy")


@pytest.fixture(params=["Caddyfile", "docker/Caddyfile"])
def proxy(request, tmp_path):
    if not CADDY:
        pytest.skip("no caddy here")
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    text = (REPO / request.param).read_text().replace("root * /app/web", f"root * {REPO}/web")
    text = text.replace("root * web", f"root * {REPO}/web").replace("127.0.0.1:30", "127.0.0.1:1")    # nobody there
    if "\n\tadmin " not in text:
        text = text.replace("{\n", "{\n\tadmin off\n", 1)
    conf = tmp_path / "Caddyfile"
    conf.write_text(text)
    p = subprocess.Popen([CADDY, "run", "--config", str(conf), "--adapter", "caddyfile"],
                         stdout=subprocess.DEVNULL, stderr=(tmp_path / "log").open("w"),
                         env={**os.environ, "AGENTKENNEL_SITE": f":{port}", "AGENTKENNEL_CADDY_ADMIN": "off",
                              "XDG_DATA_HOME": str(tmp_path), "XDG_CONFIG_HOME": str(tmp_path)})
    for _ in range(100):
        with socket.socket() as c:
            if c.connect_ex(("127.0.0.1", port)) == 0:
                break
        time.sleep(0.1)
    else:
        p.kill()
        raise AssertionError((tmp_path / "log").read_text()[-800:])
    yield f"http://127.0.0.1:{port}"
    p.terminate()
    p.wait(10)


def ask(url, accept):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"Accept": accept}), timeout=10) as r:
            return r.status, r.read().decode(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), e.headers


def test_a_person_sees_what_is_going_on(proxy):
    for path in ("/", "/login", "/tasks/", "/sess/?arg=shell"):
        code, body, h = ask(proxy + path, "text/html,application/xhtml+xml,*/*;q=0.8")
        assert code == 502 and "Back in a minute" in body, (path, code, body[:80])
        assert 'http-equiv="refresh"' in body and h["Cache-Control"] == "no-store", path


def test_the_dashboards_own_requests_still_see_an_error(proxy):
    code, body, _ = ask(proxy + "/api/library", "*/*")
    assert code == 502 and "<html" not in body
