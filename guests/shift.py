"""The owners on a guest's disk for the second Docker: number N inside is 1000000+N outside.

    sudo python3 shift.py DIR 1000000|-1000000

Modes (setuid too), ACLs, file attributes and times stay. Each owner moves once: stopped half way
it can be run again, and run the other way it is the way back."""
from __future__ import annotations

import os
import stat
import subprocess
import sys
from pathlib import Path
from typing import Callable, List

import where


def owner(uid: int, by: int) -> int:
    if by > 0:
        return uid + by if uid < by else uid
    return uid + by if uid >= -by else uid


def _acl(v: bytes, by: int) -> bytes:
    b = bytearray(v)                               # version, then (tag, perm, id); 2 a user, 8 a group
    for i in range(4, len(b), 8):
        if int.from_bytes(b[i:i + 2], "little") in (2, 8):
            b[i + 4:i + 8] = owner(int.from_bytes(b[i + 4:i + 8], "little"), by).to_bytes(4, "little")
    return bytes(b)


def one(f: str, by: int, dev: int, done: set) -> None:
    s = os.lstat(f)
    if s.st_ino in done or s.st_dev != dev:        # a hard link: once; another disk: not ours
        return
    done.add(s.st_ino)
    kept = {a: os.getxattr(f, a, follow_symlinks=False) for a in os.listxattr(f, follow_symlinks=False)}
    os.chown(f, owner(s.st_uid, by), owner(s.st_gid, by), follow_symlinks=False)
    if not stat.S_ISLNK(s.st_mode):
        os.chmod(f, stat.S_IMODE(s.st_mode))       # chown takes setuid away
    for a, v in kept.items():                      # and file capabilities
        os.setxattr(f, a, _acl(v, by) if a.startswith("system.posix_acl") else v, follow_symlinks=False)


def tree(root: str, by: int) -> int:
    dev, done = os.lstat(root).st_dev, set()
    for d, dirs, files in os.walk(root):
        for n in dirs + files:
            one(os.path.join(d, n), by, dev, done)
    one(root, by, dev, done)
    return len(done)


def disk_to(mnt: Path, by: int) -> None:
    r = subprocess.run(["sudo", "-n", sys.executable or "python3", str(Path(__file__).resolve()), str(mnt), str(by)],
                       capture_output=True, text=True)
    if r.returncode:
        raise RuntimeError(f"the owners on {mnt} were not shifted: {r.stderr.strip()[-300:]}")


_TOO_BIG = ["(", "-uid", f"+{where.SHIFT - 1}", "-o", "-gid", f"+{where.SHIFT - 1}", ")", "-printf", "%p (%U:%G)\\n"]


def strangers(name: str, mnt: Path, docker: Callable) -> List[str]:
    """Files whose owner has a number the second Docker doesn't hold: it would refuse them."""
    out = subprocess.run(["sudo", "-n", "find", str(mnt), "-xdev", *_TOO_BIG], capture_output=True, text=True).stdout
    out += docker("exec", f"sbx-{name}", "find", "/", "-xdev", *_TOO_BIG, check=False).stdout or ""
    return [ln for ln in out.splitlines() if ln.strip()]


if __name__ == "__main__":
    by_ = int(sys.argv[2])
    if abs(by_) != where.SHIFT or not os.path.ismount(sys.argv[1]):
        sys.exit("shift.py DIR 1000000|-1000000, DIR a guest's mounted disk")
    print("shifted", tree(sys.argv[1], by_))
