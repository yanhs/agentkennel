# AgentKennel guests

An optional module: other people work on your server, each in a sandbox of their own, with
a limit, through one shared Telegram bot. Off until you set it up.

- **A sandbox per person.** Each guest gets their own AgentKennel in a Docker container
  (image `agentkennel-guest:<version>`): own terminals, files and services, a dashboard at
  `https://sb-<name>.<domain>` with its own password. Guests can't see each other or your
  server: the `sbx` network lets a sandbox reach the internet and the three gates below,
  nothing else on the host or in private ranges.
- **Whose Claude.** A sandbox has only a personal pass to the Claude turnstile, and the
  turnstile decides what the guest's Claude runs on (see [Whose Claude](#whose-claude)
  below): by default your Anthropic API key, with a dollar limit a week; or the guest's own
  key or login; or your Claude subscription, as an option you choose on purpose.
- **Limits.** On your API key: a dollar limit a week (default $20). On your subscription
  (the option): a 5-hour and a weekly token limit — the 5-hour window opens with the first
  request and lasts 5 hours, the week resets with the Claude week (the turnstile reads it
  from Anthropic's replies; Monday midnight, Los Angeles time, until it has seen one);
  default 140M weighted tokens a week, a seventh of it — 20M — per 5 hours. On the guest's
  own key: no limit. The turnstile tells you if a guest on the subscription uses more than
  1% of the week in an hour.
- **One bot for everyone.** The Telegram turnstile holds the real bot token and gives each
  sandbox a Bot API of its own: a guest's agent writes only to that guest's chat.
- **You decide in your own bot.** Someone new writes `/start` to the guest bot; it only
  records the request (it is open to everyone, so it can't create anything). Your own
  AgentKennel bot — the one on the dashboard's Telegram page — asks you "… Let them in?"
  with buttons; on "yes" the sandbox is made and the person gets the address and password
  through the guest bot. Spend warnings come to your bot too. Questions and
  notifications can each have a bot of their own (the Telegram page, [docs/telegram.md](../docs/telegram.md)).
- **Files and sites.** A guest's agent hands out files as links (`https://sbx.<domain>/f/…`)
  and can publish a site from the sandbox as `https://<site>-<guest>.<domain>` (at most 3;
  you are told about each).

- **You can look in.** **Open** next to a guest on the dashboard's Server page opens their
  dashboard signed in as you, without their password, which stays as it is. The panel
  signs a login with the sandbox's own key and hands it over through a one-time link
  (one minute, one use, only on that guest's address): the guest's address sends the one
  path `/_owner-entry` to your panel, everything else goes to the sandbox. Pages made
  before this get that path the first time you press Open.
- **Web on or off.** The **Web** switch next to a guest (or `guestctl web-off <name>` /
  `guestctl web <name>`). Off takes their terminals in the browser down and keeps them down:
  the bot and the agent go on working, the sandbox and its sites keep running. The bot's
  menu loses /web and /newpassword, and /start greets without an address or password.
- **The agent's rules.** **Rules** next to a guest keeps their agent to one
  job: the work in your words, the folders it may change, and what it may do (edit the
  work's files, rebuild and restart, install packages, publish new sites, set up other
  services). The turnstile adds the rules to every Claude request of that guest, so nothing
  inside the sandbox can leave them out; the agent declines anything else politely. A new
  site is refused by the site gate itself when publishing isn't allowed. With "Tell me in
  Telegram when they ask for something strange or illegal" on (the default), you are also
  told at once of attempts to get around the rules (at most 5 an hour per guest), and get
  one digest a day, from 09:00, of the off-topic requests the agents declined (a line per
  guest; nothing when there were none).
  What the guest sends in Telegram lands in `/work/tg-uploads`, always open to the agent:
  pictures, fonts and documents go into the work; code only after the agent has read it,
  as part of the work's own files and build. Nothing is run or installed straight from there.
  The folders rule is the agent's, not the file system's: a read-only /work would break a
  site's own publish script. With web on, the rules make the guest's terminals Claude-only:
  no `!` commands, no plain command line, no tmux keys (guests/rules_gate.py, put into the
  sandbox by `guestctl rules`).

### What the rules do not close

The rules keep a cooperative agent on its job; they are not a security boundary. Give guest
access only to people you trust not to attack your server. Open today:

1. **The agent runs as root** in its sandbox, so it could remove the lock if asked to. Every
   request reaches it with your rules ("decline anything outside this work"); a determined
   jailbreak of the model is not stopped by this.
2. **Hooks the agent writes.** The gate runs hook commands from the sandbox's settings files;
   an agent that writes such a file can add its own (see 1).
3. **Guests made on an older image** (before v2.7.0) have no tmux lock and no
   `/etc/claude-code` folder; with web on, the **cmd** button and `/sess/?arg=shell` still open
   a command line there. `guestctl recreate <name>` keeps the image the guest was made with:
   pass `--image <new guest image>`.
4. **Not tried under the lock:** the Monitor tool, MCP servers the agent adds itself, every
   slash command one by one.
5. **The dashboard beyond terminals** (uploads, services, routes) was reviewed, not attacked.

![The Guests block on the Server page: a Web switch per guest; alex has web on and the Rules form open, keeping the agent to the bakery's website](../docs/screenshots/guests-rules.png)

![Alex's own dashboard with rules on: no cmd button; a ! command typed into Claude is refused, and the agent declines a request outside its work](../docs/screenshots/guest-terminal-locked.png)

**Upgrading to v2.7.0 with rules on.** After `guests/install.sh` (it builds the new guest
image), run `python3 guests/guestctl.py recreate <name>` for each guest with rules on, onto
the new image, so the command line and Ctrl+B are locked too. On an older image the **cmd**
button and `/sess/?arg=shell` still open a shell, and Ctrl+B comes back once all their
terminals are closed (`!` commands are refused either way).

## Whose Claude

Each guest has a mode, set by you (and, for their own key, by them):

- **Your API key** (the default for new guests). The key lives on your server and nothing
  more: the turnstile adds it to the guest's Claude requests; it never enters a sandbox.
  The guest has a limit in dollars a week (default **$20**); you can ask to be told in
  Telegram at 80% (the default).
- **Their own key or login.** The guest sends an API key or a `claude setup-token` token.
  No limit is counted: they pay for it themselves.
- **Your subscription** (an option, marked with a warning). It needs an explicit "I
  understand" because Anthropic's terms don't allow sharing one Claude subscription between
  several people. Its limits are the 5-hour and weekly token limits above.

**Setting it up, on the Server page → Guests → Settings → "For new guests":** Claude for
new guests, your API key, the limit for a guest on your key, "Tell me in Telegram at 80%",
and the defaults for web access and the agent's rules. Your API key is checked with
Anthropic before it is saved, kept on the host in a file only you can read (mode 0600),
shown only as its last 4 characters and never put in a sandbox. Next to each guest the
**Claude** button sets their mode and limit, or lets you paste a key for them. The row
reads `your key · $6.10 of $20`, `own key` or `your subscription ⚠ · wk 1%`.

**For the guest.** `/claude` in the guest bot shows what they run on. Sending an API key
or a `claude setup-token` token there switches them to their own key: the message is taken
by the relay, never reaches the sandbox, and is deleted from the chat (anything containing
`sk-ant-` is withheld from the sandbox). The **Claude** chip in their web panel (it opens "Your Claude") does the
same, checks the key with Anthropic, and takes effect at once. "Back to the owner's
key/subscription" returns them. You get a Telegram message when a guest switches.

**What is guaranteed.** There is no silent fallback to your subscription: if your key is
missing, revoked or out of credit, the guest sees "Claude isn't available right now, the
owner has been told", and you get one message an hour at most. The turnstile forwards only
`/v1/messages` and `/v1/messages/count_tokens` (no batches). The dollar cost is worked out
from the table `guests/prices.json`; edit it when Anthropic changes prices. A model not in
the table is priced at the table's highest price.

**Known limits.** Several requests running at once can overshoot a dollar limit by up to
the cost of that many requests. The once-an-hour messages to you are remembered in memory,
so a restart can repeat one.

**Upgrading.** Existing guests keep running exactly as before (on the subscription, with
their token limits) until you change them. New guests default to your API key, on an
upgraded install too: add the key first (until then Claude is not available to them), or
pick another default under "For new guests".

## Set up

You need AgentKennel installed from a checkout (this folder lives inside it), Docker that
your user may use, systemd, sudo without a password for your user (the services make each
guest's disk, and behind nginx its web address, in the background), and a web server on
ports 80/443 for the web addresses (the guest's dashboard address, **Open**, the guests'
own sites and the shared files address all go through it). Either one works:

- **The script install's Caddy** (`agentkennel-caddy`), when it serves 443 — the default
  HTTPS install. Each address is a small file in `<AgentKennel>/.sessions/caddy-sites/`
  that the Caddyfile imports; Caddy gets every name's certificate itself and is reloaded
  through its admin API, so nothing needs sudo. Shared files are handed to Caddy by a small
  server inside the site gate (127.0.0.1:8795) that never follows a symbolic link a guest
  puts in their folder. An install with `--http` or a self-signed certificate on :8765 has
  no public 443: run `~/agentkennel/install.sh --https` (ports 80 and 443 free) first (or
  set Web off for new guests: Telegram only). An install from before this needs
  `~/agentkennel/install.sh` once more, so its Caddy imports that folder.
- **nginx with certbot**, when nginx holds 80/443: a vhost per address in
  `guests/nginx/sites` (linked into `/etc/nginx/sites-enabled`) and a certificate per name.

The server decides (Caddy when AgentKennel's Caddy is on 443, else nginx); `GUESTS_WEB=nginx`
or `GUESTS_WEB=caddy` in `guests/.env` overrides it. `guests/install.sh --check` and
`guestctl.py doctor` say which one is used and why.

Moving a server's guests from nginx to Caddy (or back) is not automatic: addresses made for
one aren't served by the other. `guestctl.py doctor` lists any it finds; open each again
(`guestctl.py web <name>`, `guestctl.py files-web`; guests publish their sites again) and
then remove the old files.

A guest's site can't be named `sb`, `sbx`, `sb-…` or `sbx-…` (those addresses are the
dashboards and the shared files), and the site gate takes no address the web server already
serves. A guest can change their sites once a minute, and all guests together 20 times an
hour: each change reloads the web server.

1. **Settings.** `cp guests/.env.example guests/.env` (the installer does it on the first
   run) and fill in:
   - `GUESTS_DOMAIN` — guests' addresses live under it;
   - `GUEST_BOT_TOKEN` — a new bot from @BotFather, used only for guests;
   - `OWNER_TG_ID` — your Telegram id: the owner of your own AgentKennel bot (the dashboard's
     Guests wizard fills it in from there); requests to join go to that bot;
   - `GUESTS_LANG` — `en` (default): the bot, invitations, alerts and the rules written for
     the guests' agents. Another language is a file you add, `guests/locale/<code>.json`
     (`python3 guests/scripts/export_locale.py en -o guests/locale/<code>.json` gives the
     English template to translate); without its file the texts stay English and
     `guestctl.py doctor` says why;
   - DNS: a Cloudflare API token in `~/.cf_token` (names are created per guest), or a
     wildcard A record `*.<domain>` pointing at this server;
   - optional: `SERVER_IP`, `CF_TOKEN_FILE`, `CF_ZONE`, `GUESTS_NOTIFY_CMD`, `GUEST_IMAGE`,
     `GUESTS_WEB` (nginx or caddy), `GUESTS_LOCALE_DIR` (where the language files are;
     default `guests/locale/`, not in git).

   The Claude turnstile uses your login from `~/.claude/oauth.env`
   (`CLAUDE_CODE_OAUTH_TOKEN=…`, from `claude setup-token`) only for guests on your
   subscription. For guests on your API key, add the key afterwards (Settings, or
   `guestctl owner-key`).
2. **Install.** `guests/install.sh`, as yourself, not with sudo (`--check` only checks,
   `--yes` asks nothing; it calls sudo itself). It sets up
   the sandbox network and firewall, builds the guest image from this checkout and starts
   the services `agentkennel-guest-turnstile`, `agentkennel-guest-tgrelay` and
   `agentkennel-guest-sitegate`. Running it again upgrades.
3. **Check.** `python3 guests/guestctl.py doctor` — Docker, bot, owner, domain, services,
   and which web server carries the addresses.
4. **Shared files address (once).** `python3 guests/guestctl.py files-web`.

## Commands

```
python3 guests/guestctl.py add <name> --tg <telegram id> [--limit N]   new sandbox
python3 guests/guestctl.py web <name>              https://sb-<name>.<domain> (DNS, certificate)
python3 guests/guestctl.py address <name> <address>   sb-<address>.<domain> instead; the old one redirects
python3 guests/guestctl.py files-web               https://sbx.<domain>, the shared files address (once)
python3 guests/guestctl.py web-off <name>          Telegram only: the browser terminals go down
python3 guests/guestctl.py rules <name> '<json>'   the agent's rules (web on: Claude-only terminals)
python3 guests/guestctl.py folders <name>          folders in the sandbox's /work (for the rules)
python3 guests/guestctl.py session <name>          your login to their dashboard (the panel's Open)
python3 guests/guestctl.py claude <name> '<json>'  whose Claude: mode, usd_week, notify_at (own key on stdin)
python3 guests/guestctl.py defaults [--set '<json>']   what new guests get (claude_mode, usd_week, notify_at, web, rules)
python3 guests/guestctl.py owner-key [--remove]    your API key on stdin; checked with Anthropic, shows only the last 4
python3 guests/guestctl.py list [--json]           guests, state, use and limits (--json: whose Claude, dollars)
python3 guests/guestctl.py limit <name> <tokens>   the weekly token limit (subscription mode; 5 hours: a seventh)
python3 guests/guestctl.py stop|start <name>       pause / resume (the pass stops working too)
python3 guests/guestctl.py recreate <name>         new container, same data and installed programs (a snapshot first)
python3 guests/guestctl.py recreate <name> --fresh   the clean image: what the guest installed is gone
python3 guests/guestctl.py docker-move <name>      the whole sandbox into the second Docker (--back, --finish)
python3 guests/guestctl.py recreate <name> --powers docker|short   root's powers inside: all of Docker's, or the short list (new guests)
python3 guests/guestctl.py disk-move <name> [--gb N]   onto a disk of its own (no open terminals; old volumes kept)
python3 guests/guestctl.py move-domain --from <old>   every address on <old> moves to GUESTS_DOMAIN; old ones redirect
python3 guests/guestctl.py image-tag               the guest image new sandboxes get
python3 guests/guestctl.py remove <name>           container, pass and address go; volumes stay (add <name> --reuse-files gives them to another person)
python3 guests/guestctl.py check <name>            the network walls, seen from inside
python3 guests/guestctl.py doctor [--json]         is everything set up?
python3 guests/turnstile/turnstile.py unlimited <name> --hours N   lift the limit for a while
python3 guests/sitegate/sitegate.py list | remove <host>           guests' published sites
```

`add … --limit N` is tokens a week, used only in subscription mode; guests on your API key
are limited in dollars (`claude <name> '{"usd_week": N}'`, or `defaults`).

`list --json` and `doctor --json` print one JSON object for scripts and the dashboard.

## Tests

`python3 -m pytest -q guests` — nothing real is touched (Docker, systemd, DNS and Telegram
are fakes). End-to-end on a throwaway guest (real container, real DNS):
`guests/scripts/e2e_services.sh` and `python3 guests/scripts/e2e_invite.py`.
