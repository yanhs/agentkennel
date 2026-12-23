#!/usr/bin/env python3
"""guestctl — guest sandboxes: one AgentKennel container per person.

    guestctl.py add <name> --tg <telegram id> [--limit N]   create + start, prints access (N: per week)
    guestctl.py web <name>                                   https://sb-<name>.<domain>
    guestctl.py session <name>                               the owner's login to it (JSON)
    guestctl.py disk-move <name> [--gb 20] [--image I]       an existing guest onto its own disk
    guestctl.py disk-watch                                   warn about full disks (a timer runs it)
    guestctl.py list [--json]                                who, port, state, 5-hour + weekly use
    guestctl.py limit <name> <tokens per week>               change the weekly limit (5 h: a seventh)
    guestctl.py claude <name> '<json>'                       whose Claude: mode / usd_week / notify_at (key: stdin)
    guestctl.py defaults [--set '<json>']                    defaults for new guests
    guestctl.py owner-key [--remove]                         the owner's API key (stdin), checked and saved
    guestctl.py check <name>                                 network walls from inside
    guestctl.py stop|start <name>                            pause / resume a sandbox
    guestctl.py recreate <name> [--image I] [--force]        new container, same volumes
    guestctl.py remove <name>                                remove container + pass (volumes kept)
    guestctl.py files-web                                    https://sbx.<domain> (shared files)
    guestctl.py doctor [--json]                              is everything set up?
    guestctl.py image-tag                                    the image install.sh builds

Each sandbox: docker network "sbx" (see net/sbx-firewall.sh), dashboard on
127.0.0.1:<port> only, memory/CPU/process limits, Claude and Telegram reachable only
through the host turnstiles with the guest's own pass; the only host folder mounted is
the guest's public-files folder. Settings: guests/.env (see guestenv.py, .env.example).
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import re
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE / "turnstile"))
import guestenv  # noqa: E402
import disk as guest_disk  # noqa: E402  (a guest's own fixed-size disk)
import envcompat  # noqa: E402  (on the path via guestenv: AGENTKENNEL_*, then AGENTDECK_*)
import keep  # noqa: E402  (the snapshot before a recreate)
import kept  # noqa: E402  (whose files a removed name still has)
import move  # noqa: E402
import powers  # noqa: E402
import shift  # noqa: E402
import texts  # noqa: E402
from texts import t as _t  # noqa: E402
import turnstile as ts  # noqa: E402
import claudekeys  # noqa: E402
import defaults as guest_defaults  # noqa: E402
import where  # noqa: E402  (which Docker a guest lives in)

GW = "172.31.250.1"
IMAGE_NAME = "agentkennel-guest"  # tag = the AgentKennel version (install.sh builds it)
PORT_BASE = 18100
DATA = HERE / "turnstile" / "data"
REGISTRY = DATA / "sandboxes.json"
PUBLIC_ROOT = str(HERE / "public")  # host side of each guest's /work/public
SERVICES_MAX = 10  # services one sandbox may run (keeper + the agent's rule read it)
# weighted tokens per week (= 7 old days of 20M; the 5 hours get a seventh, 20M);
# change with `limit`
DEFAULT_LIMIT = 140_000_000
UNITS = ("agentkennel-guest-turnstile.service", "agentkennel-guest-tgrelay.service",
         "agentkennel-guest-sitegate.service")
# compat: the same services under their names before v2.1.0 (setups not moved yet)
UNIT_PREFIXES = ("agentkennel-guest-", "agentdeck-guest-")


def repo_version() -> str:
    """This checkout's AgentKennel version (git describe), usable as an image tag."""
    try:
        r = subprocess.run(["git", "-C", str(HERE.parent), "describe", "--tags", "--always"],
                           capture_output=True, text=True, timeout=10)
        version = r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        version = ""
    version = re.sub(r"[^A-Za-z0-9_.-]", "-", version)[:128].lstrip(".-")
    return version or "dev"


def default_image() -> str:
    return guestenv.get("GUEST_IMAGE") or f"{IMAGE_NAME}:{repo_version()}"


def domain() -> str:
    """GUESTS_DOMAIN; a sandbox, an address or a link can't be made without it."""
    d = guestenv.domain()
    if not d:
        raise SystemExit(f"GUESTS_DOMAIN is not set in {guestenv.env_file()} "
                         "(copy guests/.env.example to guests/.env and fill it in)")
    return d


def public_base_url() -> str:
    return f"https://sbx.{domain()}/f"


def dashboard_host(name: str) -> str:
    domain()  # a clear error without one
    return guestenv.dashboard_host(name, _registry())


ADDRESS_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


def _site_hosts() -> dict:
    """The site gate's published sites (turnstile/data/sites.json): host -> its entry."""
    try:
        sites = json.loads((DATA / "sites.json").read_text())
    except (OSError, ValueError):
        return {}
    return sites if isinstance(sites, dict) else {}


def _not_a_site(host: str) -> None:
    """A dashboard can't take a published site's address (the site gate checks the other
    way: no site named sb, sbx, sb-…, and nothing it didn't publish itself)."""
    site = _site_hosts().get(host)
    if site is not None:
        raise SystemExit(f"{host} is a site {(site or {}).get('guest', '?')} published; "
                         "pick another name or address")


def check_address(name: str, address: str, reg: dict) -> str:
    """A guest's own address name: DNS-safe, nobody else's name or address, and no
    published site's address."""
    if not ADDRESS_RE.match(address or ""):
        raise SystemExit(f"address {address!r}: latin letters, digits and '-', up to 40")
    for other, info in reg.items():
        if other != name and address in (other, (info or {}).get("address")):
            raise SystemExit(f"address {address!r} is {other}'s")
    if guestenv.domain():
        _not_a_site(f"sb-{address}.{guestenv.domain()}")
    return address


def set_address(name: str, address: str, ops) -> None:
    """sb-<address>.<domain> for the guest; the old address sends everyone there (only
    once the new one works). The sandbox keeps running."""
    import copy
    sys.path.insert(0, str(HERE / "sitegate"))
    import sitegate  # noqa: E402

    reg = _registry()
    if name not in reg:
        raise SystemExit(f"no guest {name}")
    check_address(name, address, reg)
    before = copy.deepcopy(reg)
    old = dashboard_host(name)
    if address == name:
        reg[name].pop("address", None)
    else:
        reg[name]["address"] = address
    _save_registry(reg)
    new = dashboard_host(name)
    if new == old or not ops.vhost_exists(old):
        return
    conf = sitegate.conf_for(ops)
    try:
        _serve_new(ops, new, dashboard_vhost(name, reg[name]["port"], conf=conf))
    except Exception:
        _save_registry(before)
        raise
    ops.write_vhost(old, conf.moved(old, new))
    ops.reload()
    print(f"https://{old} -> https://{new}")


def cmd_address(a) -> int:
    ops = _site_ops()
    _require_web(ops)
    set_address(a.name, a.address, ops)
    return 0


# The owner opens a guest's dashboard without the guest's password (decision 29.10.2026).
# `session` signs a dashboard login with the sandbox's own cookie key; the owner's panel
# hands it over on the guest's address at OWNER_ENTRY, the one path of that address that
# goes to the panel (127.0.0.1:3011, status_server.py) instead of the sandbox.
OWNER_ENTRY = "/_owner-entry"
OWNER_PANEL_ENTRY = "http://127.0.0.1:3011/api/guests/enter"
OWNER_USER = "owner"
OWNER_TTL = 12 * 3600  # first expiry; the dashboard then renews it like its own logins
SANDBOX_AUTH_SECRET = "/app/.sessions/.agents_auth_secret"  # docker/entrypoint.sh's default
SESSION_COOKIE = "agents_session"


def owner_entry_location() -> str:
    """The nginx text of OWNER_ENTRY (sitegate.nginx_entry_location)."""
    sys.path.insert(0, str(HERE / "sitegate"))
    import sitegate  # noqa: E402

    return sitegate.nginx_entry_location(OWNER_ENTRY, OWNER_PANEL_ENTRY)


def sandbox_origin(name: str) -> str:
    """The address sbx-<name> was made for ("" without a container or the setting)."""
    try:
        env = _container_env(name)
    except (subprocess.CalledProcessError, ValueError, OSError):
        return ""
    return envcompat.get("ORIGIN", env=env) or ""


def dashboard_vhost(name: str, port: int, container_origin: str | None = None,
                    conf=None) -> str:
    """The web server's config (nginx unless `conf` says otherwise: sitegate.conf_for) for
    the guest's own AgentKennel dashboard (its password is AgentKennel's), with OWNER_ENTRY.
    A sandbox made for another address (the guests' domain moved, it wasn't recreated
    since) takes writes only from that address: the browser's Origin is swapped for it."""
    sys.path.insert(0, str(HERE / "sitegate"))
    import sitegate  # noqa: E402

    host = dashboard_host(name)
    known = sandbox_origin(name) if container_origin is None else container_origin
    here = f"https://{host}"
    return (conf or sitegate.NginxConf).site(
        host, "127.0.0.1", port, tls=True, entry=(OWNER_ENTRY, OWNER_PANEL_ENTRY),
        origin=(here, known) if known and known != here else None)


