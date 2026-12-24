"""guestctl docker-move NAME: a guest's whole sandbox, with everything installed in it, into the
second Docker (docs/guests-off-root.md, step 2).

    docker-move NAME            snapshot, pass it over, shift the owners on the disk, start there.
                                Anything goes wrong: the guest runs where it was.
    docker-move NAME --back     the old sandbox again, with the disk's files as they are now
    docker-move NAME --copy-disk   also a copy of the disk as it was: disks/NAME.before-move.img
    docker-move NAME --recover  a move the server's restart cut off: the guest runs in the first Docker again
    docker-move NAME --finish   lets the old sandbox go; no way back after it

Until --finish the old container stays, stopped, and doesn't start by itself."""
from __future__ import annotations

import fcntl
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request

import disk
import keep
import shift
import where

REMEMBER = ("image", "own_image", "ip", "base_bytes")
RESERVE = 20 * 10**9                  # stays free on the server (or a tenth of a smaller disk)


def answers(port: int, seconds: int = 120) -> bool:
    """The guest's own dashboard answers on the server, as the web server will ask for it."""
    for _ in range(seconds):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/login", timeout=3).close()
            return True
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return True
        except OSError:
            pass
        time.sleep(1)
    return False


def space(name: str, docker, copy: bool = False) -> tuple:
    """(bytes the move may take at its peak, bytes it may use): the snapshot, the whole image in
    the second Docker, as much again while it is being unpacked, and the copy of the disk."""
    text = docker("ps", "-a", "-s", "--filter", f"name=^/sbx-{name}$", "--format", "{{.Size}}").stdout
    own, whole = disk.sizes(text)
    room = shutil.disk_usage("/var/lib")
    data = os.stat(disk.image(name)).st_blocks * 512 if copy else 0
    return own + 2 * whole + data, int(room.free - min(RESERVE, room.total / 10))


def copy_disk(name: str) -> None:
    """The stopped sandbox's disk image beside itself; only its real data takes room."""
    img = disk.image(name)
    subprocess.run(["sync", "-f", str(disk.mount_point(name))], check=True)
    subprocess.run(["cp", "--sparse=always", str(img), str(img.with_name(f"{name}.before-move.img"))],
                   check=True, capture_output=True, text=True)


def _save(gc, name: str, info: dict) -> None:
    """A move takes minutes: only this guest's entry is written, over the registry as it is now."""
    reg = gc._registry()
    reg[name] = info
    gc._save_registry(reg)


def resite(gc, name: str, ip: str) -> None:
    """The guest's published sites point at its address in the sandbox network."""
    f = gc.DATA / "sites.json"
    sites = {h: v for h, v in (json.loads(f.read_text()) if f.exists() else {}).items() if v["guest"] == name}
    if not sites:
        return
    ops = gc._site_ops()
    conf = gc._conf(ops)
    for host, v in sorted(sites.items()):
        ops.write_vhost(host, conf.site(host, ip, v["port"], tls=True))
    ops.reload()


def _refuse(name: str, info: dict, a, gc) -> None:
    if not where.ready():
        raise SystemExit("there is no second Docker here: guests/install.sh --second-docker")
    if info.get("moving"):
        raise SystemExit(f"{name}: an earlier move was cut off: guestctl docker-move {name} --recover")
    if where.of(name, {name: info}) == "guests":
        raise SystemExit(f"{name} is in the second Docker already")
    if not info.get("disk_gb"):
        raise SystemExit(f"{name} has no disk of its own yet: guestctl disk-move {name}")
    gc.disk_ready(name, info)
    open_now = gc.live_terminals(name)
    if open_now and not a.force:
        raise SystemExit(gc._t("ctl_recreate_busy", name=name, n=len(open_now)))
    odd = shift.strangers(name, disk.mount_point(name), gc._docker)
    if odd:
        raise SystemExit(f"{name}: files with an owner the second Docker doesn't hold: {', '.join(odd[:5])}"
                         + (f" and {len(odd) - 5} more" if len(odd) > 5 else ""))
    need, free = space(name, gc._docker, bool(getattr(a, "copy_disk", False)))
    if need > free:
        raise SystemExit(f"{name}: the move may take {need / 1e9:.1f} GB, and {max(free, 0) / 1e9:.1f} GB can be "
                         f"used: {RESERVE / 1e9:.0f} GB (or a tenth of a smaller disk) stay free")


