"""The Telegram bridge from the dashboard: its settings file, start/stop/autostart and calls
to Telegram. The questions and notifications bots: telegram_bots.py; the page: telegram_page.py.

Part of status_server (the facade re-exports every name here)."""

import http.client
import json
import subprocess
import os
import urllib.error
import urllib.parse
import urllib.request
import envcompat
import tg_bots

from backend import _HERE


# ── Telegram bridge: configure + start/stop from the dashboard ────────────────
TG_CONF = os.path.join(_HERE, ".sessions", "telegram.json")
TG_PID = os.path.join(_HERE, ".sessions", "tg_bridge.pid")
TG_SCRIPT = os.path.join(_HERE, "tg_bridge.py")


def tg_load():
    return tg_bots.load(TG_CONF)


def tg_save(cfg):
    tg_bots.save(cfg, TG_CONF)


TG_SYSTEMD_UNIT = os.environ.get("TG_SYSTEMD_UNIT", "claude-tg-bridge")


def tg_systemd_active():
    """The bridge runs as a systemd user service on this server (not started by
    this page): then the page must neither report it stopped nor start a second
    one on the same token (two pollers fight over Telegram updates)."""
    try:
        r = subprocess.run(["systemctl", "--user", "is-active", TG_SYSTEMD_UNIT],
                           capture_output=True, text=True, timeout=5)
        return r.stdout.strip() == "active"
    except (OSError, subprocess.SubprocessError):
        return False


def tg_running():
    try:
        pid = int(open(TG_PID).read().strip())
        # the number alone is not enough: the file outlives a sandbox, and in the next one
        # another program has that number (the bridge then never started again)
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return pid if os.path.basename(TG_SCRIPT).encode() in f.read() else 0
    except (OSError, ValueError):
        return 0


def tg_stop():
    pid = tg_running()
    if pid:
        try:
            os.kill(pid, 15)
        except OSError:
            pass
    try:
        os.remove(TG_PID)
    except OSError:
        pass


def tg_start(token, owner):
    tg_stop()
    os.makedirs("/work/tg-uploads", exist_ok=True)
    env = {**os.environ, "TG_BRIDGE_TOKEN": token, "TG_BRIDGE_OWNER": str(owner),
           "TG_FILES_DIR": "/work/tg-uploads", "TG_FILES_URL": "",
           "TG_AGENT_CWD": envcompat.get("WORKDIR", "/work")}
    try:
        p = subprocess.Popen(["python3", TG_SCRIPT], env=env, cwd=_HERE,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        open(TG_PID, "w").write(str(p.pid))
        return True
    except Exception:
        return False


def tg_autostart():
    """Called at startup: if the bridge was configured + enabled, bring it back up."""
    cfg = tg_load()
    if tg_systemd_active():
        return
    if cfg.get("enabled") and cfg.get("token") and cfg.get("owner") and not tg_running():
        tg_start(cfg["token"], cfg["owner"])


def tg_action(action, token, owner):
    """Start/stop from the setup page; refused when systemd owns the bridge."""
    if tg_systemd_active():
        return (f"The bot is managed by the systemd service {TG_SYSTEMD_UNIT} on this "
                "server — nothing changed here.")
    if action == "stop":
        tg_stop()
        cfg = tg_load(); cfg["enabled"] = False; tg_save(cfg)
        return "Bot stopped."
    cfg = tg_load()
    token, owner = token or cfg.get("token") or "", str(owner or cfg.get("owner") or "")
    if not token or not owner:
        return tg_bots.Refused("Enter both the bot token and your Telegram user id.")
    if not owner.isdigit():
        return tg_bots.Refused("Your Telegram user id is a number, not a @name: @userinfobot tells you it.")
    relay = tg_api_base()                # behind a relay the token is a pass: any shape
    why = tg_refusal("main", token, cfg, any_shape=bool(relay))
    if why:
        return tg_bots.Refused(why)
    ok, why = tg_call(token, "getMe", {}, relay)
    if not ok and tg_autherror(why):
        return tg_bots.Refused("Not saved. " + tg_explain(why))
    tg_save({**cfg, "token": token, "owner": owner, "enabled": True})   # keeps the other two bots
    if not tg_start(token, owner):
        return tg_bots.Refused("Could not start the bot — check the container logs.")
    if not ok:
        return f"Bot started, but the token is not checked: {tg_explain(why)}"
    return "Bot started — open Telegram and message it."


def tg_api_base():
    """The main bot's Bot API relay, if it has one (the bridge's TG_BRIDGE_API_BASE)."""
    return os.environ.get("TG_BRIDGE_API_BASE", "").rstrip("/")


def tg_call(token, method, data, base=""):
    """One Bot API call: (ok, why not). The token is in the address: never in `why`."""
    try:
        req = urllib.request.Request(f"{base or 'https://api.telegram.org'}/bot{token}/{method}",
                                     data=urllib.parse.urlencode(data).encode())
        with urllib.request.urlopen(req, timeout=15) as resp:
            return bool(json.loads(resp.read() or b"{}").get("ok")), ""
    except urllib.error.HTTPError as e:
        try:
            why = json.loads(e.read() or b"{}").get("description") or f"HTTP {e.code}"
        except (ValueError, OSError, AttributeError):
            why = f"HTTP {e.code}"
    except (OSError, ValueError, http.client.HTTPException) as e:
        why = str(e) or type(e).__name__
    return False, str(why).replace(token, "…")


def tg_send(token, chat, text, base=""):
    """One sendMessage: (ok, Telegram's description when it refused)."""
    return tg_call(token, "sendMessage", {"chat_id": chat, "text": text}, base)


def tg_autherror(why):
    """Telegram knows no such token (not: "could not be reached")."""
    return why.strip().lower() in ("unauthorized", "not found") or why in ("HTTP 401", "HTTP 404")


def tg_explain(why):
    """Telegram's refusal in words that say what to do."""
    low = why.lower()
    if tg_autherror(why):
        return f"Telegram doesn't know this token ({why}). Copy it again from @BotFather."
    if "initiate" in low or "chat not found" in low or "blocked" in low:
        return (f"The bot may not write to you yet ({why}). Open it in Telegram, press Start and try "
                "again; if you did, check your user id.")
    return f"Telegram could not be asked ({why}). Try again in a minute."


# used only inside functions, defined in modules that import this one
from backend.telegram_bots import tg_refusal  # noqa: E402
from backend.telegram_page import tg_render  # noqa: E402,F401
