# role: packages

Installs OS packages from the repo's existing manifests, the binary/CLI
tools that aren't apt-packaged (starship, neovim, lazygit, yazi,
devcontainer CLI), profile-gated AI CLIs (Claude Code, rtk), and the Windows
Scoop/winget package sets. Keeps **no
package list of its own** — the manifests at the repo root stay the single
source of truth.

## What it does

| OS family | Task file(s)                                    | Reads                         | Verified?                                                    |
| --------- | ------------------------------------------------ | ------------------------------ | ------------------------------------------------------------ |
| Debian    | `tasks/apt.yml`                                   | `packages/apt.txt`              | yes — real run + idempotent re-run, trixie & bookworm containers |
| Debian    | `tasks/delta.yml`                                 | (fallback; no manifest)         | yes — bookworm fallback path, trixie apt-available path       |
| Debian    | `tasks/starship.yml`, `neovim.yml`, `lazygit.yml`, `yazi.yml` | (unpinned upstream GitHub releases) | yes — real run + idempotent re-run + `--check --diff`, trixie & bookworm |
| (any, non-Windows) | `tasks/devcontainer_cli.yml`              | pinned in `defaults/main.yml`   | yes — real run + idempotent re-run + `--check --diff`          |
| Windows   | `tasks/windows.yml`                               | `packages/scoop.txt`, `packages/winget.txt` | **no** — written, never executed (no Windows host reachable, WinRM not enabled) |
| Debian    | `tasks/mise_apt.yml`, `tasks/mise_install.yml`    | pinned in `defaults/main.yml`; Node pin in `mise/config.toml` | `mise` from its signed apt repo, then `mise install` as the user (#106) — see "mise / Node.js provenance" |
| Debian    | `tasks/claude_code_apt.yml` (via `ai_clis.yml`)   | pinned in `defaults/main.yml`   | `claude` from Anthropic's signed apt repo (#58): real run + idempotent re-run (changed=0) + `--check --diff` (fresh and already-installed, no temp dir left behind) on trixie & bookworm; bad-fingerprint failure leaves nothing under `/etc/apt` (trixie) — see "Claude Code provenance" |
| (any)     | `tasks/ai_clis.yml`                               | pinned in `defaults/main.yml`   | `rtk` — real run + idempotent re-run + `--check --diff`, trixie & bookworm; parity-checked against `legacy/provision_legacy.py` (`claude`: see the row above) |

Every "yes" row above was verified with: a real `-e profile=agentic` run,
a real `-e profile=bare` run (AI CLIs absent, everything else present), an
idempotent re-run of the agentic run (`changed=0`), and `--check --diff` on
a separately-fresh container (no errors, sensible dry-run preview) — each
against both a fresh `debian:trixie` and a fresh `debian:bookworm`
container. See "Findings from verifying this role against a running
system (#41)" below for what that surfaced and fixed.

## Claude Code provenance (#58)

Claude Code is installed from Anthropic's **signed apt repository** on the
Debian family, replacing the old `curl https://claude.ai/install.sh | bash`:

- Source: `deb [signed-by=/etc/apt/keyrings/claude-code.asc]
  https://downloads.claude.ai/claude-code/apt/stable stable main`, package
  `claude-code` (amd64/arm64; other architectures are skipped with a message).
- The key (`https://downloads.claude.ai/keys/claude-code.asc`) is downloaded to
  a private temp dir and checked with `gpg --show-keys --with-colons` **before**
  it is copied to `/etc/apt/keyrings` or referenced by a source: the file must
  contain exactly one primary key whose fingerprint equals the pinned
  `packages_claude_apt_key_fingerprint`
  (`31DDDE24DDFAB679F42D7BD2BAA929FF1A7ECACE`, "Anthropic Claude Code Release
  Signing"). A mismatch fails the play and leaves nothing under `/etc/apt`.
  URLs, fingerprint, suite, component and package name are all defaults in
  `defaults/main.yml`; `legacy/provision_legacy.py` mirrors them (keep in sync).
- **No self-update.** Unlike the native installer, apt builds don't update
  themselves: upgrade with `sudo apt update && sudo apt upgrade` (or re-run
  this role, which only ensures presence).
- Escalation uses the role's `packages_apt_become` knob; no other host needs root.
- `--check` on a host without gpg yet cannot preview the key/source/package steps
  (gnupg is only simulated); it prints a note and skips them instead of failing.
- Non-Debian, non-Windows hosts: skipped with a message (there is no
  `curl | bash` fallback). Native Windows forwards `claude` into WSL.
  (WinGet `Anthropic.ClaudeCode` exists if native Windows is ever wanted.)

**Migration from the native installer.** After the apt install succeeds, the
role removes `~/.local/bin/claude` **only if** it is a symlink resolving under
`~/.local/share/claude/` (the native installer's layout; it shadows
`/usr/bin/claude` because `~/.local/bin` is first on `PATH`, and would keep
self-updating). A regular file, or a symlink pointing anywhere else, is left
untouched. `~/.local/share/claude` (old versions) and `~/.claude` (settings,
history) are **not** touched: once you're happy with the apt build, remove the
old versions by hand with `rm -rf ~/.local/share/claude`.

## Profile gating

`tasks/ai_clis.yml` is imported only when `want_ai_clis` is true, which
`site.yml` sets from the shared profile reader (`profile/profile.py`). So:

- `profile=bare` → OS packages + binary tools only, no AI CLIs
- `profile=inline` / `profile=agentic` → the above + `claude` + `rtk`

This is a **deliberate behaviour change from legacy**:
`legacy/provision_legacy.py` installs rtk unconditionally (gated only on
"not Windows"), with no profile awareness at all. This role's brief (#41,
epic #35) requires AI CLIs to stay gated on `profile != bare`, so rtk joins
Claude Code under that gate here, rather than reproducing legacy's ungated
behaviour verbatim. Everything
else in this role (apt/scoop/winget packages, starship, neovim,
lazygit, yazi, devcontainer CLI, delta) is **not** profile-gated, matching
legacy exactly.

## Key variables (`defaults/main.yml`)

| Variable                            | Default   | Purpose                                                       |
| ------------------------------------ | --------- | -------------------------------------------------------------- |
| `packages_apt_become`                | `true`    | set `false` to dry-run without passwordless sudo               |
| `packages_apt_update_cache`          | `true`    | set `false` to dry-run without root                             |
| `packages_apt_exclude`               | `[]`      | apt.txt entries this host sources elsewhere (a package this host sources elsewhere) |
| `packages_docker_ce_migrate`         | `false`   | set `true` to install `docker-ce` even though another Docker is present; removes distro/moby packages, but not one from snap or Docker Desktop |
| `packages_devcontainers_cli_version` | pinned    | **now the source of truth** — was `DEVCONTAINERS_CLI_VERSION` in legacy |
| `packages_rtk_version` / `packages_rtk_installer_sha` | pinned | **now the source of truth** — was `RTK_VERSION` / `RTK_INSTALLER_SHA` in legacy |
| `packages_delta_version` / `packages_delta_sha256_x86_64` / `packages_delta_sha256_arm64` | pinned | **now the source of truth** — was `DELTA_VERSION` / `DELTA_SHA256_*` in `git/ensure-delta.sh` |

`packages_apt_exclude` defaults to empty on purpose: drift between `apt.txt`
and what a machine actually has should be *visible* in `--check --diff`, not
silently masked. Only pin it per-host when a divergence is deliberate and
permanent.

Every pin above is a straight copy of the constant it replaces. Until the
legacy file/script it replaces actually retires, bump the value **here
first**, then mirror the same bump into the legacy copy so the two paths
can't silently drift while both are alive.

## Manifest parsing

- `apt.txt` / `scoop.txt` / `winget.txt`: strip `#` comments (inline +
  full-line), trim, drop blanks.

None of these parsers re-list packages — they read the file byte-for-byte
via `slurp` at play time (delegated to `localhost` in `tasks/windows.yml`,
since the manifest lives in the controller's checkout, not necessarily on a
remote Windows target).

## #67 — git-delta on bookworm

`git-delta` is not apt-installable on Debian 12 (bookworm) — see
`tasks/apt.yml`'s probe and `tasks/delta.yml`'s fallback. The fallback
downloads and checksum-verifies the same pinned release
`git/ensure-delta.sh` already uses, laid out the same way
(`~/.local/share/dotfiles/delta`, symlinked into `~/.local/bin`). Because
the same "apt doesn't have it" gate applies regardless of container-ness,
this also picks up the #41-tagged portion of legacy's "devcontainer extras"
block that shelled out to `git/ensure-delta.sh` — no separate
`is_devcontainer` branch was needed for that.

The probe generalizes to every entry in `packages/apt.txt`, not just
`git-delta`: a real (not `--check`) run against a fresh `debian:bookworm`
container while verifying this role surfaced a second, previously unnoticed
instance of the identical problem — `docker-buildx` is *also* trixie/sid-only
and absent on bookworm. A git-delta-only special case would have left that
one aborting the whole apt install again, reproducing #67 for a different
package the next time bookworm gained a manifest entry with the same gap.
`tasks/apt.yml` now probes `apt-cache policy` for every wanted package,
warns (visibly, via `ansible.builtin.debug`) about whichever entries this
release's apt cannot supply, and drops only those from the install list.

## Findings from verifying this role against a running system (#41)

A green `ansible-lint`/`--syntax-check` and a `--check --diff` pass do not
exercise real installs. Verifying with actual real runs (not just
`--check --diff`, which was all PR #55 ever used per #67) against fresh
`debian:trixie`/`debian:bookworm` containers surfaced three more defects,
all fixed in this PR:

- **`get_url` + a pre-created empty `tempfile` silently downloads nothing.**
  `neovim.yml`/`lazygit.yml`/`yazi.yml` created the destination with
  `ansible.builtin.tempfile` before calling `ansible.builtin.get_url` into
  that same path. Because the destination already existed, `get_url`
  performed a conditional GET keyed on the fresh tempfile's mtime; GitHub
  answered `304 Not Modified`, and the module reported `ok` while leaving a
  0-byte file — `unarchive` then failed on an invalid archive. Fixed with
  `force: true` on each affected `get_url` task.
- **`~/.local/bin` is never on the PATH Ansible's `connection: local`
  inherits.** Every "already on PATH" probe for a tool this role installs
  into `~/.local/bin` (starship, neovim, lazygit, yazi, Claude Code, rtk)
  reported "absent" on *every* run, real or idempotent-rerun, because the
  controller process's PATH (not a login shell's) is what `ansible_env.PATH`
  reflects. Every run reinstalled all six from scratch. Fixed by extending
  `PATH` explicitly on each probe via the new `packages_search_path`
  default (`defaults/main.yml`).
- **`ansible.builtin.tempfile`/`community.general.npm` don't fully support
  check mode.** `tempfile` registers no `path` under `--check`, and `npm`
  hard-requires the `npm` executable to exist even to preview a change —
  both broke `--check --diff` outright on a genuinely fresh box (where
  `packages/apt.txt`'s own `nodejs`/`npm` entry is only *simulated*, not
  actually installed, by the same `--check` run). Fixed by gating each
  affected install block on `not ansible_check_mode` and adding an explicit
  `ansible.builtin.debug` preview task instead — the honest equivalent of
  legacy's own `if DRY_RUN: print(...)` branches for these same installs.

## mise / Node.js provenance (#106)

Node.js and npm come from [mise](https://mise.jdx.dev), not apt (Debian's
`nodejs` is 18 on bookworm, below `@devcontainers/cli`'s `engines >=20`), and
not under any profile gate: the devcontainer CLI needs Node everywhere.

- `tasks/mise_apt.yml` is the Claude Code pattern: key downloaded to a private
  temp dir, exactly-one-primary-key fingerprint check against
  `packages_mise_apt_key_fingerprint`, then `signed-by` source
  `https://mise.jdx.dev/deb stable main` (amd64/arm64). The pinned fingerprint
  was cross-checked against the live key and Debian's extrepo-data entry.
- `tasks/mise_install.yml` runs `mise install` as the target user (no become)
  with `MISE_GLOBAL_CONFIG_FILE` pointing at the repo's `mise/config.toml`
  (Layer 1 runs before install.py links it to `~/.config/mise/config.toml`).
  Only mise's built-in `node` backend is used; no asdf plugins.
- mise is upgraded **only through apt**. No `mise self-update`, no
  `tool_update.global_auto`, no background updates.
- Shims (`~/.local/share/mise/shims`) are on `packages_search_path` for the
  role's probes and on PATH via `shell/exports.sh` and `tools/start-project.sh`.
  The devcontainer CLI is an npm global under mise's Node; the role runs
  `mise reshim` after installing it so its shim exists.
- Existing hosts: `apt` leaves a previously installed Debian `nodejs`/`npm`
  in place (removing them from `packages/apt.txt` does not uninstall them);
  remove them by hand once mise's Node works. `nvm` is no longer sourced
  anywhere (#127); `~/.nvm` can be deleted, along with any devcontainer CLI
  that was npm-installed under it or under Debian's Node, so the role installs
  its own under mise.

## Docker Engine (`tasks/docker_ce_apt.yml`)

Docker comes from [Docker's own apt repo](https://docs.docker.com/engine/install/debian/)
(`docker-ce`, `docker-ce-cli`, `containerd.io`, and the buildx and compose
plugins), not Debian's `docker.io`, which stays on one upstream version for the
life of a Debian release. The key handling is the same as for mise, with the
fingerprint pinned in `packages_docker_apt_key_fingerprint`.

- **No Docker installed:** installs `docker-ce`.
- **`docker-ce` installed:** no change. Upgrade with `apt upgrade`.
- **Any other Docker found** (Debian's or Ubuntu's packages, moby, or a `docker`
  command from Docker Desktop's WSL integration): changes nothing and prints how
  to migrate.
  Replacing the engine stops every running container, so it needs
  `-e packages_docker_ce_migrate=true`. That run downloads the new packages,
  removes the old ones, then installs.

Images, containers and volumes live in `/var/lib/docker`, which both use, and
the old packages are removed but never purged. Going back to the older engine
afterwards is not guaranteed to work, so back up first with
`tools/backup-docker-volumes.sh` (steps in the repo README, "Docker"). Don't run `apt purge docker.io` later: it can
delete `/var/lib/docker`.

Using Docker without `sudo` needs membership of the `docker` group, which is
root-equivalent, so the role does not grant it:
`sudo usermod -aG docker "$USER"`.

## Windows branch (`tasks/windows.yml`) — UNVERIFIED

Written using native `community.windows.win_scoop` /
`community.windows.win_scoop_bucket` (both idempotent, and `win_scoop`
bootstraps Scoop itself if missing — no manual `Invoke-RestMethod`
bootstrap needed, unlike `install.ps1`). `packages/winget.txt` has no
native Ansible module upstream in either `ansible.windows` or
`community.windows` as of the versions this role was built against — only
`win_package` (local `.msi`/`.exe` payloads) and `win_command`/`win_shell`
exist, none of which drive `winget install --id` idempotently. The winget
branch therefore falls back to `ansible.windows.win_command`, checking
`winget list --id` first to decide whether to install. **This is the
upstream-contribution candidate flagged in `provision/README.md`**: a
`community.windows.win_winget` module (real check-mode/idempotency support)
would remove that fallback entirely.

No Windows host was reachable while writing this role, and WinRM must not
be enabled on this host per the task brief — this branch has **never
executed**. Written and reviewed, not tested. First person with a reachable Windows target (WinRM
configured) should dry-run `site.yml --check --diff` against it and report
back.

## Devcontainer targets

This role does not special-case running *inside* a devcontainer. Its
normal per-OS-family dispatch already reproduces the #41-scoped parts of
legacy's `is_devcontainer()` block when applied to a devcontainer-like
target: `tasks/apt.yml` already installs `gh` (already in `packages/apt.txt`),
`tasks/delta.yml`'s apt-availability fallback covers the same gap
`git/ensure-delta.sh` was written for, and `tasks/ai_clis.yml` installs
claude (Debian family, via the signed apt repo) and rtk regardless of
container-ness. What legacy's
`is_devcontainer()` block does that this role does **not** yet reproduce is
the credential-forwarding checks and onboarding pre-configuration — that's
`secrets` (#44) territory, not `packages`.

The gap that remains: nothing currently *invokes* `provision/` against a
devcontainer target — there is no bootstrap layer or inventory entry that
runs `site.yml` from inside (or against) a devcontainer. That wiring is out
of scope for this role/issue; see this PR's retirement-proposal table.

## Not done here (by design)

- `bootstrap/` and `dotfiles/` layers.
- Wiring `provision/` to run against/inside a devcontainer target (see
  "Devcontainer targets" above).
- Credential-store seeding, credential-forwarding checks, Claude Code
  onboarding pre-configuration (`secrets`, #44).
