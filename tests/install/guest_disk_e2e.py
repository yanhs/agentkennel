#!/usr/bin/env python3
"""A guest with a disk of its own, for real: guestctl add / disk-watch / recreate / remove on
a machine where guests/install.sh has run. It mounts file systems and edits /etc/fstab, so run
it only on a throwaway machine (the `guests` job of .github/workflows/install.yml).

    GUEST_DISK_E2E=throwaway python3 tests/install/guest_disk_e2e.py

Prints PASS/FAIL lines; the exit code is the number of failures (0 = all passed).
"""
import http.cookiejar
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
GUESTS, NAME = REPO / "guests", "anna"
IMG, MNT, DATA = GUESTS / f"disks/{NAME}.img", GUESTS / f"disks/{NAME}", GUESTS / "turnstile/data"
FAILED = []


def check(ok, label, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {label}{('  — ' + str(detail)) if detail else ''}", flush=True)
    if not ok:
        FAILED.append(label)


def sh(cmd, **k):
    r = subprocess.run(cmd, shell=True, capture_output=True, text=True, timeout=900, **k)
    return r.returncode, (r.stdout + r.stderr).strip()


def ctl(args):
    code, out = sh(f"python3 {GUESTS}/guestctl.py {args}")
    print(f"$ guestctl {args}\n  " + out.replace("\n", "\n  ") + f"\n  exit {code}", flush=True)
    return code, out


def inside(cmd):
    return sh(f"docker exec sbx-{NAME} sh -c {json.dumps(cmd)}")


class Panel:
    """The guest's own dashboard, as their browser uses it."""
    def __init__(self):
        port = json.loads((DATA / "sandboxes.json").read_text())[NAME]["port"]
        self.base = f"http://127.0.0.1:{port}"
        env = json.loads(sh(f"docker inspect -f '{{{{json .Config.Env}}}}' sbx-{NAME}")[1])
        self.origin = next((e.split("=", 1)[1] for e in env if e.startswith("AGENTKENNEL_ORIGIN=")), self.base)
        self.pw = (DATA / f"{NAME}.dashboard-password").read_text().strip()
        self.op = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))

    def req(self, path, data=None, js=None):
        body = json.dumps(js).encode() if js is not None else data
        h = {"Origin": self.origin, **({"Content-Type": "application/json"} if js is not None else {})}
        try:
            with self.op.open(urllib.request.Request(self.base + path, body, h), timeout=30) as r:
                return r.status, r.read().decode(errors="replace")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode(errors="replace")
        except OSError as e:
            return 0, str(e)

    def wait(self, seconds=120):
        for _ in range(seconds):
            if self.req("/login")[0] == 200:
                return True
            time.sleep(1)
        return False

    def login(self):
        self.req("/login", urllib.parse.urlencode({"pass": self.pw}).encode())
        return self.req("/api/library")[0]


