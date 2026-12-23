#!/usr/bin/env bash
# AgentKennel — one-command install on your own server. The agents get the whole machine:
# they run as you, with your sudo, so they can install packages, databases, nginx,
# HTTPS, Docker… exactly like you at the keyboard. Use a dedicated VPS, not your laptop.
#
#   curl -fsSL https://raw.githubusercontent.com/yanhs/agentkennel/master/install.sh -o install.sh && bash install.sh
#   ./install.sh                 (from a clone: installs that clone as it is)
# (`curl … | bash` works too, but ends with exit 0 when curl is missing or the download fails)
#
# HTTPS is the default — the dashboard password never travels in clear text:
#   ports 80 + 443 free → https://<your-ip-with-dashes>.sslip.io (a free name that resolves
#                         to your IP; or your domain) with a Let's Encrypt certificate;
#                         http on 80 redirects there
#   443 taken, 80 free  → the same certificate, served on https://<name>:8443
#   80 taken, no public IP, or no certificate within ~2 minutes (a cloud firewall blocking
#   80/443, …)          → HTTPS on :8765 with a self-signed certificate (the browser warns
#                         once; the connection is still encrypted)
# Plain http on :8765 only with --http. The final message says which case and why.
#
#   --yes            never ask anything (sudo must then work without a password)
#   --https [domain] insist on a trusted certificate (refuses if port 80 is busy); a domain
#                    instead of <your-ip>.sslip.io (or AGENTKENNEL_SITE=your-domain.com)
#   --http           plain http on :8765 — no encryption, the password travels in clear
#   --check          only the preflight checks, change nothing
#   --telegram       also print how to connect a Telegram bot (set up in the dashboard)
#   --guests         other people will work here too (each in their own sandbox): also
#                    installs Docker; --no-guests: they won't. Without either, a person at
#                    the terminal is asked once (default: no); a script never is
#   --uninstall      stop and remove the services (terminals, board, password stay)
#   --purge          with --uninstall: also delete ~/agentkennel and its data
#
# Supported: Ubuntu 22.04 / 24.04, Debian 12 — x86_64 or aarch64, with systemd. Anything
# else stops before changing anything and points to the Docker sandbox (docker compose up
# -d), which runs anywhere Docker does. Run as root, it offers to create a user with sudo
# (only on a yes typed at the terminal) and says how to go on as that user.
#
# apt and npm write to a log (~/.cache/agentkennel/install.log); the screen gets one line
# per step, and the end of the log when a step fails.
#
# What it installs: apt packages (tmux, python3, git, curl, …), ttyd + Caddy (release
# binaries in /usr/local/bin), Node.js 22 (NodeSource, only if no Node 18+ is present),
# Claude Code (npm -g, the version pinned in the Dockerfile; CLAUDE_CODE_VERSION=… to
# override), the repo in ~/agentkennel, guard hooks in ~/.claude (AGENTKENNEL_GUARDS=0 skips),
# and systemd services that start at boot:
#   agentkennel-status    backend + login gate (status_server.py)
#   agentkennel-tasks     task board (/tasks/)
#   agentkennel-sessions  the one ttyd behind /sess/ (every terminal)
#   agentkennel-caddy     proxy + login + HTTPS, on 80/443 (or :8443 / :8765, see above)
#   agentkennel-reaper    .timer: idle_reaper.py once a minute
#   agentkennel-services  the services keeper (<work folder>/.services)
# Why system units with User=<you> and not `systemctl --user` + linger: they need no user
# D-Bus session or XDG_RUNTIME_DIR (a fresh SSH-less boot has neither), Caddy can get the
# capability to bind 80/443 without root, and `systemctl status agentkennel-*` just works.
#
# Upgrading from AgentDeck (before v2.1.0, the same program under its earlier name): the
# install folder recorded in ~/.config/agentdeck/install.env (or an existing ~/agentdeck
# clone) is kept; the agentdeck-* units are stopped, disabled and removed and the
# agentkennel-* ones started in their place. The agents' tmux server lives in
# <dir>/.sessions/tmux and the units that start it have KillMode=process, so the
# terminals keep running through the move. Settings named AGENTDECK_* are still read.
#
# Running it again upgrades / repairs; nothing is duplicated. It stops at the first error
# and says what to do; after fixing that, run it again and it continues. A re-run keeps the
# mode the last install ended up with (trusted / self-signed / --http), unless --https or
# --http changes it.
#
# Test-only env: AGENTKENNEL_TLS_INTERNAL=1 (Caddy's own CA instead of Let's Encrypt, the
# readiness probe then skips verification), AGENTKENNEL_ACME_CA=<directory url>,
# AGENTKENNEL_CERT_WAIT=<s> (default 120), AGENTKENNEL_CERT_POLL=<s> (default 3),
# AGENTKENNEL_HTTP_PORT / AGENTKENNEL_HTTPS_PORT (the ports checked, default 80 / 443),
# AGENTKENNEL_ALT_PORT (HTTPS when 443 is taken, default 8443), AGENTKENNEL_SYSTEMD_RUN
# (exists when systemd runs, default /run/systemd/system), AGENTKENNEL_TTY (a file read
# instead of /dev/tty for the questions), AGENTKENNEL_INSTALL_LOG (apt / npm output).
# Every AGENTKENNEL_<X> is also read as AGENTDECK_<X>, its name before v2.1.0 (the new
# name wins): ${AGENTKENNEL_X:-${AGENTDECK_X:-default}}.
set -Eeuo pipefail

REPO_URL="${AGENTKENNEL_REPO_URL:-${AGENTDECK_REPO_URL:-https://github.com/yanhs/agentkennel.git}}"
# the code installed is the latest release (the newest vX.Y.Z tag); --master or
# AGENTKENNEL_BRANCH=<branch> takes that branch as it is now instead
BRANCH="${AGENTKENNEL_BRANCH:-${AGENTDECK_BRANCH:-}}"
FROM_RELEASE=1; [ -z "$BRANCH" ] || FROM_RELEASE=0
BRANCH="${BRANCH:-master}"
# sha256 of what is downloaded, compared with the authors' own lists when a version is pinned
# (ttyd's are next to its version in the Dockerfile). Another version needs its checksum:
# CADDY_VERSION=… CADDY_SHA256=…, TTYD_VERSION=… TTYD_SHA256=…
CADDY_PINNED=2.11.4
CADDY_SHA256_AMD64=527fbf917c39189a1e3b31d34fa955601680b2d5c8055d2a87b8b9588dec7bb9
CADDY_SHA256_ARM64=52d42ae12b3462097e9868da6dfed3c9648ae12edd3b3638102312af84cb6904
CADDY_VERSION="${CADDY_VERSION:-$CADDY_PINNED}"
NODE_MAJOR=22
NODE_MIN=18                       # Claude Code runs on Node 18+; an existing one is kept
SYSTEMD_DIR="${AGENTKENNEL_SYSTEMD_DIR:-${AGENTDECK_SYSTEMD_DIR:-/etc/systemd/system}}"
PORT="${AGENTKENNEL_PORT:-${AGENTDECK_PORT:-8765}}"
HTTP_PORT="${AGENTKENNEL_HTTP_PORT:-${AGENTDECK_HTTP_PORT:-80}}"
HTTPS_PORT="${AGENTKENNEL_HTTPS_PORT:-${AGENTDECK_HTTPS_PORT:-443}}"
ALT_PORT="${AGENTKENNEL_ALT_PORT:-${AGENTDECK_ALT_PORT:-8443}}"
SUDO="${SUDO-sudo}"
UNITS="agentkennel-status.service agentkennel-tasks.service agentkennel-sessions.service agentkennel-caddy.service agentkennel-reaper.service agentkennel-reaper.timer agentkennel-services.service"
# compat: the same units under their names before v2.1.0 — moved by move_old_units,
# removed by --uninstall too
OLD_UNITS="${UNITS//agentkennel-/agentdeck-}"
# the units that run (the reaper .service is started by its timer)
RUN_UNITS="agentkennel-status.service agentkennel-tasks.service agentkennel-sessions.service agentkennel-caddy.service agentkennel-reaper.timer agentkennel-services.service"
INSTALL_URL="https://raw.githubusercontent.com/yanhs/agentkennel/master/install.sh"
SYSTEMD_RUN="${AGENTKENNEL_SYSTEMD_RUN:-/run/systemd/system}"
LOG="${AGENTKENNEL_INSTALL_LOG:-${XDG_CACHE_HOME:-$HOME/.cache}/agentkennel/install.log}"
SANDBOX_HINT="git clone https://github.com/yanhs/agentkennel.git && cd agentkennel && docker compose up -d --wait && docker compose logs agentkennel | grep setup"
CERT_WAIT="${AGENTKENNEL_CERT_WAIT:-${AGENTDECK_CERT_WAIT:-120}}"
CERT_POLL="${AGENTKENNEL_CERT_POLL:-${AGENTDECK_CERT_POLL:-3}}"
CHANGED_UNITS=()
STEP="start"
# SITE, what Caddy serves (recorded in install.env):
#   <name>          trusted certificate on 443        <name>:<port>  … on another port
#   https://:<port> self-signed on the dashboard port  :<port>        plain http (--http)
# WHY says how it came to be: "" (trusted) | port80 | noip | cert | requested | kept
WHY=""
BUSY_BY=""        # the program on the port that forced the choice ("" = not visible)
CERT_LOG=""       # Caddy's last words when WHY=cert
SELF_IP=""        # this server's address (the URL; what a self-signed certificate names)
CERT_NAME=""      # the name a trusted certificate was tried for
WORKDIR=""        # where new terminals start (AGENTKENNEL_WORKDIR, default ~/projects)
# What this installer set up is recorded here (outside the repo): the install folder,
# whether the installer cloned it itself (only then may --purge delete it), the tmux
# folder of the agents' own tmux server, and the site. --uninstall acts ONLY on these.
CONF_FILE="${AGENTKENNEL_CONF:-${XDG_CONFIG_HOME:-$HOME/.config}/agentkennel/install.env}"
# compat: the record an install before v2.1.0 wrote (keys AGENTDECK_*); read when there is
# no new one, removed once the new one is written
OLD_CONF_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/agentdeck/install.env"
MARKER=".agentkennel-managed"    # in a folder the installer cloned itself
OLD_MARKER=".agentdeck-managed"  # compat: the same marker, written before v2.1.0
TMUX_SUBDIR=".sessions/tmux"     # TMUX_TMPDIR of the agents: a tmux server of their own
RUN_SUBDIR=".sessions/run"       # the panel's own servers: sockets only its user can reach (localnet.py)

