#!/usr/bin/env bash
# Narrowly scoped, idempotent DOCKER-USER restrictions for the A3 physical
# MQTT broker (supa-mqtt-a3-physical).
#
# Policy: NEW inbound TCP to the published broker address/port is allowed only
# when it arrives on the LAN interface from the LAN source subnet; every other
# NEW connection to that publication is dropped. ESTABLISHED/RELATED return
# traffic is preserved. Unrelated Docker services and their rules are untouched.
#
# Requires root (CAP_NET_ADMIN). It never flushes a chain and never changes the
# global forwarding policy.
#
# Backend note: this uses the `iptables` command, which MUST resolve to the same
# backend Docker uses (on this host: nf_tables; Docker 29 default). If Docker is
# configured for the legacy backend, set A3_BROKER_IPTABLES=iptables-legacy so
# the rules land in the ruleset Docker actually consults.
#
# Usage:
#   broker-firewall.sh apply    # insert/refresh rules (idempotent, verifies result)
#   broker-firewall.sh remove   # delete only these rules
#   broker-firewall.sh status   # show DOCKER-USER with counters
#
# Overridable (all have safe defaults):
#   A3_BROKER_IPTABLES  iptables        (must match Docker's backend)
#   A3_BROKER_BIND_IP   192.168.1.8
#   A3_BROKER_BIND_IF   wlan0
#   A3_BROKER_LAN_CIDR  192.168.1.0/24
#   A3_BROKER_PORT      18883
set -Eeuo pipefail

CHAIN="DOCKER-USER"
IPTABLES_BIN="${A3_BROKER_IPTABLES:-iptables}"
BIND_IP="${A3_BROKER_BIND_IP:-192.168.1.8}"
BIND_IF="${A3_BROKER_BIND_IF:-wlan0}"
LAN_CIDR="${A3_BROKER_LAN_CIDR:-192.168.1.0/24}"
PORT="${A3_BROKER_PORT:-18883}"
TAG="supa-a3-broker"

fail() { echo "ERROR: $*" >&2; exit 1; }
need() { command -v "$1" >/dev/null 2>&1 || fail "missing command: $1"; }
ipt() { "$IPTABLES_BIN" "$@"; }

# Exact rule specs. Order applied top-down: established -> allow -> drop.
read -r -a R_EST <<<"-m conntrack --ctstate ESTABLISHED,RELATED -m comment --comment ${TAG}:est -j RETURN"
read -r -a R_ALLOW <<<"-p tcp -m conntrack --ctorigdst ${BIND_IP} --ctorigdstport ${PORT} -i ${BIND_IF} -s ${LAN_CIDR} -m conntrack --ctstate NEW -m comment --comment ${TAG}:allow -j RETURN"
read -r -a R_DROP <<<"-p tcp -m conntrack --ctorigdst ${BIND_IP} --ctorigdstport ${PORT} -m conntrack --ctstate NEW -m comment --comment ${TAG}:drop -j DROP"

ensure_chain() {
  ipt -n -L "$CHAIN" >/dev/null 2>&1 || ipt -N "$CHAIN"
  # Guarantee a terminal RETURN exists so DOCKER-USER never captures unrelated traffic.
  if ! ipt -C "$CHAIN" -j RETURN 2>/dev/null; then
    ipt -A "$CHAIN" -j RETURN
  fi
}

del_rule() { while ipt -C "$CHAIN" "$@" 2>/dev/null; do ipt -D "$CHAIN" "$@"; done; }

verify() {
  local count first
  count="$(ipt -S "$CHAIN" | awk -v t="${TAG}:" 'index($0,t){n++} END{print n+0}')"
  [[ "$count" -eq 3 ]] || fail "expected exactly 3 ${TAG} rules, found ${count}"
  ipt -C "$CHAIN" "${R_EST[@]}" || fail "missing ${TAG}:est rule"
  ipt -C "$CHAIN" "${R_ALLOW[@]}" || fail "missing ${TAG}:allow rule"
  ipt -C "$CHAIN" "${R_DROP[@]}" || fail "missing ${TAG}:drop rule"
  first="$(ipt -S "$CHAIN" | sed -n '2p')"
  [[ "$first" == *"${TAG}:est"* ]] || fail "rule order wrong: ${TAG}:est must be first"
}

apply() {
  need "$IPTABLES_BIN"
  if ! "$IPTABLES_BIN" --version 2>/dev/null | grep -q nf_tables; then
    echo "WARNING: ${IPTABLES_BIN} is not using the nf_tables backend; if Docker uses nf_tables the rules will not take effect. Set A3_BROKER_IPTABLES to match Docker." >&2
  fi
  ensure_chain
  # Remove any prior copy (idempotent refresh), then insert in final order.
  del_rule "${R_EST[@]}"; del_rule "${R_ALLOW[@]}"; del_rule "${R_DROP[@]}"
  ipt -I "$CHAIN" 1 "${R_DROP[@]}"
  ipt -I "$CHAIN" 1 "${R_ALLOW[@]}"
  ipt -I "$CHAIN" 1 "${R_EST[@]}"
  verify
  echo "Applied and verified ${TAG} rules to ${CHAIN} (ip=${BIND_IP} if=${BIND_IF} src=${LAN_CIDR} port=${PORT})."
}

remove() {
  need "$IPTABLES_BIN"
  if ipt -n -L "$CHAIN" >/dev/null 2>&1; then
    del_rule "${R_EST[@]}"; del_rule "${R_ALLOW[@]}"; del_rule "${R_DROP[@]}"
  fi
  echo "Removed ${TAG} rules from ${CHAIN}."
}

status() {
  need "$IPTABLES_BIN"
  echo "--- ${IPTABLES_BIN} -S ${CHAIN} ---"
  ipt -S "$CHAIN"
  echo "--- ${IPTABLES_BIN} -L ${CHAIN} -n -v --line-numbers ---"
  ipt -L "$CHAIN" -n -v --line-numbers
}

case "${1:-}" in
  apply) apply ;;
  remove) remove ;;
  status) status ;;
  *) echo "usage: $0 {apply|remove|status}" >&2; exit 2 ;;
esac
