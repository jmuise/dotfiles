#!/usr/bin/env bash
# start-project.sh — build/start a project's devcontainer and drop into it
# from the terminal, the way VS Code's "Reopen in Container" does from its UI.
# Linked to ~/.local/bin/start-project by install.py; aliased to `sp`.
#
# Usage: sp [path] [-c|--code]
#   path        project directory (default: current directory)
#   -c, --code  attach VS Code to the container instead of opening a shell
set -euo pipefail

use_code=false
dir=""
for arg in "$@"; do
  case "$arg" in
    -c|--code) use_code=true ;;
    -h|--help)
      echo "Usage: sp [path] [-c|--code]"
      echo "  Builds/starts the project's devcontainer via the devcontainer CLI"
      echo "  (same thing VS Code's \"Reopen in Container\" does), then:"
      echo "    default      drops you into a shell inside the container"
      echo "    -c, --code   attaches VS Code to the container instead"
      exit 0
      ;;
    *) dir="$arg" ;;
  esac
done
dir="${dir:-$PWD}"
dir="$(cd -- "$dir" && pwd)"

# devcontainer is an npm global under mise's Node (#106). Its shim lives in a
# dir only interactive shells put on PATH (shell/exports.sh), so add it here for
# callers that are not (cron, an agent's non-interactive shell, ...).
mise_shims="${XDG_DATA_HOME:-$HOME/.local/share}/mise/shims"
case ":$PATH:" in *":$mise_shims:"*) ;; *) PATH="$PATH:$mise_shims" ;; esac
export PATH

if ! command -v devcontainer >/dev/null 2>&1; then
  echo "sp: devcontainer CLI not found. The dotfiles Ansible packages role installs it" >&2
  echo "sp: (pinned, under mise's Node). From the dotfiles checkout's provision/ dir:" >&2
  echo "sp:   ansible-playbook site.yml --tags packages" >&2
  echo "sp: install.sh does not install it." >&2
  exit 1
fi

if ! command -v jq >/dev/null 2>&1; then
  echo "sp: jq not found (required to parse devcontainer CLI output). Install it and re-run." >&2
  exit 1
fi

if [[ ! -e "$dir/.devcontainer/devcontainer.json" && ! -e "$dir/.devcontainer.json" ]] \
   && ! compgen -G "$dir/.devcontainer/*/devcontainer.json" >/dev/null; then
  echo "sp: no devcontainer found in $dir" >&2
  echo "sp: add .devcontainer/devcontainer.json first (or have it provisioned)." >&2
  exit 1
fi

