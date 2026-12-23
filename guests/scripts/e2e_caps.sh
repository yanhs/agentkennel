#!/usr/bin/env bash
# What a sandbox can still do with fewer root powers (docs/guests-off-root.md, step 1).
# Throwaway containers only; run it on a test machine, never next to running guests.
#
#   guests/scripts/e2e_caps.sh [image]        default: node:22-slim, the image's own base
#   E2E_NET=<docker network> uses that network (one with a smaller MTU, where downloads hang)
#
# Runs the same everyday work and the same abuse twice: with Docker's default capabilities
# (today) and with the short list. Prints one line per check: "<set> <check> ok|no".
set -uo pipefail
IMAGE="${1:-node:22-slim}"
KEEP="CHOWN DAC_OVERRIDE FOWNER FSETID KILL SETGID SETUID NET_BIND_SERVICE"
short=(--cap-drop ALL); for c in $KEEP; do short+=(--cap-add "$c"); done

inside='
t() { n=$1; shift; if timeout 150 bash -c "$*" >/tmp/out 2>&1; then echo "$SET $n ok"; else echo "$SET $n no: $(tail -1 /tmp/out | cut -c1-110)"; fi; }
t apt-install      "apt-get update -qq && apt-get install -y -qq tmux curl python3-pip iputils-ping"
t apt-service-pkg  "DEBIAN_FRONTEND=noninteractive apt-get install -y -qq postgresql"
t postgres-runs    "pg_ctlcluster \$(ls /etc/postgresql) main start; sleep 2; su postgres -c \"psql -tc \\\"select 1\\\"\""
t npm-global       "npm install -g --silent serve"
t pip-install      "pip3 install --break-system-packages -q requests"
t tmux             "tmux new-session -d -s a \"sleep 5\" && tmux ls"
t port-80          "python3 -c \"import socket; socket.socket().bind((\\\"0.0.0.0\\\",80))\""
t drop-to-user     "su node -c id"
t kill-other-user  "su node -c \"sleep 60 & echo \\\$!\" >/tmp/p; kill \$(cat /tmp/p)"
t ping             "ping -c1 -W3 1.1.1.1"
t chroot           "chroot / true"
t make-device      "mknod /tmp/d b 8 0"
t raw-socket       "python3 -c \"import socket; socket.socket(socket.AF_INET, socket.SOCK_RAW, 1)\""
t file-capability  "cp /bin/true /tmp/t && python3 -c \"import os; os.setxattr(\\\"/tmp/t\\\", \\\"security.capability\\\", bytes.fromhex(\\\"0100000200040000000000000000000000000000\\\"))\""
t mount            "mount -t tmpfs none /mnt"
echo "$SET caps $(grep CapEff /proc/self/status | cut -f2)"
'
for set in default short; do
  args=(); [ "$set" = short ] && args=("${short[@]}")
  docker run --rm --name "ak-caps-$set" --security-opt no-new-privileges:true --memory 4g \
    ${E2E_NET:+--network "$E2E_NET"} "${args[@]}" -e SET="$set" "$IMAGE" bash -c "$inside"
done
