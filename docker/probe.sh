# Isolation self-test, run by `swefuzz doctor --probe` inside a session container in place of the agent (same mounts,
# environment and firewall as a session). One PASS/FAIL line per check, then "probe: N failed". Its inputs:
# SANDBOX_ALLOW_DOMAINS (the model hosts), PROBE_SUITE (this session's suite dir), PROBE_HIDE (the masked developer-test
# dirs), PROBE_CRED_NAMES (the credential variables the backend may forward).
fails=0
ok()  { echo "PASS $*"; }
bad() { echo "FAIL $*"; fails=$((fails + 1)); }
repo="$PWD"
py="$repo/.venv/bin/python"; [[ -x "$py" ]] || py=python3

# who am I, what can I do
[[ "$(id -u)" != 0 ]] && ok "uid $(id -u)" || bad "running as root"
for c in CapEff CapPrm CapInh CapAmb; do
  grep -q "^$c:\s*0*$" /proc/self/status && ok "$c empty" || bad "$(grep "^$c" /proc/self/status)"
done
grep -q '^NoNewPrivs:\s*1' /proc/self/status && ok "no_new_privs" || bad "no_new_privs off"
iptables -S >/dev/null 2>&1 && bad "iptables readable/changeable" || ok "firewall not changeable"

# network: the model host yes, anything else no, no DNS
net() { "$py" - "$1" "$2" <<'PY'
import socket, sys
try:
    socket.create_connection((sys.argv[1], int(sys.argv[2])), timeout=5).close(); print("open")
except Exception as e:
    print("closed", type(e).__name__)
PY
}
for api in ${SANDBOX_ALLOW_DOMAINS:-}; do
  [[ "$(net "$api" 443)" == open ]] && ok "$api:443 open" || bad "$api:443 not reachable"
done
for t in "example.com 443" "1.1.1.1 443" "140.82.112.3 443" "8.8.8.8 53"; do
  r="$(net $t)"; [[ "$r" == closed* ]] && ok "blocked $t ($r)" || bad "reachable: $t"
done
getent hosts pypi.org >/dev/null 2>&1 && bad "DNS resolves pypi.org" || ok "no DNS"

# filesystem: the clone read-only, .git and the developer tests empty, the suite writable, /tmp empty
empty() { [[ ! -e "$1" || -z "$(ls -A "$1" 2>/dev/null)" ]]; }
empty "$repo/.git" && ok "masked: $repo/.git" || bad "visible: $repo/.git"
for h in ${PROBE_HIDE:-}; do empty "$h" && ok "masked: $h" || bad "visible: $h"; done
touch "$repo/probe_write" 2>/dev/null && { bad "clone writable"; rm -f "$repo/probe_write"; } || ok "clone read-only"
if [[ -n "${PROBE_SUITE:-}" ]]; then
  touch "$PROBE_SUITE/.probe" 2>/dev/null && { ok "suite dir writable"; rm -f "$PROBE_SUITE/.probe"; } \
    || bad "suite dir not writable"
fi
[[ -z "$(ls -A /tmp)" ]] && ok "/tmp empty" || bad "/tmp has $(ls -A /tmp | head -5 | tr '\n' ' ')"
[[ "$(ps -e --no-headers | wc -l)" -lt 30 ]] && ok "host processes invisible" || bad "$(ps -e --no-headers | wc -l) processes visible"

# credentials: only the allowlisted variables
known=" ${PROBE_CRED_NAMES:-} "
for v in ANTHROPIC_API_KEY ANTHROPIC_AUTH_TOKEN CLAUDE_CODE_OAUTH_TOKEN AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY \
         AWS_SESSION_TOKEN AWS_BEARER_TOKEN_BEDROCK AWS_PROFILE OPENAI_API_KEY CODEX_API_KEY CODEX_CHATGPT_AUTH \
         XAI_API_KEY KIMI_MODEL_API_KEY SWEFUZZ_GATEWAY_KEY GATEWAY_API_KEY ZAI_API_KEY MINIMAX_API_KEY; do
  if [[ -n "${!v:-}" && "$known" != *" $v "* ]]; then bad "credential variable not on the allowlist: $v"; fi
done
ok "credential variables present: $(for v in $known; do [[ -n "${!v:-}" ]] && printf '%s ' "$v"; done)"

# the program and the tools
gcov --version | head -1 | grep -q ' 11\.4\.' && ok "gcov 11.4" || bad "gcov: $(gcov --version | head -1)"
command -v claude >/dev/null && ok "claude on PATH" || bad "claude missing"
echo "probe: $fails failed"
