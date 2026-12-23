"""First run: only the holder of the setup link may set the dashboard password.

29.10.2026: with no password yet, /login showed "Set a password" to ANYONE, and the first
POST owned the dashboard (a shell with your sudo). A fresh sslip.io certificate lands in
the public certificate logs within minutes, and bots read those logs — the window between
the install and your first visit was enough. Now the password can be set only through
/login?setup=<token>: a random token kept next to the passfile (<passfile>.setup, 0600),
printed by the installer / the container's log (`status_server.py --setup-link`), and
deleted once the password is set.
"""
import http.client
import importlib
import os
import stat
import subprocess
import sys
import threading
import urllib.parse
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture
def srv(tmp_path, monkeypatch):
    monkeypatch.setenv("AGENTKENNEL_PASSFILE", str(tmp_path / ".dashpass"))
    monkeypatch.setenv("AGENTKENNEL_AUTH_SECRET", str(tmp_path / ".secret"))
    sys.modules.pop("status_server", None)
    m = importlib.import_module("status_server")
    monkeypatch.setattr(m, "HTPASSWD_FILE", str(tmp_path / "none"))
    s = ThreadingHTTPServer(("127.0.0.1", 0), m.AuthHandler)
    port = s.server_address[1]
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def req(method, path, form=None):
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        body = urllib.parse.urlencode(form).encode() if form is not None else None
        hdrs = {"Content-Type": "application/x-www-form-urlencoded"} if body else {}
        c.request(method, path, body=body, headers=hdrs)
        r = c.getresponse()
        data = r.read().decode()
        c.close()
        return r, data

    yield m, req, tmp_path
    s.shutdown()
    sys.modules.pop("status_server", None)


def _token(m):
    link = m.setup_link_path()
    assert link.startswith("/login?setup=")
    return link.split("=", 1)[1]


def test_login_without_the_link_does_not_offer_the_setup_form(srv):
    m, req, _ = srv
    r, body = req("GET", "/login")
    assert r.status == 403
    assert 'name="pass2"' not in body
    assert "setup link" in body and "--setup-link" in body     # says where to get it


def test_post_without_the_token_cannot_set_the_password(srv):
    m, req, _ = srv
    r, _ = req("POST", "/login", {"pass": "attacker-1", "pass2": "attacker-1"})
    assert r.status == 403 and r.getheader("Set-Cookie") is None
    assert not m._pw_is_set()
    r, _ = req("POST", "/login", {"pass": "attacker-1", "pass2": "attacker-1", "setup": "guess"})
    assert r.status == 403 and not m._pw_is_set()


def test_the_link_shows_the_form_and_sets_the_password_once(srv):
    m, req, tmp = srv
    tok = _token(m)
    r, body = req("GET", "/login?setup=" + tok)
    assert r.status == 200 and 'name="pass2"' in body
    assert f'name="setup" value="{tok}"' in body              # carried into the POST
    r, _ = req("POST", "/login", {"pass": "owner-password-1", "pass2": "owner-password-1", "setup": tok})
    assert r.status == 302 and r.getheader("Set-Cookie")
    assert m._pw_is_set() and m._pw_verify("owner-password-1")
    assert not (tmp / ".dashpass.setup").exists()              # the link is spent
    assert m.setup_link_path() == ""
    r, body = req("GET", "/login?setup=" + tok)                # now an ordinary login
    assert 'name="pass2"' not in body


def test_a_mismatch_keeps_the_token_in_the_form(srv):
    m, req, _ = srv
    tok = _token(m)
    r, body = req("POST", "/login", {"pass": "owner-password-1", "pass2": "other", "setup": tok})
    assert "must match" in body and f'name="setup" value="{tok}"' in body
    assert not m._pw_is_set()


def test_the_token_is_stable_private_and_unguessable(srv):
    m, _, tmp = srv
    a = _token(m)
    assert _token(m) == a                                      # same link until used
    f = tmp / ".dashpass.setup"
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600
    assert len(a) >= 24


def test_no_link_once_a_password_is_set(srv):
    m, req, tmp = srv
    m._pw_store("pw-123456")
    assert m.setup_link_path() == ""
    assert not (tmp / ".dashpass.setup").exists()
    r, body = req("GET", "/login")
    assert r.status == 200 and 'name="pass2"' not in body       # the normal login