QUIET=0           # 1: these steps were printed already (see main: the run from the fetched code)
say()  { [ "$QUIET" = 1 ] || printf '%s\n' "$*"; }
step() { STEP="$*"; [ "$QUIET" = 1 ] || printf '\n\033[1m==> %s\033[0m\n' "$*"; }
warn() { printf 'warning: %s\n' "$*" >&2; }
die()  {
  printf '\nerror: %s\n' "$*" >&2
  exit 1
}

# ── pure helpers (unit-tested: tests/test_install_sh.py) ─────────────────────────────
# "ubuntu 22.04" | "ubuntu 24.04" | "debian 12" on stdout, or exit 1
detect_os() {
  local f="${AGENTKENNEL_OS_RELEASE:-${AGENTDECK_OS_RELEASE:-/etc/os-release}}" id ver
  [ -r "$f" ] || return 1
  id="$(. "$f" 2>/dev/null; printf '%s' "${ID:-}")"
  ver="$(. "$f" 2>/dev/null; printf '%s' "${VERSION_ID:-}")"
  case "$id $ver" in
    "ubuntu 22.04"|"ubuntu 24.04"|"debian 12") printf '%s %s\n' "$id" "$ver" ;;
    *) return 1 ;;
  esac
}

os_name() {  # a readable name for messages
  local f="${AGENTKENNEL_OS_RELEASE:-${AGENTDECK_OS_RELEASE:-/etc/os-release}}"
  [ -r "$f" ] || { printf 'an unknown system (no /etc/os-release)'; return; }
  (. "$f" 2>/dev/null; printf '%s' "${PRETTY_NAME:-${ID:-unknown} ${VERSION_ID:-}}")
}

ttyd_asset() {
  case "$1" in
    x86_64|amd64) echo ttyd.x86_64 ;;
    aarch64|arm64) echo ttyd.aarch64 ;;
    *) return 1 ;;
  esac
}

caddy_arch() {
  case "$1" in
    x86_64|amd64) echo amd64 ;;
    aarch64|arm64) echo arm64 ;;
    *) return 1 ;;
  esac
}

valid_ipv4() { [[ "$1" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]; }

public_ip() {  # AGENTKENNEL_PUBLIC_IP, else ask the internet; exit 1 if unknown
  local ip="${AGENTKENNEL_PUBLIC_IP:-${AGENTDECK_PUBLIC_IP:-}}" u
  if [ -z "$ip" ]; then
    for u in https://api.ipify.org https://ifconfig.me https://icanhazip.com; do
      ip="$(curl -4 -fsS --max-time 5 "$u" 2>/dev/null | tr -d '[:space:]')" || ip=""
      valid_ipv4 "$ip" && break
      ip=""
    done
  fi
  valid_ipv4 "$ip" || return 1
  printf '%s\n' "$ip"
}

# the site name for --https [domain]: the domain, or <ip-with-dashes>.sslip.io
https_site() {
  local d="${1:-}" ip
  if [ -n "$d" ]; then
    [[ "$d" =~ ^[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?(\.[A-Za-z0-9]([A-Za-z0-9-]*[A-Za-z0-9])?)+$ ]] \
      || return 1
    printf '%s\n' "$d"
    return 0
  fi
  ip="$(public_ip)" || return 1
  printf '%s.sslip.io\n' "${ip//./-}"
}

port_busy() {  # exit 0 when something listens on the port
  local p="$1"
  if command -v ss >/dev/null 2>&1 && [ -n "$(ss -ltnH "sport = :$p" 2>/dev/null)" ]; then
    return 0
  fi
  (exec 3<>"/dev/tcp/127.0.0.1/$p") 2>/dev/null
}

port_owner() {  # the program listening on the port, "" when not visible (needs root)
  local p="$1" out=""
  command -v ss >/dev/null 2>&1 || return 0
  if [ -n "$SUDO" ]; then out="$($SUDO -n ss -ltnpH "sport = :$p" 2>/dev/null || true)"; fi
  [ -n "$out" ] || out="$(ss -ltnpH "sport = :$p" 2>/dev/null || true)"
  printf '%s\n' "$out" | sed -n 's/.*users:(("\([^"]*\)".*/\1/p' | head -n 1
}

port_is_ours() {  # a re-run: our own running Caddy serves this port already
  local site ports unit=""
  # agentdeck-caddy: the same Caddy before v2.1.0, still running on an upgrade (compat)
  for unit in agentkennel-caddy.service agentdeck-caddy.service ""; do
    [ -n "$unit" ] || return 1
    [ -f "$SYSTEMD_DIR/$unit" ] && systemctl is-active --quiet "$unit" 2>/dev/null && break
  done
  site="$(sed -n 's/^Environment="\{0,1\}AGENT\(KENNEL\|DECK\)_SITE=\([^"]*\)"\{0,1\}$/\2/p' \
          "$SYSTEMD_DIR/$unit" | head -n 1)"
  site="${site%%,*}"
  case "$site" in
    "") return 1 ;;
    :*|https://*) ports="${site##*:}" ;;                   # plain http / self-signed
    *:*) ports="$HTTP_PORT ${site##*:}" ;;                 # trusted, on another port
    *) ports="$HTTP_PORT $HTTPS_PORT" ;;
  esac
  case " $ports " in *" $1 "*) return 0 ;; esac
  return 1
}

port_free() { ! port_busy "$1" || port_is_ours "$1"; }

# what Caddy's site address is for SITE (the self-signed one names this server's address,
# so Caddy makes a certificate for it, and also answers any other name)
caddy_address() {
  case "$SITE" in
    https://:*) printf 'https://%s:%s, %s\n' "${SELF_IP:-127.0.0.1}" "${SITE##*:}" "$SITE" ;;
    *) printf '%s\n' "$SITE" ;;
  esac
}

# Caddy's extra global options for SITE (the Caddyfile imports them; one file, rewritten
# on every install)
caddy_global_conf() {
  local ca="${AGENTKENNEL_ACME_CA:-${AGENTDECK_ACME_CA:-}}"
  case "$SITE" in
    :*) ;;
    https://:*)
      printf 'local_certs\nskip_install_trust\n'
      # port 80 may be someone else's: no http->https redirect server on it
      printf 'auto_https disable_redirects\n'
      # browsers send no SNI to an IP address: hand them this server's certificate
      printf 'default_sni %s\nfallback_sni %s\n' "${SELF_IP:-127.0.0.1}" "${SELF_IP:-127.0.0.1}" ;;
    *)
      if [ "${AGENTKENNEL_TLS_INTERNAL:-${AGENTDECK_TLS_INTERNAL:-}}" = 1 ]; then
        printf 'local_certs\nskip_install_trust\n'
      elif [ "${SITE##*:}" != "$SITE" ]; then
        # 443 is someone else's: the TLS-ALPN challenge would land there — HTTP-01 on 80 only
        printf 'cert_issuer acme {\n'
        [ -n "$ca" ] && printf '\tdir %s\n' "$ca"
        printf '\tdisable_tlsalpn_challenge\n}\n'
      elif [ -n "$ca" ]; then
        printf 'acme_ca %s\n' "$ca"
      fi ;;
  esac
}

# systemd value quoting: % → %%; a value with spaces goes in double quotes
sd_esc() { local v="${1//%/%%}"; printf '%s' "$v"; }
sd_arg() { printf '"%s"' "$(sd_esc "$1")"; }
sd_env() {
  local kv; kv="$(sd_esc "$1=$2")"
  case "$kv" in *" "*) printf 'Environment="%s"\n' "$kv" ;; *) printf 'Environment=%s\n' "$kv" ;; esac
}

# the value of AGENTDECK_<NAME> in the install's .env, when that file has no
# AGENTKENNEL_<NAME>: before v2.1.0 such a line overrode the unit's AGENTDECK_<NAME>; the
# unit now sets both names and the new one, read first, would shadow it (compat)
dotenv_old() {
  local f="$AGENTKENNEL_DIR/.env" v
  [ -f "$f" ] || return 1
  grep -Eq "^[[:space:]]*(export[[:space:]]+)?AGENTKENNEL_$1=" "$f" && return 1
  v="$(sed -n -E "s/^[[:space:]]*(export[[:space:]]+)?AGENTDECK_$1=//p" "$f" | tail -n 1)"
  v="${v%\"}"; v="${v#\"}"; v="${v%\'}"; v="${v#\'}"
  [ -n "$v" ] || return 1
  printf '%s\n' "$v"
}

# Environment= for AGENTKENNEL_<NAME> and AGENTDECK_<NAME> (compat: what earlier hooks
# and the owner's own tools read), the same value; an old-named .env line wins as before
sd_env_both() {
  local v="$2" o
  o="$(dotenv_old "$1")" && v="$o"
  sd_env "AGENTKENNEL_$1" "$v"
  sd_env "AGENTDECK_$1" "$v"
}

# The sockets' folder, or nothing where a socket can't be: its path may have about 100
# characters, and the Caddyfile can't take one with a space. Then: 127.0.0.1 ports, as before.
run_dir() {
  [ -n "$(ports_why)" ] || printf '%s\n' "$AGENTKENNEL_DIR/$RUN_SUBDIR"
}

