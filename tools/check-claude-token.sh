#!/usr/bin/env bash
# check-claude-token.sh - checks that the dotfiles-managed Claude Code token
# still authenticates, and records the result for shell/doctor.sh to show.
#
# Why: shell/exports.sh exports CLAUDE_CODE_OAUTH_TOKEN in every new shell, and
# that variable takes priority over the login `/login` saves in
# ~/.claude/.credentials.json. Once the stored token is revoked, every new
# session (and every container `sp` forwards it into) fails to authenticate and
# asks for /login, and /login only fixes the one session it runs in. Nothing
# said the token was the cause. `claude auth status` doesn't help: it reports
# "loggedIn": true for a revoked token because it never calls the server.
#
# The check calls the token-counting endpoint, which costs no usage quota:
# 200 means the token works, 401/403 means it was rejected. Any other result
# (offline, timeout, 5xx, a retired model id) changes nothing, so a flaky
# network never raises a false alarm or hides a real one.
#
# Checks the token new shells will load (the credential store), falling back
# to $CLAUDE_CODE_OAUTH_TOKEN where there's no store (e.g. a container that
# was handed the variable directly). The token goes to curl on stdin, never
# on the command line, so it can't show up in `ps`.
#
# Run automatically by shell/self-heal.sh in the background (every 6h), by
# secrets/setup-claude-token.sh right after it stores a new token, or by hand.
# Exit: 0 ok, 1 rejected, 2 couldn't tell (or no token to check).

set -uo pipefail
umask 077

CACHE_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/dotfiles"
STATE="$CACHE_DIR/claude-token.health"
MODEL="${DOTFILES_TOKEN_CHECK_MODEL:-claude-haiku-5-5}"

token=""
if [[ -f "$CACHE_DIR/claude-token.configured" ]] && command -v git &>/dev/null; then
  token=$(printf 'protocol=https\nhost=dotfiles-secrets.local\nusername=claude-code\n' \
    | GIT_ASKPASS='' GIT_TERMINAL_PROMPT=0 git -c credential.interactive=never credential fill 2>/dev/null | sed -n 's/^password=//p' | head -n 1)
fi
[[ -z "$token" ]] && token="${CLAUDE_CODE_OAUTH_TOKEN:-}"

if [[ -z "$token" ]]; then
  echo "no Claude Code token to check"
  exit 2
fi
if ! command -v curl &>/dev/null; then
  echo "curl not found - can't check the token"
  exit 2
fi

# The token is written into a curl config line, so only accept characters a
# real token uses. Anything else (quotes, backslashes, newlines) could inject
# extra curl directives, and means the stored value is malformed anyway.
if [[ ! "$token" =~ ^[A-Za-z0-9._~+/=-]+$ ]]; then
  echo "stored token contains unexpected characters - can't check it"
  exit 2
fi

code=$(printf 'header = "Authorization: Bearer %s"\n' "$token" | curl -sS \
  --config - \
  --max-time 15 \
  -o /dev/null -w '%{http_code}' \
  -X POST https://api.anthropic.com/v1/messages/count_tokens \
  -H 'anthropic-version: 2023-06-01' \
  -H 'anthropic-beta: oauth-2025-04-20' \
  -H 'content-type: application/json' \
  -d "{\"model\":\"$MODEL\",\"messages\":[{\"role\":\"user\",\"content\":\"hi\"}]}" \
  2>/dev/null)
unset token

mkdir -p "$CACHE_DIR"
case "$code" in
  200)
    echo "ok $(date +%s)" > "$STATE"
    echo "Claude Code token OK"
    exit 0
    ;;
  401|403)
    echo "rejected $(date +%s) $code" > "$STATE"
    echo "Claude Code token REJECTED (HTTP $code) - run secrets/setup-claude-token.sh"
    exit 1
    ;;
  *)
    echo "couldn't tell (HTTP ${code:-none}) - left the previous result alone"
    exit 2
    ;;
esac
