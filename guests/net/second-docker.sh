#!/usr/bin/env bash
# A second Docker for guests' sandboxes only (docs/guests-off-root.md, step 2): root inside is user
# 1000000 on the server. The server's own Docker is not restarted and none of its networks, rules or
# containers change. guests/install.sh --second-docker runs this; again is safe.
#   sudo net/second-docker.sh            install and start
#   sudo net/second-docker.sh --remove   stop and disable it (its storage stays)
set -euo pipefail
cd "$(dirname "$0")"; SOCK=/run/docker-guests.sock; FIRST=1000000; COUNT=1000000; WHO=agentguests
if [ "${1:-}" = --remove ]; then systemctl disable --now docker-guests-fw.timer docker-guests; echo "stopped; /var/lib/docker-guests stays"; exit 0; fi
id $WHO >/dev/null 2>&1 || useradd -r -M -s /usr/sbin/nologin $WHO
for f in /etc/subuid /etc/subgid; do
  touch $f
  if awk -F: -v w=$WHO -v a=$FIRST -v n=$COUNT '$1!=w && $2<a+n && $2+$3>a {bad=1} END {exit !bad}' $f; then
    echo "somebody else has numbers from $FIRST in $f" >&2; exit 1; fi
  grep -q "^$WHO:" $f || echo "$WHO:$FIRST:$COUNT" >> $f
done
install -d -m 755 /etc/docker
cat > /etc/docker/guests.json <<J
{
  "hosts": ["unix://$SOCK"], "data-root": "/var/lib/docker-guests", "exec-root": "/run/docker-guests",
  "pidfile": "/run/docker-guests.pid", "containerd-namespace": "guests", "containerd-plugins-namespace": "guests-plugins",
  "userns-remap": "$WHO", "bridge": "br-guests0", "iptables": false, "ip6tables": false, "ip-forward": false,
  "storage-driver": "overlay2", "features": {"containerd-snapshotter": false},
  "log-driver": "json-file", "log-opts": {"max-size": "10m", "max-file": "3"}
}
J
install -m 755 docker-guests-fw.sh /usr/local/sbin/docker-guests-fw
cat > /etc/systemd/system/docker-guests.service <<U
[Unit]
Description=Docker for guests' sandboxes only (root inside is an ordinary number outside)
After=network-online.target containerd.service docker.service sbx-firewall.service
Requires=containerd.service
Wants=network-online.target sbx-firewall.service

[Service]
Type=notify
# a bridge of its own: with "bridge": "none" dockerd deletes docker0, the first Docker's
ExecStartPre=/bin/sh -c "ip link show br-guests0 >/dev/null 2>&1 || { ip link add br-guests0 type bridge && ip addr add 172.31.252.1/24 dev br-guests0 && ip link set br-guests0 up; }"
# the rules first: a guest never runs without them
ExecStartPre=/usr/local/sbin/docker-guests-fw
ExecStart=/usr/bin/dockerd --config-file /etc/docker/guests.json --containerd=/run/containerd/containerd.sock
Restart=always
RestartSec=2
LimitNOFILE=1048576
TasksMax=infinity
Delegate=yes
KillMode=process
OOMScoreAdjust=-500

[Install]
WantedBy=multi-user.target
U
cat > /etc/systemd/system/docker-guests-fw.service <<U
[Unit]
Description=Firewall of the guests' second Docker (re-applied by the timer)
After=sbx-firewall.service
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/docker-guests-fw
U
cat > /etc/systemd/system/docker-guests-fw.timer <<U
[Unit]
Description=Every 2 minutes: the firewall of the guests' second Docker
[Timer]
OnBootSec=2min
OnUnitActiveSec=2min
[Install]
WantedBy=timers.target
U
systemctl daemon-reload; systemctl enable -q docker-guests; systemctl enable -q --now docker-guests-fw.timer
systemctl is-active -q docker-guests || systemctl start docker-guests
D="docker -H unix://$SOCK"
$D network inspect sbx >/dev/null 2>&1 || $D network create --driver bridge --subnet 172.31.251.0/24 --gateway 172.31.251.1 \
  -o com.docker.network.bridge.name=br-sbx2 -o com.docker.network.bridge.enable_icc=false sbx >/dev/null
$D info --format 'second Docker: {{.ServerVersion}}, storage {{.DockerRootDir}}, {{.SecurityOptions}}'
