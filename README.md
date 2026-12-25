# 🐾 AgentKennel — real Claude Code terminals in your browser

For people who run several Claude Code agents and want them on their own server, open from
any browser tab or phone. Close the tab and they keep working. Open source, by
[Arcadia Logic](https://arcadialogic.net).

**Know this first:** the agents run without permission prompts and, on a server install, with your
sudo. That is what lets them work while you are away, and why this belongs on a VPS of its own.
[You can make them ask](docs/configuration.md); [what could go wrong](docs/threat-model.md).

<picture>
  <source media="(max-width: 640px)" srcset="docs/loop-phone.gif">
  <img src="docs/loop.gif" alt="A 25-second loop: several Claude Code agents at work in one dashboard; one of them asks for a decision; the question waits on the task board and is answered with a button; the agent goes on; another question is answered with a button in Telegram">
</picture>

<sub>Demo data. The longer tour, with the server page and guests: [docs/demo.mp4](docs/demo.mp4)</sub>

<p>
  <a href="https://github.com/yanhs/agentkennel/actions/workflows/install.yml"><img alt="install.sh on fresh servers" src="https://github.com/yanhs/agentkennel/actions/workflows/install.yml/badge.svg"></a>
  <a href="LICENSE"><img alt="License: AGPL-3.0" src="https://img.shields.io/badge/License-AGPL--3.0-blue.svg"></a>
  <img alt="Docker" src="https://img.shields.io/badge/docker-compose%20up-2496ED.svg">
</p>

- **Your own server.** Your VPS, your Claude subscription or API key; AgentKennel itself
  sends no telemetry. Agents get the whole server, or stay in a Docker sandbox.
- **Real Claude Code terminals in the browser.** The actual `claude` TUI in tmux, not a chat
  wrapper. The same conversations come back after a reboot.
- **A board where agents ask and you answer with a button.** Agents log their work on a
  shared task board. When one needs a decision or an errand from you, it asks under
  **For you**, and your answer is typed into the terminal that asked.
- **A Telegram bridge.** Pick a terminal, type or send a voice note, get the screen back;
  Claude's questions arrive as buttons.
- **Guests in sandboxes.** Friends or clients get an agent of their own, on your API key with
  a dollar limit a week, or on their own key. A guest's rules are not a security boundary.
  [Guests](#-guests-other-people-on-your-server) · [Security model](#-security-model)

![The task board in the dashboard: For you at the top with two questions from agents, an errand with Done and Not now buttons and a decision with Deploy now and Wait for Monday, each with a field for your own words; the active tasks below](docs/screenshots/tasks-tab.png)

<p>
  <img src="docs/screenshots/question-phone-light.png" width="300" alt="The task board on a phone in the light theme: two questions from agents under For you, with answer buttons">
  <img src="docs/screenshots/question-telegram.png" width="300" alt="Telegram: an agent's question answered with a button, the agent's formatted reply, and a new question with two buttons">
</p>

**Before you start**

- An Ubuntu 22.04 / 24.04 or Debian 12 VPS with systemd (anything else: the Docker sandbox below).
  On every push GitHub installs it from scratch on Ubuntu 24.04 and 22.04 machines and in a Debian 12
  container, and starts the Docker sandbox on Ubuntu 24.04. aarch64 is supported but not in those checks.
- Memory (an estimate): 2 GB for one or two agents at a time, 4 GB or more to be comfortable. Each loaded
  terminal is a Claude Code process of 250–400 MB (measured on our server), plus what the agent runs.
- A user with sudo. Only root? The installer offers to create one (`deck`); then `su - deck`
  and run the command again.
- Ports 80 and 443 (and 8765, for the fallback link) open in your **provider's** firewall /
  security group, in the cloud panel, not only on the machine. On AWS, GCP, Oracle and Azure
  they start closed. (This follows from how cloud providers work.)
- A domain, or nothing: you get a free `<your-ip>.sslip.io` name.
- Your own Claude login: a Pro/Max subscription or an API key.
- `curl` (`sudo apt install -y curl` on a minimal image).
- **Already use Claude Code under this user?** The installer also writes outside its own folder, into
  `~/.claude`, which **every** Claude Code session of that user reads: hooks in `settings.json` (on a
  new install they act only in AgentKennel's terminals; in your other sessions they do nothing) and rules in
  `CLAUDE.md` (a new file if you have none, otherwise one section at its end). Your own settings and
  text stay. `AGENTKENNEL_GUARDS=0` before `bash install.sh` writes neither; `--uninstall` takes both out.

```bash
curl -fsSL https://raw.githubusercontent.com/yanhs/agentkennel/master/install.sh -o install.sh && bash install.sh
# → prints a one-time link: https://<your-ip-with-dashes>.sslip.io/login?setup=…
#   open it and set your password there
```

The command saves `install.sh` first, so you can read it before running it, and a failed
download stops loudly instead of silently doing nothing. It installs the latest release
(`bash install.sh --master`: the newest code instead) and stops
if ttyd or Caddy doesn't match the checksum written in this repository. That catches a swapped or
damaged download of those two; it doesn't help if this GitHub account is taken over, and the script
itself comes from the master branch with no checksum. Installing as root on purpose:
`AGENTKENNEL_ALLOW_ROOT=1` (the agents then run as root).

Or keep the agents inside a container:

```bash
git clone https://github.com/yanhs/agentkennel.git && cd agentkennel
docker compose up -d --wait && docker compose logs agentkennel | grep setup
# → the one-time link that sets the password: https://<your-vps-ip>:8765/login?setup=…
```

> ⚠️ **What the agents may do.** AgentKennel starts Claude Code with
> `--dangerously-skip-permissions`, so agents don't stop to ask before each command. On a
> server install they run as your user, with your sudo: they install packages, set up
> databases, nginx, HTTPS and Docker themselves. That is the point, and it is why it belongs
> on a **dedicated VPS, not your laptop** — or in the Docker sandbox, a
> container of its own, held in by Docker: a hole in the kernel or in Docker could let them out.
> [Safety](#-safety-the-rules-and-the-seat-belt) lists the rules they are given and the hooks that
> hold some of them; the [Security model](#-security-model) says what the password guards.
> **Why, and how to change it:** an agent that stops at every command does nothing while you are
> away; `AGENTKENNEL_PERMISSIONS=ask` in
> `.env` makes them ask ([Configuration](docs/configuration.md)).
> You then answer in the terminal, or in Telegram with a button under the command itself; the answer
> "switch to auto mode" ends the questions in that terminal. The task
> board can't answer these: it is for the questions agents ask in their own words.

**Latest: v2.13.2** — a log of Telegram messages sent, and a safer recovery of a guest's move. v2.13.1: the panel's page always loads whole on a server install. v2.13.0: two more Telegram bots if you want them, one for questions with buttons and one for notifications; the main bot takes over from one that does not answer. [CHANGELOG](CHANGELOG.md)

## How it compares

| | AgentKennel | Remote Control (Anthropic) | CloudCLI / claudecodeui | plain tmux + ssh |
|---|---|---|---|---|
| What you drive | the real `claude` TUI, in a browser tab | your session, in claude.ai/code or the Claude app | a chat UI, plus a shell tab | the real TUI, in an SSH client |
| Where Claude runs | your VPS | your own machine, which must stay on | your machine, or their paid cloud | your server |
| From the phone | any browser, and Telegram (voice, buttons) | the official Claude app | mobile web | an SSH app |
| Many agents at once | ✅ with a memory limit, idle unloading, archive | ✅ server mode | ✅ | ✅ by hand |
| Back after a reboot | ✅ same conversations | restart `claude` | restart its server | ❌ resume each by hand |
| Shared task board | ✅ | ❌ | TaskMaster, optional | ❌ |
| Other agents (Codex, Cursor…) | ❌ Claude only | ❌ Claude only | ✅ | anything |
| Price | free (AGPL) | included in Pro / Max / Ultra / Team / Enterprise | free (AGPL); cloud from €7/mo | free |

Want one session from your own laptop? Use Remote Control. AgentKennel is for a dozen agents
that live on a server around the clock. (Rather have no server at all? Claude Code on the
web runs in Anthropic's cloud.)

## ✨ Features

- **Named terminals.** Each terminal is one Claude conversation, with one code everywhere:
  the dashboard, tmux (`cs-<code>`), logs, the task board, Telegram and the transcript.
- **New, rename, reorder, search.** **＋ New**, ✎ to rename, drag to reorder;
  search finds terminals by name or code, archived ones too.
- **Archive — keep it, unload it now.** Click an archived terminal to restore and open it.
  **Move to Trash** for ones you don't need; nothing is erased until you empty the trash.
- **Back after a reboot.** Close the browser, restart the service or reboot: every terminal
  reopens the same conversation where it left off (`claude --resume`).
- **⟳ Restart** Claude in the same conversation, from the dashboard or `/restart` in Telegram.
- **Only what you use stays in memory.** At most 12 loaded (`AGENTKENNEL_MAX_ACTIVE`); an idle
  terminal unloads after 2 hours, but never one with an open tab, a background task or a
  pending timer. [The rule](docs/architecture.md#when-a-terminal-is-unloaded)
- **Give an agent any file.** **📎 File** (or drop files on the terminal) uploads up to
  100 MB each to a private folder on the server and types the path into the terminal.
- **Browser terminals, no SSH.** Select with the mouse to copy; Ctrl+V (⌘V on a Mac) pastes
  text and images, so dictation apps like Wispr Flow work; long scrollback. A `cmd` line
  gives you a plain `bash` shell next to the agents. **Open in tab** gives one terminal a
  browser tab of its own.
- **Claude usage at a glance.** Next to `cmd`, `5h 7%` / `wk 9%`: the 5-hour and weekly
  windows of your Claude subscription, as in `/usage` (amber from 70 %, red from 90 %); hover
  for reset times and today's busiest terminals. Read from `CLAUDE_CODE_OAUTH_TOKEN` in
  `~/.claude/oauth.env` with one tiny request at most every 10 minutes.
- **One login for everything.** A cookie-session login protects the dashboard, the
  terminals and every API; change the password with **⋯ → Password**.
- **HTTPS with no domain.** A Let's Encrypt certificate for `<your-ip>.sslip.io`, or your own
  domain with `--https your-domain.com`.
- **Chat in plain words.** Pick one agent as your manager and just talk to it: no terminal, no code,
  questions come with answer buttons. Made for a phone, works without Telegram.
- **Shared task board.** Live, with search, filters and the terminal behind each task;
  click a terminal's code to see only its tasks. Each agent puts its task on the board before
  editing, and is nudged to keep going until the task is closed, or to set a timer.
- **One queue for what the agents need from you.** An agent asks with
  `tracker.py ask "…"` (a decision or an errand, with quick answers); the board's **For you**
  section, above Active, lists every open question with who asks and since when, and your
  answer — a button or your own words — is typed into the terminal that asked.
- **Server page.** CPU and memory over 15 minutes, split into agents, sites and apps,
  background jobs and the system; each row expands into its processes. It opens at once
  with what it last showed, then refreshes.
- **Services that outlive a terminal.** A tunnel, a site's server or a bot goes into
  `.services/<name>.sh`; the keeper starts it, restarts it after a crash and keeps its log.
  Restart, stop and start them on the Server page or with `/services` in Telegram.
- **Guests.** Other people in sandboxes of their own: whose Claude, a **Web** switch and
  **Rules** for each, on the Server page ([more](#-guests-other-people-on-your-server)).
- **Agents know where they run.** Their `~/.claude/CLAUDE.md` says the dashboard and
  Telegram are two windows into the same terminals
  ([what is written there](#what-is-written-into-your-claudemd)).
- **Works on a phone.** Swipe to scroll, press and hold to select; a key bar has Ctrl+C,
  Tab, the arrows and Enter.
- **Dark and light theme**, in the **⋯** menu. Terminals stay dark.
- **No telemetry.** Your install reports nothing to us. What it does connect to:
  Anthropic (Claude Code), GitHub (the code; a new release once a day, `AGENTKENNEL_UPDATES=0` turns
  that off), Google Fonts (your browser, for the dashboard's fonts), an address lookup such as
  api.ipify.org (the server's public address, for the setup link), Let's Encrypt and the package
  sources during the install, and Telegram if you connect a bot.

## 🚀 Quick start

### On your server — agents get the whole server

Ubuntu 22.04 / 24.04 or Debian 12, x86_64 or aarch64, with systemd. Anything else stops
without changes and points you to the Docker sandbox. See **Before you start** at the top
for the ports and the user.

```bash
curl -fsSL https://raw.githubusercontent.com/yanhs/agentkennel/master/install.sh -o install.sh && bash install.sh
```

It asks one question first, whether other people will work on this server (guests):
press Enter for no; you can add guests later. It shows one line per step (apt and npm
output goes to `~/.cache/agentkennel/install.log`; a failed step shows the end of it). Getting the certificate can take up to 2 minutes; dots
and seconds show it is still working.

1. At the end the installer prints the address and a **one-time setup link**,
   `https://<host>/login?setup=<token>`. Only that link can set the password, so a stranger
   who finds the fresh server first can't. Lost it? Run the install command again.
   If the link uses `:8765` and doesn't open, allow TCP 8765 in your provider's firewall.
2. Open it and set your password.
3. Open the "Getting started" terminal it made (or press **＋ New**; it opens in
   `~/projects`) and sign in to Claude once:
   - pick a colour theme (Enter is fine);
   - pick how to log in: your Claude account (Pro/Max subscription) or an API key;
   - open the link it prints (select it with the mouse to copy) and sign in there;
   - paste the code it shows back into the terminal (Ctrl+V) and press Enter.

   Every terminal reuses the login. Then give the agent a task.

- **HTTPS by default, no domain needed.** Ports 80 and 443 free → a trusted certificate for
  `https://<your-ip-with-dashes>.sslip.io`. Only 443 taken → the same on `:8443`. Otherwise a
  self-signed certificate on `https://<your-ip>:8765` that the browser warns about once.
  `--https your-domain.com` uses your own domain; `--http` turns encryption off.
- **What it installs:** `tmux`, `python3`, `git`, `curl`, `ttyd`, Caddy, Node.js 22 (if there
  is no Node 18+), Claude Code (pinned) and the repo in `~/agentkennel`. In your
  `~/.claude`: hooks in `settings.json` and rules in `CLAUDE.md`, added to what is there
  ([which](#what-is-written-into-your-claudemd); `AGENTKENNEL_GUARDS=0` skips both).
- **How it runs:** systemd services as your user, started at boot:
  `systemctl status 'agentkennel-*'`, `journalctl -u agentkennel-status`.
- **Update or repair:** the panel says **Update available** when a new release is out and
  updates itself in one click (a backup first, rolled back if the new version doesn't answer;
  see [Configuration](docs/configuration.md)); or run the same command again. Running agents
  keep running. **A version older than 2.13.0** can't update from the panel (it says it has "commits that are
  not in the release"): run the install command once more; your terminals, board and password stay.
  **Remove:** `~/agentkennel/install.sh --uninstall` takes the services away and what it wrote into
  `~/.claude`, and keeps your terminals, board and password;
  add `--purge` to delete the folder too (only one the installer cloned itself).
- **Forgot the password?** `~/agentkennel/install.sh --reset-password` prints a new one-time
  link to set a new one; the old password and every signed-in browser stop working.

### Docker sandbox — agents stay inside a container

You need Docker with Compose v2, i.e. `docker compose version` works (no Docker yet:
`curl -fsSL https://get.docker.com | sh`, then `sudo usermod -aG docker $USER` and log in
again; Docker from Ubuntu's own packages needs `sudo apt install docker-compose-v2` too) and
one free TCP port (`8765`, or
`AGENTKENNEL_PORT=9000`) open in your firewall. Docker-published ports bypass `ufw`.

```bash
git clone https://github.com/yanhs/agentkennel.git && cd agentkennel
docker compose up -d --wait && docker compose logs agentkennel | grep setup
```

`--wait` returns once the dashboard answers, and the log line is the whole link:
`https://<your-vps-ip>:8765/login?setup=<token>`.

`docker compose up -d` downloads the ready image of the latest release,
`ghcr.io/yanhs/agentkennel` (amd64 and arm64), so nothing is built on your machine.
`AGENTKENNEL_VERSION=2.7.0 docker compose up -d` pins a version;
`docker compose up -d --build` builds your checkout instead.

1. Open that link and set the password. The
   certificate is one the container made for itself: the browser warns once, the
   connection is encrypted.
2. Open the "Getting started" terminal it made (or press **＋ New**), then sign in to
   Claude once: it asks for a colour theme, then how to log in (subscription or API key).
   The login is kept in a volume.
3. A trusted certificate, no warning: `./https.sh` (a free `<ip>.sslip.io` name, needs
   ports 80 and 443) or `./https.sh your-domain.com`; `./https.sh --off` goes back.
   Plain http behind a proxy of your own: `AGENTKENNEL_SITE=:8765 docker compose up -d`.

**Update:** the panel says **Update available** when a new release is out. In the AgentKennel
folder run `docker compose pull && docker compose up -d`. Terminals, files and the password stay;
the container restarts, so do it when no agent is working. A pinned version stays pinned.

**Forgot the password?** In the AgentKennel folder:
`docker compose exec agentkennel python3 status_server.py --reset-password` prints a new
one-time link (put your address in front); the old password and every signed-in browser
stop working.

Agents work in `/work`, a named volume that survives `docker compose down` and rebuilds; to
use your own project, replace that line in `docker-compose.yml` with `./my-project:/work`.
The price of the sandbox: agents can't manage the host, a site they start inside isn't
reachable from outside, `apt` installs vanish when the container is re-created, and there
is no systemd. No [guests](#-guests-other-people-on-your-server) either: their sandboxes
are containers on the host, so they need the script install.

Upgrading from AgentDeck: run the installer again; it moves the services to the new names and keeps your terminals, board and password.

## 🔐 Security model

AgentKennel puts a shell on the internet behind one password. Who could attack it, what stops
them and what doesn't, on one page: [threat model](docs/threat-model.md). Found a hole? Report it
privately: [SECURITY.md](SECURITY.md). Plainly:

- **The dashboard password is your server's sudo.** Whoever signs in gets every terminal,
  and the agents run Claude Code with `--dangerously-skip-permissions`, as your user, with
  your sudo (in the Docker sandbox: root inside the container). If you can, let only a VPN
  such as Tailscale, or your own addresses in the provider's firewall, reach the dashboard.
  The shortest password accepted is 6 characters, which is little for a shell with your sudo:
  pick a long passphrase. There is no second factor. The login has a lockout after wrong passwords, a one-time link for the first setup, and HTTPS.
- **Wrong passwords lock the address out.** Five in an hour lock that address out for
  15 minutes, then for an hour each time if it goes on. Other addresses can still sign in, and a
  restart forgets the locks (`sudo systemctl restart agentkennel-status`). Change the password with
  **⋯ → Password**; that also signs every other browser out.
- **Set the password right away.** A new install's HTTPS name (`<ip>.sslip.io` or your
  domain) shows up in public certificate logs within minutes, and scanners watch those logs.
  Only the one-time setup link can set the password. It works once, for 24 hours; run the
  installer again for a new one.
- **Docker-published ports bypass `ufw`.** The Docker sandbox publishes 8765 on every
  address, and a `ufw deny` does not close it. Close it in your provider's firewall.
- **A guest sandbox does not protect you from the guest.** Inside it the agent runs as root,
  and the Rules hold only as long as the model follows them. Invite only people you trust;
  see [what the rules do not close](guests/README.md#what-the-rules-do-not-close).
- **Security headers are on.** The bundled Caddy (script install and Docker) sends
  `X-Frame-Options: SAMEORIGIN`, `frame-ancestors 'self'`, `nosniff`,
  `Referrer-Policy: same-origin` and HSTS; the session cookie is HttpOnly and SameSite=Lax,
  and Secure over HTTPS. Behind your own nginx ([manual setup](docs/manual-setup.md)), add
  the headers yourself.

## 🔒 Safety: the rules and the seat belt

An agent with a shell can do in a second what takes a day to undo: push a key to a public
repo, close every terminal with one careless `pkill`, mail a client. AgentKennel tells its
agents the rules, and hooks look at each shell command for the worst of them. Neither is a wall:
the hooks read the command line, not what a script does; they let the command through if they
fail; and the agent can type the override itself.

### What is written into your CLAUDE.md

If there is no `~/.claude/CLAUDE.md`, AgentKennel writes one with the blocks below and nothing
else. What the agents need to work here safely:

- **Put multi-step work on the task board**: how an agent uses the board.
- **Do not stop in the middle of a task**: leave a timer or a background job, or close the task.
- **Where you run: an AgentKennel terminal**: closing the browser or Telegram stops nothing.
- **Safety: what never happens without the person**: no secrets or personal data in a commit, a
  public file or a link; signals only to processes the agent started; ask before deleting what it
  didn't create, force-pushing, dropping data or sending anything to people; no printing of
  secrets; a job that runs later reports how it went.
- **Programs that must keep running: make them services**: where to put a server or a bot.

**Working habits**: how we like agents to work. They are opinions, not safety, and AgentKennel works
without them:

- **what to test**: a failing test first for a bug and for money, sign-in, mail and data; shared
  checks for the look; no tests that only remember a decision.
- **dev first, checks after**: where there is a dev copy, a change goes there at once, the affected
  tests run after it, the full set before live.
- **links**: nothing is glued to a link, so chat apps don't break it.

If you already have a CLAUDE.md, only the last safety block (**Programs that must keep running**) is
added at its end; the rest of the file stays as it is. Every Claude Code session of yours reads this
file; its first lines say the AgentKennel sections are for AgentKennel's terminals.
`--uninstall` takes the blocks out again (one you edited stays, and it says so). To remove a block, delete its text and keep its `<!-- agentkennel-… -->` line, so
an update doesn't bring it back; the first two have no such line and are not added again. The full
text: [`hooks/claude_md.py`](hooks/claude_md.py).

**The guards** are Claude Code hooks that run before every shell command. Each blocks with
a message saying what it found and what to do instead, has a visible one-time override,
and lets the command through if it fails itself.

| Guard | Stops | Override |
|---|---|---|
| `guard_kill.py` | a signal to a process outside the agent's own tree (`pkill`/`killall` patterns, `kill $(pgrep …)`, `tmux kill-server`); it lists who would be hit | `KILL_OK=1` |
| `guard_email.py` | mail to people: `sendmail`, `smtplib`, mail-service APIs (Resend, SendGrid, Mailgun, SES…), also inside `docker exec` | `SEND_APPROVED=1`, after you saw the text, sender and recipient |
| `guard_secrets.py` | a commit or push with a private key, a known token (Telegram, Anthropic, GitHub, AWS, Slack) or this server's public IP | `SECRETS_OK=1` |

Each guard exists because of a real incident: a `pkill -f` pattern with a `|` in it once
matched the tmux server that hosts every terminal and closed them all, and a mail sent from
the wrong address can't be called back.

What they can't see: a script run from a file (`bash x.sh`), or a signal or mail sent from
inside a program. They are a seat belt, not a sandbox — for that, use Docker. Two more hooks
keep agents on the task board: the first file edit of a conversation waits until the task is on the
board, and a turn doesn't end mid-task with nothing scheduled. All of them act only in AgentKennel's
terminals (in Docker: in every session in the container), are on by default and off with
`AGENTKENNEL_GUARDS=0` ([details](docs/manual-setup.md#hooks)).

## 🤖 Telegram

Create a bot with [@BotFather](https://t.me/BotFather), find your numeric user id (for
example with [@userinfobot](https://t.me/userinfobot)), then in the dashboard open
**⋯ → Telegram**, paste both and press **Save & start**. The bot answers only you.

**The bot is full shell access to your server**, and your Telegram account is its only key: turn on
that account's Two-Step Verification (Telegram: Settings → Privacy and Security) before you connect it.

`/use` shows your terminals and the Claude allowance, with buttons to pick a terminal,
start a new one, bring one back from the archive, compact or restart; `/services` lists
your services. Plain text is typed into the terminal; voice
notes are transcribed locally (not in the Docker image). An agent can message you
(`tg_tell.py`), and your reply to that message goes straight back to that agent. Optional, on the same page:
a bot of its own for questions that wait for your answer (with buttons), and one for notifications
(guests' spending, strange requests and attempts to get around their Rules, published sites, updates).
Full setup and every command: [docs/telegram.md](docs/telegram.md).

## 👥 Guests: other people on your server

An optional multi-user mode, off until you set it up. Each guest gets their own
AgentKennel in a Docker sandbox (their own terminals, files and sites) and talks to their
agent through one shared Telegram bot, or in the browser. Each sandbox is on a network of its own,
without access to the server or the other guests except through three gates ([threat model](docs/threat-model.md)). Everything is set per guest in the **Guests** block of the Server page.
[Pictures](#guests-in-pictures)

**Give guest access only to people you trust.** The rules guide a cooperative agent; they
are not a security boundary: inside the sandbox the agent runs as root and could undo the
lock if talked into it. See [what the rules do not close](guests/README.md#what-the-rules-do-not-close).

- **You decide who gets in.** Someone writes `/start` to the guest bot; your own bot asks
  "Let them in?"; on yes the sandbox is made and they get their address and password.
- **Whose Claude.** By default your Anthropic API key, with a dollar limit a week ($20
  unless you change it); the key is checked with Anthropic, kept on your server and never
  put in a sandbox. Or the guest's own API key or Claude login (`claude setup-token`), sent
  with `/claude` in the guest bot or from their web panel: no limit, they pay. If your key
  is missing or out of credit, the guest is told Claude isn't available and you are told;
  it never falls back to your subscription. Running a guest on your Claude subscription is
  possible only behind an explicit "I understand", because Anthropic's terms don't allow
  sharing one subscription between people.
  [Details](guests/README.md#whose-claude)
- **Web on or off.** The **Web** switch: on, their terminals open in the browser at
  `https://sb-<name>.<your-domain>`; off, Telegram only, and the bot and the agent keep
  working. **Open** next to a guest opens their dashboard, signed in as you.
- **Rules: one job for their agent.** **Rules** sets the work in your words, the folders it
  may change, and what it may do: edit the work's files, rebuild and restart, install
  packages, publish new sites, set up other services. Your server adds the rules to every
  Claude request of that guest, outside the sandbox. The agent
  politely declines anything else; a new site is refused outright when publishing isn't
  allowed. The button is amber with a dot while a guest has rules.
- **Rules hold in their web terminal too.** With Web on, a guest with rules gets
  Claude-only terminals: no command line, no `!` commands, no tmux keys (Ctrl+B). A guest
  made before v2.7.0 needs `python3 guests/guestctl.py recreate <name>` once for this.
- **Files they send.** What a guest sends in Telegram lands in
  `/work/tg-uploads`. The agent may always use it in the work (pictures, fonts, documents;
  code only after reading it) and is told not to run or install anything straight from there. That is
  a rule for the agent, not a check of the file.
- **You hear about it.** With "Tell me in Telegram when they ask for something strange or
  illegal" on (the default), you get a message at once for a strange or illegal request and
  for every attempt to get around the rules (a `!` command, the command line, talking the
  agent out of its rules; at most 5 an hour per guest), and one summary a day of the
  ordinary off-topic requests the agents declined.
- **Their files and sites.** A guest's agent hands out files as links and can publish up to
  3 sites at `https://<site>-<name>.<your-domain>`; you are told about each.

**Set up with the script install, not the Docker image:** add `--guests` (it also installs
Docker), then **Server → Guests → Set up guests** (a Telegram bot for guests, a domain); it
ends with one command, `~/agentkennel/guests/install.sh` (run it as yourself, not with sudo:
it asks for your password itself).

```bash
curl -fsSL https://raw.githubusercontent.com/yanhs/agentkennel/master/install.sh -o install.sh && bash install.sh --guests
```

Before the first guest:
- **your own Telegram bot** is connected (**⋯ → Telegram**): "Let them in?" comes there (or to your questions bot);
- **your Anthropic API key** is added (Server → Guests → Settings), since new guests run on it;
- **DNS:** a wildcard `*.<domain>` A record pointing at the server, or a Cloudflare token in
  `~/.cf_token`;
- **sudo without a password** for your user (a cloud server's default user has it);
- **port 443 for the web addresses.** The guests' addresses, **Open**, their sites and file
  links go through the script install's Caddy when it serves 443 (the default HTTPS
  install), or through nginx with certbot if that already holds 80/443. On an install with
  `--http` or a self-signed certificate on :8765, run `~/agentkennel/install.sh --https`
  (ports 80 and 443 free) first, or turn **Web** off for new guests (Settings → "For new
  guests"). `python3 ~/agentkennel/guests/guestctl.py doctor` checks it all.

Every setting and command: [guests/README.md](guests/README.md).

## 📸 Screenshots

All made from demo data.

### The dashboard

![The dashboard: named terminals on the left with their state, the 5-hour and weekly Claude usage next to cmd, a live Claude Code session on the right](docs/screenshots/dashboard.png)

The task board, with **For you**, is shown at the top.

| The Server tab | Archived terminals |
|---|---|
| ![The Server tab: CPU and memory over 15 minutes split into agents, sites and apps, jobs and the system; your services with Log, Restart and Stop buttons](docs/screenshots/server.png) | ![Show archived: archived terminals listed under the others; click one to restore and open it](docs/screenshots/archive.png) |

<p align="center">
  <img src="docs/screenshots/light-theme.png" width="560" alt="The dashboard in the light theme; the terminal stays dark">
</p>

### Guests in pictures

**The Guests block on the Server page**, with alex's Rules open (the button is amber while
rules are on).

![The Guests block on the Server page: three guests with whose Claude each runs on and a Web switch; alex has web on and the Rules form open, keeping the agent to the bakery's website](docs/screenshots/guests-rules.png)

**Alex's own web terminal with rules on:** no `cmd` button, a `!` command is refused, a
request outside the work is declined.

![Alex's own dashboard with rules on: no cmd button; a ! command typed into Claude is refused, and the agent declines a request outside its work](docs/screenshots/guest-terminal-locked.png)

**The rules at work:** the agent declines, and your own bot tells you about that request
and about the `!` command above.

<p align="center">
  <img src="docs/screenshots/telegram-rules.png" width="720" alt="Telegram: alex asks their agent for a stranger's home address and the agent declines; your own bot reports that request and the refused ! command from the web terminal">
</p>

**Letting someone in:** a stranger writes `/start`, your own bot asks, and on yes they get
their address and password.

<p align="center">
  <img src="docs/screenshots/telegram-invite.png" width="560" alt="Telegram: Maria writes /start to the guest bot; your own bot asks Let them in?; on yes she gets her address and password">
</p>

### Telegram and the phone

| The Telegram bridge | /services in Telegram |
|---|---|
| <img src="docs/screenshots/telegram.png" width="300" alt="The Telegram bridge: /list of terminals, /archive restoring one, the agent's reply, a voice note typed in, and Claude's question as buttons"> | <img src="docs/screenshots/telegram-services.png" width="300" alt="The /services command in Telegram: each service's state with restart, stop and start buttons"> |

| The dashboard on a phone | The Server tab on a phone |
|---|---|
| <img src="docs/screenshots/mobile.png" width="300" alt="The dashboard on a phone: the terminal list on top, an open terminal below it, and a key bar with Tab, the arrows and Enter"> | <img src="docs/screenshots/server-mobile.png" width="300" alt="The Server tab on a phone: the CPU and memory chart and the groups below it"> |

## 📚 More

- [Architecture](docs/architecture.md) — how the pieces fit, and the project layout
- [Configuration](docs/configuration.md) — every setting and where it lives
- [Telegram](docs/telegram.md) — bot setup, commands, the `.env` route
- [Guests](guests/README.md) — other people in sandboxes: setup, limits, the Web switch, rules, commands
- [Advanced: manual setup behind your own nginx](docs/manual-setup.md) — run the pieces yourself
- [Upgrading from numbered slots](docs/upgrading-from-slots.md) — for v1.3.0 and earlier
- [AGENTS.md](AGENTS.md) — an example set of operating rules for agents
- [CHANGELOG](CHANGELOG.md)

## 🧪 Tests

```bash
python3 -m pip install --user -r requirements-dev.txt   # once: pytest, xdist, playwright
bin/test                    # both suites on 4 parallel workers
bin/test --random-order     # the same, shuffled
python3 -m pytest -q        # or serially, one process (no extra tools needed but pytest)
```

Tests that need `tmux` use a private tmux server and never touch your running terminals.
In a parallel run (`bin/test`, or any `pytest -n N`) each worker also runs in a sandbox of
its own, `bin/pytest-worker`: its own process, mount and network namespaces, so it sees
only the processes it started, no live tmux and no live port. That needs unprivileged
user namespaces (`unshare --user`); where they are off, `-n` stops with a message and the
serial run still works.
The installer has its own end-to-end test, `tests/install/run.sh ubuntu-24.04` (also
`ubuntu-22.04`, `debian-12`, `fedora-40` for the refusal): it boots a fresh systemd
container, installs the piped way (`bash < install.sh`), logs in, opens a terminal, reboots, re-runs and
uninstalls. On every push GitHub runs it for Debian 12 and Fedora 40, and `./install.sh --yes` on
Ubuntu 22.04 and 24.04 machines.

## 🤝 Contributing

Issues and PRs are welcome. Plain Python and Bash, no build step: clone, run `pytest`, go.
One person maintains AgentKennel. Before your first PR, read [CONTRIBUTING.md](CONTRIBUTING.md): it says how contributions are licensed.

## 📄 License

[AGPL-3.0](LICENSE) © yanhs

Use it, change it, run it on your own servers, for yourself or your company: free. If you run a
changed copy as a service for other people, the AGPL asks you to offer them its source.
Versions up to v2.2.4 were released under the MIT license and remain under it.
