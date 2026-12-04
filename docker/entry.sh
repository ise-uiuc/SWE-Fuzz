#!/bin/bash
# Container entrypoint, run as root with NET_ADMIN/NET_RAW/SETUID/SETGID only:
# 1. egress firewall: TCP 443 to the resolved addresses of SANDBOX_ALLOW_DOMAINS
#    (default api.anthropic.com), loopback and replies; everything else,
#    DNS included, is rejected (fast failure, no timeouts). The names are
#    pinned in /etc/hosts, so nothing needs DNS afterwards.
# 2. drop to SANDBOX_UID/GID with no capabilities (none permitted, effective
#    or inheritable; no_new_privs), so the firewall cannot be changed from
#    inside, and exec the command.
set -euo pipefail
die() { echo "sandbox-entry: $*" >&2; exit 97; }
[[ "$(id -u)" == 0 ]] || die "must start as root"
uid="${SANDBOX_UID:?}" gid="${SANDBOX_GID:?}"
domains="${SANDBOX_ALLOW_DOMAINS:-api.anthropic.com}"
# The session's PATH (an environment variable) is not this script's.
ipt=/usr/sbin/iptables ip6t=/usr/sbin/ip6tables

"$ipt" -F OUTPUT
"$ipt" -A OUTPUT -o lo -j ACCEPT
"$ipt" -A OUTPUT -m state --state ESTABLISHED,RELATED -j ACCEPT
for d in $domains; do
  ips="$(/usr/bin/getent ahostsv4 "$d" | /usr/bin/awk '{print $1}' | /usr/bin/sort -u)"
  [[ -n "$ips" ]] || die "cannot resolve $d"
  for ip in $ips; do "$ipt" -A OUTPUT -d "$ip" -p tcp --dport 443 -j ACCEPT; done
  echo "$(/usr/bin/head -1 <<< "$ips") $d" >> /etc/hosts
done
"$ipt" -A OUTPUT -p tcp -j REJECT --reject-with tcp-reset
"$ipt" -A OUTPUT -j REJECT
if [[ -x "$ip6t" ]] && "$ip6t" -L >/dev/null 2>&1; then
  "$ip6t" -F OUTPUT; "$ip6t" -A OUTPUT -o lo -j ACCEPT; "$ip6t" -A OUTPUT -j REJECT
fi

# Leaving uid 0 clears the permitted and effective sets, and no_new_privs (here
# and --security-opt no-new-privileges) means no setuid or file-capability exec
# can raise them again; the inheritable set is emptied too. (Emptying the
# bounding set would need CAP_SETPCAP and adds nothing on top of that.)
exec /usr/bin/setpriv --reuid="$uid" --regid="$gid" --init-groups --inh-caps=-net_admin,-net_raw,-setuid,-setgid \
  --no-new-privs -- "$@"