ports_why() {   # why no socket can be there, "" when one can (localnet.no_socket_why)
  local LC_ALL=C r="$AGENTKENNEL_DIR/$RUN_SUBDIR"       # C: the limit is in bytes, not letters
  if [ "${#r}" -gt 90 ]; then echo "its folder's path is too long"; return; fi
  case "$r" in *[[:space:]]*) echo "its folder's path has a space in it" ;; esac
}

ports_note() {  # the end of an install that couldn't close them
  local why; why="$(ports_why)"
  [ -n "$why" ] || return 0
  warn "other accounts on this machine can reach your terminals: $why."
  warn "Install AgentKennel in a folder with a short path and no spaces to close them."
}

unit_service_common() {
  local d="$AGENTKENNEL_DIR" h="$AGENTKENNEL_HOME"
  printf 'User=%s\n' "$AGENTKENNEL_USER"
  printf 'WorkingDirectory=%s\n' "$(sd_esc "$d")"
  sd_env HOME "$h"
  sd_env PATH "${AGENTKENNEL_PATH:-$h/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin}"
  sd_env LANG C.UTF-8
  sd_env LC_ALL C.UTF-8
  # new terminals start here — not in the whole home (with ~/.ssh, ~/.claude, …), so
  # Claude's "trust this folder?" is asked for ~/projects only
  sd_env_both WORKDIR "${AGENTKENNEL_WORKDIR:-$h/projects}"
  sd_env_both PASSFILE "$d/.sessions/.dashpass"
  sd_env_both AUTH_SECRET "$d/.sessions/.agents_auth_secret"
  sd_env TRACKER_STATE "$d/.sessions/tasks-state.json"
  sd_env_both SITE "${AGENTKENNEL_SITE:-:8765}"
  # the agents' tmux server gets a folder of its own: every tmux call of AgentKennel (and
  # of the agents) talks to it, and none touches your own tmux sessions
  sd_env TMUX_TMPDIR "$d/$TMUX_SUBDIR"
  [ -z "$(run_dir)" ] || sd_env AGENTKENNEL_RUN "$(run_dir)"
  sd_env XDG_DATA_HOME "$h/.local/share"
  sd_env XDG_CONFIG_HOME "$h/.config"
  [ -n "${AGENTKENNEL_CLAUDE_BIN:-}" ] && sd_env CLAUDE_BIN "$AGENTKENNEL_CLAUDE_BIN"
  # claude refuses --dangerously-skip-permissions as root unless told it is on purpose
  [ "$AGENTKENNEL_USER" = root ] && sd_env IS_SANDBOX 1
  # your own settings (AGENTKENNEL_ORIGIN, AGENTKENNEL_EMAIL, …, or their AGENTDECK_*
  # names from before v2.1.0) win
  printf 'EnvironmentFile=-%s\n' "$(sd_esc "$d/.env")"
}

render_unit() {
  local d="$AGENTKENNEL_DIR" py=/usr/bin/python3
  case "$1" in
    agentkennel-status.service)
      cat <<EOF
[Unit]
Description=AgentKennel backend (status_server.py: API + login gate)
After=network-online.target
Wants=network-online.target

[Service]
$(unit_service_common)
ExecStart=$py $(sd_arg "$d/status_server.py")
Restart=always
RestartSec=2
# the tmux server with every agent is forked from here: a restart must not kill it
KillMode=process

[Install]
WantedBy=multi-user.target
EOF
      ;;
    agentkennel-tasks.service)
      cat <<EOF
[Unit]
Description=AgentKennel task board (/tasks/)
After=network-online.target

[Service]
$(unit_service_common)
ExecStart=$py $(sd_arg "$d/tasks-dashboard/server.py")
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF
      ;;
    agentkennel-services.service)
      cat <<EOF
[Unit]
Description=AgentKennel services keeper (<work folder>/.services: programs that outlive a terminal)
After=network-online.target

[Service]
$(unit_service_common)
ExecStart=$py $(sd_arg "$d/services_keeper.py")
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF
      ;;
    agentkennel-sessions.service)
      cat <<EOF
[Unit]
Description=AgentKennel terminals (one ttyd for /sess/ -> open-session.sh)
After=network-online.target

[Service]
$(unit_service_common)
$(r="$(run_dir)"; if [ -n "$r" ]; then
  # a socket left by the run before would stop this one
  printf 'ExecStartPre=/bin/rm -f %s\n' "$(sd_arg "$r/sess.sock")"
  printf 'ExecStart=/usr/local/bin/ttyd -W -a -O -i %s --base-path /sess /bin/bash %s\n' "$(sd_arg "$r/sess.sock")" "$(sd_arg "$d/open-session.sh")"
else
  printf 'ExecStart=/usr/local/bin/ttyd -W -a -O -i lo -p 3031 --base-path /sess /bin/bash %s\n' "$(sd_arg "$d/open-session.sh")"
fi)
Restart=always
RestartSec=2
# the agents' tmux server lives in this unit too: restarting ttyd must not kill them
KillMode=process

[Install]
WantedBy=multi-user.target
EOF
      ;;
    agentkennel-caddy.service)
      cat <<EOF
[Unit]
Description=AgentKennel proxy + login + HTTPS (Caddy)
After=network-online.target agentkennel-status.service
Wants=network-online.target

[Service]
$(unit_service_common)
$(sd_env AGENTKENNEL_CADDY_GLOBAL "$AGENTKENNEL_DIR/.sessions/caddy-global.caddy")
# the guests' addresses (guests/webchoice.py): a block per name, written by guestctl
$(sd_env AGENTKENNEL_CADDY_SITES "$AGENTKENNEL_DIR/.sessions/caddy-sites/*.caddy")
$(r="$(run_dir)"; [ -z "$r" ] || {
  for n in api live buffer login paste tasks sess; do sd_env "AGENTKENNEL_UP_$(printf %s "$n" | tr a-z A-Z)" "unix/$r/$n.sock"; done
  sd_env AGENTKENNEL_CADDY_ADMIN "unix/$r/caddy.sock"
})
$(o="$(dotenv_old EMAIL)" && sd_env AGENTKENNEL_EMAIL "$o")
# Let's Encrypt refuses an @example.* contact address (the Caddyfile default): drop it then
ExecStartPre=/bin/sh -c 'case "\$\${AGENTKENNEL_EMAIL:-\$\${AGENTDECK_EMAIL:-}}" in ""|*@example.com|*@example.org|*@example.net) grep -v "^[[:space:]]*email " Caddyfile ;; *) cat Caddyfile ;; esac > .sessions/Caddyfile.run'
ExecStart=/usr/local/bin/caddy run --config .sessions/Caddyfile.run --adapter caddyfile
ExecReload=/usr/local/bin/caddy reload --config .sessions/Caddyfile.run --adapter caddyfile
AmbientCapabilities=CAP_NET_BIND_SERVICE
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF
      ;;
    agentkennel-reaper.service)
      cat <<EOF
[Unit]
Description=AgentKennel idle reaper (unloads terminals nobody uses)

[Service]
Type=oneshot
$(unit_service_common)
ExecStart=$py $(sd_arg "$d/idle_reaper.py")
EOF
      ;;
    agentkennel-reaper.timer)
      cat <<EOF
[Unit]
Description=AgentKennel idle reaper, once a minute

[Timer]
OnBootSec=1min
OnUnitActiveSec=1min
AccuracySec=5s

[Install]
WantedBy=timers.target
EOF
      ;;
    *) return 1 ;;
  esac
}

# write a unit only when its text changed; changed names collect in CHANGED_UNITS
write_unit() {
  local name="$1" target="$SYSTEMD_DIR/$1" content tmp
  content="$(render_unit "$name")"
  if [ -f "$target" ] && [ "$(cat "$target")" = "$content" ]; then
    return 0
  fi
  tmp="$(mktemp)"
  printf '%s\n' "$content" > "$tmp"
  $SUDO mkdir -p "$SYSTEMD_DIR"
  $SUDO install -m 0644 "$tmp" "$target"
  rm -f "$tmp"
  CHANGED_UNITS+=("$name")
}

conf_get() {  # conf_get NAME — AGENTKENNEL_NAME from the install record ("" if none);
  # with no record yet, AGENTDECK_NAME from the one an install before v2.1.0 wrote (compat)
  if [ -f "$CONF_FILE" ]; then
    sed -n "s/^AGENTKENNEL_$1=//p" "$CONF_FILE" | tail -n 1
  elif [ -f "$OLD_CONF_FILE" ]; then
    sed -n "s/^AGENTDECK_$1=//p" "$OLD_CONF_FILE" | tail -n 1
  fi
}

# where the code goes when piped (curl | bash): AGENTKENNEL_DIR, else the recorded install
# (an install before v2.1.0 included), else an existing ~/agentdeck clone of an older
# install that has no record, else ~/agentkennel. A live folder is never moved: the
# agents' tmux socket is inside it.
install_dir() {
  local d="${AGENTKENNEL_DIR:-${AGENTDECK_DIR:-$(conf_get DIR)}}"
  if [ -z "$d" ]; then
    if [ ! -e "$HOME/agentkennel" ] && [ -d "$HOME/agentdeck/.git" ]; then
      d="$HOME/agentdeck"        # compat: the default folder before v2.1.0
    else
      d="$HOME/agentkennel"
    fi
  fi
  printf '%s\n' "$d"
}

has_marker() { [ -f "$1/$MARKER" ] || [ -f "$1/$OLD_MARKER" ]; }