def main():
    fstab, loops = Path("/etc/fstab").read_text(), sh("losetup -a")[1]

    print("== made")
    code, _ = ctl(f"add {NAME} --tg 42 --disk-gb 1")
    check(code == 0, "a guest with a 1 GB disk is made")
    p = Panel()
    check(p.wait() and p.login() == 200, "their dashboard answers, the password signs in")
    said = sh("sudo findmnt --verify")[1]
    ours = [b for b in re.split(r"\n(?=/)", said) if str(GUESTS) in b.splitlines()[0] and "[E]" in b]
    check(not ours, "our lines in /etc/fstab are valid", " ".join(ours) or said.splitlines()[-1])
    opts = sh(f"findmnt -no OPTIONS {MNT}")[1]
    check("nosuid" in opts and "nodev" in opts, "mounted nosuid,nodev", opts)
    print("  on the server the image takes", sh(f"du -m {IMG}")[1], "MB; inside:", inside("df -m /work | tail -1")[1])
    code, out = p.req("/api/library/new", js={"name": "before"})
    check(code == 200, "a terminal opens", out[:120])
    inside("echo mine > /work/private.txt; echo shared > /work/public/hi.txt")

    print("== full")
    code, out = inside("dd if=/dev/zero of=/work/big bs=1M count=1500")
    check(code != 0 and "No space left" in out, "a write past the size fails", out.splitlines()[-1:])
    free = int(sh("df -BM --output=avail / | tail -1")[1].strip().rstrip("M"))
    print("  the server's own free space:", free, "MB; the image takes", sh(f"du -m {IMG}")[1])
    check(sh(f"docker inspect -f '{{{{.State.Running}}}}' sbx-{NAME}")[1] == "true", "the sandbox runs on")
    check(p.req("/api/library")[0] == 200, "the open dashboard still answers")
    q = Panel()
    check(q.login() == 200, "signing in with a full disk", q.req("/api/library"))
    code, out = q.req("/api/library/new", js={"name": "on a full disk"})
    print("  a new terminal on a full disk:", code, out[:300])
    code, out = q.req("/api/library")
    check(code == 200 and "before" in out, "the list of terminals is whole", out[:200])
    host = {}
    for _ in range(30):
        host = json.loads(q.req("/api/server")[1] or "{}").get("host", {})
        if host.get("disk_pct", 0) >= 97:
            break
        time.sleep(1)
    check(host.get("disk_pct", 0) >= 97 and host.get("disk_total_gb", 9) <= 1.1,
          "their Server page shows it", {k: host.get(k) for k in ("disk_pct", "disk_total_gb")})
    # nobody to tell yet (no bot): it says so and keeps the warning; with a way to tell, it is said once
    first = ctl("disk-watch")[1]
    check("not told yet" in first and "Traceback" not in first, "the watchman without a bot says so, and does not break")
    with open(GUESTS / ".env", "a") as f:
        f.write('\nGUESTS_NOTIFY_CMD=printf "%s\\n" "$1" >> /tmp/owner-told\n')
    ctl("disk-watch"), ctl("disk-watch")
    told = Path("/tmp/owner-told").read_text() if Path("/tmp/owner-told").exists() else ""
    check(told.count("full") == 1, "the owner is told once", told[:200])
    sh(f"docker restart sbx-{NAME}")
    check(q.wait() and q.login() == 200, "after a restart on a full disk: the dashboard and sign-in")
    code, out = q.req("/api/library")
    check(code == 200 and "before" in out, "after it: the list of terminals is whole", out[:200])

    print("== room again")
    inside("rm /work/big; sync")
    time.sleep(3)
    taken = int(sh(f"du -m {IMG}")[1].split()[0])
    check(taken < 400, "a deleted file gives its space back to the server", f"{taken} MB")
    check(q.req("/api/library/new", js={"name": "after"})[0] == 200, "a terminal opens again")
    check(ctl(f"recreate {NAME} --force")[0] == 0 and inside("cat /work/private.txt")[1] == "mine",
          "a recreate keeps the files")

    print("== the server restarts (unmounted, then mounted from /etc/fstab)")
    public = sh(f"findmnt -rno TARGET | grep {GUESTS}/public/")[1]
    for cmd in (f"docker stop sbx-{NAME}", f"sudo umount {public}", f"sudo umount {MNT}", "sudo systemctl daemon-reload",
                f"sudo mount {MNT}", f"sudo mount {public}", f"docker start sbx-{NAME}"):
        code, out = sh(cmd)
        if code:
            print("  ", cmd.split("/")[0], "->", code, out[:200])
    time.sleep(5)
    check(inside("cat /work/private.txt")[1] == "mine", "the files are there")

    print("== removed")
    code, said = ctl(f"remove {NAME}")
    check(code == 0, "removed")
    print("  left: mounts", sh(f"findmnt -rno TARGET | grep {GUESTS}")[1] or "none", "| loop", sh("losetup -a")[1] or "none",
          "| fstab lines", len(Path("/etc/fstab").read_text().splitlines()) - len(fstab.splitlines()),
          "| image", IMG.exists(), "| password file", (DATA / f"{NAME}.dashboard-password").exists(),
          "| shared", sh(f"ls {GUESTS}/public")[1])
    check(sh("losetup -a")[1] == loops and not sh(f"findmnt -rno TARGET | grep {GUESTS}")[1],
          "nothing of theirs stays mounted on the server")
    check(Path("/etc/fstab").read_text().split() == fstab.split(), "/etc/fstab is as before")
    check(str(IMG) in said and IMG.exists(), "the disk is kept, and the command says where")

    print("== someone else under the same name")
    code, out = ctl(f"add {NAME} --tg 43 --disk-gb 1")
    seen = inside("ls -A /work /root/.claude /app/.sessions; cat /work/private.txt")[1]
    check("mine" not in seen, "a new guest never gets the old guest's files", (out + " | " + seen)[:300])
    check(code == 0 or str(IMG) in out, "they get a disk, or the reason and the file", out[:300])
    print("FAILED: " + "; ".join(FAILED) if FAILED else "ALL PASSED")
    return len(FAILED)


if __name__ == "__main__":
    if os.environ.get("GUEST_DISK_E2E") != "throwaway":
        sys.exit(__doc__)
    sys.exit(main())
