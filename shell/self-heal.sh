# shellcheck shell=bash
# self-heal.sh — periodically re-applies install.sh so drift (a clobbered
# symlink, a stale rendered ~/.gitconfig, a template bugfix that landed
# upstream) self-corrects without a manual re-run or a git operation in this
# checkout. install.ps1 gets this for free on Windows from a Startup-folder
# launcher that fires every logon (see its "Logon sync" section); POSIX has
# no single universal login event that covers desktop terminals, SSH
# sessions, WSL, and devcontainers alike, so this runs from every
# interactive shell startup instead, gated by a once-a-day timestamp
# sentinel so it costs one stat+read on the other 99% of shells. Runs in the
# background so a slow step (e.g. ensure-gcm.sh's network probe) never
# delays the prompt; output goes to a log instead of the terminal since
# nothing interactive is there to read it.
if [[ -n "${DOTFILES_DIR:-}" && -x "$DOTFILES_DIR/install.sh" ]]; then
  _self_heal_dir="${XDG_CACHE_HOME:-$HOME/.cache}/dotfiles"
  _self_heal_sentinel="$_self_heal_dir/self-heal.last-run"
  _self_heal_now="$(date +%s)"
  _self_heal_last="$(cat "$_self_heal_sentinel" 2>/dev/null)"
  [[ "$_self_heal_last" =~ ^[0-9]+$ ]] || _self_heal_last=0

  if (( _self_heal_now - _self_heal_last > 86400 )); then
    mkdir -p "$_self_heal_dir"
    echo "$_self_heal_now" > "$_self_heal_sentinel"
    ( "$DOTFILES_DIR/install.sh" >"$_self_heal_dir/self-heal.log" 2>&1 & )
  fi

  # Claude Code token check (tools/check-claude-token.sh): a revoked token
  # otherwise only shows up as every new session asking for /login. Gated
  # more often than the install re-run (6h, not daily) because a token can
  # be revoked mid-day, and the check is one quota-free HTTP call. Result
  # lands in claude-token.health, which shell/doctor.sh reads at startup.
  _token_check="$DOTFILES_DIR/tools/check-claude-token.sh"
  _token_sentinel="$_self_heal_dir/claude-token-check.last-run"
  _token_last="$(cat "$_token_sentinel" 2>/dev/null)"
  [[ "$_token_last" =~ ^[0-9]+$ ]] || _token_last=0
  if [[ -x "$_token_check" ]] && (( _self_heal_now - _token_last > 21600 )); then
    mkdir -p "$_self_heal_dir"
    echo "$_self_heal_now" > "$_token_sentinel"
    ( "$_token_check" >/dev/null 2>&1 & )
  fi

  unset _self_heal_dir _self_heal_sentinel _self_heal_now _self_heal_last
  unset _token_check _token_sentinel _token_last
fi