# the folder --purge may delete: recorded as installer-cloned AND carrying the marker,
# absolute, not / and not $HOME. Prints it, or exits 1 with nothing printed.
purge_target() {
  local d; d="$(conf_get DIR)"
  [ -n "$d" ] && [ "$(conf_get MANAGED)" = 1 ] || return 1
  case "$d" in /*) ;; *) return 1 ;; esac
  d="${d%/}"
  [ -n "$d" ] && [ "$d" != "${HOME%/}" ] && [ -d "$d" ] && [ ! -L "$d" ] || return 1
  has_marker "$d" || return 1
  printf '%s\n' "$d"
}


# ── the installer ─────────────────────────────────────────────────────────────────────
usage() {
  cat <<'EOF'
AgentKennel installer — agents get the whole server (use a dedicated VPS).
HTTPS by default: a free Let's Encrypt certificate on https://<ip>.sslip.io when ports
80/443 are free, the same on :8443 when only 443 is taken, otherwise a self-signed one on
:8765 (the browser warns once).

  curl -fsSL https://raw.githubusercontent.com/yanhs/agentkennel/master/install.sh -o install.sh && bash install.sh
  ./install.sh [options]          (from a clone)

  --yes, -y          never ask anything (sudo must work without a password)
  --https [domain]   insist on a trusted Let's Encrypt certificate (port 80 must be free);
                     no domain → <ip>.sslip.io
  --http             plain http on :8765 — no encryption (the password travels in clear)
  --check            preflight checks only, change nothing
  --telegram         also print how to connect a Telegram bot
  --guests           other people will work here too, each in their own sandbox
                     (also installs Docker); --no-guests: they won't. Without either
                     you're asked once (default: no) — a script never is
  --reset-password   forgot the dashboard password: prints a new one-time link to set
                     one; the old password and every signed-in browser stop working
  --master           install the newest code from master instead of the latest release
  --uninstall        stop + remove the services (keeps terminals, board, password)
  --purge            with --uninstall: also delete ~/agentkennel and its data
  -h, --help         this help

Env: AGENTKENNEL_GUARDS=0 (no guard hooks), CLAUDE_CODE_VERSION=<ver|latest>,
     AGENTKENNEL_DIR (default ~/agentkennel), AGENTKENNEL_PORT (default 8765),
     AGENTKENNEL_ALLOW_ROOT=1 (install as root — agents then run as root).
     (AGENTDECK_* — the names before v2.1.0 — work too.)
Supported: Ubuntu 22.04 / 24.04, Debian 12 (x86_64, aarch64), with systemd. As root it
offers to create a user with sudo and says how to go on as that user.
apt / npm output goes to ~/.cache/agentkennel/install.log
EOF
}

YES=0 CHECK=0 UNINSTALL=0 RESET_PW=0 PURGE=0 TELEGRAM=0 HTTPS=0 HTTPS_OFF=0 DOMAIN="" GUESTS_FLAG="" GUESTS=0
ARGS=("$@")
parse_args() {
  while [ $# -gt 0 ]; do
    case "$1" in
      -y|--yes) YES=1 ;;
      --check) CHECK=1 ;;
      --uninstall) UNINSTALL=1 ;;
      --reset-password) RESET_PW=1 ;;
      --purge) PURGE=1 ;;
      --telegram) TELEGRAM=1 ;;
      --master) FROM_RELEASE=0 ;;
      --guests) GUESTS_FLAG=1 ;;
      --no-guests) GUESTS_FLAG=0 ;;
      --http) HTTPS_OFF=1 ;;
      --https)
        HTTPS=1
        if [ $# -gt 1 ] && [ "${2#-}" = "$2" ]; then DOMAIN="$2"; shift; fi ;;
      --https=*) HTTPS=1; DOMAIN="${1#--https=}" ;;
      -h|--help) usage; exit 0 ;;
      *) printf 'error: unknown option: %s (see --help)\n' "$1" >&2; exit 2 ;;
    esac
    shift
  done
  if [ "$PURGE" = 1 ] && [ "$UNINSTALL" = 0 ]; then
    die "--purge goes with --uninstall"
  fi
}

refuse_unsupported() {
  cat >&2 <<EOF

AgentKennel's installer runs on Ubuntu 22.04 / 24.04 and Debian 12 (x86_64 or aarch64).
This machine is $1: not supported — nothing was changed.

Use the Docker sandbox instead (runs anywhere Docker does):
  $SANDBOX_HINT
EOF
  exit 1
}

refuse_no_systemd() {
  cat >&2 <<EOF

This machine has no systemd (a container, LXC, WSL without systemd…), and AgentKennel
runs as systemd services — nothing was changed.

Use the Docker sandbox instead (runs anywhere Docker does):
  $SANDBOX_HINT
EOF
  exit 1
}

# apt / npm talk a lot: their output goes to $LOG, the screen keeps one line per step.
# On a failure: the last lines of the log and where it is.
quiet() {
  local rc=0
  mkdir -p "$(dirname "$LOG")"
  printf '\n$ %s\n' "$*" >>"$LOG"
  "$@" >>"$LOG" 2>&1 </dev/null || rc=$?
  [ "$rc" = 0 ] && return 0
  printf '\nfailed (exit %s): %s\nThe last lines of %s:\n' "$rc" "$*" "$LOG" >&2
  tail -n 25 "$LOG" | sed 's/^/  /' >&2
  return "$rc"
}

apt_get() { quiet $SUDO env DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=600 "$@"; }

# Run as root: offer a user with sudo to install as — only on a yes typed at the terminal
# (curl | bash: stdin is the script, so the answer comes from /dev/tty). No terminal,
# --yes / --check / --uninstall / --reset-password, or any other answer: it returns and the
# caller refuses as before. The new user gets a password for sudo, no passwordless sudo.
offer_user() {
  local tty="${AGENTKENNEL_TTY:-${AGENTDECK_TTY:-/dev/tty}}" ans="" user="" args=""
  [ "$YES$CHECK$UNINSTALL$RESET_PW" = 0000 ] || return 0
  { exec 3<"$tty"; } 2>/dev/null || return 0    # one open: the answers are read in turn
  printf '\nYou are root, and the agents would run as root too. Create a user with sudo\n' >&2
  printf 'for AgentKennel now (you set its password) and install as that user? [y/N] ' >&2
  read -r ans <&3 || ans=""
  case "$ans" in [yY]|[yY][eE][sS]) ;; *) exec 3<&-; return 0 ;; esac
  printf 'Name of the new user [deck]: ' >&2
  read -r user <&3 || user=""
  user="${user:-deck}"
  printf '%s\n' "$user" | grep -Eqx '[a-z_][a-z0-9_-]{0,31}' \
    || die "\"$user\" is not a user name (lowercase letters, digits, - and _). Nothing was changed."
  if getent passwd "$user" >/dev/null 2>&1; then
    say "User $user already exists — left as it is (no sudo yet? usermod -aG sudo $user)."
  else
    if ! command -v sudo >/dev/null 2>&1; then
      say "installing sudo"; apt_get update -q; apt_get install -y -q sudo
    fi
    useradd -m -s /bin/bash -G sudo "$user" || die "could not create the user $user"
    say "Created $user (in the sudo group). Now set $user's password — sudo asks for it:"
    passwd "$user" <&3 || die "no password set for $user. Set one (passwd $user), then: su - $user"
  fi
  [ "${#ARGS[@]}" = 0 ] || args="$(printf ' %q' "${ARGS[@]}")"
  cat <<EOF

Now go on as $user — two commands:
  su - $user
  curl -fsSL $INSTALL_URL -o install.sh && bash install.sh$args
EOF
  exit 0
}

on_error() {
  local rc=$? line=$1 cmd=$2
  # inside $(…) or a pipeline part: just pass the failure up — the caller decides
  [ "$BASHPID" = "$$" ] || exit "$rc"
  trap - ERR
  printf '\nerror: the step "%s" failed (exit %s at line %s: %s).\n' "$STEP" "$rc" "$line" "$cmd" >&2
  printf 'Fix the cause shown above, then run the installer again — it continues where it stopped.\n' >&2
  exit "$rc"
}

# the clone this script belongs to (./install.sh), or "" when piped (curl | bash)
self_dir() {
  local src="${BASH_SOURCE[0]:-}" d
  [ -n "$src" ] && [ -f "$src" ] || return 0
  d="$(cd "$(dirname "$src")" && pwd)"
  [ -f "$d/status_server.py" ] && [ -f "$d/open-session.sh" ] && printf '%s\n' "$d"
  return 0
}

preflight() {
  local arch os
  arch="$(uname -m)"
  os="$(detect_os)" || refuse_unsupported "$(os_name) ($arch)"
  ttyd_asset "$arch" >/dev/null || refuse_unsupported "$(os_name) on a $arch CPU"
  ARCH="$arch" OS="$os"
  [ -d "$SYSTEMD_RUN" ] || refuse_no_systemd

  if [ "$(id -u)" = 0 ]; then
    if [ "${AGENTKENNEL_ALLOW_ROOT:-${AGENTDECK_ALLOW_ROOT:-}}" != 1 ]; then
      SUDO=""
      offer_user          # returns only when not taken up: then the refusal, as before
      cat >&2 <<'EOF'
error: you are running this as root. The agents would run as root as well — nothing
between them and the machine, not even sudo. Run it as a normal user who has sudo:

  apt-get install -y sudo                    # only if this machine has no sudo
  adduser deck && usermod -aG sudo deck      # once, as root
  su - deck                                  # then install as deck

To install as root anyway (the agents WILL run as root): AGENTKENNEL_ALLOW_ROOT=1
EOF
      exit 1
    fi
    SUDO=""
  else
    SUDO=sudo
    command -v sudo >/dev/null 2>&1 \
      || die "this needs sudo (the user installs packages and system services). As root: apt-get install -y sudo && usermod -aG sudo $(id -un), then log in again. Or run the Docker sandbox: $SANDBOX_HINT"
    if ! sudo -n true 2>/dev/null; then
      if [ "$YES" = 1 ]; then
        die "sudo asks for a password, and --yes means nobody can type it. Run without --yes (it asks once), or allow passwordless sudo for $(id -un)."
      elif [ "$CHECK" = 1 ]; then
        say "note: sudo will ask for your password once"
      else
        say "sudo needs your password once (for apt and the system services):"
        sudo -v </dev/tty || die "sudo failed — $(id -un) needs sudo rights"
      fi
    fi
  fi

  if [ "$UNINSTALL" = 1 ]; then
    if [ "$PURGE" = 1 ] && ! purge_target >/dev/null; then
      die "--purge deletes only a folder this installer cloned itself (recorded in $CONF_FILE or the older $OLD_CONF_FILE, with a $MARKER or $OLD_MARKER marker inside). There is none here — nothing was changed. Run --uninstall without --purge; delete your own clone yourself if you want it gone."
    fi
    return 0
  fi

  resolve_workdir
  choose_site
  plan_note
  ask_guests
}

# Will other people work on this server? (the optional guests module, guests/README.md)
# --guests / --no-guests / AGENTKENNEL_GUESTS answer it; a re-run keeps the recorded answer;
# otherwise a person at the terminal is asked once — default no — and a script never is.
human_here() {
  [ "$YES" = 0 ] && [ "$CHECK" = 0 ] || return 1
  [ -n "${AGENTKENNEL_TTY:-${AGENTDECK_TTY:-}}" ] && return 0          # tests: the answer comes from this file
  [ -t 2 ] && { : </dev/tty; } 2>/dev/null
}

ask_guests() {
  local ans=""
  GUESTS="${GUESTS_FLAG:-${AGENTKENNEL_GUESTS:-${AGENTDECK_GUESTS:-$(conf_get GUESTS)}}}"
  case "$GUESTS" in 0|1) return 0 ;; esac
  GUESTS=0
  human_here || return 0
  printf '\nWill other people work on this server too? Each would get their own sandbox\n' >&2
  printf '(an AgentKennel of their own, in Docker) with Claude on your Anthropic API key and a\n' >&2
  printf 'dollar limit a week, or their own key. You can turn it on any time later. [y/N] ' >&2
  read -r ans <"${AGENTKENNEL_TTY:-${AGENTDECK_TTY:-/dev/tty}}" || ans=""
  case "$ans" in [yY]|[yY][eE][sS]) GUESTS=1 ;; esac
  return 0
}

# guests run in Docker sandboxes: Docker, and the right to use it without sudo
install_guests_prereqs() {
  [ "$GUESTS" = 1 ] || return 0
  command -v docker >/dev/null 2>&1 || apt_install docker.io
  case " $(id -nG 2>/dev/null) " in
    *" docker "*) ;;
    *) $SUDO usermod -aG docker "$(id -un)" ;;
  esac
}

guests_note() {
  if [ "$GUESTS" = 1 ]; then
    say "  Guests: open the Server page → Guests → Set up guests (a Telegram bot for them,"
    say "  a domain); it ends with one command (as you, not with sudo): $DIR/guests/install.sh"
  else
    say "  Other people can work here too, each in their own sandbox — turn it on any time:"
    say "  the dashboard's Server page → Guests."
  fi
}

# where new terminals start: AGENTKENNEL_WORKDIR now, else the last install's, else ~/projects
resolve_workdir() {
  WORKDIR="${AGENTKENNEL_WORKDIR:-${AGENTDECK_WORKDIR:-$(conf_get WORKDIR)}}"
  WORKDIR="${WORKDIR:-$HOME/projects}"
  case "$WORKDIR" in
    /*) WORKDIR="${WORKDIR%/}"; WORKDIR="${WORKDIR:-/}" ;;
    *) die "AGENTKENNEL_WORKDIR must be an absolute path (got \"$WORKDIR\"), e.g. AGENTKENNEL_WORKDIR=\$HOME/projects" ;;
  esac
}

# which address Caddy serves → SITE, WHY, BUSY_BY, SELF_IP (see the top of the file).
# Explicit flags win, then the last install's choice, then the ladder: a trusted
# certificate when port 80 is free and a name is known (AGENTKENNEL_SITE, else
# <public-ip>.sslip.io) — on 443, or on ALT_PORT when 443 is taken — else self-signed.
choose_site() {
  local prev domain="$DOMAIN" name ip p
  prev="$(conf_get SITE)"
  SITE="" WHY="" BUSY_BY=""
  ip="$(public_ip 2>/dev/null || true)"
  SELF_IP="${ip:-$(hostname -I 2>/dev/null | awk '{print $1}' || true)}"
  SELF_IP="${SELF_IP:-127.0.0.1}"
  if [ "$HTTPS_OFF" = 1 ]; then
    SITE=":$PORT" WHY=requested
  elif [ "$HTTPS" = 0 ] && [ -z "$domain" ] && [ -n "$prev" ] \
       && { [ "${prev#https://}" != "$prev" ] || { [ "${prev#:}" != "$prev" ] && case "$(conf_get WHY)" in requested|kept) true ;; *) false ;; esac; }; }; then
    # a re-run keeps a self-signed / asked-for-http install as it is (WHY=kept: a re-run
    # already kept it once — the person's --http still holds)
    case "$prev" in https://*) SITE="https://:$PORT" ;; *) SITE=":$PORT" ;; esac
    WHY=kept
  fi
  if [ -z "$SITE" ]; then
    if [ "$HTTPS" = 0 ] && [ -z "$domain" ]; then
      local env_site="${AGENTKENNEL_SITE:-${AGENTDECK_SITE:-}}"
      case "$env_site" in :*|"") ;; *) domain="$env_site" ;; esac
      # a re-run of a trusted install keeps its name (a domain, or the sslip.io one)
      case "$prev" in :*|https://*|"") ;; *) [ -n "$domain" ] || domain="${prev%%:*}" ;; esac
    fi
    if name="$(https_site "$domain")"; then
      if ! port_free "$HTTP_PORT"; then
        BUSY_BY="$(port_owner "$HTTP_PORT")"
        if [ "$HTTPS" = 1 ]; then
          die "port $HTTP_PORT is busy (${BUSY_BY:-another program} listens on it) — a trusted certificate needs it for Let's Encrypt's check. Free it and run this again — nothing was changed. Without --https the installer serves HTTPS with a self-signed certificate instead."
        fi
        SITE="https://:$PORT" WHY=port80
      elif port_free "$HTTPS_PORT"; then
        SITE="$name"
      else
        BUSY_BY="$(port_owner "$HTTPS_PORT")"
        p="$(free_alt_port)" || die "ports $HTTPS_PORT and $ALT_PORT…$((ALT_PORT + 10)) are all busy — free one of them and run this again (or AGENTKENNEL_ALT_PORT=<port>)."
        SITE="$name:$p"
      fi
    else
      if [ -n "$domain" ]; then die "\"$domain\" is not a domain name (just the name, e.g. deck.example.com)"; fi
      if [ "$HTTPS" = 1 ]; then
        die "couldn't find this server's public IPv4 address for <ip>.sslip.io — pass your domain: --https your-domain.com (or set AGENTKENNEL_PUBLIC_IP)"
      fi
      SITE="https://:$PORT" WHY=noip
    fi
  fi
  case "$SITE" in :*|https://*) check_dashboard_port ;; esac
}

free_alt_port() {  # ALT_PORT, or the next free one of the ten after it
  local p
  for p in $(seq "$ALT_PORT" $((ALT_PORT + 10))); do
    port_free "$p" && { printf '%s\n' "$p"; return 0; }
  done
  return 1
}

check_dashboard_port() {
  if ! port_free "$PORT"; then
    die "port $PORT is busy — another program listens on it. Free it, or pick another port: AGENTKENNEL_PORT=8766 ./install.sh"
  fi
}

# the dashboard address for SITE
dashboard_url() {
  case "$SITE" in
    :*) printf 'http://%s:%s\n' "$SELF_IP" "$PORT" ;;
    https://*) printf 'https://%s:%s\n' "$SELF_IP" "${SITE##*:}" ;;
    *) printf 'https://%s\n' "$SITE" ;;
  esac
}

plan_note() {  # --check / preflight: what will be served
  case "$SITE" in
    :*|https://*) explain_mode ;;
    *) say "Dashboard will be $(dashboard_url) — a free Let's Encrypt certificate is fetched during the install."
       [ "${SITE##*:}" = "$SITE" ] || say "(port $HTTPS_PORT is used by ${BUSY_BY:-another program}, so HTTPS goes on port ${SITE##*:})" ;;
  esac
}

apt_install() {  # only what is missing; apt waits for a lock (a fresh VPS runs unattended-upgrades)
  local missing=() p
  for p in "$@"; do
    dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "install ok installed" || missing+=("$p")
  done
  [ "${#missing[@]}" = 0 ] && { say "already installed: $*"; return 0; }
  say "installing: ${missing[*]} (output: $LOG)"
  apt_get update -q
  apt_get install -y -q --no-install-recommends "${missing[@]}"
}

dockerfile_arg() {  # a version pinned in the Dockerfile (one source for both installs)
  sed -n "s/^ARG $1=//p" "$DIR/Dockerfile" 2>/dev/null | head -n 1
}

check_sha() {  # check_sha FILE SHA256 NAME: stops unless the file is exactly the expected one
  [ -n "$2" ] || die "$3: no known checksum for this version. Set its sha256 too (see the top of install.sh)"
  printf '%s  %s\n' "$2" "$1" | sha256sum -c --status 2>/dev/null \
    || die "$3: the downloaded file has the wrong checksum, so it was not installed. Try again; if it repeats, please report it"
}

install_ttyd() {
  local ver asset tmp pinned sha
  pinned="$(dockerfile_arg TTYD_VERSION)"
  ver="${TTYD_VERSION:-$pinned}"
  [ -n "$ver" ] || die "no ttyd version in $DIR/Dockerfile"
  if [ -x /usr/local/bin/ttyd ] && /usr/local/bin/ttyd --version 2>/dev/null | grep -q "$ver"; then
    say "ttyd $ver already installed"; return 0
  fi
  asset="$(ttyd_asset "$ARCH")"
  tmp="$(mktemp)"
  curl -fsSL --retry 3 -o "$tmp" "https://github.com/tsl0922/ttyd/releases/download/$ver/$asset"
  sha="${TTYD_SHA256:-}"
  [ -n "$sha" ] || [ "$ver" != "$pinned" ] || sha="$(dockerfile_arg "TTYD_SHA256_${asset#ttyd.}")"
  check_sha "$tmp" "$sha" "ttyd $ver"
  $SUDO install -m 0755 "$tmp" /usr/local/bin/ttyd
  rm -f "$tmp"
  say "ttyd $ver -> /usr/local/bin/ttyd"
}

install_caddy() {
  # the release binary, not the apt package: that one also enables its own caddy.service
  # on port 80, which would take the port --https needs and serve a default page
  local v="$CADDY_VERSION" a tmp sha
  if [ -x /usr/local/bin/caddy ] && /usr/local/bin/caddy version 2>/dev/null | grep -q "^v$v"; then
    say "Caddy $v already installed"; return 0
  fi
  a="$(caddy_arch "$ARCH")"
  tmp="$(mktemp -d)"
  curl -fsSL --retry 3 -o "$tmp/caddy.tgz" \
    "https://github.com/caddyserver/caddy/releases/download/v$v/caddy_${v}_linux_$a.tar.gz"
  sha="${CADDY_SHA256:-}"
  if [ -z "$sha" ] && [ "$v" = "$CADDY_PINNED" ]; then
    case "$a" in amd64) sha="$CADDY_SHA256_AMD64" ;; arm64) sha="$CADDY_SHA256_ARM64" ;; esac
  fi
  check_sha "$tmp/caddy.tgz" "$sha" "Caddy $v"
  tar -xzf "$tmp/caddy.tgz" -C "$tmp" caddy
  $SUDO install -m 0755 "$tmp/caddy" /usr/local/bin/caddy
  rm -rf "$tmp"
  say "Caddy $v -> /usr/local/bin/caddy"
}

node_major() {  # "" when there is no node
  command -v node >/dev/null 2>&1 || return 0
  node -v 2>/dev/null | sed -n 's/^v\([0-9]*\).*/\1/p' || true
}

