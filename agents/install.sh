#!/usr/bin/env bash
# The pinned agent CLIs that live outside the image (docker/env.lock), each checked against its pins and made
# read-only under toolchain/ (SWEFUZZ_TOOLCHAIN, default <artifact>/toolchain: doctor and the sessions look there
# too); the sessions check them again before they start (swefuzz doctor shows them).
#   agents/install.sh codex SRC    Codex CLI CODEX_VERSION: SRC is the unpacked release (bin/codex,
#                                  bin/codex-code-mode-host, codex-path/rg), checked against CODEX_*SHA256
#   agents/install.sh kimi         node NODE_VERSION (nodejs.org tarball, NODE_SHA256) and Kimi Code KIMI_CODE_VERSION
#                                  (`npm pack`, KIMI_CODE_TGZ_SHA256), npm-installed, then patched to 600 s a command
#                                  (F-44; KIMI_CODE_MAIN_PATCHED_SHA256, KIMI_CODE_TREE_PATCHED_SHA256)
#   agents/install.sh grok [SRC]   Grok Build GROK_BUILD_VERSION: SRC or the release binary from x.ai, checked against
#                                  GROK_BUILD_TGZ_SHA256 and GROK_BUILD_TREE_SHA256
#   agents/install.sh              kimi, and codex / grok when SWEFUZZ_CODEX_SRC / SWEFUZZ_GROK_SRC are set
# Claude Code is in the image (docker/build.sh). SWEFUZZ_PYTHON: the interpreter of the tree hashes and the Kimi patch
# (`swefuzz setup env` passes the pinned CPython it installed first; default python3).
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
lock="$root/docker/env.lock"
tc="${SWEFUZZ_TOOLCHAIN:-$root/toolchain}"
die() { echo "install.sh: $*" >&2; exit 1; }
step() { echo "==> $*" >&2; }
lock_get() { sed -n "s/^$1=//p" "$lock" | tail -1; }
sha_ok() { printf '%s  %s\n' "$1" "$2" | sha256sum -c --quiet - >/dev/null 2>&1; }
py() { PYTHONPATH="$root" "${SWEFUZZ_PYTHON:-python3}" -m swefuzz.agents.kimi "$@"; }   # tree-hash, patch
settle() {   # DST TOP PIN [SKIP]: DST.part becomes DST once TOP's tree hashes to PIN
  local dst="$1" top="$2" pin="$3" got
  got="$(py tree-hash "$top" ${4:+--skip "$4"})" || die "tree-hash $top failed"
  [[ "$got" == "$pin" ]] || { chmod -R u+w "$dst.part"; rm -rf "$dst.part"; die "$top: tree sha256 $got is not $pin"; }
  chmod -R a-w "$dst.part" && mv "$dst.part" "$dst"
}
mkdir -p "$tc/cache"

codex() {
  local src="${1:-${SWEFUZZ_CODEX_SRC:-}}" v; v="$(lock_get CODEX_VERSION)"; local dst="$tc/codex-$v"
  [[ -n "$src" && -d "$src" ]] || die "codex SRC: the unpacked codex-$v (bin/, codex-path/)"
  check() { printf '%s  %s\n' "$(lock_get CODEX_SHA256)" "$1/bin/codex" "$(lock_get CODEX_HOST_SHA256)" \
    "$1/bin/codex-code-mode-host" "$(lock_get CODEX_RG_SHA256)" "$1/codex-path/rg" | sha256sum -c --quiet -; }
  check "$src" || die "codex $v in $src: checksum mismatch (CODEX_*SHA256)"
  if [[ ! -e "$dst" ]]; then
    rm -rf "$dst.part" && cp -R "$src" "$dst.part" && chmod -R a-w "$dst.part" && mv "$dst.part" "$dst"
  fi
  check "$dst" || die "$dst differs from the pins: remove it first"
  echo "codex $v: ready ($dst)" >&2
}

