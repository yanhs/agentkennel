"""Settings of the guests module and the owner's alert channel.

Settings live in ``guests/.env`` (KEY=VALUE lines, see ``.env.example``; another file:
GUESTS_ENV_FILE). A key set in the process environment wins over the file. Read on every
call, so a changed .env is picked up without a restart of the command that reads it.

    GUESTS_DOMAIN      dashboards at sb-<guest>.<domain>, files at sbx.<domain>,
                       sites at <site>-<guest>.<domain>
    GUEST_BOT_TOKEN    the shared guest bot (only the host's Telegram turnstile holds it)
    OWNER_TG_ID        your Telegram id: invitations and alerts go there
    SERVER_IP          this server's public IPv4 (DNS records point here); else detected
    CF_TOKEN_FILE      Cloudflare API token file for DNS (default ~/.cf_token)
    CF_ZONE            the Cloudflare zone (default: GUESTS_DOMAIN)
    GUESTS_NOTIFY_CMD  how to tell the owner something: a bash command, the text is "$1"
                       (default: a message from the guest bot to OWNER_TG_ID)
    GUEST_IMAGE        the sandbox image (default agentkennel-guest:<AgentKennel version>)
    GUESTS_LANG        language of everything guests and the owner read: en (default), or
                       a code with its file <GUESTS_LOCALE_DIR>/<code>.json (texts.py)
    GUESTS_LOCALE_DIR  where language files are (default guests/locale/, not in git)
    GUESTS_WEB         nginx | caddy: which web server carries the guests' addresses
                       (default: the server decides, see webchoice.py)
    GUESTS_FILES_PORT  publicfiles.py's port on 127.0.0.1 (sbx.<domain>/f/ behind Caddy;
                       default 8795)
    GUESTS_CADDY_ADMIN Caddy's admin API (default http://localhost:2019)
    GUESTS_CERT_WAIT   seconds to wait for Caddy's certificate of a new name (default 120)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable, Dict, Mapping, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))   # the checkout: envcompat.py
import envcompat  # noqa: E402  (AGENTKENNEL_*, then the old AGENTDECK_*)
import tg_bots  # noqa: E402
KEYS = ("GUESTS_DOMAIN", "GUEST_BOT_TOKEN", "OWNER_TG_ID", "SERVER_IP", "CF_TOKEN_FILE",
        "CF_ZONE", "GUESTS_NOTIFY_CMD", "GUEST_IMAGE", "GUESTS_LANG", "GUESTS_LOCALE_DIR",
        "GUESTS_WEB", "GUESTS_FILES_PORT", "GUESTS_CADDY_ADMIN", "GUESTS_CERT_WAIT")
# Cloudflare answers "error 1010" to Python-urllib's own User-Agent
USER_AGENT = "AgentKennel-guests/2.0 (+https://github.com/yanhs/agentkennel)"


def env_file() -> Path:
    return Path(os.environ.get("GUESTS_ENV_FILE") or HERE / ".env")


def parse(text: str) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or not key.replace("_", "").isalnum():
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        out[key] = value
    return out


def load(path: Optional[Path] = None, environ: Optional[Mapping[str, str]] = None) -> Dict[str, str]:
    """The module's settings: the file, then the process environment on top."""
    path = Path(path) if path is not None else env_file()
    environ = os.environ if environ is None else environ
    try:
        settings = parse(path.read_text(encoding="utf-8"))
    except OSError:
        settings = {}
    for key in KEYS:
        if environ.get(key):
            settings[key] = environ[key]
    return settings


def get(key: str, default: Optional[str] = None) -> Optional[str]:
    value = load().get(key)
    return value if value else default


def caddy_sites_dir() -> Path:
    """Where the guests' Caddy site blocks live: <AgentKennel>/.sessions/caddy-sites
    (install.sh points agentkennel-caddy's AGENTKENNEL_CADDY_SITES at <it>/*.caddy)."""
    return HERE.parent / ".sessions" / "caddy-sites"


def address_of(name: str, registry: Mapping) -> str:
    """The guest's own address name (registry "address", set by `guestctl address`),
    else its name: what people see in sb-<address>.<domain> and <site>-<address>.<domain>."""
    return (registry.get(name) or {}).get("address") or name


