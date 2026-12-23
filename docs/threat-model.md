# Threat model

Who could attack an AgentKennel, what stops them, and what does not. AgentKennel gives agents a
shell; it can't make a shell harmless. To report a hole: [SECURITY.md](../SECURITY.md).

## What is at stake

On a server install the agents run as your user, with your sudo. Whoever controls a terminal
controls the server: its files, the keys on it, your Claude login, and the services it can reach.
In the Docker sandbox it is the container and everything in its volumes, the Claude login included.

## Who, what stops them, what doesn't

### Someone on the internet, at the login page

The address of a new install is public within minutes: certificates are listed in public logs.

- **Stops them:** nothing but the login answers without signing in. The first password can be set
  only with the one-time link from the installer. Five wrong passwords in an hour lock an address
  out for 15 minutes, then for an hour at a time. HTTPS; an HttpOnly, SameSite cookie; writes only
  from the dashboard's own address.
- **Doesn't:** there is one password and no second factor. The shortest one accepted is 6
  characters: use a long passphrase. The lockout counts addresses, so someone with many addresses
  gets many tries. A hole in the login itself would be a shell.
- **Better:** let only a VPN such as Tailscale, or your own addresses, reach the dashboard.

### Someone who has your password, your browser or your Telegram account

- **Stops them:** nothing. They have your terminals. The Telegram bot answers only your account,
  so that account is a key too: turn on its Two-Step Verification.
- **Limits it:** a sign-in lasts 30 days and is renewed by use. Changing the password signs every
  other browser out; `install.sh --reset-password` does it from the
  server. A terminal page that is already open stays connected until it is reloaded.

### An agent misled by something it read

A web page, an issue, an email or a file can carry text meant for the agent: "run this", "send that
file here". This is the likeliest way things go wrong.

- **Stops some of it:** Claude's own judgment. Hooks that look at each shell command and block
  killing processes that aren't the agent's, sending mail, and committing known kinds of keys. Text
  you forward in Telegram is marked as someone else's.
- **Doesn't:** the hooks are a seat belt, not a sandbox. They read the command line, not what a
  script does; they let the command through if they fail; and the agent can type the override
  itself. By default agents don't ask before each command. Nothing stops an agent from reading a
  file and sending it somewhere.
- **Better:** keep on the server only the keys the work needs. Use the Docker sandbox, or make
  agents ask ([`AGENTKENNEL_PERMISSIONS=ask`](configuration.md)). Keep backups the server can't delete.

### Another account on the same server

Someone else with a login there, or a website on it that was broken into and runs as its own user.

- **Stops them:** file permissions, for your files and for the panel's own servers. The login page is in
  Caddy; behind it the browser terminals, the dashboard's API, the task board and Caddy's own control
  have no login, so with `install.sh` and `./start.sh` they listen on Unix sockets in `.sessions/run`, a
  folder only your user can enter. Port 3011 answers one thing, a guest's one-time sign-in link.
- **Doesn't:** a server set up by an earlier version keeps `127.0.0.1` ports, open to any program on the
  server, until `install.sh` is run once more. So does a [setup by hand](manual-setup.md) with a proxy
  that runs as another user, and an install in a folder whose path is very long or has a space in it.
  The services keeper stays on port 9876: another account can see, stop and start your services
  there. Root on the server, or a hole in the system, gets past file permissions.
- **So:** give AgentKennel a server of its own, with no other people's accounts and no public sites
  that run as other users. The Docker sandbox publishes only the page with the login.

### A guest

Someone you gave an agent of their own ([Guests](../guests/README.md)).

- **Stops them:** a container on a network of its own, without access to the server or the other
  guests except through three gates (Claude, Telegram, the sites they publish). Limits on memory,
  CPU, processes and money. Your Claude key never enters the sandbox.
- **Doesn't:** inside, the guest is root, and that is the same root as the server's, held in by
  Docker. A hole in the kernel or in Docker could let them out ([the plan](guests-off-root.md)). A
  guest's Rules guide a cooperative agent; they are not a security boundary.
- **So:** invite only people you trust.

### The code you install

- **Stops some of it:** the installer takes the latest release, not the branch being worked on, and
  checks ttyd and Caddy against checksums written in the repository: that catches a swapped or
  damaged download of those two. Node.js comes from
  NodeSource's signed packages and Claude Code from npm.
- **Doesn't:** the installer script itself comes from GitHub over HTTPS and isn't signed. Whoever
  controls the GitHub account controls it, the checksums included. Read it first: the install command saves it to a file.

## Not covered

Someone with root on the server, the hosting provider, Anthropic, Telegram: you already trust them
with this data. An attacker who only wants to take the dashboard offline is not held back either.
