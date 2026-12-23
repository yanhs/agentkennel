"""guestctl builds the guest container safely: own network, localhost-only port,
resource limits, turnstile addresses, and no host folders inside."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import guestctl as gc  # noqa: E402


def args():
    return gc.container_args("anna", port=18101, secret="sbx-PASS", password="pw-1",
                             image="agentkennel-guest:latest", public_key="anna-k3y")


def pairs(argv, flag):
    return [argv[i + 1] for i, a in enumerate(argv) if a == flag]


def test_runs_on_the_sandbox_network_only():
    argv = args()
    assert pairs(argv, "--network") == ["sbx"]
    assert "--privileged" not in argv
    assert "no-new-privileges:true" in pairs(argv, "--security-opt")


def test_port_is_published_on_localhost_only():
    assert pairs(args(), "-p") == ["127.0.0.1:18101:8765"]


def test_has_memory_cpu_and_process_limits():
    argv = args()
    assert pairs(argv, "--memory") == pairs(argv, "--memory-swap")  # no swap growth
    assert pairs(argv, "--cpus") and pairs(argv, "--pids-limit")


def test_talks_to_claude_and_telegram_only_through_the_turnstiles():
    env = dict(e.split("=", 1) for e in pairs(args(), "-e"))
    assert env["ANTHROPIC_BASE_URL"] == "http://172.31.250.1:8790"
    assert env["ANTHROPIC_AUTH_TOKEN"] == "sbx-PASS"
    assert env["TG_BRIDGE_API_BASE"] == "http://172.31.250.1:8792"
    assert "CLAUDE_CODE_OAUTH_TOKEN" not in env and "ANTHROPIC_API_KEY" not in env


def test_only_named_volumes_and_the_public_folder():
    mounts = pairs(args(), "-v")
    host = [m for m in mounts if m.startswith("/")]
    assert host == [f"{gc.PUBLIC_ROOT}/anna-k3y:/work/public"]
    for mount in mounts:
        if not mount.startswith("/"):
            assert mount.split(":", 1)[0].startswith("sbx-anna-")


def test_public_link_address_is_given_to_the_agent():
    env = dict(e.split("=", 1) for e in pairs(args(), "-e"))
    assert env["PUBLIC_DIR"] == "/work/public"
    assert env["PUBLIC_URL"] == "https://sbx.example.test/f/anna-k3y"


def test_public_key_is_long_and_random():
    a, b = gc.new_public_key("anna"), gc.new_public_key("anna")
    assert a != b and a.startswith("anna-") and len(a) >= len("anna-") + 16


def test_owner_ids_are_validated():
    import pytest

    with pytest.raises(ValueError):
        gc.container_args("Bad Name", port=1, secret="s", password="p", image="i",
                          public_key="k")


def test_sandbox_gets_a_fixed_address_for_its_sites():
    argv = gc.container_args("anna", port=18101, secret="s", password="p", image="i",
                             public_key="k", ip="172.31.250.11")
    assert pairs(argv, "--ip") == ["172.31.250.11"]


def test_next_ip_takes_the_lowest_free_address():
    assert gc.next_ip(set()) == "172.31.250.11"
    assert gc.next_ip({"172.31.250.11", "172.31.250.13"}) == "172.31.250.12"


def test_dashboard_knows_its_public_address():
    env = dict(e.split("=", 1) for e in pairs(args(), "-e"))
    assert env["AGENTKENNEL_ORIGIN"] == "https://sb-anna.example.test"


def test_dashboard_vhost_points_at_the_localhost_port_only():
    text = gc.dashboard_vhost("anna", 18101)
    assert "server_name sb-anna.example.test;" in text
    assert "proxy_pass http://127.0.0.1:18101;" in text


def test_recreate_refuses_while_terminals_are_open(monkeypatch):
    import pytest

    monkeypatch.setattr(gc, "_registry", lambda: {"anna": {"port": 1, "telegram_id": 2}})
    monkeypatch.setattr(gc, "live_terminals", lambda name: ["cs-1234: 1 windows"])
    removed = []
    monkeypatch.setattr(gc, "_docker", lambda *a, **k: removed.append(a))
    args = type("A", (), {"name": "anna", "image": None, "force": False})()
    with pytest.raises(SystemExit) as exc:
        gc.cmd_recreate(args)
    assert "terminals open" in str(exc.value)
    assert not any(a[:1] == ("rm",) for a in removed)


def test_an_init_process_reaps_orphans():
    """Services daemonize and leave orphans; without an init they'd pile up as zombies."""
    assert "--init" in args()


def rules_text():
    return "\n".join(m + "\n" + r for m, r in gc.seed_rules("https://u", "example.test"))


def test_the_agent_is_told_how_to_run_services():
    assert "<!-- sbx-services -->" in rules_text()
    assert "/work/.services/" in rules_text()
    assert "/services" in rules_text()            # where the human sees them
    assert "tell the person" in rules_text()      # the agent must tell the human


def test_services_limit_is_one_number_everywhere():
    env = dict(e.split("=", 1) for e in pairs(args(), "-e"))
    assert gc.SERVICES_MAX == 10
    assert env["SERVICES_MAX"] == str(gc.SERVICES_MAX)      # the keeper reads it
    assert f"At most {gc.SERVICES_MAX} services" in rules_text()   # the agent's rule too


def test_the_tmux_placeholder_is_not_a_terminal(monkeypatch):
    """hold-<hex> only keeps the tmux server up (library_cli.hold_server): it must not
    block a recreate forever."""
    class R:
        stdout = "hold-6141cd60: 1 windows (created x)\ncs-1cf36ae5: 1 windows (created y)\n"
    monkeypatch.setattr(gc, "_docker", lambda *a, **k: R())
    assert gc.live_terminals("anna") == ["cs-1cf36ae5: 1 windows (created y)"]
    R.stdout = "hold-6141cd60: 1 windows\n"
    assert gc.live_terminals("anna") == []


def test_process_limit_leaves_room():
    """4096 slots (threads count too: one Claude is ~15). With the init reaping orphans
    a sandbox uses ~40; the limit only stops a runaway (10 guests x 4096 is well under
    the host's threads-max of ~187k)."""
    assert pairs(args(), "--pids-limit") == ["4096"]


def test_new_guests_get_the_image_of_this_agentkennel_version(monkeypatch):
    """agentkennel-guest:<version> is built from this repo by install.sh (its keeper is the
    core services_keeper.py); GUEST_IMAGE in guests/.env picks another one."""
    monkeypatch.setattr(gc, "repo_version", lambda: "v2.0.0")
    assert gc.default_image() == "agentkennel-guest:v2.0.0"
    monkeypatch.setenv("GUEST_IMAGE", "my-guest:1")
    assert gc.default_image() == "my-guest:1"


def test_repo_version_is_a_valid_image_tag():
    import re
    assert re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", gc.repo_version())


class FakeOps:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        return lambda *a: self.calls.append((name, *a))


def test_taking_the_address_down_never_falls_through():
    """Same order as sitegate: a 404 stub first (Cloudflare keeps routing the name for a
    while; without a vhost nginx would answer with another guest's login page), then DNS,
    then the stub and the certificate."""
    ops = FakeOps()
    gc.take_down_web("anna", ops, delay=0)
    names = [c[0] for c in ops.calls]
    assert names == ["write_vhost", "reload", "dns_delete", "remove_vhost", "reload",
                     "cert_delete"]
    assert ops.calls[0][1] == "sb-anna.example.test" and "404" in ops.calls[0][2]


def test_remove_takes_the_address_down_too(monkeypatch, tmp_path):
    """Otherwise sb-<name> keeps pointing at a freed port the next guest may get."""
    monkeypatch.setattr(gc, "DATA", tmp_path)
    downs = []
    monkeypatch.setattr(gc, "_docker", lambda *a, **k: None)
    monkeypatch.setattr(gc, "_registry", lambda: {"anna": {"port": 18101}})
    monkeypatch.setattr(gc, "_save_registry", lambda reg: None)
    monkeypatch.setattr(gc, "web_exists", lambda name: True)
    monkeypatch.setattr(gc, "take_down_web", lambda name, ops=None, delay=90: downs.append(name))
    monkeypatch.setattr(gc.ts.GuestBook, "remove", lambda self, name: None)
    args = type("A", (), {"cmd": "remove", "name": "anna"})()
    gc.cmd_simple(args)
    assert downs == ["anna"]


# --------------------------------------------------------------------------- #
# configuration instead of one server's names
# --------------------------------------------------------------------------- #
def test_the_core_services_keeper_is_reachable_from_the_host():
    """The host's Telegram relay asks the sandbox keeper at <sandbox ip>:9876 (/services);
    the core keeper listens on localhost unless told otherwise."""
    env = dict(e.split("=", 1) for e in pairs(args(), "-e"))
    assert env["SERVICES_BIND"] == "0.0.0.0"


def test_without_a_domain_a_sandbox_is_not_made(monkeypatch, tmp_path):
    import pytest

    monkeypatch.setenv("GUESTS_ENV_FILE", str(tmp_path / "none.env"))
    with pytest.raises(SystemExit) as exc:
        args()
    assert "GUESTS_DOMAIN" in str(exc.value)