# Credential forwarding into the container (see secrets/README.md) relies on
# VS Code's Dev Containers extension proxying `git credential fill`/`approve`
# back to the host - a feature the bare devcontainer CLI this script drives
# doesn't have. Without it, CLAUDE_CODE_OAUTH_TOKEN and GH_TOKEN both come up
# empty inside an `sp`-started container. Fall back to forwarding them
# directly as env vars when this host shell already has them, bypassing the
# GCM-proxy dependency entirely for this path. (`--remote-env` puts the value
# in this process's argv, briefly visible to `ps` on the host and to Docker -
# the same trade-off VS Code's own forwarding makes, and unavoidable with the
# devcontainer CLI's interface.)
remote_env_args=()
if [[ -n "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]]; then
  remote_env_args+=(--remote-env "CLAUDE_CODE_OAUTH_TOKEN=$CLAUDE_CODE_OAUTH_TOKEN")
fi
_gh_token="${GH_TOKEN:-}"
if [[ -z "$_gh_token" ]] && command -v gh &>/dev/null; then
  _gh_token="$(gh auth token 2>/dev/null || true)"
fi
if [[ -n "$_gh_token" ]]; then
  remote_env_args+=(--remote-env "GH_TOKEN=$_gh_token")
fi
unset _gh_token

echo "sp: starting devcontainer for $dir..." >&2
set +e
result="$(devcontainer up --workspace-folder "$dir" "${remote_env_args[@]}")"
status=$?
set -e

outcome=""
[[ -n "$result" ]] && outcome="$(jq -r '.outcome // empty' <<<"$result" 2>/dev/null)"

if [[ $status -ne 0 || "$outcome" != "success" ]]; then
  echo "sp: devcontainer up failed:" >&2
  if [[ -n "$result" ]]; then
    echo "$result" | jq . >&2 2>/dev/null || echo "$result" >&2
  fi
  exit 1
fi

# Resolve the container by the id `up` reported rather than letting `exec`
# re-derive it from --workspace-folder. `exec` looks the container up by the
# label devcontainer.local_folder=<this Linux path>, but a container created
# by VS Code (Remote-WSL "Reopen in Container") carries a UNC label such as
# \\wsl.localhost\Debian\home\... instead, so a path lookup fails with
# "Dev container not found" even though `up` (which matches compose labels)
# found it. --container-id is passed together with --workspace-folder so the
# CLI still reads devcontainer.json for remoteUser/remoteEnv and the cwd.
# Scope: this cures compose-based devcontainers only. For image-based ones
# `up` itself finds the container by the local_folder label, so a VS Code
# created (UNC-labelled) container is not found and `up` would create a
# second one; the id fix does not help there.
# `up` prints its JSON result on stdout (logs go to stderr); if anything else
# ever precedes it, fall back to the last line.
container_id="$(jq -r '.containerId // empty' <<<"$result" 2>/dev/null || true)"
if [[ -z "$container_id" ]]; then
  container_id="$(tail -n1 <<<"$result" | jq -r '.containerId // empty' 2>/dev/null || true)"
fi
if [[ -z "$container_id" ]]; then
  echo "sp: devcontainer up reported success but no containerId could be parsed from its output:" >&2
  echo "$result" >&2
  exit 1
fi
if ! [[ $container_id =~ ^[0-9a-fA-F]{12,64}$ ]]; then
  echo "sp: devcontainer up reported an unexpected containerId (not a 12-64 char hex id): $container_id" >&2
  exit 1
fi

# VS Code's own Dev Containers extension clones dotfiles.repository into the
# container and runs dotfiles.installCommand on attach; the devcontainer CLI
# has no equivalent, so replicate it here from the same settings this repo
# ships to VS Code, for parity between `sp`, `sp -c`, and a native VS Code
# attach. install.sh is self-updating and safe to re-run, so this runs on
# every `sp`, not just first creation.
setup_dotfiles() {
  local self settings repo target_path install_cmd
  self="$(readlink -f "${BASH_SOURCE[0]}")"
  settings="$(dirname "$self")/../vscode/settings.json"
  [[ -f "$settings" ]] || return 0

  # Anchored to (optional whitespace +) the key at line start, so a
  # commented-out (`// "dotfiles.repository": ...`) or otherwise indented
  # example line elsewhere in this JSONC file can't be picked up instead.
  repo="$(sed -n 's/^[[:space:]]*"dotfiles\.repository"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$settings" | head -n1)"
  target_path="$(sed -n 's/^[[:space:]]*"dotfiles\.targetPath"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$settings" | head -n1)"
  install_cmd="$(sed -n 's/^[[:space:]]*"dotfiles\.installCommand"[[:space:]]*:[[:space:]]*"\([^"]*\)".*/\1/p' "$settings" | head -n1)"
  [[ -n "$repo" ]] || return 0
  target_path="${target_path:-~/dotfiles}"
  install_cmd="${install_cmd:-install.sh}"

  echo "sp: setting up dotfiles in container ($repo)..." >&2
  # target_path/repo/install_cmd come from this repo's own settings.json, but
  # are passed as argv (not interpolated into the remote script's text) so a
  # stray quote/`$(...)`/`;` in any of them can't inject into the remote
  # shell — no string-building, no eval.
  devcontainer exec --container-id "$container_id" --workspace-folder "$dir" bash -c '
    set -e
    target="${1/#\~/$HOME}"
    [[ -d "$target/.git" ]] || git clone -- "$2" "$target"
    [[ -f "$target/$3" ]] && bash "$target/$3"
  ' _ "$target_path" "$repo" "$install_cmd" \
    || echo "sp: dotfiles setup failed (continuing)" >&2
}
setup_dotfiles

if $use_code; then
  if ! command -v code >/dev/null 2>&1; then
    echo "sp: container is up, but the 'code' CLI isn't on PATH — can't attach VS Code." >&2
    exit 1
  fi
  remote_workspace="$(jq -r '.remoteWorkspaceFolder // empty' <<<"$result")"
  target="${remote_workspace:-/workspaces/$(basename "$dir")}"
  # The Dev Containers extension finds the container to attach to by the label
  # devcontainer.local_folder == the hostPath encoded in this URI (hex of the
  # UTF-8 string). Use the label the container actually carries instead of
  # assuming it is $dir: a VS Code (Remote-WSL) created container has a UNC
  # label (\\wsl.localhost\<distro>\...), an sp-created one has the Linux path.
  host_path="$(docker inspect --format '{{ index .Config.Labels "devcontainer.local_folder" }}' -- "$container_id" 2>/dev/null || true)"
  host_path="${host_path:-$dir}"
  hex="$(printf '%s' "$host_path" | od -An -tx1 | tr -d ' \n')"
  exec code --folder-uri "vscode-remote://dev-container+${hex}${target}"
fi

exec devcontainer exec --container-id "$container_id" --workspace-folder "$dir" "${remote_env_args[@]}" bash
