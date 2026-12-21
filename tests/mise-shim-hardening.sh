#!/usr/bin/env bash
# Behavioural regression test for the mise hardening in mise/config.toml
# (#126). The unit tests in tests/test_mise_node.py only pin the settings'
# text; this runs real shims, so an apt upgrade of mise that changes how the
# settings apply turns CI red instead of silently reopening the hole.
#
# Needs `mise` on PATH and network access (it downloads the pinned Node into
# a throwaway HOME). Never touches the caller's own mise state: HOME, the
# XDG dirs and every MISE_* variable are replaced for the duration.
#
# Usage: tests/mise-shim-hardening.sh
set -euo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
command -v mise >/dev/null || { echo "✖ mise not on PATH" >&2; exit 2; }

sandbox=$(mktemp -d)
trap 'rm -rf "$sandbox"' EXIT

# Fresh environment: drop any MISE_* the caller set, and point HOME at the
# sandbox, linking the global config exactly as install.py does.
while IFS= read -r v; do unset "$v"; done < <(compgen -e | grep '^MISE_' || true)
unset XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME XDG_STATE_HOME
export HOME="$sandbox/home"
mkdir -p "$HOME/.config/mise"
ln -s "$repo/mise/config.toml" "$HOME/.config/mise/config.toml"

shims="$HOME/.local/share/mise/shims"
installs="$HOME/.local/share/mise/installs/node"
fail=0
pass() { echo "✔ $1"; }
bad() { echo "✖ $1" >&2; fail=1; }

# A Node major that is neither the global pin nor installed.
global_major=$(sed -n 's/^node *= *"\([0-9]*\).*/\1/p' "$repo/mise/config.toml")
other=18
[ "$global_major" != "$other" ] || other=20

(cd "$HOME" && mise install --quiet)
global_v=$(cd "$HOME" && PATH="$shims:/usr/bin:/bin" node --version)
case "$global_v" in
  "v$global_major".*) pass "explicit mise install provides the global pin ($global_v)" ;;
  *) bad "global node is '$global_v', expected v$global_major.x" ;;
esac

# Ordinary pins must NOT be downloaded through a shim.
check_pin() { # name, file, content
  local dir="$sandbox/$1" out rc=0
  mkdir -p "$dir"
  printf '%s\n' "$3" >"$dir/$2"
  out=$(cd "$dir" && PATH="$shims:/usr/bin:/bin" node --version 2>&1) || rc=$?
  if compgen -G "$installs/$other*" >/dev/null; then
    bad "$1: shim downloaded node $other (auto-install is back on)"
    rm -rf "${installs:?}/${other:?}"*
  elif [ "$rc" -eq 0 ]; then
    bad "$1: shim succeeded ('$out') instead of reporting the missing version"
  elif ! grep -q "Tool not installed for shim" <<<"$out"; then
    bad "$1: unexpected failure: $out"
  else
    pass "$1: shim reports the missing node $other without downloading it"
  fi
}
check_pin tool-versions .tool-versions "nodejs $other"
check_pin mise-toml mise.toml "$(printf '[tools]\nnode = "%s"' "$other")"

# Idiomatic files stay ignored: the global pin wins.
mkdir -p "$sandbox/node-version" && echo "$other" >"$sandbox/node-version/.node-version"
v=$(cd "$sandbox/node-version" && PATH="$shims:/usr/bin:/bin" node --version 2>&1 || true)
[ "$v" = "$global_v" ] && pass ".node-version ignored (global $v)" \
  || bad ".node-version changed node to '$v'"

# Backend allowlist: third-party plugin backends refuse before any fetch.
for tool in asdf:mise-plugins/mise-poetry vfox:version-fox/vfox-nodejs npm:prettier; do
  out=$(cd "$HOME" && mise install --dry-run "$tool@latest" 2>&1 || true)
  if grep -q "not listed in enable_backends" <<<"$out"; then
    pass "${tool%%:*} backend blocked by enable_backends"
  else
    bad "${tool%%:*} backend not blocked: $out"
  fi
done

exit "$fail"