def test_the_seed_gets_the_agents_rules_with_the_domain_and_link():
    argv = gc.seed_argv("anna", "sbx-PASS", 42, "anna-k3y")
    assert argv[:6] == ["docker", "exec", "sbx-anna", "python3", "-c", gc.SEED]
    assert argv[6:8] == ["sbx-PASS", "42"]
    rules = json.loads(argv[8])
    assert [m for m, _ in rules] == ["<!-- sbx-public-files -->", "<!-- sbx-sites -->",
                                     "<!-- sbx-services -->"]
    assert "https://sbx.example.test/f/anna-k3y/<file name>" in rules[0][1]
    assert "<site>-<guest>.example.test" in rules[1][1]
    assert "sys.argv[3]" in gc.SEED


def test_the_wall_check_names_only_the_module_s_own_walls():
    """turnstiles, the host's ssh and nginx, the internet — nothing of another setup."""
    labels = [label for label, _, _ in gc.check_targets()]
    assert labels == ["Claude turnstile", "Telegram turnstile", "server's ssh", "server's nginx",
                      "internet (example.com:443)"]


def test_files_vhost_is_rendered_for_the_domain_and_public_folder():
    text = gc.files_vhost()
    assert "server_name sbx.example.test;" in text
    assert f"alias {gc.PUBLIC_ROOT}/;" in text
    assert "disable_symlinks on;" in text and "@" not in text.replace("$", "")


# --------------------------------------------------------------------------- #
# list --json, limit
# --------------------------------------------------------------------------- #
import json  # noqa: E402

import pytest  # noqa: E402


@pytest.fixture
def data(tmp_path, monkeypatch):
    d = tmp_path / "data"
    d.mkdir()
    monkeypatch.setattr(gc, "DATA", d)
    monkeypatch.setattr(gc, "REGISTRY", d / "sandboxes.json")
    return d


def next_monday() -> int:
    """Monday 00:00 (DAY_TZ) after now, worked out at test time."""
    from datetime import datetime, time as dtime, timedelta
    today = datetime.now(gc.ts.DAY_TZ).date()
    monday = today + timedelta(days=7 - today.weekday())
    return int(datetime.combine(monday, dtime(0), gc.ts.DAY_TZ).timestamp())


def _two_guests(data, monkeypatch):
    import math
    import time as _time
    book = gc.ts.GuestBook(data / "guests.json")
    book.add("anna", 140_000_000, 111)
    book.add("boris", 35_000, 222)
    book.set_enabled("boris", False)
    opened = _time.time()
    gc.ts.Ledger(data / "usage.db").record("anna", "opus", {"input_tokens": 1000}, ts_=opened)
    (data / "sandboxes.json").write_text(json.dumps({
        "anna": {"port": 18101, "telegram_id": 111, "created": "2026-10-27 08:54:00"},
        "boris": {"port": 18102, "telegram_id": 222, "created": "2026-10-27 09:00:00"}}))
    states = {"anna": "running", "boris": ""}
    monkeypatch.setattr(gc, "container_state", lambda name: states[name] or "missing")
    monkeypatch.setattr(gc, "web_exists", lambda name: name == "anna")
    return math.ceil(opened + 5 * 3600)


OLD_CLAUDE = {"mode": "owner_sub", "owner_mode": "owner_sub", "has_key": False, "last4": None,
              "usd": None, "usd_week": 20}


def test_list_json_shape(data, monkeypatch, capsys):
    """Decision 30.10.2026: a 5-hour and a weekly limit, like the subscription's."""
    window_end = _two_guests(data, monkeypatch)
    assert gc.main(["list", "--json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out == {"guests": [
        {"name": "anna", "telegram_id": 111, "port": 18101, "state": "running", "enabled": True,
         "five_hour": {"used": 1000, "limit": 20_000_000, "resets_at": window_end},
         "seven_day": {"used": 1000, "limit": 140_000_000, "resets_at": next_monday()},
         "url": "https://sb-anna.example.test", "created": "2026-10-27 08:54:00",
         "web": True, "rules": {}, "rules_active": False, "container": "sbx-anna", "docker": "main",
         "claude": OLD_CLAUDE},
        {"name": "boris", "telegram_id": 222, "port": 18102, "state": "missing", "enabled": False,
         "five_hour": {"used": 0, "limit": 5_000, "resets_at": 0},
         "seven_day": {"used": 0, "limit": 35_000, "resets_at": next_monday()},
         "url": None, "created": "2026-10-27 09:00:00",
         "web": True, "rules": {}, "rules_active": False, "container": "sbx-boris", "docker": "main",
         "claude": OLD_CLAUDE}],
        "owner_key": {"set": False, "last4": None}, "owner_key_week_usd": 0}


def test_list_line_shows_the_five_hours_and_the_week(data, monkeypatch, capsys):
    _two_guests(data, monkeypatch)
    assert gc.main(["list"]) == 0
    anna = [x for x in capsys.readouterr().out.splitlines() if x.startswith("anna")][0]
    assert "5h 1000 of 20000000" in anna and "week 1000 of 140000000" in anna, anna


def test_a_new_guest_gets_a_week_of_seven_old_days():
    """The old default was 20M a day: the week is 140M, the 5 hours 20M."""
    assert gc.DEFAULT_LIMIT == 140_000_000
    assert gc.ts.five_hour_of(gc.DEFAULT_LIMIT) == 20_000_000