def refresh_web(name: str, port: int) -> None:
    """The dashboard's nginx written again for the container as it is now (after a recreate)."""
    if not web_exists(name):
        return
    ops = _site_ops()
    ops.write_vhost(dashboard_host(name), dashboard_vhost(name, port, conf=_conf(ops)))
    ops.reload()


def sandbox_auth_secret(name: str) -> bytes:
    """The key the guest's dashboard signs its logins with, read inside the sandbox."""
    # the sandbox's own setting: AGENTKENNEL_* from 2.1, AGENTDECK_* before; else the default
    r = subprocess.run(_dk("docker", "exec", f"sbx-{name}", "sh", "-c",
                        'cat "${AGENTKENNEL_AUTH_SECRET:-${AGENTDECK_AUTH_SECRET:-'
                        + SANDBOX_AUTH_SECRET + '}}"'),
                       capture_output=True, timeout=20)
    key = (r.stdout or b"").strip()
    if r.returncode != 0 or not key or len(key) > 1024:
        why = (r.stderr or b"").decode(errors="replace").strip()[-200:] or "no key"
        raise SystemExit(f"{name}: the dashboard's login key can't be read ({why}); "
                         "is the sandbox running?")
    return key


def owner_session(name: str, now: float | None = None, ttl: int = OWNER_TTL,
                  secret: bytes | None = None) -> dict:
    """A login to sb-<name>.<domain> for the owner, as the dashboard itself signs one
    (status_server._sign_token): <user>.<expiry>.<hmac-sha256>."""
    key = sandbox_auth_secret(name) if secret is None else secret
    exp = int(time.time() if now is None else now) + ttl
    sig = hmac.new(key, f"{OWNER_USER}.{exp}".encode(), hashlib.sha256).hexdigest()
    return {"host": dashboard_host(name), "cookie": f"{SESSION_COOKIE}={OWNER_USER}.{exp}.{sig}",
            "max_age": ttl}


def _site_ops():
    """The ops of the web server that carries the guests' addresses here (nginx or Caddy:
    webchoice.py decides)."""
    sys.path.insert(0, str(HERE / "sitegate"))
    import sitegate  # noqa: E402

    return sitegate.make_ops()


def _conf(ops):
    """The renderer for these ops (Caddy blocks or nginx vhosts)."""
    sys.path.insert(0, str(HERE / "sitegate"))
    import sitegate  # noqa: E402

    return sitegate.conf_for(ops)


def _vhost_file(ops, host: str) -> Path:
    return Path(ops.VHOSTS) / f"{host}{getattr(ops, 'SUFFIX', '.conf')}"


def _require_web(ops) -> None:
    """Before an address is opened: stop with the reason and the fix when this server's
    web server can't serve guests (a Caddy without a public 443, say)."""
    problem = getattr(ops, "problem", None)
    problem = problem() if callable(problem) else ""
    if problem:
        raise SystemExit(f"guests' web addresses can't work on this server: {problem}")


def ensure_owner_entry(name: str, port: int) -> None:
    """Dashboards opened before the Open button get OWNER_ENTRY once. Only a served
    dashboard (https to its sandbox port): a page still waiting for its certificate is
    left to `web`, and the 404 stub of a guest being removed is never brought back."""
    if not guestenv.domain() or not port:
        return
    ops = _site_ops()
    render = _conf(ops)
    try:
        text = _vhost_file(ops, dashboard_host(name)).read_text()
    except OSError:
        return
    if not render.serves(text, port) or render.has_entry(text, OWNER_ENTRY):
        return
    ops.write_vhost(dashboard_host(name), dashboard_vhost(name, port, conf=render))
    ops.reload()


def cmd_session(a) -> int:
    info = _registry().get(a.name)
    if not info:
        raise SystemExit(f"no guest {a.name}")
    ensure_owner_entry(a.name, int(info.get("port") or 0))
    print(json.dumps(owner_session(a.name)))
    return 0


def cmd_web(a) -> int:
    """Open https://sb-<name>.<domain> — DNS, certificate, the web server's config (once
    per guest; nginx + certbot, or Caddy)."""
    info = _registry().get(a.name)
    if not info:
        raise SystemExit(f"no guest {a.name}")
    host = dashboard_host(a.name)
    ops = _site_ops()
    _require_web(ops)
    render = _conf(ops)
    ts.GuestBook(DATA / "guests.json").set_web(a.name, True)   # the owner opens it again
    ops.dns_create(host)
    ops.write_vhost(host, render.site(host, "127.0.0.1", info["port"], tls=False))
    ops.reload()
    ops.cert_issue(host)
    ops.write_vhost(host, dashboard_vhost(a.name, info["port"], conf=render))
    ops.reload()
    print(_t("ctl_web_done", host=host, pw_file=DATA / (a.name + ".dashboard-password")))
    return 0


def web_exists(name: str) -> bool:
    """Is sb-<name>.<domain> served (its nginx vhost or Caddy block written by cmd_web)?"""
    if not guestenv.domain():
        return False
    sys.path.insert(0, str(HERE / "sitegate"))
    import sitegate  # noqa: E402

    host = dashboard_host(name)
    return any(_vhost_file(cls, host).exists() for cls in (sitegate.RealOps, sitegate.CaddyOps))


def take_down_web(name: str, ops=None, delay: float = 90) -> None:
    """Take sb-<name>.<domain> down without ever falling through to another guest:
    a 404 stub first (Cloudflare keeps routing the name for a while after the DNS record
    goes; with no vhost nginx answers with its FIRST server block — another dashboard),
    then DNS, and after `delay` the stub and the certificate."""
    sys.path.insert(0, str(HERE / "sitegate"))
    import sitegate  # noqa: E402

    ops = ops or _site_ops()
    host = dashboard_host(name)
    ops.write_vhost(host, sitegate.conf_for(ops).gone(host))
    ops.reload()
    ops.dns_delete(host)
    if delay:
        time.sleep(delay)
    ops.remove_vhost(host)
    ops.reload()
    ops.cert_delete(host)


def next_ip(used: set, place: str = "main") -> str:
    """Lowest free fixed address in that Docker's sandbox network (.11 and up)."""
    for last in range(11, 250):
        ip = f"{where.NET[place]}.{last}"
        if ip not in used:
            return ip
    raise SystemExit("no free sandbox addresses")


def new_public_key(name: str) -> str:
    """Folder name for the guest's public files: name + an unguessable part."""
    return f"{name}-{secrets.token_urlsafe(16)}"


def host_public_ips() -> str:
    """This server's public IPv4s, for guard_secrets inside the sandbox (whose own
    interfaces are private). From hooks/guard_secrets.py; any trouble -> none."""
    try:
        sys.path.insert(0, str(HERE.parent / "hooks"))
        import guard_secrets
        return ",".join(sorted(guard_secrets.discover_global_ipv4()))
    except Exception:
        return ""