def test_cli_prints_the_link(tmp_path):
    env = dict(os.environ, AGENTKENNEL_PASSFILE=str(tmp_path / ".dashpass"),
               AGENTKENNEL_AUTH_SECRET=str(tmp_path / ".secret"),
               AGENTKENNEL_HTPASSWD=str(tmp_path / "none"))   # no legacy nginx login here
    p = subprocess.run([sys.executable, str(ROOT / "status_server.py"), "--setup-link"],
                       env=env, capture_output=True, text=True, timeout=20)
    assert p.returncode == 0, p.stderr
    tok = (tmp_path / ".dashpass.setup").read_text().strip()
    assert p.stdout.strip() == "/login?setup=" + tok
    (tmp_path / ".dashpass").write_text("x$y")                 # password set → no link
    p = subprocess.run([sys.executable, str(ROOT / "status_server.py"), "--setup-link"],
                       env=env, capture_output=True, text=True, timeout=20)
    assert p.returncode == 1 and p.stdout.strip() == ""


def test_installer_counts_a_fresh_403_login_as_up():
    # a fresh install answers /login with 403 (waiting for the setup link): the installer's
    # health and certificate checks must take that as "up", or every install dies at the end
    src = (ROOT / "install.sh").read_text()
    for fn in ("wait_healthy()", "wait_cert()"):
        body = src.split(fn, 1)[1].split("\n}\n", 1)[0]
        case = [l for l in body.splitlines() if 'case "$code" in' in l]
        assert case and "403" in case[0], fn


def test_container_log_line_holds_only_the_real_link():
    # README/tests grep `/login?setup=…` from `docker compose logs`: an example link in the
    # message would be grabbed instead of the real one
    src = (ROOT / "docker" / "entrypoint.sh").read_text()
    assert src.count("/login?setup=") == 0 and "--setup-url" in src           # the whole link (02.11.2026)


# At least 6 characters, when it is set and when it is changed (owner 22.12.2026: "nobody
# asks for twelve"; v2.8.7 and v2.8.8 did).
def test_a_short_password_is_not_set(srv):
    m, req, _ = srv
    tok = _token(m)
    r, body = req("POST", "/login", {"pass": "five5", "pass2": "five5", "setup": tok})
    assert "6" in body and "12" not in m.new_password_problem("five5", "five5") and not m._pw_is_set()
    r, _ = req("POST", "/login", {"pass": "sixsix", "pass2": "sixsix", "setup": tok})
    assert r.status == 302 and m._pw_verify("sixsix")


def test_the_same_rule_for_a_changed_password(srv):
    m, _, _ = srv
    assert m.new_password_problem("five5", "five5")
    assert m.new_password_problem("sixsix", "sixsiz")
    assert m.new_password_problem("sixsix", "sixsix") == ""


def test_a_password_shorter_than_the_minimum_still_logs_in(srv):
    """The minimum is for setting a password, never for using one: an owner whose password
    was set under another rule must not be locked out of his own server."""
    m, req, _ = srv
    m._pw_store("pw-12")                                       # 5 characters, set earlier
    r, _ = req("POST", "/login", {"user": "admin", "pass": "pw-12"})
    assert r.status == 302 and r.getheader("Set-Cookie"), r.status
    r, _ = req("POST", "/login", {"user": "admin", "pass": "pw-13"})
    assert r.status != 302 or not r.getheader("Set-Cookie")   # a wrong one still fails


def _age(tmp_path, seconds):
    f = tmp_path / ".dashpass.setup"
    t = f.stat().st_mtime - seconds
    os.utime(f, (t, t))


def test_an_expired_link_sets_nothing_and_a_request_never_makes_a_new_one(srv):
    m, req, tmp = srv
    tok = _token(m)
    _age(tmp, 24 * 3600 + 5)
    r, page = req("GET", f"/login?setup={tok}")
    assert r.status == 403 and "24 hours" in page
    r, _ = req("POST", "/login", {"setup": tok, "pass": "longenough", "pass2": "longenough"})
    assert r.status == 403 and not (tmp / ".dashpass").exists()
    assert (tmp / ".dashpass.setup").read_text().strip() == tok
    new = _token(m)                          # printed again: a new one, and it works
    assert new != tok
    assert req("GET", f"/login?setup={new}")[0].status == 200


def test_printing_the_link_again_gives_it_another_day(srv):
    m, req, tmp = srv
    tok = _token(m)
    _age(tmp, 20 * 3600)
    assert _token(m) == tok
    _age(tmp, 20 * 3600)
    assert req("GET", f"/login?setup={tok}")[0].status == 200
