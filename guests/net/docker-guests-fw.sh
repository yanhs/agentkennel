#!/usr/bin/env bash
# The firewall of the second Docker's sandbox network (br-sbx2, 172.31.251.0/24): the same rules as
# the first one's (net/sbx-firewall.sh makes SBX-IN and SBX-FWD), and what that Docker, which writes
# no rules itself, leaves to us: address translation, forwarding, guests apart from each other.
# Runs before the second Docker starts, and again any time. Needs root.
set -euo pipefail
BR=br-sbx2; NET=172.31.251.0/24
jump() { iptables -w -t "$1" -C "$2" "${@:3}" 2>/dev/null || iptables -w -t "$1" -I "$2" 1 "${@:3}"; }
iptables -w -nL SBX-IN >/dev/null; iptables -w -nL SBX-FWD >/dev/null      # none: no guests without them
echo 1 > /proc/sys/net/ipv4/ip_forward
modprobe br_netfilter                                                       # else guests see each other
echo 1 > /proc/sys/net/bridge/bridge-nf-call-iptables
# the whole chain at once: no moment without it, and always in this order
iptables-restore -w -n <<R
*filter
:SBX2-FWD - [0:0]
-A SBX2-FWD -i $BR -o $BR -j DROP
-A SBX2-FWD -i $BR -j SBX-FWD
-A SBX2-FWD -i $BR -j ACCEPT
-A SBX2-FWD -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
-A SBX2-FWD -j DROP
:SBX2-NONE - [0:0]
-A SBX2-NONE -j DROP
COMMIT
R
# the second Docker's own default bridge is for nobody
jump filter DOCKER-USER -o br-guests0 -j SBX2-NONE
jump filter DOCKER-USER -i br-guests0 -j SBX2-NONE
jump filter INPUT -i br-guests0 -j SBX2-NONE
jump filter DOCKER-USER -o $BR -j SBX2-FWD
jump filter DOCKER-USER -i $BR -j SBX2-FWD
jump filter INPUT -i $BR -j SBX-IN
jump nat POSTROUTING -s $NET ! -o $BR -j MASQUERADE
echo "second sandbox network: firewall applied"
