#!/usr/bin/env bash
# Build the pinned image from docker/env.lock: docker/Dockerfile + docker/entry.sh + the claude binary of
# CLAUDE_VERSION (downloaded once into toolchain/cache/, checked against CLAUDE_SHA256). Tags
# swefuzz-sandbox:<ENV_NAME> (e1: the pinned environment of the paper's runs) and labels it with the sha256 of the
# recipe (Dockerfile + entry.sh), which `swefuzz doctor` compares. The image holds no credential.
#   docker/build.sh
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
root="$(dirname "$here")"
lock="$here/env.lock"
die() { echo "build.sh: $*" >&2; exit 1; }
lock_get() { sed -n "s/^$1=//p" "$lock" | tail -1; }
[[ -f "$lock" ]] || die "no $lock"
ver="$(lock_get CLAUDE_VERSION)" sum="$(lock_get CLAUDE_SHA256)" name="$(lock_get ENV_NAME)"
[[ -n "$ver" && -n "$sum" && -n "$name" ]] || die "incomplete $lock"
cache="${SWEFUZZ_TOOLCHAIN:-$root/toolchain}/cache"; mkdir -p "$cache"
bin="$cache/claude-$ver"
if [[ ! -f "$bin" ]] || ! echo "$sum  $bin" | sha256sum -c --quiet - 2>/dev/null; then
  echo "==> claude $ver: download" >&2
  curl -fsSL "https://downloads.claude.ai/claude-code-releases/$ver/linux-x64/claude" -o "$bin.part"
  echo "$sum  $bin.part" | sha256sum -c --quiet - || die "claude $ver: checksum mismatch"
  mv "$bin.part" "$bin"
fi
ca=/etc/ssl/certs/ca-certificates.crt
[[ -s "$ca" ]] || die "no CA bundle at $ca (needed to bootstrap apt over https in the image build)"
ctx="$(mktemp -d "${TMPDIR:-/tmp}/sandbox-build.XXXXXX")"
trap 'rm -rf "$ctx"' EXIT
cp "$here/Dockerfile" "$here/entry.sh" "$ctx/"
cp "$bin" "$ctx/claude"; chmod 755 "$ctx/claude"
cp "$ca" "$ctx/ca-bootstrap.crt"
tag="swefuzz-sandbox:$name"
recipe="$(cat "$here/Dockerfile" "$here/entry.sh" | sha256sum | cut -d' ' -f1)"
docker build --pull=false --label "swefuzz.recipe_sha256=$recipe" \
  --build-arg BASE_IMAGE="$(lock_get BASE_IMAGE)" --build-arg APT_SNAPSHOT="$(lock_get APT_SNAPSHOT)" \
  --build-arg GCC_VERSION="$(lock_get GCC_VERSION)" \
  --build-arg UID="$(id -u)" --build-arg GID="$(id -g)" --build-arg USER="$(id -un)" -t "$tag" "$ctx"
echo "built $tag (claude $ver)"
