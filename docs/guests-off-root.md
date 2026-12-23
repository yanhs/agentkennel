# Guests off root: design note

Status 23.12.2026: step 1 is built, for new sandboxes only (`guests/powers.py`,
`guests/tests/test_sandbox_powers.py`). Step 2 is built and opt-in.
Step 3 is a proposal.

## In short

Today everything in a guest's sandbox runs as root, and that root is the server's root (uid 0),
held in by Docker. Simply giving the agent an ordinary user would break guests: they install
packages with `apt`, and `sudo` cannot work there (`no-new-privileges`). So:

1. **Fewer powers for root** in new sandboxes. Small, and measured on the base image.
2. **The sandbox's root stops being the server's root** (user namespaces). The real answer to
   "off root" for the server; guests should notice nothing.
3. **The agent as an ordinary user inside**, only if we want the Rules lock to hold against the
   agent itself. The most work, and the one step guests would feel.

## What runs as root today, and why

| What | Why root |
|---|---|
| `docker/entrypoint.sh`, dashboard, task board, Caddy, ttyd, idle reaper, services keeper | the image names no user, so Docker's default |
| the terminals: tmux, Claude Code, all it runs | started by the dashboard; `IS_SANDBOX=1` lets Claude skip permissions as root |
| guests' own services (`/work/.services`) | started by the keeper |
| the rules lock (`guests/rules_gate.py`) | root-owned files in `/etc`; the agent is root too and could undo them |

What already holds it: its own network and firewall (no access to the server except three gates),
no host folders except its own disk and the shared files, `no-new-privileges`, limits on memory,
CPU and processes, Docker's default seccomp and AppArmor, a disk mounted `nosuid,nodev`.

What is left: a hole in the kernel or in Docker used from inside can give root on the server
directly, because uid 0 inside is uid 0 outside.

## Step 1: fewer powers

Docker gives a container's root 14 capabilities. The short list keeps 8: CHOWN, DAC_OVERRIDE,
FOWNER, FSETID, KILL, SETGID, SETUID, NET_BIND_SERVICE. The other six go: SETPCAP, NET_RAW,
SYS_CHROOT, MKNOD, AUDIT_WRITE, SETFCAP.

Measured on a test machine with `guests/scripts/e2e_caps.sh` (image `node:22-slim`, the sandbox
image's own base):

| Check | today | short list |
|---|---|---|
| `apt install` (tmux, pip, ping), `apt install postgresql` and running it | ok | ok |
| `npm install -g`, `pip install`, tmux, port 80, `su` to a user, stopping its process, `ping` | ok | ok |
| `chroot`, making a device file, raw sockets, file capabilities | ok | refused |
| mounting | refused | refused |

- New guests get the short list; the registry remembers it (`short_caps`).
- `guestctl recreate` keeps what a guest has, so an existing guest never changes by accident.
- Expected to break: an SSH server inside (it uses chroot), raw network scans, a package that
  insists on file capabilities.
- Back, for one guest: `guestctl recreate <name> --powers docker`.

On the real guest image (23.12.2026, a throwaway guest made with `guestctl add`), its Claude was
given ordinary work with the short list on: PostgreSQL from `apt`, a Python page with tests, both
kept running as services, Playwright with Chromium and a screenshot. All done.

- Chromium runs with `--no-sandbox` only. The refusal is "Running as root without --no-sandbox is
  not supported", a check for root, not for capabilities.
- Tailscale starts in userspace mode (not signed in). The ordinary mode needs `/dev/net/tun`,
  which sandboxes never had.
- `recreate` kept the list; `--powers docker` and back worked, files stayed.
- Not measured: a guest on its own disk (this one was on Docker volumes); an SSH server was not
  tried, only the chroot it needs.

## Step 2: the sandbox's root is nobody on the server

With user namespaces uid 0 inside is, say, uid 100000 outside: `apt` should work as before, and
whoever gets out is a user without rights. Three ways:

| Way | For | Against |
|---|---|---|
| `userns-remap` for the whole Docker | built in | Docker then uses a separate storage folder: every container and image on the server, live sites included, disappears from view until recreated. **No.** |
| a second Docker service for guests only, with `userns-remap` | built in; live sites untouched | `guestctl`, the panel, the firewall and disk scripts must talk to the second one; two services to keep up |
| Sysbox, a different runtime for guests only | one Docker, one flag | another vendor's root program to trust and update |

I would try the second on a test machine first. Work: one place in the code that says which Docker
the guests live in; the files on each guest's disk change owner (a shift of the numbers, after a
copy); the shared-files folder must stay readable for the web server.

