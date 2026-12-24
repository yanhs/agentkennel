"""Step 2 of docs/guests-off-root.md: a second Docker for guests only, where the sandbox's root is
an ordinary number on the server. Which Docker each call goes to, the snapshot before every
recreate, the move there and back."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT.parent)]
import disk  # noqa: E402
import guestctl as gc  # noqa: E402
import keep  # noqa: E402
import move  # noqa: E402
import shift  # noqa: E402
import where  # noqa: E402

H = ["-H", "unix://" + where.SOCK]


class Docker:
    """Both Dockers in one: writes down what is asked (">" = the second one), fails on demand."""

    def __init__(self):
        self.calls, self.fail, self.after_stop, self.says = [], [], "false no", "no"

    def __call__(self, words, **kw):
        words = [str(w) for w in words]
        assert words[0] == "docker", words
        second = words[1:3] == H
        line = (">" if second else "") + " ".join(words[3 if second else 1:])
        self.calls.append(line)
        bad = any(line.startswith(f) for f in self.fail)
        out = ""
        if "json .Config.Env" in line:
            out = json.dumps(["ANTHROPIC_AUTH_TOKEN=s3cret", "AGENTKENNEL_PASSWORD=pa55", "PATH=/bin"])
        elif "json .Config.Entrypoint" in line:
            out = json.dumps(["bash", "/app/docker/entrypoint.sh"])
        elif ".RootFS.Layers" in line:
            out = "20 800000000"
        elif ".RestartPolicy." in line:
            out = self.after_stop
        elif ".State." in line:
            out = "true" if "Running" in line else "running"
        if bad and kw.get("check"):
            raise gc.subprocess.CalledProcessError(1, words, stderr="no space left on device")
        return NS(returncode=1 if bad else 0, stdout=out, stderr=self.says if bad else "")

    def at(self, start):
        return next(i for i, c in enumerate(self.calls) if c.startswith(start))

    def has(self, start):
        return [c for c in self.calls if c.startswith(start)]


@pytest.fixture
def server(monkeypatch, tmp_path):
    d = Docker()
    reg = {"anna": {"port": 18101, "telegram_id": 2, "public_key": "anna-k3y", "image": "ak-guest:1",
                    "ip": "172.31.250.11", "disk_gb": 20}}
    s = NS(docker=d, reg=reg, shifted=[], sites=[], copied=[], up=True)
    monkeypatch.setattr(gc, "REGISTRY", tmp_path / "sandboxes.json")
    monkeypatch.setattr(gc, "DATA", tmp_path)
    monkeypatch.setattr(gc, "PUBLIC_ROOT", str(tmp_path / "public"))
    gc._save_registry(reg)
    monkeypatch.setattr(gc.subprocess, "run", lambda words, **kw: d(words, **kw))
    for name, fake in (("live_terminals", lambda n: []), ("host_public_ips", lambda: ""),
                       ("public_base_url", lambda: "https://sbx.example.test/f"),
                       ("refresh_web", lambda *a: None), ("_release_disk", lambda *a: True),
                       ("disk_ready", lambda n, i: bool(i.get("disk_gb"))),
                       ("sync_rules_lock", lambda *a, **k: "")):
        monkeypatch.setattr(gc, name, fake)
    monkeypatch.setattr(gc.time, "sleep", lambda x: None)
    monkeypatch.setattr(where, "ready", lambda: s.up)
    monkeypatch.setattr(where, "copy_image", lambda tag, src, dst: s.copied.append((tag, src, dst)))
    monkeypatch.setattr(shift, "disk_to", lambda mnt, by: s.shifted.append(by))
    monkeypatch.setattr(shift, "strangers", lambda name, mnt, run: [])
    monkeypatch.setattr(move, "answers", lambda port: True)
    monkeypatch.setattr(move, "space", lambda name, run, copy: (1, 10))
    monkeypatch.setattr(move, "resite", lambda gc_, name, ip: s.sites.append(ip))
    monkeypatch.setattr(disk, "create", lambda name, pub, **k: tmp_path / name)
    monkeypatch.setattr(disk, "image", lambda name: tmp_path / f"{name}.img")
    monkeypatch.setattr(keep, "forget_bridge", lambda mnt: d.calls.append("forget-bridge"))
    where.forget()
    yield s
    where.forget()


def entry(name="anna"):
    return json.loads(gc.REGISTRY.read_text())[name]


# --- which Docker ---------------------------------------------------------------------------
@pytest.mark.parametrize("words", [
    ["docker", "exec", "-i", "sbx-anna", "sh"], ["docker", "rm", "-f", "sbx-anna"],
    ["docker", "ps", "-s", "--filter", "name=^/sbx-anna$"],
    ["docker", "volume", "inspect", "sbx-anna-work"]])
def test_a_guest_is_asked_for_in_the_docker_it_lives_in(words):
    assert where.argv(words, {"anna": {"docker": "guests"}}) == ["docker", *H, *words[1:]]
    assert where.argv(words, {"anna": {}}) == words                 # as ever for everybody else
    assert where.argv(words, {}) == words


def test_names_that_begin_alike_are_not_mixed_up():
    reg = {"anna": {"docker": "guests"}, "anna-2": {}, "ann": {}}
    assert where.argv(["docker", "stop", "sbx-anna-2"], reg)[1] == "stop"
    assert where.argv(["docker", "stop", "sbx-ann"], reg)[1] == "stop"
    # whose sandbox it is comes first; what is said inside it doesn't count
    assert where.argv(["docker", "exec", "sbx-ann", "echo", "sbx-anna"], reg)[1] == "exec"


# --- a new guest ----------------------------------------------------------------------------
def add(name="bob", **kw):
    return gc.cmd_add(NS(**{"name": name, "tg": 5, "limit": 10, "image": "ak-guest:2", "powers": "short",
                            "disk_gb": 20, "reuse_files": False, "docker": None, **kw}))


def test_a_new_guest_goes_to_the_second_docker_when_there_is_one(server):
    assert add() == 0
    run = server.docker.has(">run ")[0]
    assert "--ip 172.31.251.11" in run and not server.docker.has("run ")
    assert entry("bob")["docker"] == "guests" and entry("bob")["ip"] == "172.31.251.11"
    assert server.shifted == [where.SHIFT]                          # its root can write its folders


def test_without_the_second_docker_nothing_changes(server):
    server.up = False
    assert add() == 0
    assert "--ip 172.31.250.12" in server.docker.has("run ")[0]
    assert "docker" not in entry("bob") and not server.shifted
    with pytest.raises(SystemExit, match="second Docker"):
        add("carl", docker="guests")


def test_a_guest_without_a_disk_of_its_own_stays_in_the_first(server):
    """Its shared files lie in a server folder the shifted root may not write."""
    assert add(disk_gb=0) == 0
    assert "docker" not in entry("bob")
    with pytest.raises(SystemExit, match="disk"):
        add("carl", disk_gb=0, docker="guests")


def test_an_add_that_fails_there_leaves_nothing_there(server):
    server.docker.fail = [">run"]
    with pytest.raises(SystemExit):
        add()
    assert server.docker.has(">rm -f sbx-bob") and "bob" not in json.loads(gc.REGISTRY.read_text())


# --- the snapshot before a recreate ----------------------------------------------------------
def recreate(**kw):
    return gc.cmd_recreate(NS(**{"name": "anna", "image": None, "force": False, "powers": None,
                                 "fresh": False, **kw}))


def test_what_a_guest_installed_survives_a_recreate(server):
    d = server.docker
    assert recreate() == 0
    assert d.at("stop") < d.at("commit") < d.at("rm -f sbx-anna") < d.at("run ")
    own = entry()["own_image"]
    assert own.startswith("agentkennel-guest-own:anna-") and d.has("run ")[0].endswith(own)
    assert entry()["image"] == "ak-guest:1"                         # whose AgentKennel is inside


def test_the_snapshot_does_not_hold_the_guests_pass(server):
    recreate()
    c = server.docker.has("commit")[0]
    for key in ("ANTHROPIC_AUTH_TOKEN", "AGENTKENNEL_PASSWORD", "AGENTDECK_PASSWORD"):
        assert f"ENV {key}=" in c
    assert "s3cret" not in c and "pa55" not in c


def test_no_snapshot_no_recreate(server):
    """The disk is full: the old sandbox runs again, nothing of it is removed."""
    server.docker.fail = ["commit"]
    with pytest.raises(SystemExit, match="nothing was changed"):
        recreate()
    assert not server.docker.has("rm -f sbx-anna") and server.docker.has("start sbx-anna")
    assert "own_image" not in entry()


def test_a_new_agentkennel_goes_into_the_guests_own_system(server):
    d = server.docker
    assert recreate(image="ak-guest:2") == 0
    assert d.at("commit") < d.at("build") < d.at("rm -f sbx-anna")
    assert entry()["image"] == "ak-guest:2" and d.has("run ")[0].endswith(entry()["own_image"])
    # the guest's own programs run in that step: a build is outside the sandboxes' firewall
    assert "--network none" in d.has("build")[0]


def test_a_clean_system_only_when_asked(server):
    recreate()
    assert recreate(fresh=True) == 0
    assert len(server.docker.has("commit")) == 1 and server.docker.has("run ")[-1].endswith("ak-guest:1")
    assert "own_image" not in entry()


def test_the_snapshot_before_the_last_one_is_let_go(server):
    recreate()
    first = entry()["own_image"]
    server.docker.calls.clear()
    recreate()
    assert entry()["own_image"] != first and server.docker.has(f"rmi {first}")
    assert server.docker.at("run ") < server.docker.at(f"rmi {first}")


def test_the_watchman_still_counts_what_is_installed():
    """After a recreate the programs lie in the image, and the container itself is empty."""
    assert disk.programs("12kB (virtual 4.5GB)", 800_000_000) == 3_700_000_000
    assert disk.programs("640MB (virtual 1.44GB)", 0) == 640_000_000


# --- the move --------------------------------------------------------------------------------
def go(**kw):
    return move.cmd_move(NS(**{"name": "anna", "back": False, "finish": False, "force": False, **kw}), gc)


def test_a_move_takes_the_whole_sandbox(server):
    d = server.docker
    assert go() == 0
    e = entry()
    assert d.at("stop") < d.at("commit") < d.at(">run ")
    assert (e["own_image"], "main", "guests") in server.copied
    assert server.shifted == [where.SHIFT] and server.sites == ["172.31.251.11"]
    assert e["docker"] == "guests" and e["ip"] == "172.31.251.11" and e["port"] == 18101
    # it must not wake up beside the new one after a reboot: same port, same disk
    assert d.has("update --restart no sbx-anna") and not d.has("rm -f sbx-anna")


@pytest.mark.parametrize("broken", ["commit", ">run", "copy", "silent"])
def test_a_move_that_fails_leaves_the_guest_where_it_was(server, monkeypatch, broken):
    def full(*a):
        raise RuntimeError("full")
    if broken == "copy":
        monkeypatch.setattr(where, "copy_image", full)
    elif broken == "silent":
        monkeypatch.setattr(move, "answers", lambda port: False)
    else:
        server.docker.fail = [broken]
    with pytest.raises(SystemExit, match="where it was"):
        go()
    e, d = entry(), server.docker
    assert "docker" not in e and e["ip"] == "172.31.250.11" and "own_image" not in e
    assert d.has("start sbx-anna") and d.has("update --restart unless-stopped sbx-anna")
    assert sum(server.shifted) == 0                                 # what was shifted is shifted back
    assert not server.sites or server.sites[-1] == "172.31.250.11"


@pytest.mark.parametrize("why", ["no disk", "terminals", "strangers", "space", "no docker", "there"])
def test_a_move_refuses_before_it_stops_anybody(server, monkeypatch, why):
    if why == "no disk":
        server.reg["anna"].pop("disk_gb")
    elif why == "there":
        server.reg["anna"]["docker"] = "guests"
    gc._save_registry(server.reg)
    if why == "terminals":
        monkeypatch.setattr(gc, "live_terminals", lambda n: ["one"])
    elif why == "strangers":
        monkeypatch.setattr(shift, "strangers", lambda n, m, run: ["/work/x (2000000)"])
    elif why == "space":
        monkeypatch.setattr(move, "space", lambda n, run, copy: (10, 1))
    elif why == "no docker":
        server.up = False
    with pytest.raises(SystemExit):
        go()
    assert not [c for c in server.docker.calls if c.lstrip(">").startswith(("stop", "commit", "run", "rm"))]


def test_a_guest_that_was_off_is_off_after_the_move(server, monkeypatch):
    monkeypatch.setattr(gc, "container_state", lambda n: "exited")
    assert go() == 0
    d = server.docker
    assert d.at(">run ") < d.at(">stop") and entry()["docker"] == "guests"
    server.reg["anna"].pop("docker", None)
    gc._save_registry(server.reg)
    d.fail, d.calls[:] = [">run"], []
    with pytest.raises(SystemExit):
        go()
    assert not d.has("start")


def test_back_again_with_the_files_as_they_are_now(server):
    go()
    server.docker.calls.clear()
    assert go(back=True) == 0
    e, d = entry(), server.docker
    assert d.at(">stop") < d.at("start sbx-anna")
    assert "docker" not in e and e["ip"] == "172.31.250.11"
    assert server.shifted == [where.SHIFT, -where.SHIFT] and server.sites[-1] == "172.31.250.11"


def test_the_room_counts_the_copy_and_leaves_some_to_others(monkeypatch, tmp_path):
    (tmp_path / "a.img").write_bytes(b"x" * 8192)
    monkeypatch.setattr(disk, "image", lambda n: tmp_path / "a.img")
    monkeypatch.setattr(move.shutil, "disk_usage", lambda p: NS(total=210 * 10**9, free=31 * 10**9))

    def ps(*a, **k):
        return NS(stdout="3.67GB (virtual 4.48GB)")
    need, may = move.space("a", ps)
    assert (need, may) == (3_670_000_000 + 2 * 4_480_000_000, 11 * 10**9)
    assert move.space("a", ps, True)[0] == need + (tmp_path / "a.img").stat().st_blocks * 512
    monkeypatch.setattr(move.shutil, "disk_usage", lambda p: NS(total=40 * 10**9, free=31 * 10**9))
    assert move.space("a", ps)[1] == 27 * 10**9


@pytest.mark.parametrize("back", [False, True])
@pytest.mark.parametrize("step", ["snapshot", "shift", "start"])
def test_a_move_cut_off_by_the_server_is_recovered(server, monkeypatch, back, step):
    class Cut(BaseException):
        """The server went down: nothing after this runs, the putting back neither."""

    def cut(*a, **k):
        raise Cut
    if back:
        go()
    with monkeypatch.context() as m:
        m.setattr(move, "print", cut, raising=False)
        if step == "shift" or back:
            m.setattr(shift, "disk_to", cut)
        elif step == "snapshot":
            m.setattr(keep, "snapshot", cut)
        else:
            m.setattr(gc, "_wait_running", cut)
        with pytest.raises(Cut):
            go(back=back)
    assert entry()["moving"]
    for busy in (go, recreate, lambda: gc.main(["start", "anna"]), lambda: gc.main(["remove", "anna"])):
        with pytest.raises(SystemExit, match="--recover"):
            busy()
    server.docker.calls.clear()
    assert go(recover=True) == 0
    e, d = entry(), server.docker
    assert "moving" not in e and "docker" not in e and e["ip"] == "172.31.250.11"
    assert server.shifted[-1] == -where.SHIFT
    assert d.at("update --restart unless-stopped") < d.at("start sbx-anna")
    if back or step == "start":                                     # a box may be there: put aside first
        assert d.at(">stop") < d.at(">rename sbx-anna left-anna-") < d.at("start sbx-anna")
    with pytest.raises(SystemExit):
        go(recover=True)


@pytest.mark.parametrize("why", ["down", "deaf", "says nothing of it", "runs on", "comes back at boot", "keeps its name"])
def test_recover_never_leaves_two_sandboxes_on_one_disk(server, monkeypatch, why):
    entry_ = server.reg["anna"]
    entry_["moving"] = {"image": "ak-guest:1", "ip": "172.31.250.11", "ran": True, "there": True}
    gc._save_registry(server.reg)
    d = server.docker
    if why == "down":
        server.up = False
    d.fail = {"deaf": [">version"], "says nothing of it": [">inspect -f {{.State.Status}}"], "keeps its name": [">rename"]}.get(why, [])
    d.after_stop = {"runs on": "true no", "comes back at boot": "false unless-stopped"}.get(why, "false no")
    with pytest.raises(SystemExit):
        go(recover=True)
    assert not d.has("start") and not server.shifted and entry()["moving"]


@pytest.mark.parametrize("says,never_made", [
    ("error: no such object: sbx-anna", True), ("Error: No such object: sbx-anna", True),
    ("dial unix /run/docker-guests.sock: connect: no such file or directory", False),
    ("error during connect: lookup docker: no such host", False), ("Error: No such container: sbx-anna", False)])
def test_only_no_such_object_means_the_other_box_was_never_made(server, says, never_made):
    server.docker.fail, server.docker.says = [">inspect -f {{.State.Status}}"], says
    if never_made:
        assert move._off_there("anna") == ""
    else:
        with pytest.raises(SystemExit, match="did not say"):
            move._off_there("anna")


@pytest.mark.parametrize("why", ["down", "deaf", "says nothing of it", "runs on", "comes back at boot", "keeps its name"])
@pytest.mark.parametrize("late", [False, True])
def test_a_failed_move_starts_the_first_box_only_when_the_other_is_seen_off(server, monkeypatch, why, late):
    """The second Docker stops answering after the box is made: before its dashboard answers, or after the
    registry has the move already. Two boxes on one disk, the second coming back later, would ruin it."""
    d = server.docker

    def breaks(*_):
        server.up = why != "down"
        d.fail = {"deaf": [">"], "says nothing of it": [">inspect -f {{.State.Status}}"], "keeps its name": [">rename"]}.get(why, [])
        d.after_stop = {"runs on": "true no", "comes back at boot": "false unless-stopped"}.get(why, "false no")
        if late:
            raise RuntimeError("the site gate does not answer")
        return False
    monkeypatch.setattr(move, "resite" if late else "answers", breaks)
    with pytest.raises(SystemExit):
        go()
    assert not d.has("start") and not d.has("update --restart unless-stopped")
    assert server.shifted == [where.SHIFT]                         # the owners stay as the box there needs them
    e = entry()
    assert e["moving"] == {"image": "ak-guest:1", "ip": "172.31.250.11", "ran": True, "there": True}
    # the second Docker is well again: --recover finishes it
    server.up, d.fail, d.after_stop = True, [], "false no"
    monkeypatch.setattr(move, "resite", lambda gc_, name, ip: server.sites.append(ip))
    monkeypatch.setattr(move, "answers", lambda port: True)
    assert go(recover=True) == 0
    assert d.has("start sbx-anna") and sum(server.shifted) == 0
    assert "moving" not in entry() and "docker" not in entry() and entry()["ip"] == "172.31.250.11"


def test_recover_needs_no_second_docker_when_nothing_was_made_there(server):
    server.reg["anna"]["moving"] = {"image": "ak-guest:1", "ip": "172.31.250.11", "ran": True}
    gc._save_registry(server.reg)
    server.up = False
    assert go(recover=True) == 0 and server.docker.has("start sbx-anna")


def test_a_guest_added_during_a_move_is_not_forgotten(server, monkeypatch):
    def meanwhile(tag, src, dst):
        gc._save_registry({**gc._registry(), "carl": {"port": 18109}})
    monkeypatch.setattr(where, "copy_image", meanwhile)
    go()
    assert entry("carl") and entry()["docker"] == "guests"


def test_the_address_of_the_way_back_is_not_given_away(server):
    go()
    assert add(docker="main") == 0
    assert entry("bob")["ip"] == "172.31.250.12"


def test_finish_lets_the_old_one_go(server):
    with pytest.raises(SystemExit):
        go(finish=True)                                             # it hasn't moved
    go()
    server.docker.calls.clear()
    assert go(finish=True) == 0
    assert server.docker.has("rm sbx-anna") and "moved_from" not in entry()
    with pytest.raises(SystemExit):
        go(back=True)                                               # nothing to go back to


def test_a_moved_guest_is_not_recreated_past_its_way_back(server):
    """The old sandbox is the way back only while the new one hasn't been made anew."""
    go()
    server.docker.calls.clear()
    recreate()
    assert server.docker.has(">commit") and server.docker.has(">run ")
    assert not server.docker.has("rm") and entry()["docker"] == "guests"


