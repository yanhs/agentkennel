"""Where AgentKennel's own servers listen, and how its programs reach them.

A server install (install.sh, start.sh) sets AGENTKENNEL_RUN to a folder only the panel's
user can enter (<install>/.sessions/run, mode 0700): every server listens on a Unix socket
there, and another account on the same machine finds no door past the login. Without the
variable (Docker, where the container is the wall, and installs whose services are from
before) they listen on 127.0.0.1 ports as they always did."""
from __future__ import annotations

import errno
import http.client
import os
import socket
import urllib.parse
import urllib.request
from pathlib import Path

import envcompat

PORTS = {"api": 3011, "live": 3014, "buffer": 3045, "login": 3046, "paste": 3047,
         "tasks": 9308, "sess": 3031, "caddy": 2019}
# Connections that may wait to be accepted. Python's own 5 is less than one page load opens at once, and
# a full Unix socket refuses instead of making the caller wait: Caddy answers 502.
QUEUE = 512
DEFAULT_RUN = Path(__file__).resolve().parent / ".sessions" / "run"


def run_dir():
    """The sockets' folder this program was told to use, or None (ports)."""
    d = envcompat.get("RUN")
    return Path(d) if d else None


def no_socket_why(install_dir) -> str:
    """Why no socket can be in that install's folder, "" when one can (install.sh's ports_why
    has the same rule and the same words)."""
    r = os.path.join(str(install_dir), ".sessions", "run")
    if len(os.fsencode(r)) > 90:
        return "its folder's path is too long"
    return "its folder's path has a space in it" if any(c.isspace() for c in r) else ""


def make_run_dir(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    if d.stat().st_mode & 0o077:
        d.chmod(0o700)
    return d


def sock(name: str):
    """That server's socket, when there is one; a program started without the variable (a
    terminal, a cron job) finds the usual folder by itself."""
    d = run_dir()
    if d:
        return d / f"{name}.sock"
    s = DEFAULT_RUN / f"{name}.sock"
    try:
        return s if s.is_socket() else None
    except OSError:
        return None


def _alive(path) -> bool:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
        c.settimeout(2)
        try:
            c.connect(str(path))
            return True
        except OSError:
            return False


def server(cls, name: str, handler, port=None):
    """An http.server of class `cls`, on the socket or on 127.0.0.1:port."""
    d = run_dir()
    if not d:
        OnPort = type(cls.__name__, (cls,), {"request_queue_size": QUEUE})
        return OnPort(("127.0.0.1", PORTS[name] if port is None else port), handler)
    path = make_run_dir(d) / f"{name}.sock"

    class OnSocket(cls):
        address_family = socket.AF_UNIX
        request_queue_size = QUEUE

        def server_bind(self):
            if _alive(self.server_address):             # as a port in use would say
                raise OSError(errno.EADDRINUSE, f"already served: {self.server_address}")
            try:
                os.unlink(self.server_address)          # left by the run before
            except FileNotFoundError:
                pass
            self.socket.bind(self.server_address)
            os.chmod(self.server_address, 0o600)
            self.server_name, self.server_port = "localhost", 0

        def get_request(self):
            conn, _ = self.socket.accept()
            return conn, ("127.0.0.1", 0)               # the proxy on this machine, as before

    OnSocket.__name__ = cls.__name__
    return OnSocket(str(path), handler)


class _Connection(http.client.HTTPConnection):
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self._path = str(path)

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._path)


class _UnixHandler(urllib.request.HTTPHandler):       # in place of urllib's own
    def __init__(self, path):
        super().__init__()
        self._path = path

    def http_open(self, req):
        req.add_unredirected_header("Host", "127.0.0.1")        # what Caddy's admin API expects on a socket
        return self.do_open(lambda host, timeout=30, **k: _Connection(self._path, timeout), req)


def urlopen(url, timeout=30):
    """urllib's urlopen; a url (or Request) of one of our own ports goes to its socket when
    there is one. Same errors, same answers."""
    full = url.full_url if isinstance(url, urllib.request.Request) else url
    u = urllib.parse.urlsplit(full)
    if u.scheme == "http" and u.hostname in ("127.0.0.1", "localhost"):
        name = next((n for n, p in PORTS.items() if p == u.port), "")
        path = sock(name) if name else None
        if path:
            return urllib.request.build_opener(urllib.request.ProxyHandler({}), _UnixHandler(path)).open(url, timeout=timeout)
    return urllib.request.urlopen(url, timeout=timeout)