### Step 2, built

    guests/install.sh --second-docker            a second Docker beside yours; yours is not restarted
    guestctl add <name>                          a new guest goes there (it needs a disk of its own; --docker main: not)
    guestctl docker-move <name> [--copy-disk]    a guest that exists: down for the copy, its terminals close
    guestctl docker-move <name> --back           the old sandbox again, the disk's files as they are now
    guestctl docker-move <name> --finish         lets the old sandbox go; no way back after it
    guestctl docker-move <name> --recover        after a move the server's restart cut off: back in the first Docker
    sudo guests/net/second-docker.sh --remove    stops the second Docker; refuses while a guest runs there

- `guests/where.py` is the one place that knows which Docker a guest lives in; the registry says `"docker": "guests"`.
- If anything fails during a move, the guest is put back where it was. The old container stays, stopped, until `--finish`.
- A move needs room for the snapshot, the whole system twice and the disk's copy, and leaves 20 GB of the server's disk
  free (a tenth of a smaller one). Otherwise it refuses before anything stops.
- The installer starts the second Docker, compares the first one with what it was (networks and who is in them, start
  times, bridges), and only then switches the second on for boot. If the first lost a bridge, only
  `systemctl restart docker` brings it back, and that restarts every container on the server.
- `docker-guests` needs `containerd`: when containerd restarts, the guests there restart too. After a Docker upgrade
  restart it yourself (`systemctl restart docker-guests`); the guests are down for some seconds.
- Backups: a guest's disk copy is `guests/disks/<name>.before-move.img`, a large file; the second Docker's storage is
  `/var/lib/docker-guests`.
- The firewall of the second network (`net/docker-guests-fw.sh`) is in place before the second Docker starts, and is
  applied again every two minutes.
- A web config you wrote by hand with the guest's address (172.31.250.x) has to be changed by hand to 172.31.251.x.
  Sites published through the site gate are rewritten by the move.

### Step 2, tried (23.12.2026)

On a virtual machine (Ubuntu 22.04, kernel 5.15, Docker 29.10): a guest made with `guestctl add` and Docker's own
14 powers, filled with packages from `apt`, `npm -g` and `pip`, a program built by hand in `/usr/local/bin`, PostgreSQL
with two rows and a site that reads them, both kept running by the keeper, and files with odd owners and modes. It was
moved **whole**: `docker commit`, `docker save | docker load` into the second Docker, then the owners on its disk shifted.

**What does not carry over**

- What is running: processes and open terminals end, and services start again. (Not tried with a terminal open.)
- The guest's address in the sandbox network, 172.31.250.x → 172.31.251.x. Whatever has the old one written down (a
  published site's web config) must be written again.
- `/etc/hosts`, `/etc/hostname`, `/etc/resolv.conf` and the container's log: Docker makes them anew.
- Files owned by a user number the range doesn't hold. With 1,000,000 numbers per service 70000 works and 2000000 is
  refused; Docker's usual 65,536 would refuse 70000 as well.
- The AgentKennel inside stays at the snapshot's version until the next `recreate --image`.

**What holds**