def dashboard_host(name: str, registry: Mapping) -> str:
    return f"sb-{address_of(name, registry)}.{domain()}"


def domain(settings: Optional[Mapping[str, str]] = None) -> str:
    """GUESTS_DOMAIN, lower-case, without a scheme, slashes or outer dots ("" if unset)."""
    raw = (settings if settings is not None else load()).get("GUESTS_DOMAIN") or ""
    raw = raw.strip().lower()
    for scheme in ("https://", "http://"):
        if raw.startswith(scheme):
            raw = raw[len(scheme):]
    return raw.split("/", 1)[0].strip(".")


def _post(url: str, data: Dict, timeout: float) -> Dict:
    req = urllib.request.Request(url, data=urllib.parse.urlencode(data).encode(),
                                 headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read() or b"{}")


def admin_bot_conf() -> Path:
    """AgentKennel's own Telegram settings ("Your bot"): <AgentKennel>/.sessions/telegram.json."""
    return Path(envcompat.get("TG_CONF")
                or Path(__file__).resolve().parent.parent / ".sessions" / "telegram.json")


def _admin_bot(path: Optional[Path] = None) -> Optional[Dict]:
    try:
        cfg = json.loads(Path(path or admin_bot_conf()).read_text())
    except (OSError, ValueError):
        return None
    # (the main bot's token may be in .env while the notifications bot is set on the page)
    if isinstance(cfg, dict) and (cfg.get("notify_token") or cfg.get("token")) and cfg.get("owner"):
        return cfg
    return None


def _bridge_token(owner: str) -> str:
    """The main bot's token when a systemd service runs the bridge: it is in AgentKennel's .env."""
    try:
        conf = parse((HERE.parent / ".env").read_text())
    except OSError:
        return ""
    return conf.get("TG_BRIDGE_TOKEN") or "" if conf.get("TG_BRIDGE_OWNER") == str(owner) else ""


def notify_owner(text: str, settings: Optional[Mapping[str, str]] = None,
                 run: Callable = subprocess.run, post: Callable = _post,
                 admin_conf: Optional[Path] = None) -> None:
    """Tell the owner: GUESTS_NOTIFY_CMD if set, else the owner's own bot (AgentKennel's
    Telegram page, when its owner is OWNER_TG_ID; its notifications bot when one is set
    there), else the guest bot -> OWNER_TG_ID. A bot that doesn't take it is stood in for by
    the next one. Raises when none did (the callers log it; a guest's request never waits on it)."""
    s = load() if settings is None else settings
    cmd = s.get("GUESTS_NOTIFY_CMD")
    if cmd:
        r = run(["bash", "-c", cmd, "_", text], timeout=30, capture_output=True)
        if r.returncode != 0:
            raise RuntimeError(f"GUESTS_NOTIFY_CMD exit {r.returncode}")
        return
    token, owner = s.get("GUEST_BOT_TOKEN"), s.get("OWNER_TG_ID")
    admin = _admin_bot(admin_conf)
    bots, note = [token], None
    if owner and admin and str(admin.get("owner")) == str(owner):
        # the admin's own bot (decision 27.10.2026), or its notifications bot (12.11.2026)
        note = admin.get("notify_token")
        bots = [note, admin.get("token") or _bridge_token(owner), token]
    bots = [t for t in bots if t]
    if not (bots and owner):
        raise RuntimeError("nowhere to send: set GUEST_BOT_TOKEN + OWNER_TG_ID "
                           "(or GUESTS_NOTIFY_CMD) in guests/.env")
    names = {token: "guests' bot", **({b: "main" for b in bots if b not in (note, token)}), note: "notify"}
    for n, tok in enumerate(bots):
        try:
            post(f"https://api.telegram.org/bot{tok}/sendMessage",
                 {"chat_id": owner, "text": text}, timeout=30)
        except (OSError, ValueError):
            tg_bots.sent(names[tok], "guests", False)
            if tok == note:
                tg_bots.answered("notify", False)
            if n == len(bots) - 1:
                raise
            continue
        tg_bots.sent(names[tok], "guests", True)
        if tok == note:
            tg_bots.answered("notify", True)
        return
