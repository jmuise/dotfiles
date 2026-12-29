# shellcheck shell=bash
# exports.sh — environment variables
# Sourced by .bashrc and .zshrc

# XDG base dirs
export XDG_CONFIG_HOME="$HOME/.config"
export XDG_DATA_HOME="$HOME/.local/share"
export XDG_CACHE_HOME="$HOME/.cache"

# Editor — context-aware shim, see tools/smart-editor.sh for why this isn't
# just hardcoded to `code --wait`.
export EDITOR="smart-editor"
export VISUAL="$EDITOR"

# Locale
export LANG="en_US.UTF-8"
export LC_ALL="en_US.UTF-8"

# History
export HISTSIZE=50000
export HISTFILESIZE=50000
export HISTCONTROL="ignoreboth:erasedups"
export HISTIGNORE="ls:ll:cd:pwd:exit:clear:history"

# Less / Man
export LESS="-RFX"
export MANPAGER="sh -c 'col -bx | bat -l man -p'" 2>/dev/null || export MANPAGER="less"

# Color for ls
export CLICOLOR=1
export LSCOLORS="ExFxCxDxBxegedabagacad"

# PATH — add common locations; dedup at the end
path_prepend() { [[ ":$PATH:" != *":$1:"* ]] && export PATH="$1:$PATH"; }

path_prepend "$HOME/.local/bin"
path_prepend "$HOME/bin"
path_prepend "/usr/local/bin"

# Node.js comes from mise (#106). Shims, not `mise activate`:
# they resolve node/npm/devcontainer in non-interactive shells too, and nothing
# runs at prompt time. Prepended so mise's node wins over any system one.
path_prepend "$XDG_DATA_HOME/mise/shims"

# pyenv
if command -v pyenv &>/dev/null; then
  export PYENV_ROOT="$HOME/.pyenv"
  path_prepend "$PYENV_ROOT/bin"
  eval "$(pyenv init -)"
fi

# Go
if command -v go &>/dev/null; then
  export GOPATH="$HOME/go"
  path_prepend "$GOPATH/bin"
fi

# Rust
[[ -f "$HOME/.cargo/env" ]] && source "$HOME/.cargo/env"

# SSH agent on WSL: relay the Windows OpenSSH agent (keys loaded with
# ssh-add.exe) into this distro via wsl2-ssh-agent, installed by
# provision/roles/wsl (tasks/ssh_agent_bridge.yml). The Dev Containers
# extension then forwards this SSH_AUTH_SOCK into every devcontainer, so keys
# never have to be copied into one. Skipped when:
#   - SSH_AUTH_SOCK already points at this relay, or at another live agent
#     that holds keys (e.g. this shell came in over `ssh -A`). An agent with
#     NO keys doesn't count: Debian's openssh-client ships a systemd user
#     ssh-agent.socket, so with systemd on, every WSL login gets
#     SSH_AUTH_SOCK=$XDG_RUNTIME_DIR/openssh_agent -- live, but empty -- and
#     deferring to it would hide the Windows keys. (Once you `ssh-add` a key
#     into that agent it has keys and is kept; to use it while it's still
#     empty, point SSH_AUTH_SOCK back at it yourself),
#   - this isn't a WSL distro session, or is a container (the agent arrives
#     forwarded there, not relayed) -- WSL sets WSL_DISTRO_NAME for distro
#     sessions and containers don't inherit it,
#   - WSL interop is off (the relay execs powershell.exe), or
#   - wsl2-ssh-agent isn't installed.
# Called by absolute path, never a PATH lookup, so a binary planted earlier
# on PATH can't stand in for the checksum-verified one. Its output (a
# `SSH_AUTH_SOCK=...; export` line) is not eval'd: the socket path is fixed
# here and exported only once it exists. umask 077 makes the socket
# owner-only even if ~/.ssh's 0700 is ever loosened. Starting is idempotent
# -- a relay that's already running is left alone -- and failures go to a
# log instead of being discarded.
_wsl_agent_bin="$HOME/.local/bin/wsl2-ssh-agent"
_wsl_agent_sock="$HOME/.ssh/wsl2-ssh-agent.sock"
# Keep the current agent only if it's this relay, or a live agent with keys.
# `ssh-add -l` exits 0 only when the agent lists at least one identity
# (1 = no identities, 2 = unreachable); bounded by `timeout` so a wedged
# agent can't hang shell startup.
_wsl_agent_keep=0
if [[ "${SSH_AUTH_SOCK:-}" == "$_wsl_agent_sock" && -S "$_wsl_agent_sock" ]]; then
  _wsl_agent_keep=1
elif [[ -S "${SSH_AUTH_SOCK:-}" ]] \
     && command -v ssh-add &>/dev/null && command -v timeout &>/dev/null \
     && timeout 2 ssh-add -l &>/dev/null; then
  _wsl_agent_keep=1
fi
if (( ! _wsl_agent_keep )) \
   && [[ -n "${WSL_DISTRO_NAME:-}" && ! -f /.dockerenv && -z "${REMOTE_CONTAINERS:-}" ]] \
   && [[ -e /proc/sys/fs/binfmt_misc/WSLInterop || -e /proc/sys/fs/binfmt_misc/WSLInterop-late ]] \
   && [[ -x "$_wsl_agent_bin" ]]; then
  mkdir -p "$XDG_CACHE_HOME/dotfiles"
  ( umask 077; "$_wsl_agent_bin" -socket "$_wsl_agent_sock" \
      -log "$XDG_CACHE_HOME/dotfiles/wsl2-ssh-agent.log" >/dev/null 2>&1 )
  # On a cold start the daemon forks and creates its socket a moment after
  # the parent returns, so wait briefly (up to ~2s, first shell only).
  for _wsl_agent_try in {1..40}; do
    [[ -S "$_wsl_agent_sock" ]] && break
    sleep 0.05
  done
  [[ -S "$_wsl_agent_sock" ]] && export SSH_AUTH_SOCK="$_wsl_agent_sock"