kimi() {
  local nv node tgz dist v pack dst
  nv="$(lock_get NODE_VERSION)"; node="$tc/node-v$nv"; tgz="node-v$nv-linux-x64.tar.xz"
  dist="${SWEFUZZ_NODE_DIST:-https://nodejs.org/dist}/v$nv"
  if [[ ! -e "$node" ]]; then
    step "node $nv -> $node"
    sha_ok "$(lock_get NODE_SHA256)" "$tc/cache/$tgz" || curl -fsSL --retry 3 -o "$tc/cache/$tgz" "$dist/$tgz"
    sha_ok "$(lock_get NODE_SHA256)" "$tc/cache/$tgz" || die "$tgz: sha256 is not NODE_SHA256"
    rm -rf "$node.part" && mkdir -p "$node.part" && tar -xJf "$tc/cache/$tgz" -C "$node.part" --strip-components=1
    settle "$node" "$node.part" "$(lock_get NODE_TREE_SHA256)"
  fi
  v="$(lock_get KIMI_CODE_VERSION)"; dst="$tc/kimi-code-$v"; pack="$tc/cache/moonshot-ai-kimi-code-$v.tgz"
  if [[ ! -e "$dst" ]]; then
    step "Kimi Code $v -> $dst"
    export PATH="$node/bin:$PATH" npm_config_cache="$tc/cache/npm" npm_config_update_notifier=false
    sha_ok "$(lock_get KIMI_CODE_TGZ_SHA256)" "$pack" || (cd "$tc/cache" && npm pack --silent "@moonshot-ai/kimi-code@$v" >/dev/null)
    sha_ok "$(lock_get KIMI_CODE_TGZ_SHA256)" "$pack" || die "$pack: sha256 is not KIMI_CODE_TGZ_SHA256"
    rm -rf "$dst.part" && mkdir -p "$dst.part"
    printf '{\n  "dependencies": {\n    "@moonshot-ai/kimi-code": "file:%s"\n  }\n}\n' "$pack" > "$dst.part/package.json"
    (cd "$dst.part" && npm install --silent --ignore-scripts --omit=dev --no-audit --no-fund)
    [[ "$(py tree-hash "$dst.part/node_modules" --skip .package-lock.json)" == "$(lock_get KIMI_CODE_TREE_SHA256)" ]] \
      || { rm -rf "$dst.part"; die "npm's tree is not KIMI_CODE_TREE_SHA256"; }
    py patch "$dst.part" >&2
    sha_ok "$(lock_get KIMI_CODE_MAIN_PATCHED_SHA256)" "$dst.part/node_modules/@moonshot-ai/kimi-code/dist/main.mjs" \
      || { rm -rf "$dst.part"; die "patched main.mjs is not KIMI_CODE_MAIN_PATCHED_SHA256"; }
    settle "$dst" "$dst.part/node_modules" "$(lock_get KIMI_CODE_TREE_PATCHED_SHA256)" .package-lock.json
  fi
  echo "Kimi Code $v (patched): ready ($dst)" >&2
}

grok() {
  local v src dst; v="$(lock_get GROK_BUILD_VERSION)"; dst="$tc/grok-build-$v"
  src="${1:-${SWEFUZZ_GROK_SRC:-$tc/cache/grok-$v-linux-x86_64}}"
  [[ -f "$src" ]] || curl -fsSL --retry 3 -o "$src" "https://x.ai/cli/grok-$v-linux-x86_64"
  sha_ok "$(lock_get GROK_BUILD_TGZ_SHA256)" "$src" || die "$src: sha256 is not GROK_BUILD_TGZ_SHA256"
  if [[ ! -e "$dst" ]]; then
    rm -rf "$dst.part" && mkdir -p "$dst.part" && cp "$src" "$dst.part/grok" && chmod 555 "$dst.part/grok"
    settle "$dst" "$dst.part" "$(lock_get GROK_BUILD_TREE_SHA256)"
  fi
  echo "Grok Build $v: ready ($dst)" >&2
}

case "${1:-all}" in
  codex) codex "${2:-}" ;;
  kimi) kimi ;;
  grok) grok "${2:-}" ;;
  all) kimi; [[ -z "${SWEFUZZ_CODEX_SRC:-}" ]] || codex; [[ -z "${SWEFUZZ_GROK_SRC:-}" ]] || grok ;;
  *) die "usage: agents/install.sh [codex SRC | kimi | grok [SRC]]" ;;
esac