install_node() {
  local m; m="$(node_major)"
  if [ -n "$m" ] && [ "$m" -ge "$NODE_MIN" ]; then
    say "Node.js $(node -v) found — kept"; return 0
  fi
  say "installing Node.js $NODE_MAJOR (NodeSource apt repo)"
  $SUDO install -d -m 0755 /etc/apt/keyrings
  curl -fsSL https://deb.nodesource.com/gpgkey/nodesource-repo.gpg.key \
    | $SUDO gpg --dearmor --yes -o /etc/apt/keyrings/nodesource.gpg
  printf 'deb [signed-by=/etc/apt/keyrings/nodesource.gpg] https://deb.nodesource.com/node_%s.x nodistro main\n' \
    "$NODE_MAJOR" > "$DIR/.sessions/nodesource.list.tmp"
  $SUDO install -m 0644 "$DIR/.sessions/nodesource.list.tmp" /etc/apt/sources.list.d/nodesource.list
  rm -f "$DIR/.sessions/nodesource.list.tmp"
  apt_get update -q
  apt_get install -y -q nodejs
  hash -r
  m="$(node_major)"
  [ -n "$m" ] && [ "$m" -ge "$NODE_MIN" ] || die "Node.js install did not give a node >= $NODE_MIN (got: $(node -v 2>&1))"
}

