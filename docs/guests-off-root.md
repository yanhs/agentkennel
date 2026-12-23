# Guests off root: design note

Status 23.12.2026: step 1 is built, for new sandboxes only (`guests/powers.py`,
`guests/tests/test_sandbox_powers.py`). Steps 2 and 3 are proposals. running sandboxes were only
looked at, from outside.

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
copy); the shared-files folder must stay readable for the web server. None of this is tried yet.

## Step 3: an ordinary user for the agent

The agent, its terminals and services run as `agent`; the dashboard, keeper and rules lock stay
root. Then the lock is a real boundary, and the README's "the agent runs as root in its sandbox,
so it could remove the lock" goes away.

The price: no `apt` for the agent. It needs a small root helper that installs packages by name from
the image's own repositories, and nothing else (a guest's own `.deb` or repository would be root
again). Also: the home moves from `/root` to `/home/agent` (`guestctl.py`, the entrypoint, the disk
layout), tmux must start under the user, and files of old guests change owner. Worth it only for
guests whose Rules must hold against a hostile person.

## The two running sandboxes

Both run an image from v2.2.0. What moving either of them would touch:

- **Any move needs `recreate`, and that drops what was installed outside their folders.** `/work`,
  `~/.claude`, `/app/.sessions` and `/data` are on their disk and stay. Packages do not: one guest
  has thousands of files there (graphics libraries, fonts, caches) and a running Tailscale; the
  other has mostly npm caches, and runs a Next.js site. A list of packages has to be taken first
  and installed again after. This is true of `recreate` today, not only of this plan.
- `recreate` needs their terminals closed, and their sites are down for the restart.
- Their rules lock is put back after `recreate` (it is today too).

So: they stay as they are until steps 1 and 2 have run on a new test guest for a week; then one at
a time, at an hour agreed with the person, with a copy of the disk made before.

## Order

| Step | Size (a guess) | Gate |
|---|---|---|
| 1 | hours | this note read; a test guest on the real image with Claude signed in |
| 2 | days | works on a test machine; firewall and disk checks repeated; the way back tried |
| running guests | an hour each | a week without trouble on the test guest; the person agrees |
| 3 | a week or more | decided separately |
