#!/usr/bin/env bash
# Guest sandboxes' network: the docker network "sbx" (bridge br-sbx, 172.31.250.0/24,
# containers can't talk to each other) and the firewall around it. From a sandbox:
#   - to the host: ONLY the gates (Claude :8790, Telegram :8792, sites :8794) — no ssh,
#     no nginx, no databases, no 3x-ui, nothing else on the server;
#   - to private / internal ranges (other docker networks, Tailscale, link-local,
#     the cloud metadata address): dropped;
#   - to the internet: allowed, except outgoing mail on port 25 (21.12.2026).
# Idempotent — safe to run again any time (sbx-firewall.timer re-applies it).
# Needs root.
set -euo pipefail

NET=sbx
BR=br-sbx
SUBNET=172.31.250.0/24
GW=172.31.250.1
PORTS=8790,8792,8794

if ! docker network inspect "$NET" >/dev/null 2>&1; then
  docker network create --driver bridge --subnet "$SUBNET" --gateway "$GW" \
    -o com.docker.network.bridge.name="$BR" \
    -o com.docker.network.bridge.enable_icc=false "$NET" >/dev/null
  echo "created docker network $NET ($SUBNET, $BR, icc off)"
fi

# Both chains in one piece: emptied and filled line by line they were open for a moment at every run
# (a guest could reach the owner's private machines then, and what was opened stayed open).
#   SBX-IN:  sandbox -> the host itself
#   SBX-FWD: sandbox -> anything routed through the host. Outgoing mail (port 25) is dropped (owner,
#            21.12.2026): spam from the server's address would land abuse reports on the provider and
#            could get the server blocked; a guest who needs mail uses a provider's submission port
#            (587/465, with a login)
{
  echo "*filter"
  echo ":SBX-IN - [0:0]"
  echo ":SBX-FWD - [0:0]"
  echo "-A SBX-IN -p tcp -d $GW -m multiport --dports $PORTS -j ACCEPT"
  echo "-A SBX-IN -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT"
  echo "-A SBX-IN -j DROP"
  echo "-A SBX-FWD -m conntrack --ctstate ESTABLISHED,RELATED -j RETURN"
  for range in 10.0.0.0/8 172.16.0.0/12 192.168.0.0/16 100.64.0.0/10 169.254.0.0/16 \
               127.0.0.0/8 0.0.0.0/8 224.0.0.0/4 240.0.0.0/4; do
    echo "-A SBX-FWD -d $range -j DROP"
  done
  echo "-A SBX-FWD -p tcp --dport 25 -j DROP"
  echo "-A SBX-FWD -j RETURN"
  echo "COMMIT"
} | iptables-restore -w -n
iptables -C INPUT -i "$BR" -j SBX-IN 2>/dev/null || iptables -I INPUT 1 -i "$BR" -j SBX-IN
iptables -N DOCKER-USER 2>/dev/null || true
iptables -C DOCKER-USER -i "$BR" -j SBX-FWD 2>/dev/null || iptables -I DOCKER-USER 1 -i "$BR" -j SBX-FWD

echo "sbx firewall applied: host only $GW:{$PORTS}, private ranges dropped, mail port 25 dropped, internet open"