install_claude() {
  local pin want have prefix npm sudo_npm=""
  npm="$(command -v npm)" || die "npm not found after installing Node.js"
  prefix="$("$npm" prefix -g)"
  # a user-owned Node (nvm, …) installs globals without sudo; a system one needs it
  [ -w "$prefix/lib" ] || [ -w "$prefix" ] || sudo_npm="$SUDO"
  have=""
  if [ -f "$prefix/lib/node_modules/@anthropic-ai/claude-code/package.json" ]; then
    have="$(sed -n 's/^ *"version": *"\([^"]*\)".*/\1/p' \
            "$prefix/lib/node_modules/@anthropic-ai/claude-code/package.json" | head -n 1)"
  fi
  pin="$(dockerfile_arg CLAUDE_CODE_VERSION)"; pin="${pin:-latest}"
  want="${CLAUDE_CODE_VERSION:-}"
  if [ -z "$want" ] && [ -n "$have" ]; then
    say "Claude Code $have already installed — kept (CLAUDE_CODE_VERSION=… to change it)"
  elif [ -n "$have" ] && [ "$want" = "$have" ]; then
    say "Claude Code $have already installed"
  else
    want="${want:-$pin}"
    say "installing Claude Code $want (npm -g)"
    quiet $sudo_npm env PATH="$(dirname "$npm"):$PATH" npm_config_update_notifier=false \
      "$npm" install -g --no-fund --no-audit "@anthropic-ai/claude-code@$want"
  fi
  hash -r
  CLAUDE="$(command -v claude || true)"
  [ -n "$CLAUDE" ] || CLAUDE="$prefix/bin/claude"
  [ -x "$CLAUDE" ] || die "claude not found after npm install (looked in PATH and $prefix/bin)"
  NODE_DIR="$(dirname "$(command -v node)")"
}

latest_release() {  # latest_release URL — the newest vX.Y.Z tag there, "" if none; exit 1: no answer
  local tags
  tags="$(git ls-remote --tags --refs "$1" </dev/null)" || return 1
  printf '%s\n' "$tags" | sed -n 's#.*refs/tags/\(v[0-9]*\.[0-9]*\.[0-9]*\)$#\1#p' | sort -V | tail -n 1
}

pull_repo() {  # an install that is there: forward to the latest release (or along its branch)
  local tag=""
  if [ "$FROM_RELEASE" = 1 ]; then
    tag="$(latest_release "$(git -C "$DIR" remote get-url origin)")" || return 1
  fi
  if [ -z "$tag" ]; then git -C "$DIR" pull --ff-only -q </dev/null; return; fi
  git -C "$DIR" fetch -q --no-tags origin "+refs/tags/$tag:refs/tags/$tag" </dev/null || return 1
  # an install exactly at a release may cross to a history written anew (new commit numbers, same files)
  if ! git -C "$DIR" merge-base --is-ancestor HEAD "$tag" && ! git -C "$DIR" merge-base --is-ancestor "$tag" HEAD \
     && git -C "$DIR" tag --points-at HEAD | grep -qE '^v[0-9]+\.[0-9]+\.[0-9]+$'; then
    git -C "$DIR" reset -q --keep "$tag" </dev/null || return 1
  else
    git -C "$DIR" merge --ff-only -q "$tag" </dev/null || return 1    # newer code is left as it is
  fi
  say "release $tag"
}

get_repo() {
  local s tag=""; s="$(self_dir)"
  if [ -n "$s" ]; then
    DIR="$s"; say "using this clone as it is: $DIR"; return 0
  fi
  DIR="$(install_dir)"
  if [ -d "$DIR/.git" ]; then
    say "updating $DIR"
    pull_repo \
      || warn "couldn't fast-forward $DIR (local changes?) — installing the code that is there"
  elif [ -e "$DIR" ]; then
    die "$DIR exists but is not a git clone of AgentKennel. Move it away, or set AGENTKENNEL_DIR=/another/path"
  else
    if [ "$FROM_RELEASE" = 1 ]; then
      tag="$(latest_release "$REPO_URL")" || die "couldn't ask $REPO_URL for its latest release (network?). Try again"
    fi
    say "cloning $REPO_URL (${tag:+release }${tag:-branch $BRANCH}) -> $DIR"
    git clone -q -b "$BRANCH" "$REPO_URL" "$DIR" </dev/null
    # the branch stands at the release: the dashboard's updates move it forward from there
    [ -z "$tag" ] || git -C "$DIR" reset -q --hard "$tag"
    printf 'This folder was cloned by install.sh; `install.sh --uninstall --purge` may delete it.\n' \
      > "$DIR/$MARKER"
  fi
}

prepare_data() {
  mkdir -p "$DIR/.sessions"
  chmod 700 "$DIR/.sessions"
  local state="$DIR/.sessions/tasks-state.json" pf="$DIR/.sessions/.dashpass"
  [ -f "$state" ] || echo '{"title":"Task Tracker","tasks":[]}' > "$state"
  local seed="${AGENTKENNEL_PASSWORD:-${AGENTDECK_PASSWORD:-}}"
  if [ -n "$seed" ] && [ ! -s "$pf" ]; then
    python3 - "$pf" "$seed" <<'PY'
import sys, os, hashlib
p, pw = sys.argv[1], sys.argv[2]
salt = os.urandom(16); h = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
os.umask(0o077); open(p, "w").write(f"{salt.hex()}${h.hex()}")
PY
    say "dashboard password seeded from AGENTKENNEL_PASSWORD"
  fi
  mkdir -p "$DIR/$TMUX_SUBDIR"
  chmod 700 "$DIR/$TMUX_SUBDIR"
  mkdir -p "$DIR/$RUN_SUBDIR"
  chmod 700 "$DIR/$RUN_SUBDIR"
  [ -n "$WORKDIR" ] || resolve_workdir
  if [ ! -d "$WORKDIR" ]; then   # yours; outside your home it takes sudo to make
    mkdir -p "$WORKDIR" 2>/dev/null \
      || { $SUDO mkdir -p "$WORKDIR" && $SUDO chown "$(id -un)": "$WORKDIR"; }
    say "new terminals start in $WORKDIR"
  fi
  write_record
}

write_record() {  # what the install set up — --uninstall and the next run read it
  mkdir -p "$(dirname "$CONF_FILE")"
  {
    printf 'AGENTKENNEL_DIR=%s\n' "$DIR"
    printf 'AGENTKENNEL_MANAGED=%s\n' "$(has_marker "$DIR" && echo 1 || echo 0)"
    printf 'AGENTKENNEL_TMUX_TMPDIR=%s\n' "$DIR/$TMUX_SUBDIR"
    printf 'AGENTKENNEL_SITE=%s\n' "$SITE"
    printf 'AGENTKENNEL_WHY=%s\n' "$WHY"
    printf 'AGENTKENNEL_WORKDIR=%s\n' "$WORKDIR"
    printf 'AGENTKENNEL_GUESTS=%s\n' "$GUESTS"
  } > "$CONF_FILE"
  # compat: the record of an install before v2.1.0 is replaced by this one
  if [ -f "$OLD_CONF_FILE" ] && [ "$OLD_CONF_FILE" != "$CONF_FILE" ]; then
    rm -f -- "$OLD_CONF_FILE"
    rmdir -- "$(dirname "$OLD_CONF_FILE")" 2>/dev/null || true
  fi
}

install_guards() {
  if [ "${AGENTKENNEL_GUARDS:-${AGENTDECK_GUARDS:-1}}" = 0 ]; then
    say "guard hooks: skipped (AGENTKENNEL_GUARDS=0)"; return 0
  fi
  mkdir -p "$HOME/.claude"
  python3 "$DIR/hooks/install_guards.py" --settings "$HOME/.claude/settings.json" \
    --hooks-dir "$DIR/hooks" --tracker-state "$DIR/.sessions/tasks-state.json" \
    --claude-md "$HOME/.claude/CLAUDE.md" --tracker "$DIR/tasks-dashboard/tracker.py" \
    --services-dir "$WORKDIR/.services" --backup-dir "$(dirname "$CONF_FILE")/claude-before"
  say "written to ~/.claude: hooks in settings.json and rules in CLAUDE.md"
  say "(every Claude Code session of yours reads that CLAUDE.md; --uninstall takes both out again)"
}

# An install before v2.1.0 has the same services as agentdeck-* units: stop and disable
# them, remove their files, and let the agentkennel-* ones (written just before) take the
# ports. The agents' tmux server survives: it was started by agentdeck-status or
# agentdeck-sessions, whose KillMode=process stops only the unit's main process, and it
# lives in <dir>/.sessions/tmux, which stays where it is. It stays in the old unit's
# cgroup until the next reboot (systemd then lists that unit as not-found, inactive).
move_old_units() {
  local u moved=()
  for u in $OLD_UNITS; do
    [ -e "$SYSTEMD_DIR/$u" ] || continue
    $SUDO systemctl disable --now -q "$u" 2>/dev/null || true
    $SUDO rm -f "$SYSTEMD_DIR/$u"
    moved+=("$u")
  done
  [ "${#moved[@]}" -gt 0 ] || return 0
  $SUDO systemctl daemon-reload
  # shellcheck disable=SC2086
  $SUDO systemctl reset-failed ${moved[*]} 2>/dev/null || true
  say "moved the services to their new names: agentdeck-* → agentkennel-* (terminals keep running)"
}

install_services() {
  local u
  # what the units are rendered from (render_unit, unit_service_common)
  AGENTKENNEL_DIR="$DIR" AGENTKENNEL_USER="$(id -un)" AGENTKENNEL_SITE="$(caddy_address)"
  mkdir -p "$DIR/.sessions" "$DIR/.sessions/caddy-sites"
  { printf '# written by install.sh for AGENTKENNEL_SITE=%s — rewritten on every install\n' "$SITE"
    caddy_global_conf; } > "$DIR/.sessions/caddy-global.caddy"
  AGENTKENNEL_HOME="$(getent passwd "$AGENTKENNEL_USER" | cut -d: -f6)"; AGENTKENNEL_HOME="${AGENTKENNEL_HOME:-$HOME}"
  AGENTKENNEL_CLAUDE_BIN="$CLAUDE"
  [ -n "$WORKDIR" ] || resolve_workdir
  AGENTKENNEL_WORKDIR="$WORKDIR"
  AGENTKENNEL_PATH="$AGENTKENNEL_HOME/.local/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
  case ":$AGENTKENNEL_PATH:" in *":$NODE_DIR:"*) ;; *) AGENTKENNEL_PATH="$NODE_DIR:$AGENTKENNEL_PATH" ;; esac
  for u in $UNITS; do write_unit "$u"; done
  if [ "${#CHANGED_UNITS[@]}" -gt 0 ]; then
    say "unit files written: ${CHANGED_UNITS[*]}"
  else
    say "unit files unchanged"
  fi
  move_old_units
  $SUDO systemctl daemon-reload
  # shellcheck disable=SC2086
  $SUDO systemctl enable -q $RUN_UNITS
  # restart = pick up new code / settings; KillMode=process keeps running agents alive
  # shellcheck disable=SC2086
  $SUDO systemctl restart $RUN_UNITS
}