def container_args(name: str, port: int, secret: str, password: str, image: str,
                   public_key: str, memory: str = "4g", cpus: str = "2",
                   pids: int = 4096, ip: str = "", public_ips=None, disk: bool = False,
                   short_caps: bool = False) -> list:
    if not ts.NAME_RE.match(name):
        raise ValueError(f"bad guest name {name!r}")
    argv = [
        "docker", "run", "-d", "--name", f"sbx-{name}", "--hostname", name,
        "--network", "sbx", "--restart", "unless-stopped", "--init",
        "--memory", memory, "--memory-swap", memory, "--cpus", cpus,
        "--pids-limit", str(pids), "--security-opt", "no-new-privileges:true",
        *powers.docker_args(short_caps),
        "-p", f"127.0.0.1:{port}:8765",
    ]
    if ip:  # fixed address: published sites point here (sitegate)
        argv += ["--ip", ip]
    env = {
        "ANTHROPIC_BASE_URL": f"http://{GW}:8790",
        "ANTHROPIC_AUTH_TOKEN": secret,
        "ANTHROPIC_MODEL": "opus",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "TG_BRIDGE_API_BASE": f"http://{GW}:8792",
        # both names (envcompat.both): an image from before v2.1.0 reads the old ones
        **envcompat.both("PASSWORD", password),
        **envcompat.both("SITE", ":8765"),
        "TZ": "America/Los_Angeles",
        **envcompat.both("ORIGIN", f"https://{dashboard_host(name)}"),
        "PUBLIC_DIR": "/work/public",
        "PUBLIC_URL": f"{public_base_url()}/{public_key}",
        "SERVICES_MAX": str(SERVICES_MAX),
        # the core services keeper (services_keeper.py) listens on localhost by default;
        # the host's Telegram relay asks it at <sandbox ip>:9876 (other sandboxes can't:
        # the sbx network has inter-container traffic off)
        "SERVICES_BIND": "0.0.0.0",
    }
    public_ips = host_public_ips() if public_ips is None else public_ips
    if public_ips:  # a commit with the server's IP is blocked in the sandbox too
        env.update(envcompat.both("PUBLIC_IPS", public_ips))
    if disk:   # its Server page shows the sandbox's own disk (guests/disk.py)
        env["AGENTKENNEL_DISK_PATH"] = "/work"
    for key, value in env.items():
        argv += ["-e", f"{key}={value}"]
    if disk:
        # the guest's folders on its own fixed-size disk (owner's decision 30.10.2026);
        # the shared-files folder is on it too, bound back to where nginx serves it
        argv += guest_disk.binds(name)
    else:
        for volume, target in (("claude", "/root/.claude"), ("sessions", "/app/.sessions"),
                               ("data", "/data"), ("work", "/work")):
            argv += ["-v", f"sbx-{name}-{volume}:{target}"]
        # the only host folder: files the guest hands out by link (served by nginx
        # on sbx.<domain> with symlinks and scripts disabled)
        argv += ["-v", f"{PUBLIC_ROOT}/{public_key}:/work/public"]
    argv.append(image)
    return argv


def disk_ready(name: str, info: dict) -> bool:
    """The guest has its own disk: True when it is mounted; a registered disk that isn't
    mounted is an error — the sandbox would start on empty volumes instead of its files."""
    if not info.get("disk_gb"):
        return False
    if not guest_disk.RealOps().is_mounted(guest_disk.mount_point(name)):
        raise SystemExit(f"{name}: its disk {guest_disk.image(name)} is not mounted at "
                         f"{guest_disk.mount_point(name)} (sudo mount {guest_disk.mount_point(name)})")
    return True


def _volume_dir(volume: str) -> Path:
    return Path(_docker("volume", "inspect", "-f", "{{.Mountpoint}}", volume).stdout.strip())


def cmd_disk_move(a) -> int:
    """An existing guest onto a disk of its own: needs no open terminals (the sandbox is
    stopped while its files are copied); the old Docker volumes stay as a backup."""
    reg = _registry()
    info = reg.get(a.name)
    if not info:
        raise SystemExit(f"no guest {a.name}")
    if info.get("disk_gb"):
        raise SystemExit(f"{a.name} already has its own disk ({info['disk_gb']} GB)")
    open_now = live_terminals(a.name)
    if open_now:
        raise SystemExit(_t("ctl_recreate_busy", name=a.name, n=len(open_now)))
    public_key = info.get("public_key") or new_public_key(a.name)
    public_dir = Path(PUBLIC_ROOT) / public_key
    ops = guest_disk.RealOps()
    mnt = guest_disk.create(a.name, public_dir, gb=a.gb, ops=ops, bind_public=False)
    _docker("stop", f"sbx-{a.name}")
    for folder in ("claude", "sessions", "data", "work"):
        guest_disk.copy_tree(_volume_dir(f"sbx-{a.name}-{folder}"), mnt / folder)
    guest_disk.copy_tree(public_dir, mnt / "public")
    guest_disk.create(a.name, public_dir, gb=a.gb, ops=ops)       # now bind it back
    info.update(disk_gb=int(a.gb), public_key=public_key)
    _save_registry(reg)
    rc = cmd_recreate(argparse.Namespace(name=a.name, image=getattr(a, "image", None), force=False))
    print(f"{a.name}: moved onto its own {a.gb} GB disk {guest_disk.image(a.name)}; "
          f"the old volumes sbx-{a.name}-* are kept")
    return rc


def cmd_disk_watch(a) -> int:
    """The watchman (a timer runs it): warnings at 80 % / full and for big programs."""
    import invites  # noqa: E402  (the guest bot's sender)
    token = guestenv.get("GUEST_BOT_TOKEN") or ""
    send = invites.guest_bot_sender(token) if token else (lambda tid, text: None)

    def tell_guest(tid, text):
        try:
            send(tid, text)
        except Exception as e:  # noqa: BLE001 — the owner still hears about it
            print(f"guest {tid}: not told ({e})", file=sys.stderr)
    reg = _registry()
    ops = guest_disk.RealOps()
    guests = {n: v for n, v in reg.items() if container_state(n) == "running"}
    sent = guest_disk.check(guests, DATA / "disk-alerts.json", ops,
                            tell_owner=guestenv.notify_owner, tell_guest=tell_guest,
                            mounted=lambda n: bool(reg.get(n, {}).get("disk_gb"))
                            and ops.is_mounted(guest_disk.mount_point(n)))
    for line in sent:
        print(line)
    return 0


# --------------------------------------------------------------------------- #
def _registry() -> dict:
    return json.loads(REGISTRY.read_text()) if REGISTRY.exists() else {}


def _save_registry(reg: dict) -> None:
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = REGISTRY.with_suffix(".tmp")
    tmp.write_text(json.dumps(reg, indent=2, ensure_ascii=False))
    tmp.chmod(0o600)
    tmp.replace(REGISTRY)


def _dk(*argv: str) -> list:
    """The command for the Docker its guest lives in."""
    return where.argv(list(argv), _registry())