def cmd_move(a, gc) -> int:
    with open(gc.DATA / "docker-move.lock", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("another move is running")
        return _cmd(a, gc)


def _cmd(a, gc) -> int:
    reg = gc._registry()
    info = reg.get(a.name)
    if not info:
        raise SystemExit(f"no guest {a.name}")
    try:
        if getattr(a, "recover", False):
            return _recover(a.name, reg, gc)
        if a.finish:
            return _finish(a.name, reg, gc)
        return _back(a.name, reg, gc) if a.back else _go(a, reg, gc)
    finally:
        where.put(a.name, None)


def _go(a, reg: dict, gc) -> int:
    name, info, box, docker = a.name, reg[a.name], f"sbx-{a.name}", gc._docker
    _refuse(name, info, a, gc)
    env, mnt = gc._container_env(name), disk.mount_point(name)
    old = {k: info[k] for k in REMEMBER if k in info}
    ip = gc.next_ip({v.get("ip") for v in reg.values()}, "guests")
    own, shifted, there, began = "", False, False, time.time()
    ran = gc.container_state(name) == "running"
    info["moving"] = {**old, "ran": ran}           # nobody starts it meanwhile; --recover reads it
    _save(gc, name, info)
    try:
        docker("update", "--restart", "no", box)   # after a reboot both would want the port and the disk
        docker("stop", "-t", "30", box)
        if getattr(a, "copy_disk", False):
            copy_disk(name)
        own = keep.snapshot(name, docker)
        keep.forget_bridge(mnt)
        where.copy_image(own, "main", "guests")
        shifted = True
        shift.disk_to(mnt, where.SHIFT)
        there = info["moving"]["there"] = True     # from here on a box of it may be in the second Docker
        _save(gc, name, info)
        where.put(name, "guests")
        docker(*gc.container_args(name, info["port"], env["ANTHROPIC_AUTH_TOKEN"], gc.envcompat.get("PASSWORD", env=env),
                                  own, info["public_key"], ip=ip, disk=True,
                                  short_caps=gc.powers.wanted(info, None))[1:])
        gc._wait_running(name)
        if not answers(info["port"]):
            raise RuntimeError("its dashboard does not answer")
        info.pop("moving")
        info.update(docker="guests", ip=ip, own_image=own, moved_from={**old, "snapshot": own},
                    base_bytes=keep.base_bytes(info["image"], "guests"))
        _save(gc, name, info)
        resite(gc, name, ip)
        gc.sync_rules_lock(name, only_when_on=True, when="move")
        if not ran:                                # it was off: it has been seen to work, off again
            docker("stop", "-t", "30", box)
    except BaseException as exc:                   # Ctrl-C too: a guest is never left between the two
        print(f"{name}: {keep.why(exc)}; putting it back", file=sys.stderr)
        if there:
            info["moving"] = {**old, "ran": ran, "there": True}      # stays if the box there is not seen off
            _save(gc, name, info)
            aside = _off_there(name)
            if aside:                              # nobody has worked in it
                subprocess.run(where.on("guests", ["docker", "rm", aside]), capture_output=True, text=True)
        where.put(name, "main")
        if shifted:
            shift.disk_to(mnt, -where.SHIFT)
        keep.forget_bridge(mnt)
        docker("update", "--restart", "unless-stopped", box, check=False)
        if ran:
            docker("start", box)
        if info.get("docker"):
            for k in ("docker", "moved_from", *REMEMBER):
                info.pop(k, None)
            info.update(old)
            resite(gc, name, info["ip"])
        info.pop("moving", None)
        _save(gc, name, info)
        if own:
            docker("rmi", own, check=False)
            subprocess.run(where.on("guests", ["docker", "rmi", own]), capture_output=True, text=True)
        raise SystemExit(f"{name} was not moved ({keep.why(exc)}); it is where it was")
    print(f"{name}: moved into the second Docker, down {time.time() - began:.0f} s. "
          f"The way back: guestctl docker-move {name} --back; done with it: --finish")
    return 0


def _back(name: str, reg: dict, gc) -> int:
    info, box, docker = reg[name], f"sbx-{name}", gc._docker
    old = info.get("moved_from")
    if not old:
        raise SystemExit(f"{name}: there is no old sandbox to go back to")
    info["moving"] = {**{k: v for k, v in old.items() if k in REMEMBER}, "ran": True, "there": True}
    _save(gc, name, info)
    docker("update", "--restart", "no", box)
    docker("stop", "-t", "30", box)
    docker("rename", box, f"left-{name}-{int(time.time())}")
    keep.forget_bridge(disk.mount_point(name))
    shift.disk_to(disk.mount_point(name), -where.SHIFT)
    return _first_again(name, reg, gc, old)


def _off_there(name: str) -> str:
    """The box in the second Docker is off for good, and seen to be: two of them on one disk, each
    with its own owners, would ruin it. Gives the name it was put aside under ("" = there was none)."""
    box = f"sbx-{name}"

    def ask(*words):
        return subprocess.run(where.on("guests", ["docker", *words]), capture_output=True, text=True)
    if not where.ready() or ask("version").returncode:
        raise SystemExit(f"{name}: the second Docker does not answer, and {box} may be in it. Start it first "
                         "(systemctl start docker-guests), then --recover again")
    seen = ask("inspect", "-f", "{{.State.Status}}", box)
    if seen.returncode:
        if "no such object" in seen.stderr.lower():    # "no such file", "no such host": it did not answer
            return ""                              # it was never made, or has been renamed already
        raise SystemExit(f"{name}: the second Docker did not say whether {box} is there ({seen.stderr.strip()[-200:]}); "
                         "nothing was changed")
    ask("update", "--restart", "no", box)
    ask("stop", "-t", "30", box)
    state = ask("inspect", "-f", "{{.State.Running}} {{.HostConfig.RestartPolicy.Name}}", box).stdout.split()
    if state != ["false", "no"]:
        raise SystemExit(f"{name}: {box} in the second Docker could not be stopped ({' '.join(state)}); nothing was changed")
    aside = f"left-{name}-{int(time.time())}"
    r = ask("rename", box, aside)
    if r.returncode:
        raise SystemExit(f"{name}: {box} in the second Docker could not be put aside ({r.stderr.strip()[-200:]})")
    return aside


def _recover(name: str, reg: dict, gc) -> int:
    """Whatever step the move was cut off at, there or back: each step here may be done already."""
    info = reg[name]
    was = info.get("moving")
    if not was:
        raise SystemExit(f"{name}: no move was cut off")
    if was.get("there"):
        _off_there(name)
    where.put(name, "main")
    gc._docker("stop", "-t", "30", f"sbx-{name}")
    gc.disk_ready(name, info)
    keep.forget_bridge(disk.mount_point(name))
    shift.disk_to(disk.mount_point(name), -where.SHIFT)
    for tag in gc._docker("images", "--format", "{{.Repository}}:{{.Tag}}", check=False).stdout.split():
        if tag.startswith(f"{where.OWN}:{name}-") and tag != was.get("own_image"):
            gc._docker("rmi", tag, check=False)            # the snapshot of the move that was cut off
    return _first_again(name, reg, gc, was, was.get("ran", True))


def _first_again(name: str, reg: dict, gc, old: dict, ran: bool = True) -> int:
    info, box, docker = reg[name], f"sbx-{name}", gc._docker
    for k in ("docker", "moved_from", "moving", *REMEMBER):
        info.pop(k, None)
    info.update({k: v for k, v in old.items() if k in REMEMBER})
    where.put(name, "main")
    docker("update", "--restart", "unless-stopped", box)
    _save(gc, name, info)
    if ran:
        docker("start", box)
    resite(gc, name, info["ip"])
    if ran and not answers(info["port"]):
        raise SystemExit(f"{name} is back in the first Docker, but its dashboard does not answer")
    print(f"{name}: back in the first Docker. Its files are as they are now; what was installed since the "
          "move is only in the stopped container left-" + name + "-… of the second one")
    return 0


def _finish(name: str, reg: dict, gc) -> int:
    info = reg[name]
    old = info.get("moved_from")
    if not old:
        raise SystemExit(f"{name}: no old sandbox is kept")
    where.put(name, "main")
    gc._docker("rm", f"sbx-{name}", check=False)
    for tag in {old.get("snapshot"), old.get("own_image")} - {None, ""}:
        gc._docker("rmi", tag, check=False)
    info.pop("moved_from")
    _save(gc, name, info)
    print(f"{name}: the old sandbox is gone")
    return 0