# trusted HTTPS: wait until Caddy serves the site with a certificate (probed on this host,
# by name). Returns 1 after CERT_WAIT seconds without one.
wait_cert() {
  local code k=() start=$SECONDS end n=0 port="$HTTPS_PORT" name="$SITE"
  [ "${AGENTKENNEL_TLS_INTERNAL:-${AGENTDECK_TLS_INTERNAL:-}}" = 1 ] && k=(-k)
  [ "${SITE##*:}" = "$SITE" ] || { port="${SITE##*:}"; name="${SITE%:*}"; }
  printf 'Getting a certificate for %s (up to %s s)… ' "$name" "$CERT_WAIT"
  end=$((SECONDS + CERT_WAIT))
  while :; do
    code="$(curl -s "${k[@]}" -o /dev/null -w '%{http_code}' --max-time 5 \
              --resolve "$name:$port:127.0.0.1" "https://$name:$port/login" 2>/dev/null || true)"
    case "$code" in 200|302|403) say " got it"; return 0 ;; esac   # 403: fresh, waits for the setup link
    [ "$SECONDS" -ge "$end" ] && { say " not issued — using a self-signed one"; return 1; }
    sleep "$CERT_POLL"
    n=$((n + 1)); printf '.'               # visible progress: a dot a try, the seconds every 5
    [ $((n % 5)) != 0 ] || printf ' %s s ' "$((SECONDS - start))"
  done
}

caddy_log_excerpt() {  # Caddy's certificate errors (the "error" field of its JSON log)
  $SUDO journalctl -u agentkennel-caddy.service --no-pager -o cat -n 300 2>/dev/null \
    | sed -n '/"level":"error"/{s/.*"error":"//;s/"[,}].*//;s/\\"/"/g;p;}' \
    | awk '!seen[$0]++' | tail -n 3 | cut -c1-300 || true
}

# the services with SITE; for a trusted certificate, wait for it — and when none comes,
# HTTPS with a self-signed certificate on the dashboard port instead
bring_up() {
  write_record
  install_services
  wait_healthy
  case "$SITE" in :*|https://*) return 0 ;; esac
  wait_cert && return 0
  CERT_LOG="$(caddy_log_excerpt)"
  CERT_NAME="${SITE%:*}"
  say "No certificate for $CERT_NAME after $CERT_WAIT s — switching to HTTPS with a self-signed certificate on :$PORT."
  if ! port_free "$PORT"; then
    die "no certificate for $CERT_NAME after $CERT_WAIT s, and the fallback port $PORT is busy (another program listens on it). Open ports $HTTP_PORT/$HTTPS_PORT in the firewall and run install.sh --https again, or free port $PORT and run the installer again."
  fi
  SITE="https://:$PORT" WHY=cert
  write_record
  CHANGED_UNITS=()
  install_services
  wait_healthy
}

wait_healthy() {
  local url code i k=()
  case "$SITE" in
    :*) url="http://127.0.0.1:$PORT/login" ;;
    https://*) url="https://127.0.0.1:${SITE##*:}/login"; k=(-k) ;;   # self-signed
    *) url="http://127.0.0.1:$HTTP_PORT/" ;;          # Caddy's redirect to https
  esac
  for i in $(seq 1 45); do
    code="$(curl -s "${k[@]}" -o /dev/null -w '%{http_code}' --max-time 3 "$url" || true)"
    case "$code" in 200|301|302|308|403) return 0 ;; esac   # 403: no password yet
    sleep 1
  done
  $SUDO systemctl --no-pager status $RUN_UNITS | tail -n 40 >&2 || true
  die "the dashboard did not answer on $url. Logs: sudo journalctl -u 'agentkennel-*' -n 50"
}

firewall_hint() {
  local p="$1"
  if command -v ufw >/dev/null 2>&1 && $SUDO ufw status 2>/dev/null | grep -q "Status: active"; then
    $SUDO ufw status 2>/dev/null | grep -qE "^$p(/tcp)?[[:space:]]+ALLOW" \
      || say "firewall: ufw is on and port $p is not open — sudo ufw allow $p/tcp"
  fi
}

# what the dashboard's security is and why, in plain words — one paragraph per case
explain_mode() {
  local url me="${DIR:-~/agentkennel}/install.sh" p80="port $HTTP_PORT"
  url="$(dashboard_url)"
  case "$SITE" in
    :*)
      if [ "$WHY" = requested ]; then
        say "HTTP only, as requested (--http). Dashboard: $url"
      else
        say "HTTP only (you chose --http at the last install). Dashboard: $url"
      fi
      say "WARNING: no encryption — your password travels unencrypted and can be read on the way."
      say "Consider $me --https (a free certificate, no domain needed)." ;;
    https://*)
      case "$WHY" in
        port80)
          say "HTTPS with a self-signed certificate: $p80 is taken, so Let's Encrypt can't check this server." ;;
        cert)
          say "No trusted certificate: Let's Encrypt couldn't reach this server on port $HTTP_PORT within $CERT_WAIT s —"
          say "usually the cloud firewall / security group blocks ports $HTTP_PORT and $HTTPS_PORT$(case "${CERT_NAME:-}" in *.sslip.io|"") ;; *) printf ' (or %s does not point to this server yet)' "$CERT_NAME" ;; esac)."
          if [ -n "$CERT_LOG" ]; then
            say "Caddy log (last lines):"
            printf '%s\n' "$CERT_LOG" | sed 's/^/  /'
          fi ;;
        noip)
          say "No trusted certificate: couldn't find this server's public IPv4 address, so there is no"
          say "<ip>.sslip.io name to get one for. With a domain pointing here: $me --https your-domain.com" ;;
        *)
          say "HTTPS with a self-signed certificate (kept from the last install)." ;;
      esac
      say "Dashboard: $url — HTTPS with a self-signed certificate: your browser will warn once"
      say "('not secure / certificate not trusted') — continue anyway; the connection and your password are still encrypted."
      case "$WHY" in
        port80) say "For a trusted certificate free $p80 (it's used by ${BUSY_BY:-another program}) and run $me --https" ;;
        cert)   say "For a trusted certificate open ports $HTTP_PORT and $HTTPS_PORT, then run $me --https" ;;
        noip)   ;;
        *)      say "For a trusted certificate (ports $HTTP_PORT and $HTTPS_PORT free and open) run $me --https" ;;
      esac ;;
    *)
      if [ "${AGENTKENNEL_TLS_INTERNAL:-${AGENTDECK_TLS_INTERNAL:-}}" = 1 ]; then
        say "Dashboard: $url — HTTPS is on (certificate from Caddy's internal test CA,"
        say "AGENTKENNEL_TLS_INTERNAL=1: browsers will warn). Plain http is off."
      else
        say "Dashboard: $url — HTTPS is on (free certificate from Let's Encrypt for ${SITE%:*},"
        say "renewed automatically). Plain http is off, so your password never travels unencrypted."
      fi
      if [ "${SITE##*:}" != "$SITE" ]; then
        say "Port $HTTPS_PORT is used by ${BUSY_BY:-another program}, so the dashboard is on port ${SITE##*:};"
        say "port $HTTP_PORT answers Let's Encrypt and redirects to it."
      fi ;;
  esac
}

