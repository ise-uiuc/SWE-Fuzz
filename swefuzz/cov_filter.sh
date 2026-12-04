# The instrumentation filter (F-10). Sourced by swefuzz/target.py
# (Build.cov_flags): TARGET_REPO is the clone, $1 the conf's cov_source, $2 the instrumented copy's physical path.
# A directory or "." in cov_source: no filter (every object instrumented; collect scores cov_source by path).
# shellcheck shell=bash
cov_filter_regex() {
  local out="" e esc root
  root="$(printf '%s' "${2:-}" | sed 's/[.[\*^$()+?{|]/\\&/g')"
  for e in $1; do
    e="${e#./}"; e="${e%/}"
    esc="$(printf '%s' "$e" | sed 's/[.[\*^$()+?{|]/\\&/g')"
    [[ -d "$TARGET_REPO/$e" ]] && esc="$esc/"
    if [[ -n "$root" ]]; then esc="(^|^$root/)$esc"; else esc="^$esc"; fi
    out="${out:+$out;}$esc"
  done
  printf '%s' "$out"
}
cov_filter_flag() {
  local e
  [[ -n "$1" && "$1" != "." ]] || return 0
  for e in $1; do
    e="${e#./}"
    [[ "$e" == "." || "$e" == */ || -d "$TARGET_REPO/$e" ]] && return 0
  done
  printf "%s" "-fprofile-filter-files='$(cov_filter_regex "$1" "$2")'"
}