| Check | Result |
|---|---|
| Package lists (256 apt, 7 npm, 19 pip), the hand-built program, the rows, both services | the same; services came up by themselves |
| The system's files: 25,563 before | the same content, owners, modes, times and links; only the files Docker makes itself differ (10) |
| The disk's files: 50, with setuid, ACL, hard links, a sparse file, a pipe | all the same |
| Inside | still root; `apt install` works |
| Outside | user 1000000 and up; PostgreSQL's user is 1000102; none is 0 |
| Rules lock, memory and process limits, `no-new-privileges` | back |
| Shared files | the web server reads them |
| Firewall | the Claude gate answers and knows the guest's pass; internet open; ssh, web server, other containers and other guests closed |
| Reboot of the machine | everything back by itself, the same data |
| The way back (old container, copy of the disk) | seconds; the same data |
| Down time | 26 s with 0.6 GB of programs, 15 s of it passing the snapshot over; a snapshot 3 GB larger took 41 s to pass |
| Space | twice the programs, plus the base image once, plus a copy of the disk's files; at the peak about one image more |

**Traps, each met in the trial**

- `"bridge": "none"` in the second Docker **deletes `docker0`**, and every container of the first Docker on it goes
  dark. The second one needs a bridge of its own (`ip link add`, before it starts).
- It must not write firewall rules (`"iptables": false`), so ours must do its part: address translation, forwarding,
  guests apart from each other. Guests are kept apart only while `net.bridge.bridge-nf-call-iptables` is 1; at 0 one
  guest reached another. The rules go in **before** the second Docker starts, after `sbx-firewall.service`.
- The snapshot holds the guest's pass and dashboard password in its environment: it must never leave the server.

**What our programs need**

- `guestctl`, `invites`, `dashpass`, `disk`: they work unchanged with `DOCKER_HOST` set to the second service. With
  guests in both, each guest's entry must say where it lives.
- `guestctl add` in the second service: fails today (addresses are handed out from 172.31.250.x only), and a new disk's
  folders must belong to the shifted root.
- The dashboard's Server page: sees the first Docker only; the moved guest shows as stopped.
- The firewall script: the second bridge. The gates need no change.
- New: the move itself, which must refuse a user number outside the range before it stops anybody.

Not tried: a guest at work with Claude signed in, a published site, the Telegram bridge, Chromium, Tailscale, a guest
with the short list of powers, a server with `ufw` on.

## Step 3: an ordinary user for the agent

The agent, its terminals and services run as `agent`; the dashboard, keeper and rules lock stay
root. Then the lock is a real boundary, and the README's "the agent runs as root in its sandbox,
so it could remove the lock" goes away.

The price: no `apt` for the agent. It needs a small root helper that installs packages by name from
the image's own repositories, and nothing else (a guest's own `.deb` or repository would be root
again). Also: the home moves from `/root` to `/home/agent` (`guestctl.py`, the entrypoint, the disk
layout), tmux must start under the user, and files of old guests change owner. Worth it only for
guests whose Rules must hold against a hostile person.

## Sandboxes that already exist

Nothing changes for them by itself: `recreate` keeps the powers a guest has. Before moving one:

- `recreate` makes a new container, so what was installed outside `/work`, `~/.claude`,
  `/app/.sessions` and `/data` is gone: packages from `apt`, `npm -g` and `pip`. Take a list
  first and install it again after. This is true of any `recreate`, not only of this plan.
- Its terminals have to be closed, and its sites are down for the restart.
- The rules lock is put back by `recreate`.
- Agree the hour with the person, and copy the disk first.

## Order

| Step | Size (a guess) | Gate |
|---|---|---|
| 1 | hours | this note read; a test guest on the real image with Claude signed in |
| 2 | days | tried on a test machine (above); next: built into `guestctl` with tests, and a throwaway guest on the real server for a week |
| existing guests | an hour each | a week without trouble on the test guest; the person agrees |
| 3 | a week or more | decided separately |