fi
unset _wsl_agent_bin _wsl_agent_sock _wsl_agent_try _wsl_agent_keep

# fzf defaults
export FZF_DEFAULT_COMMAND='fd --type f --hidden --follow --exclude .git'
export FZF_DEFAULT_OPTS='--height 40% --layout=reverse --border'
export FZF_CTRL_T_COMMAND="$FZF_DEFAULT_COMMAND"

# Secrets — see secrets/README.md. Claude Code's token is stored via
# git-credential-manager under a synthetic host (secrets/setup-claude-token.sh);
# GH_TOKEN is just reused from gh's own already-persisted session. Both are
# strictly no-ops if unconfigured/unauthenticated - never blocks shell startup.
#
# The sentinel-file gate matters: git-credential-fill against an unconfigured
# synthetic host isn't a fast local no-op - GCM tries (and fails) to network-
# probe the host first, adding several real seconds to every new shell until
# setup has run. The sentinel (created only by the setup script) skips that
# path entirely pre-setup, and the `-z` check means post-setup cost is paid
# once per login, not once per terminal tab (child shells inherit the export).
#
# GIT_ASKPASS='' GIT_TERMINAL_PROMPT=0 on each lookup: git older than the one
# that learned credential.interactive=never (e.g. 2.39 on Debian 12) ignores
# that setting and would prompt for a password when the lookup misses.
#
# OpenRouter takes precedence over the Claude Pro OAuth path below: when
# configured, ANTHROPIC_API_KEY="" forces Claude Code to use ANTHROPIC_AUTH_TOKEN
# instead of any cached OAuth session. See secrets/setup-openrouter-key.sh.
if [[ -z "${OPENROUTER_API_KEY:-}" ]] \
   && [[ -f "$XDG_CACHE_HOME/dotfiles/openrouter-token.configured" ]] \
   && command -v git &>/dev/null; then
  _openrouter_key=$(printf 'protocol=https\nhost=dotfiles-openrouter.local\nusername=openrouter\n' \
    | GIT_ASKPASS='' GIT_TERMINAL_PROMPT=0 git -c credential.interactive=never credential fill 2>/dev/null | sed -n 's/^password=//p')
  if [[ -n "$_openrouter_key" ]]; then
    export OPENROUTER_API_KEY="$_openrouter_key"
    export ANTHROPIC_BASE_URL="https://openrouter.ai/api"
    export ANTHROPIC_AUTH_TOKEN="$OPENROUTER_API_KEY"
    export ANTHROPIC_API_KEY=""
  fi
  unset _openrouter_key
fi

if [[ -z "${OPENROUTER_API_KEY:-}" ]] \
   && [[ -z "${CLAUDE_CODE_OAUTH_TOKEN:-}" ]] \
   && [[ -f "$XDG_CACHE_HOME/dotfiles/claude-token.configured" ]] \
   && command -v git &>/dev/null; then
  _claude_token=$(printf 'protocol=https\nhost=dotfiles-secrets.local\nusername=claude-code\n' \
    | GIT_ASKPASS='' GIT_TERMINAL_PROMPT=0 git -c credential.interactive=never credential fill 2>/dev/null | sed -n 's/^password=//p')
  [[ -n "$_claude_token" ]] && export CLAUDE_CODE_OAUTH_TOKEN="$_claude_token"
  unset _claude_token
fi

if [[ -z "${GH_TOKEN:-}" ]]; then
  _gh_token=""
  command -v gh &>/dev/null && _gh_token=$(gh auth token 2>/dev/null)
  # A devcontainer has no persisted `gh auth login` session of its own, so
  # fall back to the same credential-forwarding channel used for the Claude
  # Code token above - install.sh pushes gh's token there from the host/WSL
  # (see git/.gitconfig.template's dotfiles-gh.local block). Same sentinel
  # gate reasoning as the Claude Code block: skip the lookup entirely until
  # install.sh has confirmed forwarding works, since a probe against an
  # unconfigured synthetic host isn't a fast no-op. Confirmed live: `gh auth
  # token`/`gh auth status` both honor a GH_TOKEN env var directly, so no
  # `gh auth login` is needed inside the container once this is exported.
  # Not gated on gh being installed: the sentinel can exist before gh does
  # (gh's install failed, or self-heal.sh's install.sh run overlapped VS
  # Code's), and a shell opened in that window never re-runs this lookup.
  if [[ -z "$_gh_token" ]] \
     && [[ -f "$XDG_CACHE_HOME/dotfiles/gh-token.configured" ]] \
     && command -v git &>/dev/null; then
    _gh_token=$(printf 'protocol=https\nhost=dotfiles-gh.local\nusername=gh-cli\n' \
      | GIT_ASKPASS='' GIT_TERMINAL_PROMPT=0 git -c credential.interactive=never credential fill 2>/dev/null | sed -n 's/^password=//p')
  fi
  [[ -n "$_gh_token" ]] && export GH_TOKEN="$_gh_token"
  unset _gh_token
fi