reset_password() {  # forgot the password: a new one-time link; the old password and sign-ins stop working
  # the folder: this script's own clone (~/agentkennel/install.sh), else the install record /
  # AGENTKENNEL_DIR / the default — DIR itself is only set later, by get_repo
  local d link
  d="${DIR:-}"; [ -n "$d" ] || d="$(self_dir)"; [ -n "$d" ] || d="$(install_dir)"
  [ -f "$d/status_server.py" ] || die "no AgentKennel in $d (AGENTKENNEL_DIR says where it is)"
  link="$(cd "$d" && AGENTKENNEL_PASSFILE="$d/.sessions/.dashpass" \
    AGENTKENNEL_AUTH_SECRET="$d/.sessions/.agents_auth_secret" \
    python3 status_server.py --reset-password)" || die "could not reset the password"
  say "Password reset: the old one and every signed-in browser no longer work."
  say "Set a new password at this one-time link (it works for 24 hours — keep it private):"
  say "  $(dashboard_url)$link"
}

setup_link() {  # the first-run link's path (/login?setup=…), empty once a password is set
  (cd "$DIR" && AGENTKENNEL_PASSFILE="$DIR/.sessions/.dashpass" \
    AGENTKENNEL_AUTH_SECRET="$DIR/.sessions/.agents_auth_secret" \
    python3 status_server.py --setup-link 2>/dev/null) || true
}

finish() {
  local link
  link="$(setup_link)"
  echo
  say "AgentKennel is running:  $(dashboard_url)"
  explain_mode
  if [ -n "$link" ]; then
    say "  1. Set your password at this one-time link (it works for 24 hours — keep it private):"
    say "       $(dashboard_url)$link"
  else
    say "  1. Open it and sign in with your password."
  fi
  say "  2. Open the \"Getting started\" terminal it made (or press + New) and sign in to Claude"
  say "     once: pick how to log in (Pro/Max subscription or API key), open the link it"
  say "     prints, paste the code back. Every terminal reuses the login."
  [ -n "$WORKDIR" ] || resolve_workdir
  say "  New terminals open in ${WORKDIR/#$HOME/\~} (set AGENTKENNEL_WORKDIR to change)"
  case "$SITE" in
    :*|https://*) firewall_hint "$PORT"
      say "  The link uses port $PORT. If it doesn't open: allow TCP $PORT in your cloud provider's"
      say "  firewall / security group (the cloud panel, not only on this machine)." ;;
    *:*) firewall_hint "$HTTP_PORT"; firewall_hint "${SITE##*:}" ;;
    *) firewall_hint "$HTTP_PORT"; firewall_hint "$HTTPS_PORT" ;;
  esac
  if [ "$TELEGRAM" = 1 ]; then
    say "  Telegram: in the dashboard open Telegram (/telegram), paste your bot token from"
    say "  @BotFather there — the installer never handles the token."
  fi
  guests_note
  AGENTKENNEL_DIR="$DIR" ports_note
  echo
  say "Agents run as $(id -un) with full access to this machine (sudo included)."
  say "Status: systemctl status 'agentkennel-*' · logs: journalctl -u agentkennel-status -f"
  say "The agents' tmux server is their own: TMUX_TMPDIR=$DIR/$TMUX_SUBDIR tmux ls"
  say "Update: run the same command again · remove: $DIR/install.sh --uninstall"
}

uninstall() {
  local u dir tdir purge_dir=""
  dir="$(conf_get DIR)"
  for u in agentkennel-status.service agentdeck-status.service; do   # agentdeck-: compat
    if [ -z "$dir" ] && [ -f "$SYSTEMD_DIR/$u" ]; then
      dir="$(sed -n 's/^WorkingDirectory=//p' "$SYSTEMD_DIR/$u" | head -n 1)"
    fi
  done
  [ "$PURGE" = 1 ] && purge_dir="$(purge_target)"
  step "Stopping and removing the services"
  for u in $UNITS $OLD_UNITS; do      # OLD_UNITS: an install from before v2.1.0
    $SUDO systemctl disable --now -q "$u" 2>/dev/null || true
    if [ -e "$SYSTEMD_DIR/$u" ]; then $SUDO rm -f "$SYSTEMD_DIR/$u"; fi
  done
  $SUDO systemctl daemon-reload || true
  $SUDO systemctl reset-failed 'agentkennel-*' 'agentdeck-*' 2>/dev/null || true
  # the agents' own tmux server (KillMode=process kept it through the stop) — it lives in
  # the recorded TMUX_TMPDIR, so no other tmux server of this user is ever touched
  tdir="$(conf_get TMUX_TMPDIR)"
  case "$tdir" in
    /*/"$TMUX_SUBDIR")
      if [ -d "$tdir" ]; then
        TMUX_TMPDIR="$tdir" tmux kill-server 2>/dev/null || true
        say "stopped the agents' tmux server ($tdir)"
      fi ;;
  esac
  local args=()
  if [ -n "$dir" ] && [ -f "$dir/hooks/install_guards.py" ] && [ -d "$HOME/.claude" ]; then
    if [ -f "$dir/hooks/remove_guards.py" ]; then       # from v2.10.1: CLAUDE.md too
      args=(--claude-md "$HOME/.claude/CLAUDE.md" --backup-dir "$(dirname "$CONF_FILE")/claude-before")
    fi
    if python3 "$dir/hooks/install_guards.py" --settings "$HOME/.claude/settings.json" \
      --hooks-dir "$dir/hooks" --remove "${args[@]}"; then
      say "taken out of ~/.claude: the hooks in settings.json${args:+ and the rules in CLAUDE.md}"
    else
      warn "could not take the hooks out of ~/.claude/settings.json; look for $dir/hooks in it"
    fi
  fi
  if [ "$PURGE" = 1 ]; then
    step "Deleting AgentKennel's files"
    if [ -n "$purge_dir" ]; then
      rm -rf -- "$purge_dir"; say "deleted $purge_dir"
      rm -f -- "$CONF_FILE" "$OLD_CONF_FILE"
    fi
    say "kept: ttyd, Caddy, Node.js, Claude Code and your Claude login in ~/.claude"
  else
    say "kept: ${dir:-the AgentKennel folder} with your terminals, task board and password — --uninstall --purge deletes them"
  fi
  say "AgentKennel services removed."
}

main() {
  parse_args "$@"
  # piped or run as a lone file, the installer goes on from the code it fetched: the first
  # three steps run again there (they set things up), but are not printed twice
  if [ "${AGENTKENNEL_REEXEC:-}" = 1 ]; then QUIET=1; fi
  step "Checking this machine"
  preflight
  say "OK: $OS on $ARCH, user $(id -un)"
  if [ "$CHECK" = 1 ]; then say "preflight ok — nothing was changed"; return 0; fi
  [ "$UNINSTALL" = 1 ] && { uninstall; return 0; }
  [ "$RESET_PW" = 1 ] && { reset_password; return 0; }
  trap 'on_error $LINENO "$BASH_COMMAND"' ERR

  step "System packages (apt)"
  apt_install tmux python3 git curl ca-certificates procps uuid-runtime openssl gnupg iproute2 tar

  step "AgentKennel code"
  local was_piped=0; [ -z "$(self_dir)" ] && was_piped=1
  get_repo
  if [ "$was_piped" = 1 ] && [ -z "${AGENTKENNEL_REEXEC:-${AGENTDECK_REEXEC:-}}" ]; then
    # continue with the installer from the code just fetched (always the matching version)
    AGENTKENNEL_GUESTS="$GUESTS" AGENTKENNEL_REEXEC=1 exec bash "$DIR/install.sh" "${ARGS[@]}" </dev/null
  fi
  QUIET=0
  mkdir -p "$DIR/.sessions"

  step "ttyd (terminals in the browser)"
  install_ttyd
  step "Caddy (proxy, login, HTTPS)"
  install_caddy
  step "Node.js"
  install_node
  step "Claude Code"
  install_claude
  if [ "$GUESTS" = 1 ]; then
    step "Docker (for guests' sandboxes)"
    install_guests_prereqs
  fi

  step "Data folder + guard hooks"
  prepare_data
  install_guards

  step "systemd services"
  bring_up
  finish
}

# tests source the functions only (tests/test_install_sh.py, always on a copy)
[ "${AGENTKENNEL_SOURCE_ONLY:-${AGENTDECK_SOURCE_ONLY:-}}" = 1 ] && return 0 2>/dev/null
main "$@" </dev/null