@pytest.mark.parametrize("uid, by, want", [(0, 1000000, 1000000), (1234, 1000000, 1001234),
                                           (1001234, -1000000, 1234), (1000000, 1000000, 1000000),
                                           (7, -1000000, 7)])
def test_an_owner_is_shifted_once_even_when_it_starts_over(uid, by, want):
    assert shift.owner(uid, by) == want


def test_the_bridge_starts_again_in_the_new_sandbox(server):
    """Seen in the rehearsal: the old process number, kept on the disk, was another program's there."""
    d = server.docker
    go()
    assert d.at("stop") < d.at("forget-bridge") < d.at(">run ")
    d.calls.clear()
    go(back=True)
    assert d.at(">stop") < d.at("forget-bridge") < d.at("start sbx-anna")
    d.calls.clear()
    recreate()
    assert d.at("rm -f") < d.at("forget-bridge") < d.at("run ")


# --- the firewall ---------------------------------------------------------------------------
def test_the_first_networks_rules_are_never_empty(tmp_path):
    """Emptied and refilled line by line every two minutes, a guest could slip through."""
    import subprocess
    for name in ("docker", "iptables", "iptables-restore"):
        f = tmp_path / name
        f.write_text(f'#!/bin/sh\necho "{name} $*" >> {tmp_path}/log\n'
                     f'[ {name} != iptables-restore ] || cat >> {tmp_path}/rules\n')
        f.chmod(0o755)
    subprocess.run(["bash", str(ROOT / "net" / "sbx-firewall.sh")], check=True, capture_output=True,
                   env={"PATH": f"{tmp_path}:/usr/bin:/bin"})
    log, rules = (tmp_path / "log").read_text(), (tmp_path / "rules").read_text()
    assert " -F" not in log and " -A " not in log and log.count("iptables-restore -w -n") == 1
    assert rules.startswith("*filter\n:SBX-IN") and rules.rstrip().endswith("COMMIT")
    for must in ("-A SBX-IN -j DROP", "--dports 8790,8792,8794 -j ACCEPT", "-A SBX-FWD -d 100.64.0.0/10 -j DROP",
                 "-A SBX-FWD -d 10.0.0.0/8 -j DROP", "--dport 25 -j DROP"):
        assert must in rules


# --- the server page ------------------------------------------------------------------------
def test_the_server_page_sees_both_dockers(monkeypatch, tmp_path):
    import server_status as ss
    sock = tmp_path / "guests.sock"
    monkeypatch.setattr(ss, "GUESTS_DOCKER", str(sock))
    out = {False: "a1\tsite\trunning\tUp\tnginx\nb0\tsbx-anna\texited\tExited\tx\n",
           True: "b1\tsbx-anna\trunning\tUp\tx\n"}
    monkeypatch.setattr(ss, "_run", lambda words, **k: out["-H" in words])
    assert [v["name"] for v in ss.default_docker_ps().values()] == ["site", "sbx-anna"]   # no second one
    sock.write_text("")
    got = [(v["name"], v["state"]) for v in ss.default_docker_ps().values()]
    assert sorted(got) == [("sbx-anna", "running"), ("site", "running")]      # the guest as it is now, once