def test_list_json_with_no_guests_yet(data, capsys):
    assert gc.main(["list", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {
        "guests": [], "owner_key": {"set": False, "last4": None}, "owner_key_week_usd": 0}


def test_container_state_is_missing_without_a_container(monkeypatch):
    class R:
        stdout, returncode = "", 1
    monkeypatch.setattr(gc, "_docker", lambda *a, **k: R())
    assert gc.container_state("anna") == "missing"
    R.stdout, R.returncode = "exited\n", 0
    assert gc.container_state("anna") == "exited"


def test_limit_sets_the_week_and_the_five_hours_get_a_seventh(data, capsys):
    book = gc.ts.GuestBook(data / "guests.json")
    book.add("anna", 140_000_000, 111)
    assert gc.main(["limit", "anna", "35000000"]) == 0
    g = gc.ts.GuestBook(data / "guests.json").get("anna")
    assert (g.five_hour_limit, g.week_limit) == (5_000_000, 35_000_000)
    out = capsys.readouterr().out
    assert "35000000" in out and "5000000" in out and "week" in out


def test_limit_of_an_unknown_guest_is_refused(data):
    with pytest.raises(SystemExit) as exc:
        gc.main(["limit", "nobody", "10"])
    assert "nobody" in str(exc.value)


def test_limit_must_not_be_negative(data):
    gc.ts.GuestBook(data / "guests.json").add("anna", 1, 1)
    with pytest.raises(SystemExit):
        gc.main(["limit", "anna", "-5"])


# --------------------------------------------------------------------------- #
# doctor: the setup wizard's checks
# --------------------------------------------------------------------------- #
class Run:
    def __init__(self, rc=0, out="", err="", missing=False):
        self.rc, self.out, self.err, self.missing, self.calls = rc, out, err, missing, []

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        if self.missing:
            raise FileNotFoundError(argv[0])
        return type("R", (), {"returncode": self.rc, "stdout": self.out, "stderr": self.err})()


def keys(check):
    return set(check)


def test_docker_check():
    ok = gc.check_docker(Run(out="27.3.1\n"))
    assert ok["ok"] and ok["id"] == "docker" and "27.3.1" in ok["detail"] and ok["fix"] == ""
    denied = gc.check_docker(Run(rc=1, err="permission denied while trying to connect"))
    assert not denied["ok"] and "usermod -aG docker" in denied["fix"]
    absent = gc.check_docker(Run(missing=True))
    assert not absent["ok"] and "install" in absent["fix"].lower()


def test_bot_check():
    good = gc.check_bot({"GUEST_BOT_TOKEN": "1:T"}, get_me=lambda token: "my_guest_bot")
    assert good["ok"] and good["detail"] == "@my_guest_bot"
    unset = gc.check_bot({}, get_me=lambda token: pytest.fail("no call without a token"))
    assert not unset["ok"] and "BotFather" in unset["fix"] and "GUEST_BOT_TOKEN" in unset["fix"]

    def refuse(token):
        raise RuntimeError("401 Unauthorized")
    bad = gc.check_bot({"GUEST_BOT_TOKEN": "1:T"}, get_me=refuse)
    assert not bad["ok"] and "401" in bad["detail"] and "GUEST_BOT_TOKEN" in bad["fix"]


def test_get_me_sends_a_user_agent_and_a_short_timeout():
    seen = {}

    def opener(req, timeout):
        seen.update(ua=req.get_header("User-agent"), timeout=timeout, url=req.full_url)

        class Resp:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return b'{"ok": true, "result": {"username": "my_guest_bot"}}'
        return Resp()
    assert gc.telegram_get_me("1:T", opener=opener) == "my_guest_bot"
    assert seen["url"] == "https://api.telegram.org/bot1:T/getMe"
    assert seen["timeout"] <= 10 and "urllib" not in (seen["ua"] or "urllib").lower()


@pytest.mark.parametrize("value,ok", [("123456789", True), ("", False), ("@me", False),
                                      (None, False)])
def test_owner_check(value, ok):
    c = gc.check_owner({"OWNER_TG_ID": value} if value is not None else {})
    assert c["ok"] is ok and c["id"] == "owner"
    if not ok:
        assert "OWNER_TG_ID" in c["fix"]


def test_domain_check_resolves_to_this_server():
    resolve = {"sb-test.example.org": ["203.0.113.5"]}.get
    c = gc.check_domain("example.org", "203.0.113.5", resolve=lambda h: resolve(h) or [])
    assert c["ok"] and "203.0.113.5" in c["detail"]


def test_domain_check_falls_back_to_the_domain_itself():
    names = {"example.org": ["203.0.113.5"]}
    c = gc.check_domain("example.org", "203.0.113.5", resolve=lambda h: names.get(h, []))
    assert c["ok"]


def test_domain_elsewhere_fails_unless_cloudflare_manages_it():
    names = {"example.org": ["104.16.0.1"]}
    c = gc.check_domain("example.org", "203.0.113.5", resolve=lambda h: names.get(h, []))
    assert not c["ok"] and "104.16.0.1" in c["detail"] and "203.0.113.5" in c["fix"]
    cf = gc.check_domain("example.org", "203.0.113.5", resolve=lambda h: names.get(h, []),
                         cf_zone=lambda d: "example.org")
    assert cf["ok"] and "Cloudflare" in cf["detail"]


def test_domain_check_without_settings():
    c = gc.check_domain("", "203.0.113.5", resolve=lambda h: pytest.fail("no lookup"))
    assert not c["ok"] and "GUESTS_DOMAIN" in c["fix"]
    c = gc.check_domain("example.org", "", resolve=lambda h: ["203.0.113.5"])
    assert not c["ok"] and "SERVER_IP" in c["fix"]


def test_services_check():
    up = gc.check_services(lambda unit: True)
    assert up["ok"]
    half = gc.check_services(lambda unit: "tgrelay" not in unit)
    assert not half["ok"] and "agentkennel-guest-tgrelay" in half["detail"]
    assert "install.sh" in half["fix"]


def test_unit_active_asks_the_system_then_the_user_manager():
    calls = []

    def run(argv, **kw):
        calls.append(argv)
        return type("R", (), {"returncode": 0 if "--user" in argv else 3})()
    assert gc.unit_active("agentkennel-guest-turnstile.service", run=run)
    assert calls[0][:2] == ["systemctl", "is-active"] and "--user" in calls[1]


def test_doctor_without_any_settings_fails_every_check_with_a_fix(monkeypatch, tmp_path):
    monkeypatch.setenv("GUESTS_ENV_FILE", str(tmp_path / "none.env"))
    checks = gc.doctor(run=Run(missing=True), get_me=lambda t: pytest.fail("no token"),
                       resolve=lambda h: [], detect_ip=lambda: "", cf_zone=lambda d: None,
                       is_active=lambda u: False)
    assert [c["id"] for c in checks] == ["docker", "bot", "owner", "domain", "services"]
    for c in checks:
        assert keys(c) == {"id", "title", "ok", "detail", "fix"}
        assert c["ok"] is False and c["fix"] and c["title"]


def test_doctor_all_good(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text("GUESTS_DOMAIN=example.org\nGUEST_BOT_TOKEN=1:T\nOWNER_TG_ID=42\n"
                   "SERVER_IP=203.0.113.5\n")
    monkeypatch.setenv("GUESTS_ENV_FILE", str(env))
    checks = gc.doctor(run=Run(out="27.0\n"), get_me=lambda t: "b", resolve=lambda h: ["203.0.113.5"],
                       detect_ip=lambda: pytest.fail("SERVER_IP is set"), cf_zone=lambda d: None,
                       is_active=lambda u: True)
    assert all(c["ok"] for c in checks), checks


def test_doctor_detects_the_server_ip_when_not_set(monkeypatch, tmp_path):
    env = tmp_path / ".env"
    env.write_text("GUESTS_DOMAIN=example.org\n")
    monkeypatch.setenv("GUESTS_ENV_FILE", str(env))
    checks = gc.doctor(run=Run(), get_me=lambda t: "b", resolve=lambda h: ["198.51.100.9"],
                       detect_ip=lambda: "198.51.100.9", cf_zone=lambda d: None,
                       is_active=lambda u: True)
    assert {c["id"]: c for c in checks}["domain"]["ok"]


def test_doctor_json_cli(monkeypatch, capsys):
    fake = [{"id": "docker", "title": "Docker", "ok": False, "detail": "d", "fix": "f"}]
    monkeypatch.setattr(gc, "doctor", lambda **kw: fake)
    assert gc.main(["doctor", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == {"checks": fake}
    assert gc.main(["doctor"]) == 1          # human form: failure is the exit code


def test_the_seed_program_writes_each_rule_once(tmp_path):
    """SEED itself, run against a temporary folder instead of the sandbox's /app and /root."""
    import subprocess
    code = gc.SEED.replace("/app/", f"{tmp_path}/app/").replace("/root/", f"{tmp_path}/root/")
    argv = gc.seed_argv("anna", "sbx-PASS", 42, "anna-k3y")
    for _ in range(2):                                     # a recreate seeds again
        r = subprocess.run(["python3", "-c", code, *argv[6:]], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
    md = (tmp_path / "root" / ".claude" / "CLAUDE.md").read_text()
    expected = "".join("\n" + m + "\n" + rule for m, rule in json.loads(argv[8]))
    assert md == expected
    bridge = json.loads((tmp_path / "app" / ".sessions" / "telegram.json").read_text())
    assert bridge == {"enabled": True, "token": "sbx-PASS", "owner": 42}


def test_the_sandbox_knows_the_servers_public_ip():
    """guard_secrets in the sandbox blocks a commit with the server's IP; inside Docker
    the interfaces are private, so the host hands its public IPs in."""
    argv = gc.container_args("anna", port=1, secret="s", password="p", image="i",
                             public_key="k", public_ips="203.0.113.7")
    env = dict(e.split("=", 1) for e in pairs(argv, "-e"))
    assert env["AGENTKENNEL_PUBLIC_IPS"] == "203.0.113.7"
    argv = gc.container_args("anna", port=1, secret="s", password="p", image="i",
                             public_key="k", public_ips="")
    assert not any(e.startswith("AGENTKENNEL_PUBLIC_IPS=") for e in pairs(argv, "-e"))


def test_host_public_ips_come_from_the_secrets_guard(monkeypatch):
    import types
    fake = types.SimpleNamespace(discover_global_ipv4=lambda: {"203.0.113.9", "203.0.113.7"})
    monkeypatch.setitem(sys.modules, "guard_secrets", fake)
    assert gc.host_public_ips() == "203.0.113.7,203.0.113.9"
    broken = types.SimpleNamespace(discover_global_ipv4=lambda: 1 / 0)
    monkeypatch.setitem(sys.modules, "guard_secrets", broken)
    assert gc.host_public_ips() == ""                     # never stops a guest's sandbox


# ── v2.1.0: AGENTKENNEL_* names; containers made earlier carry AGENTDECK_* ───────────
import pytest  # noqa: E402


@pytest.mark.parametrize("env_name", ["AGENTDECK_PASSWORD", "AGENTKENNEL_PASSWORD"])
def test_recreate_reads_the_password_under_either_name(monkeypatch, env_name):
    """A sandbox created before v2.1.0 has AGENTDECK_PASSWORD in `docker inspect`; a new
    one has AGENTKENNEL_PASSWORD. Either is carried into the new container."""
    import json as _json
    monkeypatch.setattr(gc, "_registry", lambda: {"anna": {"port": 18101, "telegram_id": 2,
                                                           "public_key": "anna-k3y",
                                                           "image": "agentdeck-guest:v2.0.5",
                                                           "ip": "172.31.250.11"}})
    monkeypatch.setattr(gc, "_save_registry", lambda reg: None)
    monkeypatch.setattr(gc, "live_terminals", lambda name: [])
    monkeypatch.setattr(gc, "_public_folder", lambda key: None)
    monkeypatch.setattr(gc, "_wait_running", lambda name: None)
    monkeypatch.setattr(gc, "public_base_url", lambda: "https://sbx.example.test/f")
    monkeypatch.setattr(gc, "host_public_ips", lambda: "")
    monkeypatch.setattr(gc.time, "sleep", lambda s: None)
    monkeypatch.setattr(gc.subprocess, "run", lambda *a, **k: None)
    calls = []

    class R:
        stdout = _json.dumps(["ANTHROPIC_AUTH_TOKEN=sbx-PASS", f"{env_name}=pw-1", "X=1"])

    def docker(*argv, check=True):
        calls.append(argv)
        return R()
    monkeypatch.setattr(gc, "_docker", docker)
    args = type("A", (), {"name": "anna", "image": None, "force": False, "fresh": True})()
    assert gc.cmd_recreate(args) == 0
    run = next(a for a in calls if a[:1] == ("run",))
    env = dict(e.split("=", 1) for e in pairs(list(run), "-e"))
    assert env["AGENTKENNEL_PASSWORD"] == "pw-1" and env["AGENTDECK_PASSWORD"] == "pw-1"
    assert run[-1] == "agentdeck-guest:v2.0.5"     # the image it had: no rollout here


def test_new_containers_get_both_names():
    """New code reads the new name; an older image inside (until a rollout) the old one."""
    env = dict(e.split("=", 1) for e in pairs(args(), "-e"))
    for name in ("PASSWORD", "SITE", "ORIGIN"):
        assert env[f"AGENTKENNEL_{name}"] == env[f"AGENTDECK_{name}"], name
    argv = gc.container_args("anna", port=1, secret="s", password="p", image="i",
                             public_key="k", public_ips="203.0.113.7")
    env = dict(e.split("=", 1) for e in pairs(argv, "-e"))
    assert env["AGENTKENNEL_PUBLIC_IPS"] == env["AGENTDECK_PUBLIC_IPS"] == "203.0.113.7"


def test_the_guest_image_has_the_new_name(monkeypatch):
    monkeypatch.setattr(gc, "repo_version", lambda: "v2.1.0")
    monkeypatch.delenv("GUEST_IMAGE", raising=False)
    assert gc.default_image() == "agentkennel-guest:v2.1.0"


def test_services_check_accepts_the_old_unit_names():
    """The owner's server still runs agentdeck-guest-* (user units from before v2.1.0)."""
    up = gc.check_services(lambda unit: unit.startswith("agentdeck-guest-"))
    assert up["ok"], up
    up = gc.check_services(lambda unit: unit.startswith("agentkennel-guest-"))
    assert up["ok"], up
    down = gc.check_services(lambda unit: "tgrelay" not in unit)
    assert not down["ok"] and "agentkennel-guest-tgrelay" in down["detail"]


def test_public_folder_made_by_root_with_the_right_modes_is_left_alone(tmp_path, monkeypatch):
    """A guest's public folder is a mount of its own disk, owned by root: a recreate must
    not fail on chmod when the modes are already right."""
    root = tmp_path / "public"
    (root / "anna-key").mkdir(parents=True)
    (root / "anna-key").chmod(0o755)
    root.chmod(0o711)
    monkeypatch.setattr(gc, "PUBLIC_ROOT", str(root))

    def refuse(self, mode, **kw):
        raise PermissionError(1, "Operation not permitted")
    monkeypatch.setattr(gc.Path, "chmod", refuse)
    assert gc._public_folder("anna-key") == root / "anna-key"


# --------------------------------------------------------------------------- #
# web-off: the guest keeps the bot and the agent, but no terminals in the browser
# (owner, 07.11.2026)
# --------------------------------------------------------------------------- #
def _book_with_anna(monkeypatch, tmp_path):
    book = gc.ts.GuestBook(tmp_path / "guests.json")
    book.add("anna", week_limit=10, telegram_id=1001)
    monkeypatch.setattr(gc, "DATA", tmp_path)
    return book


def test_web_off_takes_the_address_down_and_remembers(monkeypatch, tmp_path):
    book = _book_with_anna(monkeypatch, tmp_path)
    downs, docker = [], []
    monkeypatch.setattr(gc, "web_exists", lambda name: True)
    monkeypatch.setattr(gc, "take_down_web", lambda name, ops=None, delay=90: downs.append(name))
    monkeypatch.setattr(gc, "_docker", lambda *a, **k: docker.append(a))
    gc.cmd_simple(type("A", (), {"cmd": "web-off", "name": "anna"})())
    assert downs == ["anna"]
    assert book.get("anna").web is False
    assert book.get("anna").enabled is True                  # the bot and agent stay
    assert docker == []                                      # the sandbox keeps running


def test_web_off_without_an_address_still_remembers(monkeypatch, tmp_path):
    book = _book_with_anna(monkeypatch, tmp_path)
    monkeypatch.setattr(gc, "web_exists", lambda name: False)
    monkeypatch.setattr(gc, "take_down_web", lambda *a, **k: pytest.fail("nothing to take down"))
    gc.cmd_simple(type("A", (), {"cmd": "web-off", "name": "anna"})())
    assert book.get("anna").web is False


def test_start_does_not_bring_web_back(monkeypatch, tmp_path):
    book = _book_with_anna(monkeypatch, tmp_path)
    book.set_web("anna", False)
    book.set_enabled("anna", False)
    monkeypatch.setattr(gc, "_docker", lambda *a, **k: None)
    gc.cmd_simple(type("A", (), {"cmd": "start", "name": "anna"})())
    assert book.get("anna").enabled is True and book.get("anna").web is False


def test_web_off_is_a_command():
    import inspect
    assert '"web-off"' in inspect.getsource(gc.main)


# --------------------------------------------------------------------------- #
# rules: what a guest's agent may do (owner, 12.11.2026), set from the Server page
# --------------------------------------------------------------------------- #
SITE_RULES = {"on": True, "work": "The website bakery.example", "folders": ["/work/bakery-site"],
              "actions": {"edit": True, "publish": False}, "flag": True}


def test_rules_are_set_and_listed(monkeypatch, tmp_path, capsys):
    import json as _json
    book = _book_with_anna(monkeypatch, tmp_path)
    gc.cmd_rules(type("A", (), {"name": "anna", "rules": _json.dumps(SITE_RULES)})())
    assert book.get("anna").rules["work"] == "The website bakery.example"
    monkeypatch.setattr(gc, "_registry", lambda: {"anna": {"port": 18101}})
    monkeypatch.setattr(gc, "container_state", lambda name: "running")
    monkeypatch.setattr(gc, "web_exists", lambda name: False)
    book.set_web("anna", False)
    [row] = gc.guests_report()
    assert row["web"] is False and row["rules"]["on"] is True and row["rules_active"] is True


def test_bad_rules_say_why(monkeypatch, tmp_path):
    _book_with_anna(monkeypatch, tmp_path)
    with pytest.raises(SystemExit) as e:
        gc.cmd_rules(type("A", (), {"name": "anna", "rules": '{"on": true, "folders": ["/etc"]}'})())
    assert "rules" in str(e.value)
    with pytest.raises(SystemExit):
        gc.cmd_rules(type("A", (), {"name": "anna", "rules": "not json"})())


def test_folders_lists_the_sandboxs_work_folders(monkeypatch, capsys):
    calls = []

    class R:
        returncode, stdout = 0, "bakery-site\nbakery-site-live\npublic\ntg-uploads\n"

    monkeypatch.setattr(gc, "_docker", lambda *a, **k: calls.append(a) or R())
    gc.cmd_folders(type("A", (), {"name": "anna"})())
    import json as _json
    assert _json.loads(capsys.readouterr().out) == {
        "folders": ["/work/bakery-site", "/work/bakery-site-live", "/work/public"],
        "always": ["/work/tg-uploads"]}    # the Telegram inbox: always allowed, no checkbox
    assert calls[0][:2] == ("exec", "sbx-anna")


def test_rules_and_folders_are_commands():
    import inspect
    src = inspect.getsource(gc.main)
    assert '"rules"' in src and '"folders"' in src


# --------------------------------------------------------------------------- #
# Task 7: per-guest Claude, defaults for new guests, the owner's key
# --------------------------------------------------------------------------- #
import io  # noqa: E402
import types  # noqa: E402

import claudekeys  # noqa: E402
import defaults as gdefaults  # noqa: E402

API_KEY = "sk-ant-api03-" + "A" * 30 + "WXYZ"
GUEST_KEY = "sk-ant-api03-" + "B" * 30 + "QRST"
OAT_KEY = "sk-ant-oat01-" + "C" * 30 + "LMNO"


def ns(**kw):
    return types.SimpleNamespace(**kw)


def stdin(monkeypatch, text):
    monkeypatch.setattr(sys, "stdin", io.StringIO(text))


def out_json(capsys):
    return json.loads(capsys.readouterr().out)


def fake_check(monkeypatch, ok=True, why="bad key"):
    seen = []

    def chk(kind, secret, **kw):
        seen.append((kind, secret))
        return (ok, "" if ok else why)
    monkeypatch.setattr(gc, "key_check", chk)
    return seen


def fake_add_env(data, monkeypatch):
    monkeypatch.setattr(gc, "domain", lambda: "example.test")
    monkeypatch.setattr(gc, "new_public_key", lambda name: name + "-k3y")
    monkeypatch.setattr(gc, "_public_folder", lambda k: None)
    monkeypatch.setattr(gc, "_docker", lambda *a, **k: None)
    monkeypatch.setattr(gc, "_wait_running", lambda *a, **k: None)
    monkeypatch.setattr(gc, "container_args", lambda *a, **k: ["docker", "run"])
    monkeypatch.setattr(gc, "seed_argv", lambda *a, **k: ["true"])
    monkeypatch.setattr(gc.time, "sleep", lambda s: None)
    monkeypatch.setattr(gc.subprocess, "run", lambda *a, **k: None)


def add_args(name="newbie", **kw):
    d = dict(name=name, tg=777, limit=None, image="img", disk_gb=0)
    d.update(kw)
    return ns(**d)


def test_defaults_missing_file_is_the_release_defaults(tmp_path):
    assert gdefaults.load(tmp_path) == {"claude_mode": "owner_key", "usd_week": 20,
                                        "notify_at": 0.8, "week_limit": 140000000,
                                        "web": True, "rules": {}}


def test_defaults_save_validates_and_round_trips(tmp_path):
    d = gdefaults.load(tmp_path)
    d.update(usd_week=50, notify_at=0.5, claude_mode="owner_sub")
    gdefaults.save(tmp_path, d)
    assert gdefaults.load(tmp_path)["usd_week"] == 50
    for bad in ({"usd_week": 0}, {"usd_week": 100001}, {"notify_at": 0}, {"notify_at": 1.5},
                {"week_limit": 0}, {"week_limit": 1.5}, {"web": "yes"}, {"rules": []},
                {"claude_mode": "nobody"}, {"bogus": 1}):
        with pytest.raises(ValueError):
            gdefaults.save(tmp_path, {**gdefaults.load(tmp_path), **bad})


def test_add_without_defaults_file_is_owner_key_20_dollars(data, monkeypatch, capsys):
    fake_add_env(data, monkeypatch)
    assert gc.cmd_add(add_args()) == 0
    g = gc.ts.GuestBook(data / "guests.json").get("newbie")
    assert g.claude["mode"] == "owner_key" and g.claude["owner_mode"] == "owner_key"
    assert g.claude["usd_week"] == 20 and g.claude["notify_at"] == 0.8
    assert g.week_limit == 140_000_000


def test_add_takes_the_saved_defaults(data, monkeypatch, capsys):
    fake_add_env(data, monkeypatch)
    gdefaults.save(data, {**gdefaults.load(data), "claude_mode": "owner_sub", "usd_week": 33,
                          "week_limit": 70_000_000})
    gc.cmd_add(add_args())
    g = gc.ts.GuestBook(data / "guests.json").get("newbie")
    assert g.claude["mode"] == "owner_sub" and g.claude["owner_mode"] == "owner_sub"
    assert g.claude["usd_week"] == 33 and g.week_limit == 70_000_000


def test_add_limit_given_wins_over_defaults(data, monkeypatch, capsys):
    fake_add_env(data, monkeypatch)
    gc.cmd_add(add_args(limit=5_000_000))
    assert gc.ts.GuestBook(data / "guests.json").get("newbie").week_limit == 5_000_000


def test_add_applies_rules_and_web_off_from_defaults(data, monkeypatch, capsys):
    fake_add_env(data, monkeypatch)
    gdefaults.save(data, {**gdefaults.load(data), "web": False, "rules": SITE_RULES})
    gc.cmd_add(add_args())
    g = gc.ts.GuestBook(data / "guests.json").get("newbie")
    assert g.web is False and g.rules["work"] == SITE_RULES["work"]


def test_add_warns_when_owner_key_default_has_no_key(data, monkeypatch, capsys):
    fake_add_env(data, monkeypatch)
    assert gc.cmd_add(add_args()) == 0
    assert json.loads(capsys.readouterr().out.strip().splitlines()[-1])["warning"] == "no_owner_key"


def test_add_has_no_warning_with_a_saved_owner_key(data, monkeypatch, capsys):
    fake_add_env(data, monkeypatch)
    claudekeys.KeyStore(data).set_owner(API_KEY)
    gc.cmd_add(add_args())
    assert "no_owner_key" not in capsys.readouterr().out


def test_claude_command_leaves_old_guests_alone_but_sets_the_asked_one(data, capsys):
    book = gc.ts.GuestBook(data / "guests.json")
    book.add("old", 10, 1)
    book.add("anna", 10, 2)
    book.add("zed", 10, 3)
    gc.cmd_claude(ns(name="anna", json='{"mode": "owner_key", "usd_week": 40}'))
    assert out_json(capsys)["ok"] is True
    raw = json.loads((data / "guests.json").read_text())["guests"]
    assert "claude" not in raw["old"] and "claude" not in raw["zed"]
    assert raw["anna"]["claude"]["mode"] == "owner_key" and raw["anna"]["claude"]["usd_week"] == 40


def test_claude_owner_sub_needs_understood(data, capsys):
    gc.ts.GuestBook(data / "guests.json").add("anna", 10, 2, claude={"mode": "owner_key"})
    assert gc.cmd_claude(ns(name="anna", json='{"mode": "owner_sub"}')) != 0
    assert out_json(capsys)["ok"] is False
    assert gc.ts.GuestBook(data / "guests.json").get("anna").claude["mode"] == "owner_key"
    assert gc.cmd_claude(ns(name="anna", json='{"mode": "owner_sub", "understood": true}')) == 0
    g = gc.ts.GuestBook(data / "guests.json").get("anna")
    assert g.claude["mode"] == "owner_sub"
    assert "understood" not in json.loads((data / "guests.json").read_text())["guests"]["anna"]["claude"]


def test_claude_rejects_bad_json_unknown_guest_and_unknown_fields(data, capsys):
    gc.ts.GuestBook(data / "guests.json").add("anna", 10, 2)
    for name, body in (("anna", "nope"), ("ghost", '{"mode": "owner_key"}'),
                       ("anna", '{"bogus": 1}'), ("anna", '{"usd_week": -1}')):
        assert gc.cmd_claude(ns(name=name, json=body)) != 0
        assert out_json(capsys)["ok"] is False


def test_claude_secret_reads_stdin_and_switches_without_notifying(data, monkeypatch, capsys):
    import threading
    import time as _time
    import guestenv
    gc.ts.GuestBook(data / "guests.json").add("anna", 10, 2, claude={"mode": "owner_key"})
    seen = fake_check(monkeypatch)
    stdin(monkeypatch, GUEST_KEY + "\n")
    told = []
    monkeypatch.setattr(guestenv, "notify_owner", lambda *a: told.append(a))   # the real seam
    assert gc.cmd_claude(ns(name="anna", json='{"secret": true}')) == 0
    for th in threading.enumerate():
        if th is not threading.current_thread() and th.daemon:
            th.join(1)
    _time.sleep(0.1)
    res = out_json(capsys)
    assert res["ok"] is True and GUEST_KEY not in json.dumps(res)
    assert seen == [("api", GUEST_KEY)]
    assert gc.ts.GuestBook(data / "guests.json").get("anna").claude["mode"] == "own"
    assert claudekeys.KeyStore(data).get("anna") == ("api", GUEST_KEY)
    assert told == []


def test_the_notify_seam_is_not_vacuous(data, monkeypatch):
    """Control: with the default notify the same switch DOES reach guestenv.notify_owner."""
    import threading
    import guestenv
    gc.ts.GuestBook(data / "guests.json").add("anna", 10, 2, claude={"mode": "owner_key"})
    told = []
    monkeypatch.setattr(guestenv, "notify_owner", lambda *a: told.append(a))
    claudekeys.switch_own(gc.ts.GuestBook(data / "guests.json"), claudekeys.KeyStore(data),
                          "anna", GUEST_KEY, check=lambda k, s: (True, ""))
    for th in threading.enumerate():
        if th is not threading.current_thread() and th.daemon:
            th.join(1)
    assert len(told) == 1


def test_claude_secret_failing_check_changes_nothing(data, monkeypatch, capsys):
    gc.ts.GuestBook(data / "guests.json").add("anna", 10, 2, claude={"mode": "owner_key"})
    fake_check(monkeypatch, ok=False)
    stdin(monkeypatch, GUEST_KEY)
    assert gc.cmd_claude(ns(name="anna", json='{"secret": true}')) != 0
    res = out_json(capsys)
    assert res["ok"] is False and GUEST_KEY not in json.dumps(res)
    assert gc.ts.GuestBook(data / "guests.json").get("anna").claude["mode"] == "owner_key"
    assert claudekeys.KeyStore(data).get("anna") is None


def test_owner_key_saves_after_the_check_and_prints_only_last4(data, monkeypatch, capsys):
    seen = fake_check(monkeypatch)
    stdin(monkeypatch, API_KEY + "\n")
    assert gc.cmd_owner_key(ns(remove=False)) == 0
    res = out_json(capsys)
    assert res == {"ok": True, "last4": "WXYZ"}
    assert seen == [("api", API_KEY)]
    assert claudekeys.KeyStore(data).owner() == API_KEY
    assert oct((data / "keys" / "_owner.json").stat().st_mode & 0o777) == "0o600"


def test_owner_key_refuses_an_oauth_token_and_a_failed_check(data, monkeypatch, capsys):
    seen = fake_check(monkeypatch)
    stdin(monkeypatch, OAT_KEY)
    assert gc.cmd_owner_key(ns(remove=False)) != 0
    res = out_json(capsys)
    assert res["ok"] is False and "token" in res["error"].lower() and seen == []
    stdin(monkeypatch, "just words")
    assert gc.cmd_owner_key(ns(remove=False)) != 0
    assert out_json(capsys)["ok"] is False
    fake_check(monkeypatch, ok=False, why="rejected")
    stdin(monkeypatch, API_KEY)
    assert gc.cmd_owner_key(ns(remove=False)) != 0
    res = out_json(capsys)
    assert res["ok"] is False and API_KEY not in json.dumps(res)
    assert claudekeys.KeyStore(data).owner() is None


def test_owner_key_remove(data, monkeypatch, capsys):
    claudekeys.KeyStore(data).set_owner(API_KEY)
    assert gc.cmd_owner_key(ns(remove=True)) == 0
    assert out_json(capsys)["ok"] is True
    assert claudekeys.KeyStore(data).owner() is None


def test_defaults_prints_and_sets(data, capsys):
    assert gc.cmd_defaults(ns(set=None)) == 0
    assert out_json(capsys)["claude_mode"] == "owner_key"
    claudekeys.KeyStore(data).set_owner(API_KEY)
    assert gc.cmd_defaults(ns(set='{"usd_week": 45, "web": false}')) == 0
    res = out_json(capsys)
    assert res["usd_week"] == 45 and res["web"] is False
    assert gdefaults.load(data)["usd_week"] == 45


def test_defaults_owner_key_needs_a_saved_owner_key(data, capsys):
    gdefaults.save(data, {**gdefaults.load(data), "claude_mode": "owner_sub"})
    assert gc.cmd_defaults(ns(set='{"claude_mode": "owner_key"}')) != 0
    assert out_json(capsys)["ok"] is False
    assert gdefaults.load(data)["claude_mode"] == "owner_sub"
    claudekeys.KeyStore(data).set_owner(API_KEY)
    assert gc.cmd_defaults(ns(set='{"claude_mode": "owner_key"}')) == 0


def test_defaults_owner_sub_needs_understood_and_it_is_not_stored(data, capsys):
    assert gc.cmd_defaults(ns(set='{"claude_mode": "owner_sub"}')) != 0
    capsys.readouterr()
    assert gc.cmd_defaults(ns(set='{"claude_mode": "owner_sub", "understood": true}')) == 0
    assert "understood" not in out_json(capsys)
    assert "understood" not in json.loads((data / "new_guest_defaults.json").read_text())


def test_defaults_rejects_unknown_keys_and_bad_values_and_bad_rules(data, capsys):
    claudekeys.KeyStore(data).set_owner(API_KEY)
    for body in ('{"bogus": 1}', '{"usd_week": 0}', '{"notify_at": 2}', '{"week_limit": -5}',
                 '{"web": "no"}', '{"rules": {"on": true, "folders": ["/etc"]}}',
                 '{"claude_mode": "nobody"}', "nope"):
        assert gc.cmd_defaults(ns(set=body)) != 0, body
        assert out_json(capsys)["ok"] is False
    assert gdefaults.load(data) == {"claude_mode": "owner_key", "usd_week": 20, "notify_at": 0.8,
                                    "week_limit": 140000000, "web": True, "rules": {}}


def test_list_json_has_claude_rows_owner_key_and_no_secret(data, monkeypatch, capsys):
    book = gc.ts.GuestBook(data / "guests.json")
    book.add("anna", 10, 1, claude={"mode": "owner_key"})
    book.add("bob", 10, 2, claude={"mode": "own"})
    book.add("old", 10, 3)
    keys = claudekeys.KeyStore(data)
    keys.set_owner(API_KEY)
    keys.put("bob", "api", GUEST_KEY)
    monkeypatch.setattr(gc, "_registry", lambda: {n: {"port": 1} for n in ("anna", "bob", "old")})
    monkeypatch.setattr(gc, "container_state", lambda n: "running")
    monkeypatch.setattr(gc, "web_exists", lambda n: False)
    gc.cmd_list(ns(json=True))
    raw = capsys.readouterr().out
    assert "sk-ant" not in raw
    res = json.loads(raw)
    assert isinstance(res["guests"], list)                       # the panel's parser still works
    assert res["owner_key"] == {"set": True, "last4": "WXYZ"}
    assert res["owner_key_week_usd"] == 0
    rows = {r["name"]: r for r in res["guests"]}
    assert rows["anna"]["claude"]["mode"] == "owner_key" and rows["anna"]["claude"]["usd"]
    assert rows["bob"]["claude"]["mode"] == "own" and rows["bob"]["claude"]["last4"] == "QRST"
    assert rows["old"]["claude"]["mode"] == "owner_sub"


def test_list_json_without_an_owner_key(data, monkeypatch, capsys):
    monkeypatch.setattr(gc, "_registry", lambda: {})
    gc.cmd_list(ns(json=True))
    res = json.loads(capsys.readouterr().out)
    assert res["guests"] == [] and res["owner_key"] == {"set": False, "last4": None}
    assert res["owner_key_week_usd"] == 0


def test_new_commands_are_registered():
    import inspect
    src = inspect.getsource(gc.main)
    for c in ('"claude"', '"defaults"', '"owner-key"'):
        assert c in src


# --------------------------------------------------------------------------- #
# Task 7 fix round 1
# --------------------------------------------------------------------------- #
def _raw(data):
    return (data / "guests.json").read_bytes()


@pytest.mark.parametrize("body", ['{"owner_mode": "owner_sub"}',
                                  '{"mode": "own", "owner_mode": "owner_sub"}',
                                  '{"mode": "owner_key", "owner_mode": "owner_sub"}',
                                  '{"owner_mode": "owner_key", "understood": true}'])
def test_claude_never_takes_owner_mode(data, capsys, body):
    gc.ts.GuestBook(data / "guests.json").add("anna", 10, 2, claude={"mode": "owner_key"})
    before = _raw(data)
    assert gc.cmd_claude(ns(name="anna", json=body)) != 0
    res = out_json(capsys)
    assert res["ok"] is False and "owner_mode" in res["error"]
    assert _raw(data) == before


def test_claude_owner_sub_with_understood_works(data, capsys):
    gc.ts.GuestBook(data / "guests.json").add("anna", 10, 2, claude={"mode": "owner_key"})
    assert gc.cmd_claude(ns(name="anna", json='{"mode": "owner_sub", "understood": true}')) == 0
    c = gc.ts.GuestBook(data / "guests.json").get("anna").claude
    assert c["mode"] == "owner_sub" and c["owner_mode"] == "owner_sub"


def test_claude_leaving_own_drops_the_stored_key(data, capsys):
    book = gc.ts.GuestBook(data / "guests.json")
    book.add("anna", 10, 2, claude={"mode": "own"})
    claudekeys.KeyStore(data).put("anna", "api", GUEST_KEY)
    assert gc.cmd_claude(ns(name="anna", json='{"mode": "owner_key"}')) == 0
    assert claudekeys.KeyStore(data).get("anna") is None
    book.add("bob", 10, 3, claude={"mode": "own"})
    claudekeys.KeyStore(data).put("bob", "api", GUEST_KEY)
    assert gc.cmd_claude(ns(name="bob", json='{"mode": "owner_sub", "understood": true}')) == 0
    assert claudekeys.KeyStore(data).get("bob") is None


def test_claude_keeps_the_key_when_the_guest_stays_on_own_or_was_not_on_own(data, capsys):
    book = gc.ts.GuestBook(data / "guests.json")
    book.add("anna", 10, 2, claude={"mode": "own"})
    claudekeys.KeyStore(data).put("anna", "api", GUEST_KEY)
    assert gc.cmd_claude(ns(name="anna", json='{"usd_week": 30}')) == 0
    assert claudekeys.KeyStore(data).get("anna") == ("api", GUEST_KEY)


def test_claude_owner_key_without_an_owner_key_warns(data, capsys):
    gc.ts.GuestBook(data / "guests.json").add("anna", 10, 2, claude={"mode": "owner_sub"})
    assert gc.cmd_claude(ns(name="anna", json='{"mode": "owner_key"}')) == 0
    assert out_json(capsys)["warning"] == "no_owner_key"
    claudekeys.KeyStore(data).set_owner(API_KEY)
    assert gc.cmd_claude(ns(name="anna", json='{"usd_week": 25}')) == 0
    assert "warning" not in out_json(capsys)


def test_a_broken_defaults_file_gives_defaults_an_error_and_a_stderr_line(data, capsys):
    (data / "new_guest_defaults.json").write_text('{"usd_week": -3}')
    assert gdefaults.load(data)["usd_week"] == 20
    assert gc.cmd_defaults(ns(set=None)) == 0
    cap = capsys.readouterr()
    res = json.loads(cap.out)
    assert res["usd_week"] == 20 and "usd_week" in res["error"]
    assert cap.err.strip() and "defaults" in cap.err
    (data / "new_guest_defaults.json").write_text("not json")
    gc.cmd_defaults(ns(set=None))
    assert "error" in json.loads(capsys.readouterr().out)


def test_a_missing_defaults_file_is_no_error(data, capsys):
    gc.cmd_defaults(ns(set=None))
    cap = capsys.readouterr()
    assert "error" not in json.loads(cap.out) and cap.err == ""


def test_owner_key_week_usd_is_rounded_to_cents(data, monkeypatch, capsys):
    book = gc.ts.GuestBook(data / "guests.json")
    book.add("anna", 10, 1, claude={"mode": "owner_key"})
    monkeypatch.setattr(gc, "_registry", lambda: {"anna": {"port": 1}})
    monkeypatch.setattr(gc, "container_state", lambda n: "running")
    monkeypatch.setattr(gc, "web_exists", lambda n: False)
    monkeypatch.setattr(gc.ts.Ledger, "usd_between", lambda self, g, a, b: 1.0 / 3 + 0.0049)
    gc.cmd_list(ns(json=True))
    assert json.loads(capsys.readouterr().out)["owner_key_week_usd"] == 0.34


# -- fix round 1 (Task 10 review): "Their own key or login" is a default too ------------ #
def test_defaults_own_is_a_default(data, capsys):
    """Controller ruling A: the spec and the approved mockup offer it for new guests."""
    assert gc.main(["defaults", "--set", '{"claude_mode": "own"}']) == 0
    assert out_json(capsys)["claude_mode"] == "own"
    assert gdefaults.load(data)["claude_mode"] == "own"


def test_add_with_the_own_default_waits_for_their_key(data, monkeypatch, capsys):
    fake_add_env(data, monkeypatch)
    gdefaults.save(data, {**gdefaults.load(data), "claude_mode": "own"})
    assert gc.cmd_add(add_args()) == 0
    g = gc.ts.GuestBook(data / "guests.json").get("newbie")
    assert g.claude["mode"] == "own" and g.claude["owner_mode"] == "owner_key"
    assert "no_owner_key" not in capsys.readouterr().out


def test_defaults_accept_the_rules_exactly_as_the_page_sends_them(data, capsys):
    """Controller ruling C: the Settings page sends {on, work, actions, flag} ("Only this
    work…" with no saved rules) or the saved rules with on: false; the real guestctl takes both."""
    page = {"on": True, "work": "The bakery site",
            "actions": {"edit": True, "restart": True, "packages": True, "publish": False,
                        "services": False},
            "flag": True}
    assert gc.main(["defaults", "--set", json.dumps({"rules": page})]) == 0
    saved = out_json(capsys)["rules"]
    assert saved["on"] is True and saved["work"] == "The bakery site" and saved["flag"] is True
    off = {**saved, "on": False}
    assert gc.main(["defaults", "--set", json.dumps({"rules": off})]) == 0
    assert out_json(capsys)["rules"]["on"] is False
    assert gdefaults.load(data)["rules"]["work"] == "The bakery site"


# -- final review: never repaired into the subscription; the week's owner-key total ----- #
BROKEN = {"mode": "owner_key", "usd_week": "twenty"}


def _store(data, name, block):
    """Write a guest's claude block as found on disk (None: a legacy record without one)."""
    path = data / "guests.json"
    raw = json.loads(path.read_text())
    if block is None:
        raw["guests"][name].pop("claude", None)
    else:
        raw["guests"][name]["claude"] = block
    path.write_text(json.dumps(raw))


def test_guestctl_claude_without_mode_on_a_broken_block_is_refused(data, capsys):
    """Path B: `guestctl claude anna '{"usd_week": 30}'` used to store owner_sub."""
    gc.ts.GuestBook(data / "guests.json").add("anna", 10, 2, claude={"mode": "owner_key"})
    _store(data, "anna", BROKEN)
    before = _raw(data)
    assert gc.cmd_claude(ns(name="anna", json='{"usd_week": 30}')) == 1
    res = out_json(capsys)
    assert res["ok"] is False and "broken" in res["error"] and "choose a mode" in res["error"]
    assert _raw(data) == before


def _claude_on_disk(data, name="anna"):
    return json.loads((data / "guests.json").read_text())["guests"][name].get("claude")


START = {"owner_key": {"mode": "owner_key"},
         "own": {"mode": "own", "owner_mode": "owner_key", "usd_week": 20, "notify_at": 0.8},
         "broken_type": BROKEN, "broken_mode": {"mode": "bogus"},
         "broken_own": {"mode": "own", "usd_week": -1},
         "legacy": None}

OPS = {
    "set_claude own": lambda book, keys: book.set_claude("anna", mode="own"),
    "set_claude owner_key": lambda book, keys: book.set_claude("anna", mode="owner_key"),
    "set_claude usd": lambda book, keys: book.set_claude("anna", usd_week=30),
    "set_claude notify": lambda book, keys: book.set_claude("anna", notify_at=0.5),
    "guestctl own": lambda book, keys: gc.cmd_claude(ns(name="anna", json='{"mode": "own"}')),
    "guestctl usd": lambda book, keys: gc.cmd_claude(ns(name="anna", json='{"usd_week": 30}')),
    "guestctl owner_key": lambda book, keys: gc.cmd_claude(
        ns(name="anna", json='{"mode": "owner_key", "usd_week": 5}')),
    "guestctl owner_sub not understood": lambda book, keys: gc.cmd_claude(
        ns(name="anna", json='{"mode": "owner_sub"}')),
    "switch_back": lambda book, keys: claudekeys.switch_back(book, keys, "anna",
                                                             notify=lambda t: None),
    "own, key, back": lambda book, keys: (
        gc.cmd_claude(ns(name="anna", json='{"mode": "own"}')),
        claudekeys.switch_own(book, keys, "anna", GUEST_KEY, check=lambda k, s: (True, ""),
                              notify=lambda t: None),
        claudekeys.switch_back(book, keys, "anna", notify=lambda t: None)),
}


@pytest.mark.parametrize("op", list(OPS))
@pytest.mark.parametrize("start", list(START))
def test_no_write_ends_on_the_subscription_unless_asked(data, monkeypatch, capsys,
                                                          start, op):
    """Across set_claude / guestctl claude / switch_back: nothing that did not ask for
    owner_sub stores it — except a legacy record without `claude` (that one IS owner_sub)."""
    # switch_* tell the owner about a broken block once an hour (module state): keep that
    # throttle to this test, or a later test's "the owner is told" finds it already used
    monkeypatch.setattr(claudekeys, "_broken_told", {})
    book = gc.ts.GuestBook(data / "guests.json")
    book.add("anna", 10, 2, claude={"mode": "owner_key"})
    _store(data, "anna", START[start])
    keys = claudekeys.KeyStore(data)
    if start == "own":
        keys.put("anna", "api", GUEST_KEY)
    try:
        OPS[op](book, keys)
    except (ValueError, KeyError):
        pass
    capsys.readouterr()
    c = _claude_on_disk(data)
    if start == "legacy":
        return
    if c == START[start]:
        return                                   # refused: the stored block is untouched
    assert c["mode"] != "owner_sub" and c["owner_mode"] != "owner_sub", (start, op, c)


def test_the_guard_is_not_vacuous_owner_sub_when_asked(data, capsys):
    book = gc.ts.GuestBook(data / "guests.json")
    book.add("anna", 10, 2, claude={"mode": "owner_key"})
    _store(data, "anna", BROKEN)
    assert gc.cmd_claude(ns(name="anna", json='{"mode": "owner_sub", "understood": true}')) == 0
    assert _claude_on_disk(data)["mode"] == "owner_sub"


@pytest.mark.parametrize("mode", ["owner_key", "own"])
def test_add_never_stores_the_subscription_unless_the_defaults_say_so(data, monkeypatch,
                                                                      capsys, mode):
    fake_add_env(data, monkeypatch)
    gdefaults.save(data, {**gdefaults.load(data), "claude_mode": mode})
    assert gc.cmd_add(add_args()) == 0
    c = _claude_on_disk(data, "newbie")
    assert c["mode"] == mode and "owner_sub" not in (c["mode"], c["owner_mode"])


def test_owner_key_week_usd_counts_every_guest_that_spent_on_the_key(data, monkeypatch, capsys):
    """bob spent on the owner's key this week, then moved to his own key: still counted."""
    import time as _time
    book = gc.ts.GuestBook(data / "guests.json")
    book.add("anna", 10, 1, claude={"mode": "owner_key"})
    book.add("bob", 10, 2, claude={"mode": "own"})
    book.add("old", 10, 3)
    ledger = gc.ts.Ledger(data / "usage.db")
    now = _time.time()
    ledger.record("anna", "m", {"input_tokens": 1}, ts_=now, mode="owner_key", usd=1.25)
    ledger.record("bob", "m", {"input_tokens": 1}, ts_=now, mode="owner_key", usd=2.5)
    ledger.record("bob", "m", {"input_tokens": 1}, ts_=now, mode="own", usd=9.0)
    ledger.record("old", "m", {"input_tokens": 1}, ts_=now, mode="owner_sub", usd=7.0)
    ledger.record("anna", "m", {"input_tokens": 1}, ts_=now - 30 * 86400, mode="owner_key",
                  usd=100.0)
    monkeypatch.setattr(gc, "_registry", lambda: {n: {"port": 1} for n in ("anna", "bob", "old")})
    monkeypatch.setattr(gc, "container_state", lambda n: "running")
    monkeypatch.setattr(gc, "web_exists", lambda n: False)
    gc.cmd_list(ns(json=True))
    assert json.loads(capsys.readouterr().out)["owner_key_week_usd"] == 3.75


def test_claude_leaving_own_when_the_key_cannot_be_deleted(data, monkeypatch, capsys):
    book = gc.ts.GuestBook(data / "guests.json")
    book.add("anna", 10, 2, claude={"mode": "own"})
    claudekeys.KeyStore(data).put("anna", "api", GUEST_KEY)

    def drop(self, name):
        raise OSError("read-only")
    monkeypatch.setattr(claudekeys.KeyStore, "drop", drop)
    assert gc.cmd_claude(ns(name="anna", json='{"mode": "owner_key"}')) == 0
    cap = capsys.readouterr()
    res = json.loads(cap.out)
    assert res["ok"] is True and res["claude"]["mode"] == "owner_key"
    assert res["key_not_deleted"] is True and "could not be deleted" in res["message"]
    assert "KEY-NOT-DELETED guest=anna" in cap.err and GUEST_KEY not in cap.err + cap.out


# --------------------------------------------------------------------------- #
# rules in the live terminal too (owner, 17.11.2026): guestctl puts the lock into the
# sandbox as root (guests/rules_gate.py) — Claude-only terminals while the rules are on
# --------------------------------------------------------------------------- #
def test_rules_lock_pipes_the_gate_into_the_sandbox_as_root():
    import rules_gate
    seen = {}

    class R:
        returncode, stdout, stderr = 0, "rules lock: on\nstale-claudes: 2\n", ""

    def run(argv, **kw):
        seen.update(argv=argv, **kw)
        return R()
    assert gc.rules_lock("anna", True, run=run) == {"error": "", "stale_claudes": 2}
    assert seen["timeout"] == gc.LOCK_TIMEOUT
    argv = seen["argv"]
    assert argv[:6] == ["docker", "exec", "-i", "-u", "0", "sbx-anna"]
    assert argv[6:9] == ["python3", "-c", rules_gate.LOADER] and argv[9:] == ["install", "on"]
    assert seen["input"] == (gc.HERE / "rules_gate.py").read_text()
    seen.clear()
    gc.rules_lock("anna", False, run=run)
    assert seen["argv"][-2:] == ["install", "off"]


def test_rules_lock_says_what_failed():
    class R:
        returncode, stdout, stderr = 1, "", "Error: No such container: sbx-anna\n"
    assert "No such container" in gc.rules_lock("anna", True, run=lambda *a, **k: R())["error"]


def lock_calls(monkeypatch, state="running", error="", stale=0):
    calls = []
    monkeypatch.setattr(gc, "container_state", lambda name: state)
    monkeypatch.setattr(gc, "rules_lock", lambda name, on, **k: calls.append((name, on))
                        or {"error": error, "stale_claudes": stale})
    return calls


@pytest.fixture
def told(monkeypatch):
    out = []
    monkeypatch.setattr(gc.guestenv, "notify_owner", lambda text, **k: out.append(text))
    return out


def test_setting_rules_locks_a_running_sandbox_web_or_not(monkeypatch, tmp_path, capsys):
    import json as _json
    _book_with_anna(monkeypatch, tmp_path)               # web on (the default)
    calls = lock_calls(monkeypatch)
    gc.cmd_rules(ns(name="anna", rules=_json.dumps(SITE_RULES)))
    assert calls == [("anna", True)]
    assert _json.loads(capsys.readouterr().out) == {"ok": True, "lock": "on"}
    gc.cmd_rules(ns(name="anna", rules=_json.dumps({**SITE_RULES, "on": False})))
    assert calls[-1] == ("anna", False)


def test_rules_on_a_stopped_sandbox_wait_for_its_start(monkeypatch, tmp_path, capsys):
    import json as _json
    book = _book_with_anna(monkeypatch, tmp_path)
    calls = lock_calls(monkeypatch, state="exited")
    gc.cmd_rules(ns(name="anna", rules=_json.dumps(SITE_RULES)))
    assert calls == []
    assert _json.loads(capsys.readouterr().out)["lock"] == "at start"
    monkeypatch.setattr(gc, "_docker", lambda *a, **k: None)
    calls = lock_calls(monkeypatch, state="running")
    book.set_enabled("anna", False)
    gc.cmd_simple(ns(cmd="start", name="anna"))
    assert calls == [("anna", True)]


def test_a_lock_that_fails_is_an_error_and_the_owner_hears(monkeypatch, tmp_path, told):
    import json as _json
    _book_with_anna(monkeypatch, tmp_path)
    lock_calls(monkeypatch, error="exec failed")
    with pytest.raises(SystemExit) as e:
        gc.cmd_rules(ns(name="anna", rules=_json.dumps(SITE_RULES)))
    assert "exec failed" in str(e.value)
    assert len(told) == 1 and "anna" in told[0] and "exec failed" in told[0]


def test_claudes_that_cannot_take_the_lock_live_are_told(monkeypatch, tmp_path, told, capsys):
    import json as _json
    _book_with_anna(monkeypatch, tmp_path)
    lock_calls(monkeypatch, stale=2)
    gc.cmd_rules(ns(name="anna", rules=_json.dumps(SITE_RULES)))
    assert _json.loads(capsys.readouterr().out)["lock"] == "on"
    assert len(told) == 1 and "anna" in told[0] and "2" in told[0] and "restart" in told[0]


def test_a_failed_unlock_does_not_fail_turning_the_rules_off(monkeypatch, tmp_path, told, capsys):
    import json as _json
    _book_with_anna(monkeypatch, tmp_path)
    lock_calls(monkeypatch, error="exec failed")
    gc.cmd_rules(ns(name="anna", rules=_json.dumps({**SITE_RULES, "on": False})))
    assert _json.loads(capsys.readouterr().out)["lock"] == "unlock failed"


def test_start_with_the_rules_off_never_fails_on_the_lock(monkeypatch, tmp_path, told):
    book = _book_with_anna(monkeypatch, tmp_path)
    book.set_rules("anna", {**SITE_RULES, "on": False})
    monkeypatch.setattr(gc, "_docker", lambda *a, **k: None)
    calls = lock_calls(monkeypatch, error="exec failed")
    assert gc.cmd_simple(ns(cmd="start", name="anna")) == 0
    assert calls == [("anna", False)]


def test_start_with_the_rules_on_and_a_failed_lock_says_so(monkeypatch, tmp_path, told):
    book = _book_with_anna(monkeypatch, tmp_path)
    book.set_rules("anna", SITE_RULES)
    monkeypatch.setattr(gc, "_docker", lambda *a, **k: None)
    lock_calls(monkeypatch, error="exec failed")
    with pytest.raises(SystemExit):
        gc.cmd_simple(ns(cmd="start", name="anna"))
    assert told and "anna" in told[0]


def test_a_failed_lock_on_add_reaches_the_owner(data, monkeypatch, capsys, told):
    """invites.py treats exit 0 as done and never reads stdout: a warning there is lost."""
    fake_add_env(data, monkeypatch)
    lock_calls(monkeypatch, error="exec failed")
    gdefaults.save(data, {**gdefaults.load(data), "rules": SITE_RULES})
    assert gc.cmd_add(add_args()) == 0                 # the guest exists and works
    assert len(told) == 1 and "newbie" in told[0] and "exec failed" in told[0]
    assert "newbie" in gc._registry()


def recreate_env(monkeypatch, tmp_path, saved, refreshed):
    import json as _json
    book = _book_with_anna(monkeypatch, tmp_path)
    book.set_rules("anna", SITE_RULES)
    reg = {"anna": {"port": 18101, "telegram_id": 2, "public_key": "anna-k3y",
                    "image": "agentkennel-guest:old", "ip": "172.31.250.11"}}
    monkeypatch.setattr(gc, "_registry", lambda: reg)
    monkeypatch.setattr(gc, "_save_registry", lambda r: saved.append(_json.loads(_json.dumps(r))))
    monkeypatch.setattr(gc, "refresh_web", lambda name, port: refreshed.append(name))
    monkeypatch.setattr(gc, "live_terminals", lambda name: [])
    monkeypatch.setattr(gc, "_public_folder", lambda key: None)
    monkeypatch.setattr(gc, "_wait_running", lambda name: None)
    monkeypatch.setattr(gc, "disk_ready", lambda name, info: False)
    monkeypatch.setattr(gc, "public_base_url", lambda: "https://sbx.example.test/f")
    monkeypatch.setattr(gc, "host_public_ips", lambda: "")
    monkeypatch.setattr(gc.time, "sleep", lambda s: None)
    monkeypatch.setattr(gc.subprocess, "run", lambda *a, **k: None)

    class R:
        stdout = _json.dumps(["ANTHROPIC_AUTH_TOKEN=sbx-PASS", "AGENTKENNEL_PASSWORD=pw-1"])
        returncode = 0
    monkeypatch.setattr(gc, "_docker", lambda *a, **k: R())


def test_recreate_saves_the_new_container_before_a_failed_lock(monkeypatch, tmp_path, told):
    saved, refreshed = [], []
    recreate_env(monkeypatch, tmp_path, saved, refreshed)
    lock_calls(monkeypatch, error="exec failed")
    with pytest.raises(SystemExit) as e:
        gc.cmd_recreate(ns(name="anna", image="agentkennel-guest:new", force=False, fresh=True))
    assert saved and saved[-1]["anna"]["image"] == "agentkennel-guest:new"
    assert refreshed == ["anna"]
    assert "recreated" in str(e.value) and "exec failed" in str(e.value)
    assert told and "anna" in told[0]


def test_recreate_locks_a_sandbox_with_rules(monkeypatch, tmp_path, told):
    saved, refreshed = [], []
    recreate_env(monkeypatch, tmp_path, saved, refreshed)
    calls = lock_calls(monkeypatch)
    assert gc.cmd_recreate(ns(name="anna", image=None, force=False, fresh=True)) == 0
    assert calls == [("anna", True)] and told == []


def test_the_lock_fits_in_the_servers_wait_for_rules():
    """status_server waits GUESTS_RULES_TIMEOUT for `guestctl rules`; the lock must fit."""
    import re as _re
    src = (gc.HERE.parent / "backend" / "guests.py").read_text()   # status_server's Guests block
    server = int(_re.search(r"GUESTS_RULES_TIMEOUT = (\d+)", src).group(1))
    assert '"rules", name, json.dumps(rules, ensure_ascii=False), timeout=GUESTS_RULES_TIMEOUT' in src
    assert gc.LOCK_TIMEOUT + 10 <= server


def test_add_locks_a_new_sandbox_with_rules_from_the_defaults(data, monkeypatch, capsys):
    fake_add_env(data, monkeypatch)
    calls = lock_calls(monkeypatch)
    gdefaults.save(data, {**gdefaults.load(data), "rules": SITE_RULES})
    gc.cmd_add(add_args())
    assert calls == [("newbie", True)]


def test_add_without_rules_touches_nothing(data, monkeypatch, capsys):
    fake_add_env(data, monkeypatch)
    calls = lock_calls(monkeypatch)
    gc.cmd_add(add_args())
    assert calls == []


def test_the_report_counts_rules_active_with_web_on(monkeypatch, tmp_path):
    book = _book_with_anna(monkeypatch, tmp_path)
    book.set_rules("anna", SITE_RULES)
    monkeypatch.setattr(gc, "_registry", lambda: {"anna": {"port": 18101}})
    monkeypatch.setattr(gc, "container_state", lambda name: "running")
    monkeypatch.setattr(gc, "web_exists", lambda name: True)
    [row] = gc.guests_report()
    assert row["web"] is True and row["rules_active"] is True


def test_a_new_guest_gets_the_short_list_of_powers(data, monkeypatch):
    """docs/guests-off-root.md, step 1: by default, remembered; --powers docker for one guest."""
    fake_add_env(data, monkeypatch)
    made = []
    monkeypatch.setattr(gc, "container_args", lambda *a, **k: made.append(k) or ["docker", "run"])
    gc.cmd_add(add_args())
    gc.cmd_add(add_args(name="sshbox", tg=778, powers="docker"))
    assert [k["short_caps"] for k in made] == [True, False]
    reg = gc._registry()
    assert (reg["newbie"]["short_caps"], reg["sshbox"]["short_caps"]) == (True, False)


def test_your_own_rules_for_every_guest(data):
    """guests/turnstile/data/house-rules.md: optional, one block under its own mark."""
    assert not any("house-rules" in m for m, _ in gc.seed_rules("https://u", "example.test"))
    (data / "house-rules.md").write_text("## Our way\nBakery sites are blue.\n")
    assert gc.seed_rules("https://u", "example.test")[-1] == [
        "<!-- sbx-house-rules -->", "## Our way\nBakery sites are blue.\n"]
