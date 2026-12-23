"""Limit failed logins per visitor (owner 25.11.2026: the panel's password could be guessed
endlessly, and behind it are terminals with full power over the server).

MAX_FAILS wrong passwords within WINDOW seconds -> that address is refused for BANS seconds
without its password being checked. Whoever goes on after a ban is refused for longer each
time (BANS). One address gets about 120 tries a day at most, whether it runs into the bans
(5, then an hour) or stays just under them (4 an hour); with a 15-minute window the patient
one had 384.
Kept in memory: a restart forgets it. Other visitors are never affected, so a stranger can't lock the owner out from
another address."""
import ipaddress
import sys
import threading
import time

MAX_FAILS = 5
WINDOW = 3600
BANS = (15 * 60, 3600)     # the first ban, any later one in a row
REMEMBER = 24 * 3600       # this long after a ban ended, the next one is a first again
MAX_KEYS = 10_000          # memory bound against a flood of addresses


# Cloudflare's own addresses (cloudflare.com/ips). A dashboard behind it sees one of these for
# everybody: without a look at the visitor's own address, one guesser would lock out the owner.
CLOUDFLARE = [ipaddress.ip_network(n) for n in (
    "103.21.244.0/22 103.22.200.0/22 103.31.4.0/22 104.16.0.0/13 104.24.0.0/14 "
    "108.162.192.0/18 131.0.72.0/22 141.101.64.0/18 162.158.0.0/15 172.64.0.0/13 "
    "173.245.48.0/20 188.114.96.0/20 190.93.240.0/20 197.234.240.0/22 198.41.128.0/17 "
    "2400:cb00::/32 2405:8100::/32 2405:b500::/32 2606:4700::/32 2803:f800::/32 "
    "2a06:98c0::/29 2c0f:f248::/32").split()]


def _ip(text):
    try:
        return ipaddress.ip_address(text.strip())
    except ValueError:
        return None


def _internal(ip):
    return ip.is_private or ip.is_loopback or ip.is_link_local


def client_key(peer, forwarded_for, cf_connecting_ip=""):
    """Whose attempt it is: _last_hop(), and when that is Cloudflare, the visitor it names in
    CF-Connecting-IP (from anyone else that header is just a claim, and is ignored)."""
    hop = _last_hop(peer, forwarded_for)
    ip, named = _ip(hop or ""), _ip(cf_connecting_ip or "")
    if ip is not None and named is not None and any(ip in net for net in CLOUDFLARE):
        return str(named)
    return hop


def _last_hop(peer, forwarded_for):
    """The visitor's address. A public TCP peer IS the visitor (its own X-Forwarded-For could
    say anything). Behind our own proxy (loopback/private peer) the proxy appended the
    visitor to X-Forwarded-For: take it from the right, skipping internal hops (a sandbox's
    own Caddy behind the host's). Nothing usable -> the peer."""
    peer_ip = _ip(peer or "")
    if peer_ip is None or not _internal(peer_ip):
        return peer
    for part in reversed((forwarded_for or "").split(",")):
        ip = _ip(part)
        if ip is not None and not _internal(ip):
            return str(ip)
    return peer


class LoginGuard:
    def __init__(self, max_fails=MAX_FAILS, window=WINDOW, bans=BANS, clock=time.time,
                 max_keys=MAX_KEYS):
        self.max_fails, self.window, self.bans = max_fails, window, bans
        self.clock, self.max_keys = clock, max_keys
        self._fails = {}      # key -> [timestamps within the window]
        self._banned = {}     # key -> banned until
        self._record = {}     # key -> (bans so far, when the last one ends)
        self._lock = threading.Lock()

    def banned_for(self, key):
        """Seconds left of this visitor's ban, 0 if none."""
        with self._lock:
            until = self._banned.get(key, 0)
            left = until - self.clock()
            if left <= 0:
                self._banned.pop(key, None)
                return 0
            return int(left) + 1

    def failed(self, key):
        """Count a wrong password; True when this one starts a ban."""
        with self._lock:
            now = self.clock()
            recent = [t for t in self._fails.get(key, []) if now - t < self.window]
            recent.append(now)
            if len(recent) >= self.max_fails:
                self._fails.pop(key, None)
                n, ended = self._record.pop(key, (0, 0))
                n = 0 if now - ended > REMEMBER else n
                ban = self.bans[min(n, len(self.bans) - 1)]
                self._banned[key] = now + ban
                self._record[key] = (n + 1, now + ban)
                self._trim()
                print(f"[login-guard] {key}: {len(recent)} failed logins, refused for "
                      f"{ban // 60} min", file=sys.stderr, flush=True)
                return True
            self._fails[key] = recent
            self._trim()
            return False

    def succeeded(self, key):
        with self._lock:
            self._fails.pop(key, None)
            self._record.pop(key, None)

    def size(self):
        with self._lock:
            return max(len(self._fails) + len(self._banned), len(self._record))

    def _trim(self):
        # drop the oldest entries first (dicts keep insertion order); bans are kept longest
        while len(self._fails) + len(self._banned) > self.max_keys and self._fails:
            self._fails.pop(next(iter(self._fails)))
        while len(self._banned) > self.max_keys:
            self._banned.pop(next(iter(self._banned)))
        while len(self._record) > self.max_keys:
            self._record.pop(next(iter(self._record)))