def _docker(*argv: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(_dk("docker", *argv), capture_output=True, text=True, check=check)


def _exec_py(name: str, code: str) -> str:
    return _docker("exec", f"sbx-{name}", "python3", "-c", code).stdout.strip()


SEED = r"""
import json, os, sys
secret, owner, rules = sys.argv[1], int(sys.argv[2]), sys.argv[3]
os.makedirs("/app/.sessions", exist_ok=True)
old = os.umask(0o077)
json.dump({"enabled": True, "token": secret, "owner": owner},
          open("/app/.sessions/telegram.json", "w"))
os.umask(old)
p = "/root/.claude/.claude.json"
cfg = json.load(open(p)) if os.path.exists(p) else {}
cfg.update(hasCompletedOnboarding=True, theme="dark", bypassPermissionsModeAccepted=True)
cfg.setdefault("projects", {}).setdefault("/work", {})["hasTrustDialogAccepted"] = True
os.makedirs("/root/.claude", exist_ok=True)
json.dump(cfg, open(p, "w"), indent=2)
md = "/root/.claude/CLAUDE.md"
text = open(md).read() if os.path.exists(md) else ""
for mark, rule in json.loads(rules):          # [[mark, text], ...] rendered by guestctl
    if mark not in text:
        text += "\n" + mark + "\n" + rule
        open(md, "w").write(text)
print("seeded")
"""


def seed_rules(public_url: str, domain_: str, services_max: int = SERVICES_MAX) -> list:
    """The agent's rules for the sandbox's CLAUDE.md, each under its own mark (added once),
    in GUESTS_LANG."""
    return [["<!-- sbx-public-files -->", _t("rule_files", url=public_url)],
            ["<!-- sbx-sites -->", _t("rule_sites", domain=domain_)],
            ["<!-- sbx-services -->", _t("rule_services", max=services_max)]] + house_rules()


def house_rules() -> list:
    """Your own rules for every guest's agent: guests/turnstile/data/house-rules.md, if you
    write one. Each sandbox gets it once, when it is made or recreated."""
    f = DATA / "house-rules.md"
    text = f.read_text().strip() if f.is_file() else ""
    return [["<!-- sbx-house-rules -->", text + "\n"]] if text else []


def seed_argv(name: str, secret: str, tg: int, public_key: str) -> list:
    """docker exec that writes the sandbox's Telegram bridge config and the agent's rules."""
    rules = seed_rules(f"{public_base_url()}/{public_key}", domain())
    return _dk("docker", "exec", f"sbx-{name}", "python3", "-c", SEED, secret, str(tg),
               json.dumps(rules, ensure_ascii=False))


def _wait_running(name: str, seconds: int = 60) -> None:
    for _ in range(seconds):
        r = _docker("inspect", "-f", "{{.State.Running}}", f"sbx-{name}", check=False)
        if r.stdout.strip() == "true":
            return
        time.sleep(1)
    raise SystemExit(f"sbx-{name} did not start")


def cmd_add(a) -> int:
    domain()  # before anything is created
    a.image = a.image or default_image()
    disk_gb = int(getattr(a, "disk_gb", 0) or 0)
    place = where.choose(getattr(a, "docker", None), disk_gb)
    book = ts.GuestBook(DATA / "guests.json")
    reg = _registry()
    if a.name in reg or book.get(a.name):
        raise SystemExit(f"guest {a.name} already exists")
    _not_a_site(f"sb-{a.name}.{domain()}")
    old_files = [] if getattr(a, "reuse_files", False) else kept.someone_elses(
        DATA, a.name, a.tg, lambda n: kept.leftovers(n, _docker))
    if old_files:
        raise SystemExit(
            f"the name {a.name} still has a removed guest's files: {', '.join(old_files)}. Take another "
            "name, or delete them, or give them to the new guest on purpose: --reuse-files")
    had_disk = guest_disk.image(a.name).exists()
    used = {v["port"] for v in reg.values()}
    port = next(p for p in range(PORT_BASE + 1, PORT_BASE + 900) if p not in used)
    d = guest_defaults.load(DATA)
    if a.limit is None:
        a.limit = d["week_limit"]
    claude = {"mode": d["claude_mode"],
              "owner_mode": d["claude_mode"] if d["claude_mode"] != "own" else "owner_key",
              "usd_week": d["usd_week"], "notify_at": d["notify_at"]}
    secret = book.add(a.name, a.limit, a.tg, claude=claude)
    if d["rules"]:
        book.set_rules(a.name, d["rules"])
    if not d["web"]:
        book.set_web(a.name, False)
    password = secrets.token_urlsafe(12)
    public_key = new_public_key(a.name)
    _public_folder(public_key)
    held = {(v.get("moved_from") or {}).get("ip") for v in reg.values()}      # the way back needs it
    ip = next_ip(held | {v.get("ip") for v in reg.values()}, place)
    short = (getattr(a, "powers", None) or "short") == "short"
    where.put(a.name, place)
    try:
        where.have_image(a.image, place)
        if disk_gb:   # a disk of its own (30.10.2026): the folders can't outgrow it
            mnt = guest_disk.create(a.name, Path(PUBLIC_ROOT) / public_key, gb=disk_gb)
            if place == "guests":
                shift.disk_to(mnt, where.SHIFT)
            elif had_disk:                       # kept files may come from the second Docker
                shift.disk_to(mnt, -where.SHIFT)
        _docker(*container_args(a.name, port, secret, password, a.image, public_key,
                                ip=ip, disk=bool(disk_gb), short_caps=short)[1:])
        _wait_running(a.name)
        # entrypoint symlinks /root/.claude.json into the volume; give it a moment
        time.sleep(3)
        subprocess.run(seed_argv(a.name, secret, a.tg, public_key), check=True, capture_output=True,
                       text=True)
        _docker("restart", f"sbx-{a.name}")  # status_server starts the bridge on boot
        _wait_running(a.name)
    except (subprocess.CalledProcessError, SystemExit, RuntimeError, OSError) as exc:  # the disk too
        book.remove(a.name)
        _docker("rm", "-f", f"sbx-{a.name}", check=False)
        where.put(a.name, None)
        if disk_gb:
            _release_disk(a.name, public_key)
            if not had_disk:                     # made a moment ago, nobody's files are on it
                guest_disk.image(a.name).unlink(missing_ok=True)
        err = getattr(exc, "stderr", "") or str(exc)
        raise SystemExit(f"failed, rolled back: {err.strip()[:400]}")
    if d["rules"].get("on"):     # Claude-only terminals from the start (rules_lock)
        failed = apply_rules_lock(a.name, True, "new sandbox")   # the owner is told
        if failed:
            print(f"warning: {a.name}'s terminals are not locked to Claude: {failed}")
    reg[a.name] = {"port": port, "telegram_id": a.tg, "image": a.image,
                   "public_key": public_key, "ip": ip, "short_caps": short,
                   "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    if disk_gb:
        reg[a.name]["disk_gb"] = disk_gb
    if place == "guests":
        reg[a.name]["docker"] = place
    _save_registry(reg)
    where.put(a.name, None)
    kept.forget(DATA, a.name)
    pw_file = DATA / f"{a.name}.dashboard-password"
    pw_file.write_text(password + "\n")
    pw_file.chmod(0o600)
    print(f"guest {a.name}: tg={a.tg} dashboard=127.0.0.1:{port} "
          f"limit={a.limit}/week password-file={pw_file}")
    if d["claude_mode"] == "owner_key" and not claudekeys.KeyStore(DATA).owner():
        print(json.dumps({"ok": True, "name": a.name, "warning": "no_owner_key"}))
    return 0


def _release_disk(name: str, public_key: str) -> bool:
    try:
        guest_disk.release(name, Path(PUBLIC_ROOT) / public_key if public_key else None)
        return True
    except (RuntimeError, OSError) as e:
        print(f"warning: {name}'s disk is still mounted ({e}): sudo umount {guest_disk.mount_point(name)}, "
              "and take its lines out of /etc/fstab", file=sys.stderr)
        return False


def _public_folder(public_key: str) -> Path:
    folder = Path(PUBLIC_ROOT) / public_key
    folder.mkdir(parents=True, exist_ok=True)
    # a guest with its own disk has this folder as a mount, owned by root: chmod only
    # what isn't right yet
    for path, mode in ((folder, 0o755), (Path(PUBLIC_ROOT), 0o711)):  # nginx may enter,
        if path.stat().st_mode & 0o7777 != mode:                       # nobody may list keys
            path.chmod(mode)
    return folder


def _container_env(name: str) -> dict:
    raw = _docker("inspect", "-f", "{{json .Config.Env}}", f"sbx-{name}").stdout
    return dict(e.split("=", 1) for e in json.loads(raw))


def live_terminals(name: str) -> list:
    """tmux sessions open in the sandbox right now (a recreate would close them)."""
    r = _docker("exec", f"sbx-{name}", "sh", "-c", "tmux ls 2>/dev/null || true", check=False)
    return [line for line in r.stdout.splitlines()
            if line.strip() and not line.startswith("hold-")]   # hold-*: tmux placeholder


def cmd_recreate(a) -> int:
    """New container with the current settings; volumes, pass and password kept, and since
    2.12 what the guest installed too: it starts from a snapshot (keep.py; --fresh: clean).
    Refuses while the guest has terminals open (they would be cut off) unless --force."""
    reg = _registry()
    info = reg.get(a.name)
    if not info:
        raise SystemExit(f"no guest {a.name}")
    _not_moving(info, a.name)
    open_now = live_terminals(a.name)
    if open_now and not getattr(a, "force", False):
        raise SystemExit(_t("ctl_recreate_busy", name=a.name, n=len(open_now)))
    env = _container_env(a.name)
    # a container made before v2.1.0 has only AGENTDECK_PASSWORD (envcompat reads either)
    secret, password = env["ANTHROPIC_AUTH_TOKEN"], envcompat.get("PASSWORD", env=env)
    if not password:
        raise SystemExit(f"sbx-{a.name} has no dashboard password in its environment")
    public_key = info.get("public_key") or new_public_key(a.name)
    _public_folder(public_key)
    image = a.image or info.get("image") or default_image()
    place = where.of(a.name, reg)
    ip = info.get("ip") or next_ip({v.get("ip") for n, v in reg.items() if n != a.name}, place)
    use_disk = disk_ready(a.name, info)          # before anything is removed
    short = powers.wanted(info, getattr(a, "powers", None))
    fresh, before = bool(getattr(a, "fresh", False)), info.get("own_image")
    if fresh:
        where.have_image(image, place)
    system = image if fresh else keep.before_recreate(a.name, info, image, place, _docker, container_state(a.name))
    _docker("rm", "-f", f"sbx-{a.name}")
    if use_disk:
        keep.forget_bridge(guest_disk.mount_point(a.name))
    _docker(*container_args(a.name, info["port"], secret, password, system, public_key,
                            ip=ip, disk=use_disk, short_caps=short)[1:])
    _wait_running(a.name)
    time.sleep(3)
    subprocess.run(seed_argv(a.name, secret, info["telegram_id"], public_key), check=True,
                   capture_output=True)
    _docker("restart", f"sbx-{a.name}")
    _wait_running(a.name)
    info.update(public_key=public_key, image=image, ip=ip, short_caps=short)
    for key in ("own_image", "base_bytes"):
        info.pop(key, None)
    if system != image:
        info.update(own_image=system, base_bytes=keep.base_bytes(image, place))
    _save_registry(reg)               # first: the new container is what runs now
    if before and before != system:
        _docker("rmi", before, check=False)
    refresh_web(a.name, info["port"])
    try:                              # a new container: the old one's lock went with it
        sync_rules_lock(a.name, only_when_on=True, when="recreate")
    except SystemExit as exc:
        raise SystemExit(f"recreated sbx-{a.name} (image {image}), but {exc}")
    print(f"recreated sbx-{a.name}: files -> {public_base_url()}/{public_key}/")
    return 0


def container_state(name: str) -> str:
    """docker's state of sbx-<name> (running, exited, ...), "missing" without one."""
    r = _docker("inspect", "-f", "{{.State.Status}}", f"sbx-{name}", check=False)
    state = (r.stdout or "").strip() if r.returncode == 0 else ""
    return state or "missing"


def guests_report() -> list:
    """Everything `list --json` prints, one dict per guest (sorted by name)."""
    reg = _registry()
    if not reg:
        return []
    book = ts.GuestBook(DATA / "guests.json")
    ledger = ts.Ledger(DATA / "usage.db")
    keys = claudekeys.KeyStore(DATA)
    has_domain = bool(guestenv.domain())
    out = []
    for name, info in sorted(reg.items()):
        g = book.get(name)
        out.append({
            "name": name,
            "telegram_id": int(info.get("telegram_id") or (g.telegram_id if g else 0) or 0),
            "port": int(info.get("port") or 0),
            "state": container_state(name),
            "enabled": bool(g and g.enabled),
            # "five_hour", "seven_day": {used, limit, resets_at} (decision 30.10.2026)
            **ts.usage_windows(g or ts.Guest(name, 0, 0, None, False), ledger),
            "url": f"https://{dashboard_host(name)}" if has_domain and web_exists(name) else None,
            "created": str(info.get("created") or ""),
            "web": bool(g.web) if g else True,             # off: guestctl web-off
            "rules": dict(g.rules) if g else {},           # what its agent may do
            "rules_active": bool(g and ts.rules_active(g)),
            # the panel counts the agents in it (status_server -> server_status)
            "container": f"sbx-{name}",
            "docker": where.of(name, reg),
            # whose Claude (claude_view: never a secret); an old guest reads as owner_sub
            "claude": ts.claude_view(g or ts.Guest(name, 0, 0, None, False), ledger, keys),
        })
    return out


def cmd_list(a) -> int:
    rows = guests_report()
    if getattr(a, "json", False):
        key = claudekeys.KeyStore(DATA).owner()
        spent = 0.0
        if rows:     # every guest's owner-key dollars this week, whatever they run on now
            ledger = ts.Ledger(DATA / "usage.db")
            start, end = ts.week_bounds(time.time(), ledger.week_reset())
            spent = sum(ledger.usd_between(r["name"], start, end) for r in rows)
        print(json.dumps({"guests": rows,
                          "owner_key": {"set": bool(key), "last4": claudekeys.last4(key) if key else None},
                          "owner_key_week_usd": round(spent, 2)}, ensure_ascii=False))
        return 0
    for r in rows:
        print(_t("ctl_list_line", name=r["name"], tg=r["telegram_id"], port=r["port"],
                 state=r["state"] if r["state"] != "missing" else _t("ctl_no_container"),
                 on=_t("ts_on") if r["enabled"] else _t("ts_off"),
                 five_used=r["five_hour"]["used"], five_limit=r["five_hour"]["limit"],
                 week_used=r["seven_day"]["used"], week_limit=r["seven_day"]["limit"]))
    return 0


LOCK_TIMEOUT = 20      # seconds for the lock's docker exec (status_server waits longer)
# what the owner is told (English only, owner 17.11.2026)
LOCK_FAILED = ("⚠️ {name}: the rules are on, but the sandbox's terminals are not locked to Claude "
               "({when}): {error}. Save the rules again on the Server page "
               "(or: guestctl rules {name} '<json>').")
LOCK_STALE = ("⚠️ {name}: {n} Claude terminal(s) were already open before the sandbox could take "
              "the rules lock. In those, `!` commands still run until the terminal is restarted: "
              "restart them from {name}'s dashboard, or guestctl recreate {name}.")


def rules_lock(name: str, on: bool, run=subprocess.run) -> dict:
    """The sandbox Claude-only while the guest's rules are on (owner, 17.11.2026), web on or
    off: guests/rules_gate.py runs in it as root, piped in (any image has python3), and
    closes the ways around the agent — `!` commands, the command line, tmux keys, an editor,
    plugins. {"error": "" or what failed, "stale_claudes": claudes that need a restart}."""
    import rules_gate
    argv = [*_dk("docker", "exec", "-i", "-u", "0", f"sbx-{name}"), "python3", "-c",
            rules_gate.LOADER, "install", "on" if on else "off"]
    try:
        r = run(argv, input=(HERE / "rules_gate.py").read_text(), capture_output=True,
                text=True, timeout=LOCK_TIMEOUT)
    except (OSError, subprocess.SubprocessError) as exc:
        return {"error": str(exc)[:300], "stale_claudes": 0}
    if r is not None and r.returncode != 0:
        return {"error": ((r.stderr or "") + (r.stdout or "")).strip()[:300]
                or f"exit {r.returncode}", "stale_claudes": 0}
    m = re.search(r"^stale-claudes: (\d+)$", getattr(r, "stdout", "") or "", re.M)
    return {"error": "", "stale_claudes": int(m.group(1)) if m else 0}


def tell_owner(text: str) -> None:
    """The owner's Telegram (guestenv.notify_owner); a failure to tell is printed, never fatal."""
    try:
        guestenv.notify_owner(text)
    except Exception as exc:
        print(f"warning: could not tell the owner ({exc}): {text}", file=sys.stderr)


def apply_rules_lock(name: str, on: bool, when: str) -> str:
    """rules_lock + telling the owner. "" when done, else what failed (already told)."""
    res = rules_lock(name, on)
    if res["error"]:
        if on:
            tell_owner(LOCK_FAILED.format(name=name, when=when, error=res["error"]))
        else:
            print(f"warning: {name}: the lock was not lifted ({when}): {res['error']}",
                  file=sys.stderr)
        return res["error"]
    if on and res["stale_claudes"]:
        tell_owner(LOCK_STALE.format(name=name, n=res["stale_claudes"]))
    return ""


def sync_rules_lock(name: str, only_when_on: bool = False, when: str = "rules saved") -> str:
    """Bring a running sandbox's lock in line with the book: "on", "off", "at start" (not
    running: `start` applies it), "unlock failed" (rules off: never fatal), or "" when
    only_when_on and the rules are off. A lock that fails while on: SystemExit."""
    g = ts.GuestBook(DATA / "guests.json").get(name)
    on = bool(g and (g.rules or {}).get("on"))
    if only_when_on and not on:
        return ""
    if container_state(name) != "running":
        return "at start"
    failed = apply_rules_lock(name, on, when)
    if failed and on:
        raise SystemExit(f"{name}: the rules are saved, but the sandbox's terminals could not "
                         f"be locked: {failed}")
    if failed:
        return "unlock failed"
    return "on" if on else "off"


def cmd_rules(a) -> int:
    """guestctl rules <name> '<json>': what the guest's agent may do (owner, 12.11.2026);
    the turnstile applies them to every request, and since 17.11.2026 with web access on too:
    the sandbox's terminals are then Claude-only (rules_lock)."""
    try:
        rules = json.loads(a.rules)
    except ValueError:
        raise SystemExit("rules: not JSON")
    try:
        ts.GuestBook(DATA / "guests.json").set_rules(a.name, rules)
    except KeyError:
        raise SystemExit(f"no guest {a.name}")
    except ValueError as exc:
        raise SystemExit(str(exc))
    print(json.dumps({"ok": True, "lock": sync_rules_lock(a.name)}))
    return 0


def cmd_folders(a) -> int:
    """The sandbox's folders in /work, for the Rules form (JSON)."""
    r = _docker("exec", f"sbx-{a.name}", "find", "/work", "-mindepth", "1", "-maxdepth", "1",
                "-type", "d", "-not", "-name", ".*", "-printf", "%f\\n", check=False)
    names = sorted(n for n in (r.stdout or "").split("\n") if n.strip()) if r.returncode == 0 else []
    paths = [f"/work/{n}" for n in names]
    # the Telegram inbox is always allowed (the rules say so), so it gets no checkbox
    print(json.dumps({"folders": [p for p in paths if p != ts.GUEST_INBOX],
                      "always": [ts.GUEST_INBOX]}))
    return 0


def cmd_limit(a) -> int:
    if a.tokens < 0:
        raise SystemExit("the limit is a number of weighted tokens per week, 0 or more")
    book = ts.GuestBook(DATA / "guests.json")
    try:
        book.set_limit(a.name, a.tokens)
    except KeyError:
        raise SystemExit(f"no guest {a.name}")
    print(f"{a.name}: limit {a.tokens} per week, {ts.five_hour_of(a.tokens)} per 5 hours")
    return 0


def _fail(msg: str) -> int:
    print(json.dumps({"ok": False, "error": str(msg)}, ensure_ascii=False))
    return 1


def _json_object(text: str, what: str):
    try:
        d = json.loads(text)
    except (ValueError, TypeError):
        raise ValueError(f"{what}: not JSON")
    if not isinstance(d, dict):
        raise ValueError(f"{what}: an object")
    return d


def key_check(kind: str, secret: str):
    """(ok, why) from Anthropic; tests replace this, they never reach the real API."""
    return claudekeys.check(kind, secret)


def _read_secret() -> str:
    """A key comes on stdin, never in argv."""
    return sys.stdin.read().strip()


def cmd_claude(a) -> int:
    """guestctl claude <name> '<json>': {"mode"?, "usd_week"?, "notify_at"?, "understood"?,
    "secret"?}. owner_sub needs "understood" (not stored); "secret": true reads the guest's own
    key from stdin and goes through switch_own (the owner pasted it, so no owner notice)."""
    book = ts.GuestBook(DATA / "guests.json")
    try:
        d = _json_object(a.json, "claude")
    except ValueError as exc:
        return _fail(exc)
    if not book.get(a.name):
        return _fail(f"no guest {a.name}")
    if "owner_mode" in d:
        return _fail("owner_mode is not accepted: `mode` sets it (owner_sub needs understood)")
    secret, understood = d.pop("secret", False), d.pop("understood", False)
    if not isinstance(secret, bool) or not isinstance(understood, bool):
        return _fail("secret and understood are true or false")
    if secret:
        if set(d) - {"mode"} or d.get("mode", "own") != "own":
            return _fail("secret: the key goes to the guest's own mode, nothing else with it")
        ok, msg = claudekeys.switch_own(book, claudekeys.KeyStore(DATA), a.name, _read_secret(),
                                        check=lambda k, s: key_check(k, s),
                                        notify=lambda *_: None)
        print(json.dumps({"ok": bool(ok), "message": msg} if ok else
                         {"ok": False, "error": msg}, ensure_ascii=False))
        return 0 if ok else 1
    if d.get("mode") == "owner_sub" and not understood:
        return _fail("owner_sub: say \"understood\": true (it runs on the owner's subscription)")
    was_own = book.get(a.name).claude["mode"] == "own"
    try:
        book.set_claude(a.name, **d)
    except (ValueError, TypeError) as exc:
        return _fail(exc)
    keys = claudekeys.KeyStore(DATA)
    res = {"ok": True, "claude": book.get(a.name).claude}
    if was_own and res["claude"]["mode"] != "own":
        try:
            keys.drop(a.name)                 # the secret does not outlive its use
        except OSError as exc:
            print(f"KEY-NOT-DELETED guest={a.name} {type(exc).__name__}", file=sys.stderr)
            res["key_not_deleted"] = True
            res["message"] = "Saved, but the guest's own key could not be deleted from the host."
    if d.get("mode") == "owner_key" and not keys.owner():
        res["warning"] = "no_owner_key"
    print(json.dumps(res))
    return 0


def cmd_defaults(a) -> int:
    """guestctl defaults [--set '<json>']: what a new guest gets (new_guest_defaults.json)."""
    cur, problem = guest_defaults.load_checked(DATA)
    if a.set is None:
        if problem:
            print(f"guestctl defaults: {problem}; using the release defaults", file=sys.stderr)
            cur = {**cur, "error": problem}
        print(json.dumps(cur))
        return 0
    try:
        patch = _json_object(a.set, "defaults")
        understood = patch.pop("understood", False)
        new = {**cur, **patch}
        if new["claude_mode"] == "owner_sub" and patch.get("claude_mode") == "owner_sub" \
                and understood is not True:
            raise ValueError("owner_sub: say \"understood\": true (it runs on the owner's subscription)")
        if new["claude_mode"] == "owner_key" and "claude_mode" in patch \
                and not claudekeys.KeyStore(DATA).owner():
            raise ValueError("owner_key: save your API key first (it has to pass the check)")
        saved = guest_defaults.save(DATA, new)
    except ValueError as exc:
        return _fail(exc)
    print(json.dumps(saved))
    return 0


def cmd_owner_key(a) -> int:
    """guestctl owner-key [--remove]: the owner's API key on stdin; saved only after Anthropic
    accepts it. Prints {"ok", "last4"} or {"ok": false, "error"} — never the key."""
    keys = claudekeys.KeyStore(DATA)
    if a.remove:
        keys.drop_owner()
        print(json.dumps({"ok": True}))
        return 0
    found = claudekeys.classify(_read_secret())
    if not found:
        return _fail("that is not an Anthropic API key (sk-ant-api...)")
    kind, secret = found
    if kind != "api":
        return _fail("that is a subscription token, not an API key; the owner's key must be sk-ant-api...")
    ok, why = key_check("api", secret)
    if not ok:
        return _fail(why or "Anthropic did not accept the key")
    keys.set_owner(secret)
    print(json.dumps({"ok": True, "last4": claudekeys.last4(secret)}))
    return 0


CHECK = r"""
import json, socket, sys
opened, closed, targets = json.loads(sys.argv[1])
def tcp(host, port):
    s = socket.socket(); s.settimeout(3)
    try:
        s.connect((host, port)); return opened
    except OSError:
        return closed
    finally:
        s.close()
for label, host, port in targets:
    print(f"{label:28} {tcp(host, port)}")
"""


def check_targets() -> list:
    """What `check` probes from inside a sandbox: [label, host, port] (labels in GUESTS_LANG)."""
    return [[_t("ctl_wall_claude"), GW, 8790], [_t("ctl_wall_telegram"), GW, 8792],
            [_t("ctl_wall_ssh"), GW, 22], [_t("ctl_wall_nginx"), GW, 443],
            [_t("ctl_wall_internet"), "example.com", 443]]


def cmd_check(a) -> int:
    spec = json.dumps([_t("ctl_open"), _t("ctl_closed"), check_targets()], ensure_ascii=False)
    print(_docker("exec", f"sbx-{a.name}", "python3", "-c", CHECK, spec).stdout, end="")
    return 0


def _not_moving(info: dict, name: str) -> None:
    """Between two Dockers nobody else starts, stops or remakes a guest: its disk is half shifted."""
    if info.get("moving"):
        raise SystemExit(f"{name} is being moved between the Dockers. If no move is running now, it was cut "
                         f"off: guestctl docker-move {name} --recover")


def cmd_simple(a) -> int:
    book = ts.GuestBook(DATA / "guests.json")
    _not_moving(_registry().get(a.name) or {}, a.name)
    if a.cmd == "stop":
        _docker("stop", f"sbx-{a.name}")
        book.set_enabled(a.name, False)
    elif a.cmd == "start":
        book.set_enabled(a.name, True)
        _docker("start", f"sbx-{a.name}")
        if (book.get(a.name).rules or {}):   # ever set: they may have changed while stopped
            sync_rules_lock(a.name, when="start")   # rules off: never fails the start
    elif a.cmd == "web-off":             # the bot and the agent stay, the sandbox runs on
        if web_exists(a.name):
            take_down_web(a.name)
        book.set_web(a.name, False)
    elif a.cmd == "remove":
        if web_exists(a.name):           # before the port is freed for someone else
            take_down_web(a.name)
        _docker("rm", "-f", f"sbx-{a.name}", check=False)
        book.remove(a.name)
        reg = _registry()
        if (reg.get(a.name) or {}).get("own_image"):
            _docker("rmi", reg[a.name]["own_image"], check=False)
        if (reg.get(a.name) or {}).get("moved_from"):      # the old sandbox in the first Docker
            move.cmd_move(argparse.Namespace(name=a.name, finish=True, back=False, force=False), sys.modules[__name__])
            reg = _registry()
        info = reg.pop(a.name, None) or {}
        if info:
            kept.remember(DATA, a.name, info)
        _save_registry(reg)
        (DATA / f"{a.name}.dashboard-password").unlink(missing_ok=True)
        key = info.get("public_key") or ""
        if info.get("disk_gb") and _release_disk(a.name, key):
            print(f"removed sbx-{a.name}; their files are kept in {guest_disk.image(a.name)}, no longer "
                  "mounted, and the links they shared no longer open. Delete that file to erase them.")
        else:
            print(f"removed sbx-{a.name}; volumes sbx-{a.name}-* kept"
                  + (f"; what they shared by link still opens until you delete {Path(PUBLIC_ROOT) / key}"
                     if key else ""))
    return 0


# --------------------------------------------------------------------------- #
# sbx.<domain>: the files guests hand out by link
# --------------------------------------------------------------------------- #
def files_host() -> str:
    return f"sbx.{domain()}"


def files_vhost(conf=None) -> str:
    """sbx.<domain>'s config: nginx (guests/nginx/sbx.conf.template) unless `conf` says
    otherwise (Caddy: a block that proxies /f/ to sitegate/publicfiles.py)."""
    sys.path.insert(0, str(HERE / "sitegate"))
    import sitegate  # noqa: E402

    return (conf or sitegate.NginxConf).files(domain(), PUBLIC_ROOT)


def cmd_files_web(a) -> int:
    """Open https://sbx.<domain> — DNS, certificate, the web server's config (once per
    server)."""
    host = files_host()
    Path(PUBLIC_ROOT).mkdir(parents=True, exist_ok=True)
    Path(PUBLIC_ROOT).chmod(0o711)
    ops = _site_ops()
    _require_web(ops)
    _serve_new(ops, host, files_vhost(conf=_conf(ops)))
    print(f"https://{host}/f/<guest>-<key>/<file>")
    return 0


# --------------------------------------------------------------------------- #
# move-domain: the guests' addresses onto GUESTS_DOMAIN, no sandbox restarted
# --------------------------------------------------------------------------- #
def rules_on_new_domain(text: str, old: str, new: str) -> str:
    """The agent's rules (CLAUDE.md) with the module's own addresses on the new domain:
    the files link and the sites pattern; whatever else names `old` is the guest's."""
    return text.replace(f"sbx.{old}/", f"sbx.{new}/").replace(f">.{old}", f">.{new}")


def fix_rules_in_sandbox(name: str, old: str, new: str) -> None:
    if container_state(name) != "running":
        print(f"{name}: not running — its rules get the new domain on the next recreate")
        return
    md = "/root/.claude/CLAUDE.md"
    r = _docker("exec", f"sbx-{name}", "cat", md, check=False)
    out = rules_on_new_domain(r.stdout, old, new)
    if r.returncode != 0 or out == r.stdout:
        print(f"{name}: rules unchanged")
        return
    subprocess.run(_dk("docker", "exec", "-i", f"sbx-{name}", "sh", "-c", f"cat > {md}"),
                   input=out, text=True, capture_output=True, check=True)
    print(f"{name}: rules -> {new}")


def _serve_new(ops, host: str, final: str) -> None:
    """DNS, a certificate, then the full config for a new address."""
    sys.path.insert(0, str(HERE / "sitegate"))
    import sitegate  # noqa: E402

    ops.dns_create(host)
    ops.write_vhost(host, sitegate.conf_for(ops).site(host, "127.0.0.1", 1, tls=False))
    ops.reload()
    ops.cert_issue(host)
    ops.write_vhost(host, final)
    ops.reload()


def move_domain(old: str, ops, guests: dict, fix_rules) -> None:
    """Every address the module served on `old` is served on GUESTS_DOMAIN; the old one
    sends everyone there (only once the new one works). Sandboxes keep running."""
    sys.path.insert(0, str(HERE / "sitegate"))
    import sitegate  # noqa: E402

    new = domain()
    old = old.strip().strip(".").lower()
    if not old or old == new:
        raise SystemExit(f"move-domain: --from must be the old domain, not {new!r}")
    pairs = []
    conf = sitegate.conf_for(ops)
    if ops.vhost_exists(f"sbx.{old}"):
        _serve_new(ops, files_host(), files_vhost(conf=conf))
        pairs.append((f"sbx.{old}", files_host()))
    for name, info in sorted(guests.items()):
        was = f"sb-{guestenv.address_of(name, guests)}.{old}"
        if ops.vhost_exists(was):
            _serve_new(ops, dashboard_host(name), dashboard_vhost(name, info["port"], conf=conf))
            pairs.append((was, dashboard_host(name)))
        fix_rules(name, old, new)
    for was, now in pairs:
        ops.write_vhost(was, conf.moved(was, now))
        print(f"https://{was} -> https://{now}")
    ops.reload()


def cmd_move_domain(a) -> int:
    ops = _site_ops()
    _require_web(ops)
    move_domain(a.old, ops, _registry(), fix_rules_in_sandbox)
    return 0


# --------------------------------------------------------------------------- #
# doctor: what the setup wizard checks (every outside call can be swapped in tests)
# --------------------------------------------------------------------------- #
def _check(id_: str, title: str, ok: bool, detail: str, fix: str = "") -> dict:
    return {"id": id_, "title": title, "ok": bool(ok), "detail": detail,
            "fix": "" if ok else fix}


def _env_name() -> str:
    return str(guestenv.env_file())


def check_docker(run=subprocess.run) -> dict:
    title = "Docker"
    try:
        r = run(["docker", "info", "--format", "{{.ServerVersion}}"], capture_output=True,
                text=True, timeout=20)
    except FileNotFoundError:
        return _check("docker", title, False, "docker is not installed",
                      "Install Docker (https://docs.docker.com/engine/install/), then run "
                      "guests/install.sh again")
    except (OSError, subprocess.SubprocessError) as exc:
        return _check("docker", title, False, f"docker info failed: {exc}",
                      "Start Docker: sudo systemctl start docker")
    if r.returncode == 0:
        return _check("docker", title, True, f"Docker {(r.stdout or '').strip() or 'is running'}")
    err = (r.stderr or r.stdout or "").strip()
    if "permission denied" in err.lower():
        return _check("docker", title, False, "this user may not use Docker",
                      "sudo usermod -aG docker $USER, then log in again")
    return _check("docker", title, False, err[-200:] or "docker info failed",
                  "Start Docker: sudo systemctl start docker")


def telegram_get_me(token: str, opener=urllib.request.urlopen, timeout: float = 8) -> str:
    """The bot's @username (without @); raises when Telegram refuses or is unreachable."""
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/getMe",
                                 headers={"User-Agent": guestenv.USER_AGENT})
    try:
        with opener(req, timeout=timeout) as resp:
            data = json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Telegram answered {exc.code} {exc.reason}")
    if not data.get("ok"):
        raise RuntimeError(f"Telegram: {data.get('description') or 'not ok'}")
    return str(data["result"].get("username") or "")


def check_bot(settings: dict, get_me=telegram_get_me) -> dict:
    title = "Guest bot"
    token = settings.get("GUEST_BOT_TOKEN") or ""
    if not token:
        return _check("bot", title, False, "no bot token",
                      f"Create a bot with @BotFather and put its token into {_env_name()} "
                      "as GUEST_BOT_TOKEN=...")
    try:
        name = get_me(token)
    except Exception as exc:  # noqa: BLE001 — any failure is the check's answer
        return _check("bot", title, False, f"getMe failed: {exc}",
                      f"Check GUEST_BOT_TOKEN in {_env_name()} (the token from @BotFather)")
    return _check("bot", title, True, f"@{name}")


def check_owner(settings: dict) -> dict:
    title = "Owner's Telegram ID"
    value = (settings.get("OWNER_TG_ID") or "").strip()
    if value.isdigit():
        return _check("owner", title, True, value)
    return _check("owner", title, False, f"not a number: {value!r}" if value else "not set",
                  f"Put your Telegram user id (a number; @userinfobot tells it) into "
                  f"{_env_name()} as OWNER_TG_ID=...")


def resolve_ipv4(host: str) -> list:
    try:
        return sorted({ai[4][0] for ai in socket.getaddrinfo(host, None, socket.AF_INET)})
    except OSError:
        return []


def check_domain(domain_: str, server_ip: str, resolve=resolve_ipv4, cf_zone=None) -> dict:
    """GUESTS_DOMAIN is usable: sb-test.<domain> (a wildcard record) or the domain itself
    points at this server — or Cloudflare manages the zone (names are made per guest)."""
    title = "Domain"
    if not domain_:
        return _check("domain", title, False, "not set",
                      f"Put the domain for the guests' addresses into {_env_name()} as "
                      "GUESTS_DOMAIN=example.com (dashboards: sb-<name>.example.com)")
    if not server_ip:
        return _check("domain", title, False, "this server's public IP is unknown",
                      f"Set SERVER_IP=<this server's public IPv4> in {_env_name()}")
    probe = f"sb-test.{domain_}"
    for host in (probe, domain_):
        ips = resolve(host)
        if server_ip in ips:
            return _check("domain", title, True, f"{host} -> {server_ip} (this server)")
        if ips:
            break
    zone = cf_zone(domain_) if cf_zone else None
    if zone:
        return _check("domain", title, True,
                      f"DNS by Cloudflare (zone {zone}): each guest's name is created on demand")
    where = f"{host} -> {', '.join(ips)}" if ips else f"{probe} and {domain_} do not resolve"
    return _check("domain", title, False, f"{where}; this server is {server_ip}",
                  f"Point *.{domain_} (a wildcard A record) at {server_ip}, or put a Cloudflare "
                  "API token (Zone.DNS edit) into the file named by CF_TOKEN_FILE "
                  "(default ~/.cf_token)")


def cloudflare_zone(domain_: str) -> "str | None":
    """The Cloudflare zone for the domain when a token is there and works, else None."""
    sys.path.insert(0, str(HERE / "sitegate"))
    import sitegate  # noqa: E402

    if not sitegate.cf_token_file().exists():
        return None
    try:
        res = sitegate.cloudflare_api("GET", f"zones?name={sitegate.cf_zone()}", timeout=8)
        zones = res.get("result") or []
        return zones[0]["name"] if res.get("success") and zones else None
    except Exception:  # noqa: BLE001
        return None


def unit_active(unit: str, run=subprocess.run) -> bool:
    """A system unit (install.sh), or a user unit (older setups) — either counts."""
    for argv in (["systemctl", "is-active", "--quiet", unit],
                 ["systemctl", "--user", "is-active", "--quiet", unit]):
        try:
            if run(argv, capture_output=True, timeout=10).returncode == 0:
                return True
        except (OSError, subprocess.SubprocessError):
            pass
    return False


def check_services(is_active=unit_active) -> dict:
    title = "Guest services"
    new, old = UNIT_PREFIXES
    down = [u.removesuffix(".service") for u in UNITS
            if not (is_active(u) or is_active(u.replace(new, old, 1)))]
    if not down:
        return _check("services", title, True, "turnstile, Telegram relay and site gate running")
    return _check("services", title, False, "not running: " + ", ".join(down),
                  "Run guests/install.sh (it writes and starts the units)")


def detect_server_ip() -> str:
    sys.path.insert(0, str(HERE / "sitegate"))
    import sitegate  # noqa: E402

    return sitegate.server_ip()


def web_leftovers(backend: str) -> list:
    """Addresses written for the OTHER web server (moving a guest set from nginx to Caddy,
    or back, is not automatic): this one doesn't serve them."""
    sys.path.insert(0, str(HERE / "sitegate"))
    import sitegate  # noqa: E402

    other = sitegate.RealOps if backend == "caddy" else sitegate.CaddyOps
    try:
        return sorted(p.name[:-len(other.SUFFIX)] for p in Path(other.VHOSTS).iterdir()
                      if p.name.endswith(other.SUFFIX))
    except OSError:
        return []


def check_web(choice) -> dict:
    """Which web server carries the guests' addresses, why, and the fix when it can't
    (or a warning when it works with a catch); addresses left for the other one."""
    detail = f"{choice.backend}: {choice.why}"
    if getattr(choice, "warning", ""):
        detail += f"; warning: {choice.warning}"
    ok, fix = choice.works, choice.fix
    left = web_leftovers(choice.backend)
    if left:
        other = "nginx" if choice.backend == "caddy" else "Caddy"
        detail += (f"; {len(left)} address(es) were made for {other} and are not served "
                   f"by {choice.backend}: {', '.join(left)}")
        ok = False
        fix = ((fix + "; ") if fix else "") + (
            f"open each again on {choice.backend}: python3 guests/guestctl.py web <name> for "
            "a guest (sb-…), python3 guests/guestctl.py files-web for sbx.…; a guest's site "
            f"is published again from its sandbox; then remove the old files")
    return _check("web", "Web addresses", ok, detail, fix)


def web_choice():
    import webchoice  # noqa: E402

    return webchoice.probe()


def check_language(settings: dict) -> "dict | None":
    """Only when GUESTS_LANG names another language than English: is its file there?"""
    code = texts.wanted(settings)
    if code == texts.DEFAULT:
        return None
    title = "Language"
    why = texts.problem(settings)
    if not why:
        return _check("language", title, True, f"{code} ({texts.locale_file(code, settings)})")
    return _check("language", title, False, why,
                  f"Put the language file at {texts.locale_file(code, settings)} (start from "
                  "python3 guests/scripts/export_locale.py en), or set GUESTS_LANG=en in "
                  f"{_env_name()}")


def doctor(run=subprocess.run, get_me=telegram_get_me, resolve=resolve_ipv4,
           detect_ip=detect_server_ip, cf_zone=cloudflare_zone, is_active=unit_active,
           web=None) -> list:
    """The checks; `web` (a function giving webchoice's Choice) adds the web server's."""
    s = guestenv.load()
    d = guestenv.domain(s)
    ip = (s.get("SERVER_IP") or "").strip() or (detect_ip() if d else "")
    checks = [check_docker(run), check_bot(s, get_me), check_owner(s),
              check_domain(d, ip, resolve, cf_zone), check_services(is_active)]
    if web is not None:
        checks.append(check_web(web()))
    language = check_language(s)
    return checks + [language] if language else checks


def cmd_doctor(a) -> int:
    checks = doctor(web=web_choice)
    if a.json:
        print(json.dumps({"checks": checks}, ensure_ascii=False))
        return 0          # the JSON carries the answer; the wizard reads "ok" per check
    for c in checks:
        print(f"{'OK  ' if c['ok'] else 'FAIL'}  {c['title']}: {c['detail']}")
        if not c["ok"]:
            print(f"      -> {c['fix']}")
    return 0 if all(c["ok"] for c in checks) else 1


def cmd_image_tag(a) -> int:
    print(default_image())
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="guestctl.py")
    sub = ap.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add")
    add.add_argument("name")
    add.add_argument("--tg", type=int, required=True)
    add.add_argument("--limit", type=int, default=None,
                     help="tokens per week (default: from `defaults`)")
    add.add_argument("--image", default=None)
    add.add_argument("--powers", choices=powers.CHOICES, default="short", help=powers.HELP)
    add.add_argument("--disk-gb", type=int, default=guest_disk.DEFAULT_GB,
                     help="the guest's own disk in GB (0: Docker volumes, no cap)")
    add.add_argument("--docker", choices=("main", "guests"),
                     help="where it lives: the second Docker (guests) when there is one, else the server's (main)")
    add.add_argument("--reuse-files", action="store_true",
                     help="give the new guest what a removed guest of this name left")
    sub.add_parser("list").add_argument("--json", action="store_true")
    lim = sub.add_parser("limit")
    lim.add_argument("name")
    lim.add_argument("tokens", type=int)
    cl = sub.add_parser("claude")
    cl.add_argument("name")
    cl.add_argument("json")
    sub.add_parser("defaults").add_argument("--set", default=None)
    sub.add_parser("owner-key").add_argument("--remove", action="store_true")
    sub.add_parser("doctor").add_argument("--json", action="store_true")
    sub.add_parser("files-web")
    sub.add_parser("image-tag")
    for c in ("check", "stop", "start", "remove", "web-off"):
        sub.add_parser(c).add_argument("name")
    sub.add_parser("web").add_argument("name")
    rl = sub.add_parser("rules")
    rl.add_argument("name")
    rl.add_argument("rules")
    sub.add_parser("folders").add_argument("name")
    sub.add_parser("session").add_argument("name")
    rec = sub.add_parser("recreate")
    rec.add_argument("name")
    rec.add_argument("--image")
    rec.add_argument("--powers", choices=powers.CHOICES, help=powers.HELP + "; default: as it is now")
    rec.add_argument("--force", action="store_true")
    rec.add_argument("--fresh", action="store_true", help="the clean image: what the guest installed is gone")
    dm = sub.add_parser("docker-move", help="the whole sandbox into the second Docker (move.py)")
    dm.add_argument("name")
    dm.add_argument("--force", action="store_true", help="even with terminals open")
    dm.add_argument("--copy-disk", action="store_true", help="keep a copy of its disk as it was")
    dm.add_argument("--back", action="store_true")
    dm.add_argument("--finish", action="store_true")
    dm.add_argument("--recover", action="store_true", help="after a move that was cut off")
    mv = sub.add_parser("disk-move")
    mv.add_argument("name")
    mv.add_argument("--gb", type=int, default=guest_disk.DEFAULT_GB)
    mv.add_argument("--image", help="recreate on this image too (one stop for the guest)")
    sub.add_parser("disk-watch")
    ad = sub.add_parser("address")
    ad.add_argument("name")
    ad.add_argument("address", help="sb-<address>.<domain> instead of sb-<name>")
    sub.add_parser("move-domain").add_argument("--from", dest="old", required=True,
                                               help="the domain the guests were on")
    a = ap.parse_args(argv)
    return {"add": cmd_add, "list": cmd_list, "check": cmd_check, "limit": cmd_limit,
            "recreate": cmd_recreate, "web": cmd_web, "rules": cmd_rules, "folders": cmd_folders, "session": cmd_session, "doctor": cmd_doctor,
            "files-web": cmd_files_web, "image-tag": cmd_image_tag, "disk-move": cmd_disk_move,
            "docker-move": lambda x: move.cmd_move(x, sys.modules[__name__]),
            "disk-watch": cmd_disk_watch, "move-domain": cmd_move_domain,
            "address": cmd_address, "claude": cmd_claude, "defaults": cmd_defaults,
            "owner-key": cmd_owner_key}.get(a.cmd, cmd_simple)(a)


if __name__ == "__main__":
    sys.exit(main())
