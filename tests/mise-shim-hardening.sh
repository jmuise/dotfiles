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
# sandbox, linking the global config exactly as install.py does. Changing
# HOME is not enough on its own: mise also reads system config (/etc/mise),
# system installs, and every parent directory's project config, so redirect
# the first two into the sandbox and stop the search at its boundary.
while IFS= read -r v; do unset "$v"; done < <(compgen -e | grep '^MISE_' || true)
unset XDG_CONFIG_HOME XDG_DATA_HOME XDG_CACHE_HOME XDG_STATE_HOME
export HOME="$sandbox/home"
export MISE_SYSTEM_CONFIG_DIR="$sandbox/etc-mise"
export MISE_CEILING_PATHS="$sandbox"
# Shared system installs (/usr/local/share/mise): a node 18 there would make
# the pin probes resolve, failing them falsely.
export MISE_SYSTEM_DATA_DIR="$sandbox/system-data"
mkdir -p "$HOME/.config/mise" "$MISE_SYSTEM_CONFIG_DIR"
ln -s "$repo/mise/config.toml" "$HOME/.config/mise/config.toml"

# A decoy `node` after the shims on PATH. If a shim ever falls back to a
# system binary (not_found_system_fallback), the probes below see it, whether
# or not the host has a real node installed.
mkdir -p "$sandbox/sysbin"
printf '#!/bin/sh\necho DECOY-SYSTEM-NODE\n' >"$sandbox/sysbin/node"
chmod +x "$sandbox/sysbin/node"

shims="$HOME/.local/share/mise/shims"
probe_path="$shims:$sandbox/sysbin:/usr/bin:/bin"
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
  out=$(cd "$dir" && PATH="$probe_path" node --version 2>&1) || rc=$?
  if compgen -G "$installs/$other*" >/dev/null; then
    bad "$1: shim downloaded node $other (auto-install is back on)"
    rm -rf "${installs:?}/${other:?}"*
  elif grep -q DECOY-SYSTEM-NODE <<<"$out"; then
    bad "$1: shim fell back to a system node (not_found_system_fallback is back on)"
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

# Idiomatic files stay ignored: the global pin wins. Each in its own dir, so
# a release that starts honouring just one of them is caught.
for f in .node-version .nvmrc; do
  mkdir -p "$sandbox/idiomatic$f" && echo "$other" >"$sandbox/idiomatic$f/$f"
  v=$(cd "$sandbox/idiomatic$f" && PATH="$probe_path" node --version 2>&1 || true)
  if [ "$v" = "$global_v" ]; then
    pass "$f ignored (global $v)"
  else
    bad "$f changed node to '$v'"
  fi
done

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
