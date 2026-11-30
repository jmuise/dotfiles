# dotfiles

Personal dev machine config for macOS, Linux, and Windows — built to work seamlessly inside **devcontainers**.

## What's included

| Path | What it configures |
|------|-------------------|
| `git/` | `.gitconfig` with aliases, delta diff, sane push/pull defaults |
| `shell/` | `.zshrc`, `.bashrc`, shared `aliases.sh` and `exports.sh` (exports `CLAUDE_CODE_OAUTH_TOKEN`, `GH_TOKEN`, and any forwarded Kilo provider keys) |
| `powershell/` | PowerShell 7+ profile (PSReadLine, posh-git, `claude` → WSL forwarding, `kilo` → WSL forwarding, `copilot` → WSL forwarding, `rtk` → WSL forwarding) + a Windows PowerShell 5.1 shim that hands off to pwsh |
| `cmd/` | `init.cmd` — doskey macros + prompt for cmd.exe, loaded via AutoRun |
| `vscode/` | `settings.json`, `keybindings.json`, `extensions.txt` |
| `claude/` | Claude Code **global** config (`CLAUDE.md`, `settings.json`), plus `agents/` (the subagent roster, led by the `number-one` orchestrator — generated, see `roster/` below), `skills/` (on-demand procedural knowledge, including the global-vs-project config-scoping convention and the vendored `caveman` output-compression skill), `hooks/` (`PreToolUse` guardrails blocking PR-merge/force-push and AI-attribution lines, the devcontainer guard the other two CLIs defer to, and `rtk-rewrite.sh` for token-saving command rewrites) and `rtk-awareness.md` |
| `roster/` | Jinja2 templates (`templates/*.md.j2`) and the generator (`render.py`) that produce every file under `claude/agents/`, `kilo/.kilo/agents/` and `copilot/agents/`. `make roster` regenerates them; `make roster-check` (also CI's `agent-spine-drift` job) regenerates and fails on any diff. See [Sharing the roster](#sharing-the-roster-with-kilo-and-copilot) |
| `kilo/` | Kilo Code global config (`kilo.jsonc`, `tui.jsonc`), plus `plugin/` (a thin shim porting the devcontainer guard to Kilo) and `.kilo/agents/` (the `number-one` orchestrator subagent in Kilo's frontmatter format — the only one of the five ported so far, and Kilo gets no skills wiring at all). `AGENTS.md` is symlinked from `claude/CLAUDE.md` |
| `copilot/` | GitHub Copilot CLI global config: `settings.json` (the `preToolUse` hook wiring plus `includeCoAuthoredBy: false`), `hooks/` (a shim porting the same devcontainer guard) and `agents/` (the subagent roster, generated into Copilot's `*.agent.md` schema — five agents, but not the same five: no provisioning agent, and `devcontainer-reviewer` stands in for the dev-env sign-off half of Claude's `chief-engineer`). `copilot-instructions.md` and `skills/` are symlinked straight from `claude/CLAUDE.md` and `claude/skills/` — same pattern, same source of truth |
| `starship/` | Cross-shell prompt config |
| `tmux/` | `.tmux.conf` with vim-style nav and Catppuccin colours |
| `ssh/` | `config.template` (rendered to `~/.ssh/config`, no keys) |
| `secrets/` | One-time setup scripts that seed `CLAUDE_CODE_OAUTH_TOKEN` (and reuse `gh`'s own session for `GH_TOKEN`) via your OS credential store — see [secrets/README.md](secrets/README.md) |
| `packages/` | `Brewfile`, `apt.txt`, `winget.txt` + a versioned lockfile/update-review workflow for winget |
| `macos/` | Sensible `defaults write` settings |
| `wsl/` | Provisions WSL Debian as the primary Windows shell (apt packages, gitconfig migration, `install.sh`) |
| `windows-terminal/` | Points Windows Terminal's default profile at Debian WSL |

## Install

### macOS / Linux

```bash
git clone https://github.com/jmuise/dotfiles ~/dotfiles
cd ~/dotfiles
./install.sh
```

Preview what will be symlinked first:

```bash
./install.sh --dry-run
```

### Windows (PowerShell — run as admin, or with Developer Mode enabled)

```powershell
git clone https://github.com/jmuise/dotfiles $HOME\dotfiles
cd $HOME\dotfiles
.\install.ps1
```

The profile targets PowerShell 7+. If you run `install.ps1` from the
built-in Windows PowerShell 5.1, it installs PowerShell 7 via winget (if
missing) and re-launches itself under it automatically — no need to install
pwsh yourself first.

By default `install.ps1` also provisions WSL Debian as your primary shell and
points Windows Terminal at it — see [WSL](#wsl-debian) below. Pass `-SkipWSL`
to skip both and keep `install.ps1` Windows-native-only.

### Packages

```bash
# macOS
brew bundle --file=packages/Brewfile

# Ubuntu/Debian
xargs sudo apt-get install -y < packages/apt.txt

# Windows — install.ps1 already does this (pinning to winget.lock.json where
# an entry exists); the one-liner below is only for running it standalone.
Get-Content packages\winget.txt |
  Where-Object { $_ -notmatch '^#|^\s*$' } |
  ForEach-Object { winget install --id $_ -e --silent }
```

#### Windows package version tracking

`packages/winget.txt` is a hand-curated list of package IDs (not a dump of
everything installed on the machine — `winget export` includes OS components
and unrelated software, so it's a poor source of truth here). Versions are
tracked separately in `packages/winget.lock.json`, a small lockfile pinning
exactly what's installed:

| Script | Purpose |
|--------|---------|
| `packages/winget-lock.ps1` | Regenerate the lock file from currently-installed versions. Run after editing `winget.txt`. |
| `packages/winget-check-updates.ps1` | Checks for newer versions and, if found, commits an updated lock file to a `winget-updates` branch — never touches your working tree or checked-out branch. Registered as a weekly Windows Task Scheduler job (`dotfiles-winget-check-updates`) by `install.ps1`. |
| `packages/winget-apply.ps1` | Installs/upgrades packages to match the pinned versions in the lock file. Run after reviewing and merging `winget-updates`. |

Review proposed updates with `git log winget-updates -p`, and accept them
with `git merge winget-updates` followed by `packages/winget-apply.ps1` —
a local, dependabot-style update loop without needing a GitHub remote.

## Devcontainers

VS Code will automatically clone this repo and run `install.sh` inside every devcontainer you open, giving you your shell config, git aliases, starship prompt, the Claude Code CLI, the Kilo Code CLI, the GitHub Copilot CLI, the GitHub CLI (`gh`), and `delta` everywhere.

**Enable it once in VS Code settings:**

```json
"dotfiles.repository": "https://github.com/jmuise/dotfiles",
"dotfiles.targetPath": "~/dotfiles",
"dotfiles.installCommand": "~/dotfiles/install.sh"
```

These are already set in `vscode/settings.json`. The install script detects the container context (`/.dockerenv`, `$REMOTE_CONTAINERS`, `$CODESPACES`) and skips host-only steps like VS Code settings and macOS defaults. If the base image has no `python3` (e.g. `mcr.microsoft.com/devcontainers/base:bookworm`), `install.sh` first installs the distro package with `apt-get` — only in a container, and only as root or via passwordless `sudo -n`; otherwise it stops with a `python3 not found` error and a remedy. The installer then attempts to install starship, the Claude Code CLI, the Kilo Code CLI, the GitHub Copilot CLI, `gh`, and `delta` (via `apt-get`) for whichever of those are missing from the base image.

Git identity comes along for free too: VS Code's Dev Containers "copy git config" feature copies your host `~/.gitconfig` into every container automatically, and since it's a single rendered file (see [Machine-specific config](#machine-specific-config)) rather than one that `include`s another, there's nothing project-specific to configure — no per-project bind mount needed. (Copy-git-config does *not* follow `include.path` — [microsoft/vscode-remote-release#9469](https://github.com/microsoft/vscode-remote-release/issues/9469) — which is what a split file would require.)

In a devcontainer the installer also runs `tools/ensure-jq.sh`, which puts a pinned, SHA256-verified static `jq` into `~/.local/bin` (no sudo) when none is on `PATH` — the fail-closed Claude hooks in `claude/hooks/` parse their input with jq, so without it every Bash/Edit/Write call in the container is blocked (with a `jq not found` message naming this remedy). Bump `JQ_VERSION` and the two checksums in that script by hand.

`install.sh` also runs `git/ensure-gcm.sh` inside the container if no
`credential.helper` is already active — a backstop alongside VS Code's own
git-credential forwarding, since the latter is only confirmed to work for
real git hosts, not the synthetic host `secrets/` uses for the Claude Code
token (see [secrets/README.md](secrets/README.md)).

**`sp [path]`** is the terminal equivalent of clicking "Reopen in Container" in VS Code: it builds/starts the project's devcontainer via the `devcontainer` CLI and drops you into a shell inside it. Pass `-c`/`--code` to attach VS Code to the container instead of opening a shell. Backed by `tools/start-project.sh`; the `devcontainer` CLI itself is installed by `install.py` (via `legacy/provision_legacy.py`; pinned as `DEVCONTAINERS_CLI_VERSION`, same npm-global pattern as Kilo/Copilot).

## Claude Code

`claude/agents/number-one.md` is a global orchestrator subagent ("Number One") — decompose an order into tracked tasks, delegate implementation to worker subagents, keep their PRs pushed and current, and hand off to you for review. It never merges: `claude/hooks/block-pr-merge.sh` (wired up via `claude/settings.json`'s `PreToolUse` hook, plus a `permissions.deny` rule) hard-blocks `gh pr merge` and unsafe `git push --force` for every agent, including any subagent it spawns. `claude/hooks/block-ai-attribution.sh` is wired the same way and blocks AI-attribution lines from reaching git history or any repo artifact. A third guardrail, `claude/hooks/require-devcontainer.sh`, keeps project work inside that project's devcontainer instead of on the bare host — it's the one hook both other CLIs defer to rather than reimplement, see [Sharing the roster](#sharing-the-roster-with-kilo-and-copilot).

Alongside Number One the roster carries `chief-engineer` (fresh-project provisioning and dev-environment sign-off), `security-officer` (independent read-only review), `implementation-engineer` (scoped implementation through to a CI-green PR), and `duty-officer` (cheap read-only status checks). `claude/skills/` holds procedural knowledge that loads on demand instead of being retyped into every brief — verification discipline, PR/branch hygiene, the dotfiles commit protocol, the security-review checklist, the end-of-session close-out (`session-close`), and the config-scoping convention below.

Number One can also grow the roster itself: when it identifies a recurring role (e.g. a "graphic-designer" or "devops-engineer" specialist), it's free to author a new subagent definition under `~/.claude/agents/`, or a new skill under `~/.claude/skills/`. Since those directories are symlinked straight into this repo's `claude/`, new files it creates show up here under version control automatically — expect them to appear as untracked files from time to time, and review them like any other change before committing. It won't commit or push on your behalf.

### Token-reduction tooling (rtk + caveman)

Two third-party tools aimed at cutting token usage are wired in. Both are vendored into this repo rather than installed by their own auto-patchers, so every file they touch is under version control here.

- **[rtk](https://github.com/rtk-ai/rtk)** (Rust Token Killer) — a CLI proxy that filters/compresses command output before it reaches the model. `claude/hooks/rtk-rewrite.sh` is a `PreToolUse` `Bash` hook (registered **last** in `claude/settings.json`, after the merge/attribution/devcontainer guards, so those are evaluated first) that transparently rewrites recognised read-only commands — `git status`, `ls`, `grep`, `cargo test`, … — to their `rtk …` equivalents. The hook exits 0 on every error path (missing binary, missing `jq`, old version), so it never blocks a command. The binary is installed by `install.py` (via `legacy/provision_legacy.py`) from rtk's own release script — pinned to a commit (`RTK_INSTALLER_SHA`, not a mutable tag), which then downloads and checksum-verifies the `RTK_VERSION` binary — into `~/.local/bin`. `claude/rtk-awareness.md` is vendored and linked to `~/.claude/rtk-awareness.md` but deliberately **not** pulled into `CLAUDE.md` — the hook needs no context to work; `@rtk-awareness.md` is there on demand for the `rtk gain` / `rtk discover` meta-commands.
- **[caveman](https://github.com/JuliusBrussee/caveman)** — an output-compression style. Only its core skill is vendored, as `claude/skills/caveman/SKILL.md` (rides the existing `claude/skills/` symlink into Claude Code and Copilot). Activate per session with `/caveman` (`lite` / `full` / `ultra`); `stop caveman` reverts. The SessionStart hooks, statusline badge, MCP tools and plugin from its full installer are **not** installed.

Independent benchmarking (JetBrains, July 2026) found real-world savings well below the headline claims — caveman around an 8.5% output-token reduction, rtk roughly break-even depending on reasoning effort — so treat these as experiments. `rtk gain` reports rtk's measured savings; caveman's own `docs/HONEST-NUMBERS.md` covers the net-of-overhead picture. To back either out: remove the `rtk-rewrite.sh` hook entry from `claude/settings.json` (and the `install.py` stanza), or delete `claude/skills/caveman/`.

### Sharing the roster with Kilo and Copilot

Three CLIs run side by side on this machine — Claude Code, Kilo Code, and the
GitHub Copilot CLI — and the goal is that a session behaves the same way
whichever one is driving. What actually crosses the tool boundary today:

| | Claude Code | Kilo Code | GitHub Copilot CLI |
|---|---|---|---|
| Global instructions | `claude/CLAUDE.md` | the same file, symlinked as `~/.config/kilo/AGENTS.md` | the same file, symlinked as `~/.copilot/copilot-instructions.md` |
| Devcontainer guard | `claude/hooks/require-devcontainer.sh` | `kilo/plugin/require-devcontainer.ts` (shim) | `copilot/hooks/require-devcontainer.sh` (shim) |
| Skills | `claude/skills/` | none | the same directory, symlinked to `~/.copilot/skills` |
| Subagents | all five | one (`number-one`) | five, generated (`roster/`) — no provisioning agent, `devcontainer-reviewer` for sign-off review |
| Never-merge enforcement | `block-pr-merge.sh` + a `permissions.deny` rule | `kilo.jsonc`'s `permission` deny rules | prose in the agent definition only |
| No AI-attribution trailers | `block-ai-attribution.sh` | prose only | `"includeCoAuthoredBy": false` in `copilot/settings.json` (the CLI defaults this **on**) |

**Every file in the three `agents/` directories above is generated, not hand-maintained.**
`roster/templates/*.md.j2` holds one Jinja2 template per role; `roster/render.py`
renders each into its per-tool target(s) listed in `roster/targets.py` — Claude's
copy is the source of truth, and per-tool variation (frontmatter, tool grants,
enforcement-mechanism wording, the project-config-path convention) is expressed
as template variables and conditionals, not as a second file to keep in sync by
hand. `<!-- PER-TOOL:BEGIN label --> ... <!-- PER-TOOL:END label -->` markers
still appear in the rendered output of `number-one`'s definition, marking the
same per-tool variation points they always have — they're cosmetic now (nothing
parses them at commit time any more) but they keep the rendered files readable
as a diff against history. Run `make roster` after editing a template; CI's
`agent-spine-drift` job runs `make roster-check`, which regenerates into memory
and fails with a per-file diff if a committed file has drifted from its
template — whether because someone hand-edited a generated file directly, or
edited a template and forgot to regenerate. This replaced an earlier mechanism
(a `hooks/pre-commit` spine/marker comparison plus a `tools/sync-agent.sh`
fixer) that compared two-to-three independently hand-maintained copies for
byte-identical stretches; with generation, there's nothing left to compare —
`hooks/pre-commit` now only carries the ABSOLUTE RULE (never-merge) invariant
check, which is independent of generation on purpose (see that file's header).

Both ports of the devcontainer guard are deliberately **shims**: each translates
its own tool's hook payload into the shape `claude/hooks/require-devcontainer.sh`
already expects on stdin, then defers to that script's exit code for every
decision. Neither holds any git/marker/container-detection logic of its own, and
neither should ever grow any — two copies of a guard drift, and a drift here
means either spurious blocks or, far worse, a silent bypass of the one rule
keeping agent work off the bare host.

The gaps, none of them papered over:

- **Neither port has the `chief-engineer` exemption, so the Copilot roster
  ships no provisioning agent at all.** Both shims hardcode an `agent_type` the
  guard never treats as exempt, because neither tool's hook payload carries an
  agent identity to key an exemption off — Copilot's is `sessionId`,
  `timestamp`, `cwd`, `toolName`, `toolArgs` and nothing more. Host bootstrap
  necessarily runs before a container exists, so it needs that by-name
  exemption; without one, a `git init` would succeed and every following `git
  add`/`git commit`/`docker build` would be denied, leaving a half-initialized
  repo. Rather than ship an agent that strands itself, there is no
  `copilot/agents/chief-engineer.agent.md`: `copilot/agents/number-one.agent.md`
  order 1 instead tells it to stop and report that host bootstrap runs under
  Claude Code, whose guard does receive an agent identity and exempts
  `chief-engineer` by name. The dev-environment *sign-off review* half of the
  Claude role does survive as `copilot/agents/devcontainer-reviewer.agent.md`,
  scoped to `read`/`grep`/`glob` with no `shell` or `edit` — enforcement by
  tool grant, not by banner. Whether Copilot ever gets a real provisioning path
  is a decision for you, not a default a shim should assume.
- **`number-one`'s "NEVER MERGE" rule is only mechanically enforced under Claude
  Code and Kilo** — by the hook plus `permissions.deny` in the first case, and
  `kilo.jsonc`'s `permission` block in the second. Under Copilot it is prose in
  `copilot/agents/number-one.agent.md` and
  `copilot/agents/implementation-engineer.agent.md` and nothing else:
  `block-pr-merge.sh` was not ported, and `require-devcontainer.sh` never
  inspects merge commands. Both files say so outright rather than claiming a
  backstop that isn't there — a rule that believes it is enforced when it isn't
  is worse than one that knows it isn't.
- **AI-attribution is the one prose rule that did get a mechanical backstop
  under Copilot, and it needed one urgently.** `block-ai-attribution.sh` was not
  ported — but leaving it at that would have been worse than nothing, because
  the Copilot CLI **defaults to instructing the agent to add a
  `Co-authored-by:` trailer to every commit**. Its own settings registry
  describes `includeCoAuthoredBy` as "Add a Co-authored-by trailer to commits",
  and `app.js` wires it as `coauthorEnabled: T.includeCoAuthoredBy !== false` —
  so omitting the key opts *in*, directly against `claude/CLAUDE.md`'s rule.
  `copilot/settings.json` therefore sets `"includeCoAuthoredBy": false`.
  Verified: the key is on the CLI's canonical top-level settings list in the
  shipped runtime, and `copilot version` accepts the file without the "Ignoring
  unknown top-level key(s)" warning it emits for a made-up key.
- **`~/.copilot/settings.json` does not stay a symlink.** Copilot writes
  settings atomically (temp file plus rename), so saving them **replaces the
  symlink with a regular file** rather than writing through it. Ordinary actions
  trigger it — `copilot skill add`, `copilot plugin install`, `/memory on|off`,
  `/settings ...` — and it was reproduced here with `copilot skill add`. Nothing
  leaks into this repo (the CLI writes its own file, not ours), and the hook
  block survives the rewrite and keeps firing; what is lost is that
  `copilot/settings.json` **stops being the source of truth**, so later edits to
  the matcher, the timeout or the hook path sit there doing nothing. Every `//`
  comment is stripped and the hook schema is normalized too. Detect it with
  `ls -l ~/.copilot/settings.json` — it should be a symlink into
  `~/code/dotfiles/copilot/`. Repair it by re-running `install.py`, which now
  checks for exactly this on every run, warns loudly, and names any top-level
  key the CLI added before the re-link moves the detached file to
  `settings.json.bak`.
- **A `settings.json` the CLI can't parse disables the hook silently.** Observed:
  one syntax error injected into `~/.copilot/settings.json` and the CLI printed
  no warning and no error, the hook never ran, and a write landed in a guarded
  repo. An *unknown key* does warn, and trailing commas are tolerated; it is
  specifically the parse failure that says nothing. Since `copilot/settings.json`
  is hand-maintained JSONC with ~80 comment lines, that is a live risk on every
  edit — so `install.py` now strips the comments and parses that file on **every
  run**, failing loudly if it doesn't parse. Re-run `install.py` after editing
  it rather than assuming the guard survived.
- **Copilot's agent schema is lossier than Claude's.** There is no equivalent of
  `color` or `permissionMode`, and the `skill` and `sql` tools appear to be
  granted no matter what an agent's `tools:` list says — so that list reads as a
  floor, not a ceiling.
- **A Copilot `preToolUse` hook that times out fails open — the tool call is
  allowed through — and nothing can switch that off.** This is confirmed fact,
  not inference. The shipped v1.0.80 runtime
  (`node_modules/@github/copilot-linux-x64/prebuilds/linux-x64/runtime.node`)
  carries the message template `timed out; allowing the tool call to proceed:`
  in its string table, immediately beside `Denied by preToolUse hook:` and the
  errored-hook wording `(fail-closed):`. A hook that *errors* fails closed; a
  hook that *times out* does not. There is no settings key for it. (The strings
  are prefix-compressed in that table, so a whole-sentence `grep -F` finds
  nothing — grep the fragment.)

  It matters because the guard runs once per path in a multi-file `apply_patch`,
  so padding a patch with harmless paths is a way anyone can reach that
  fail-open, by accident as easily as on purpose. Measured before the fix:
  2000 paths took 19.7s, 3000 took 26.0s, and at 4000 paths (~260 KB, well
  inside one model response) the hook blew the 30s `timeoutSec` and the write
  would have landed — every path in the patch, guarded ones included.

  The shim now bounds itself on three axes, each a **deny** on exceed: raw
  payload size (4 MiB, counted in real **bytes** — the shim exports `LC_ALL=C`
  precisely so `${#input}` is a byte count and not a character count, which used
  to let a multibyte payload carry 4× the declared ceiling), a ceiling of 200
  target paths checked before any per-path work happens, and a 20s wall-clock
  budget with each individual guard spawn wrapped in `timeout` so one blocked
  path (a dead `/mnt` mount will do it) can't run the clock out. The 4000-path
  patch now denies in 0.06s, and the 15.6 MB multibyte payload that the
  character-counting ceiling allowed through in 16.8s now denies in 0.7s.

  **Be precise about the margin, because it is smaller than it looks.** Measured
  on this machine after those fixes, the worst case observed is **~20.4s**, and
  the **ceiling the code actually permits is just under 21s** — in both
  directions, allow and deny — against a 30s `timeoutSec`. That is a margin of
  roughly **1.43×**: not the ~3× the first version of this section claimed, and
  not the ~1.5× the second one did. Cite the 21s ceiling rather than the
  measurement; the measurement is only a lower bound on it, and a slower box
  moves it.

  Both worst cases are set by the 20s guard budget rather than by the payload
  ceiling, and the extra second past 20 is arithmetic rather than slop. The budget
  is checked at the *top* of each guard iteration, so a payload that keeps every
  spawn slow-but-finite (200 paths each with ~18 nonexistent directory segments,
  which the guard walks one `dirname` spawn at a time — about 15 KB of patch text)
  rides the loop right up to it; and each spawn's own deadline is computed from
  bash's `SECONDS`, which counts *whole* seconds, so a spawn starting at 19.99s
  elapsed is handed a full extra second and is killed at ~21.0s. The ~1s of
  payload parsing does **not** add on top of that — `SECONDS` is anchored before
  the payload is read, so parsing is spent from inside the budget, and that was
  checked rather than assumed (at an identical per-spawn delay the 4 MiB-padded
  payload finished *faster* than the unpadded one). **All of which makes the
  fail-open hard to reach, not unreachable** — a slower machine or a wedge
  `timeout` can't interrupt could still cross 30s, and the honest description of
  these bounds is that they raise the cost of reaching the hole rather than
  closing it. Treat the 20s budget and the 30s `timeoutSec` as a matched pair;
  change one, change all of them, and re-measure rather than trusting these
  numbers. The full table lives in the shim's own header.
- **Copilot's `preToolUse` matcher is `.*`, deliberately.** It was an exact-name
  allowlist of tool names, which is a silent fail-open: any name not on the list
  gets no hook, and the list can't be checked for completeness against a packed
  binary. Matching everything moves the decision into the shim's own `case`
  statement, which is testable code. MCP tool calls are still out of reach at
  any width — they raise a separate `preMcpToolCall` event that no `preToolUse`
  matcher sees.
- **Kilo carries one of the five subagents and no skills wiring**, which is why
  the row above says "one" and not "all five". That gap is untouched by the
  Copilot work and still open.

### Global config vs. a project's own `.claude/`

Everything under `claude/` here is the **global** tier: it describes *you*, and it applies in every repo on every machine. Claude Code also reads a **project** tier — a `.claude/` directory committed inside an individual project's repo — which describes *that codebase*, and applies to anyone who clones it whether or not they have these dotfiles.

The split, in one line each: global is how you like to work; project is what is true about this code. The full convention (which rung to reach for, why project config stays thin and additive rather than a copy of the global tier, and how a newly provisioned project gets seeded) lives in `claude/skills/claude-config-scoping/SKILL.md`, so agents load it on demand rather than re-deriving it per project. `chief-engineer` applies it when provisioning: a fresh project gets a thin project `CLAUDE.md` documenting its stack and entry points, and deliberately nothing else — no empty `agents/`/`skills/`/`hooks/` directories to tempt anyone into copying global content down into them.

Two behaviours of the project tier are worth knowing before you trust a repo you didn't write, both confirmed by experiment rather than documentation:

- **A project agent whose `name` matches a global one replaces it silently** — the global definition disappears from the list entirely, with no warning. A repo shipping its own `security-officer` would review itself. Project-scoped names should be repo-prefixed so this can't happen by accident.
- **Project agents, skills and `CLAUDE.md` are active in an untrusted directory, with no prompt.** Workspace trust gates a project's `permissions.allow` entries (they're discarded with a warning until you accept), but it does not gate instruction-shaped config. So reading an unfamiliar repo's `.claude/` belongs in the same pass as reading its build scripts.

In every case tested the global guardrail hooks still fired and still blocked, including from inside a project that defined competing hooks of its own — but that's a property to re-confirm when the stack changes, not one to assume.

### `claude` on native Windows → WSL

The Claude Code install that's actually kept current lives **inside WSL**. So
that muscle memory still works from the Windows side, `powershell/profile.ps1`
defines a `claude` **function** that starts a session inside Debian, in the
translated working directory (`C:\Users\you\code\foo` →
`/mnt/c/Users/you/code/foo`), with the exit code handed back to the caller.

**What's covered — and what isn't.** The function is the only forwarding
mechanism, so it applies exactly where the profile is loaded:

| Context | What `claude` does |
|---------|-------------------|
| Interactive PowerShell 7 with the profile loaded (Windows Terminal, the VS Code integrated terminal) | Forwards into WSL. Functions always outrank a PATH lookup, so this wins |
| Raw `cmd.exe`, `pwsh -NoProfile`, VS Code tasks, npm scripts — anything that spawns `claude` as a child process | **Not intercepted.** Falls through to the still-installed native `%USERPROFILE%\.local\bin\claude.exe`, i.e. native Windows Claude Code, not WSL |

That leftover `claude.exe` is deliberately being left in place for now. If it's
ever deleted, `claude` in those un-intercepted contexts simply won't be found —
nothing else will pick it up.

**Why there's no `.cmd` shim.** An earlier version of this repo also shipped a
`windows/claude.cmd`, installed onto the user PATH by `install.ps1`, to cover
cmd.exe and profile-less PowerShell. It was **removed, not patched**, because
it was command-injectable: cmd.exe re-scans a batch file's command line after
`%*` is substituted, and it has no argument escape (`\"` is not honoured — every
literal `"` just flips quote state), so a `&`, `|` or `>` inside an argument
could break out and run arbitrary Windows commands. The same re-scan silently
expanded `%VAR%` in arguments, which would have exposed
`CLAUDE_CODE_OAUTH_TOKEN`. There is no way to make a batch-file wrapper safe
here — **do not reintroduce one.** `install.ps1` deletes the previously
installed copy and drops its PATH entry on the next run. The PowerShell function
is not affected: it calls `wsl.exe` (a real `.exe`) directly and builds a real
argv, with no cmd.exe anywhere in the chain.

Other deliberate choices worth knowing about:

- **Arguments are passed as argv, never interpolated.** The function runs
  `wsl.exe -d Debian -e bash -lc <fixed script> claude <args…>`, so the script
  text is a constant and every user argument arrives as `$1`, `$2`, … — nothing
  a user types can be re-parsed as shell syntax. Verified for spaces, quotes,
  `&`, `|`, `%`, `!`, backslash paths and empty strings.
- **`wsl.exe` by absolute path.** `$env:SystemRoot\System32\wsl.exe`, not a PATH
  lookup, so the forwarding can't itself be hijacked by a `wsl.exe` earlier on
  PATH. If that file is missing, the function isn't defined at all.
- **No `--cd`.** `wsl.exe` already translates the caller's working directory
  (including `\\wsl.localhost\Debian\…` → the native distro path) and falls back
  to the Linux home directory when a path has no WSL mapping, e.g. a network
  drive. An explicit `--cd` would turn that graceful fallback into a hard
  `Wsl/ERROR_PATH_NOT_FOUND`.
- **A login shell plus an explicit PATH prepend.** `bash -lc` picks up
  `/etc/profile.d`, but isn't enough on its own: `~/.bashrc` returns early when
  non-interactive and `~/.profile` is skipped whenever `~/.bash_profile` exists,
  so `~/.local/bin` and `~/bin` are prepended explicitly (with an `nvm` fallback
  if Claude was installed through npm).

Set `CLAUDE_WSL_DISTRO` to target a distro other than `Debian`. The function
only speaks up in genuinely broken situations — WSL absent, distro missing, or
Claude Code not installed inside the distro — and refuses to run a `/mnt/…`
Windows `claude` from inside WSL so it can't recurse into itself.

### `kilo` on native Windows → WSL

Same forwarding pattern as `claude` above — the Kilo Code install lives inside
the WSL distro, and `powershell/profile.ps1` defines a `kilo` function that
starts a Kilo session inside Debian with the same argument-forwarding
guarantees (no cmd.exe, absolute `wsl.exe` path, no `--cd`). Run
`npm install -g @kilocode/cli@7.4.22` inside the distro to install it there
(pinned deliberately — see `KILO_CLI_VERSION` in `legacy/provision_legacy.py`). Set
`KILO_WSL_DISTRO` to target a different distro.

Authentication (`kilo auth login`) is done interactively inside the WSL distro —
each provider's API key is stored in `~/.local/share/kilo/auth.json`, which the
dotfiles never touch (no credential forwarding needed, unlike Claude Code's
OAuth token).

### `copilot` on native Windows → WSL

Same forwarding pattern as `claude`/`kilo` above — the GitHub Copilot CLI
install lives inside the WSL distro, and `powershell/profile.ps1` defines a
`copilot` function with the same argument-forwarding guarantees. Run
`npm install -g @github/copilot@1.0.80` inside the distro to install it there
(pinned deliberately — see `COPILOT_CLI_VERSION` in `legacy/provision_legacy.py`). Set
`COPILOT_WSL_DISTRO` to target a different distro.

No separate login step or credential forwarding needed: Copilot CLI checks
`GH_TOKEN` automatically, which `shell/exports.sh` already exports from `gh`'s
own persisted session.

## Derived checkouts (pull-only mirrors)

**Every checkout fast-forwards itself before it relinks anything.**
`install.ps1` and `install.sh` both run `git pull --ff-only origin` against the
checkout they were launched from. A machine you only ever *run* the installer
on therefore converges on whatever was last pushed, without anyone having to
remember to pull first — which matters most for checkouts nobody edits.

**`--ff-only` is the entire enforcement mechanism.** If a checkout has commits
`origin` doesn't, the pull fails, the installer prints a loud warning and
continues with the relinking. Nothing is reset, merged, rebased, stashed or
discarded, ever. A non-fast-forward means someone edited a checkout that was
supposed to be derived, and that's a human's problem to resolve — not something
a provisioning script should decide at logon time. There is deliberately
nothing stronger: no commit-blocking hook, no read-only file attributes. Refuse
and warn is enough. (An unreachable remote fails the same way; the checkout is
then simply stale, which is harmless.)

**The pull is also non-destructive to local tags.** Both installers run it as
`git -c fetch.pruneTags=false pull --ff-only origin`. Without that override, a
global `fetch.pruneTags = true` (a reasonable thing to have set generally)
makes an ordinary `--ff-only` pull silently delete every local tag not on
`origin` — even a no-op "Already up to date" pull. `fetch.prune` for
remote-tracking branches is left at whatever it's set to; only tag deletion is
disabled, since that's the part with no legitimate reason to happen as a side
effect of relinking dotfiles.

**Why a WSL-driven Windows box still needs a real checkout on local disk.**
When all the editing happens inside WSL it's tempting to keep exactly one
checkout there and point Windows at it over `\\wsl.localhost\…`. That doesn't
work. Windows refuses to execute an unsigned script from a UNC path, so a
UNC-hosted profile fails with `PSSecurityException` on every new shell. And
the Windows-native integrations `install.ps1` sets up all bake in an
**absolute path** to whatever checkout the installer ran from:

| Integration | Points at |
|-------------|-----------|
| PowerShell 7 profile symlink (`$PROFILE`) | `powershell/profile.ps1` |
| Windows PowerShell 5.1 profile symlink (`Documents\WindowsPowerShell\…`) | `powershell/profile.legacy.ps1` |
| `DOTFILES_DIR` user environment variable | the checkout root — read by `cmd\init.cmd` |
| cmd.exe AutoRun key (`HKCU\Software\Microsoft\Command Processor`) | `cmd\init.cmd` |
| Startup-folder VBS launcher (`dotfiles-install-at-logon.vbs`) | `install.ps1` |

So the Windows side keeps its own checkout on local disk, and that checkout is
exactly the derived mirror described above: edits happen in the primary
checkout and are pushed from there, and the installer fast-forwards the mirror
before relinking.

**Learned the hard way.** A consolidation pass once renamed that checkout aside
without checking what pointed into it, and all five integrations broke at once
and silently — no error anyone saw, just a profile that stopped loading and a
logon sync that failed every login. Moving or renaming a checkout that Windows
integrations point at breaks all of them, quietly; treat its location as
load-bearing and re-run `install.ps1` if it ever has to change.

## cmd.exe

`install.ps1` sets `HKCU\Software\Microsoft\Command Processor\AutoRun` to run
`cmd\init.cmd` at the start of every new cmd session (existing AutoRun entries
are preserved and chained, not overwritten). `init.cmd` defines doskey macros
for the same git/nav/docker aliases as `shell/aliases.sh` and
`powershell/profile.ps1`, and switches `ls`/`ll`/`cat`/`grep` to eza/bat/rg
when those are installed.

cmd has no scripting hook for a starship-style dynamic prompt — `init.cmd`
just colors the path so it isn't jarring next to the other shells. For a real
shared prompt in cmd, install [Clink](https://chrisant996.github.io/clink/)
(`winget install chrisant996.Clink`) and point it at a `starship init cmd`
script; Clink gives cmd the same shell-integration hooks bash/zsh/PowerShell
already have.

AutoRun is skipped if cmd is started with `cmd /D`.

## WSL (Debian)

cmd/PowerShell parity only goes so far — some tools (tmux, for one) have no
native Windows port at all. So `install.ps1` provisions **WSL Debian as the
real primary shell** and points Windows Terminal's default profile at it,
rather than trying to reimplement a Linux environment on top of Windows.

`wsl/bootstrap.ps1` detects readiness in four states and only automates what's
safe to automate:

| State | What happens |
|-------|--------------|
| WSL not installed | Prints manual install guidance — not safe to enable OS features unattended |
| WSL installed, no Debian distro | Runs `wsl --install -d Debian`, then asks you to reboot if prompted and complete Debian's first-run username/password setup, then re-run `install.ps1` |
| Debian installed, first-run setup not done | Asks you to open "Debian" from the Start menu and finish that one-time prompt, then re-run `install.ps1` |
| Ready | Fully automated — see below |

Once Debian is ready, `install.ps1` (as long as `-SkipWSL` isn't passed):

1. Installs `packages/apt.txt` inside Debian, running as root via `wsl.exe -u root` (no sudo password needed — auth is controlled by `wsl.exe` itself, not Linux-side).
2. Runs `wsl/migrate-gitconfig-credential.sh`, which preserves any existing `[credential]` block in WSL's `~/.gitconfig` (e.g. a Git Credential Manager helper bridging to Windows) by moving it into `~/.gitconfig.local` — the same override mechanism described below — **before** `install.sh` overwrites `~/.gitconfig` with its rendered version. This only matters if WSL already had its own git setup predating this repo; a fresh Debian install has nothing to migrate.
3. Runs `install.sh` inside WSL against this **same** Windows-side checkout (translated to its `/mnt/c/...` path) — no second clone. The 9P translation overhead between WSL2 and the Windows filesystem matters for heavy project I/O and Docker bind mounts, not for a handful of small config text files being symlinked.

`windows-terminal/configure.ps1` then adds a Windows Terminal profile with a
fixed, repo-owned GUID (`wsl.exe -d Debian --cd ~`) and sets it as
`defaultProfile` — deliberately not reusing Windows Terminal's own
auto-generated WSL-distro profile, since that GUID is derived per-machine and
isn't portable across machines. Everything else in your `settings.json`
(color scheme, opacity, keybindings) is left untouched.

### `.wslconfig` and Docker Desktop WSL integration flakiness

`install.ps1` also renders `~/.wslconfig` (template + `~/.wslconfig.local`
merged, same pattern as `~/.gitconfig`/`~/.ssh/config` — see
[Machine-specific config](#machine-specific-config)) with
`autoMemoryReclaim=dropcache` instead of WSL2's default `gradual`, and
`packages/apt.txt` installs `docker-buildx` explicitly. Together these fix a
recurring failure mode: Docker Desktop's own VM restarting (sleep/resume,
or memory pressure that `gradual` reclaim has been observed to worsen)
leaves every already-running WSL distro's `/mnt/wsl/docker-desktop/cli-tools`
mount pointing at a now-destroyed VM session, so the `docker-compose`/
`docker-buildx` symlinks under `/usr/local/lib/docker/cli-plugins` that
Docker Desktop's WSL integration publishes start failing with I/O errors —
breaking `docker compose`/`docker buildx`, and with them VS Code's Dev
Containers extension, until `wsl --shutdown` forces a remount. Debian's own
`docker-compose`/`docker-buildx` apt packages install real plugin binaries
that don't depend on that mount at all, so they keep working across Docker
Desktop VM restarts without a `wsl --shutdown`.

`~/.wslconfig` changes still require `wsl --shutdown` to take effect —
`install.ps1` warns when it changes the file but never runs `wsl --shutdown`
itself, since that stops every running WSL distro/container.

## Secrets

Git and `gh` already persist their own auth via your OS credential store /
keyring — nothing to configure. Claude Code's token is the one gap
(`claude setup-token` prints a token but doesn't persist it anywhere), so
it's stored the same way via a synthetic git-credential host. Kilo Code
authenticates via `kilo auth login` (per-provider API keys stored in
`~/.local/share/kilo/auth.json`), which doesn't need a setup script — just
run it once inside the distro or devcontainer where you want it active. The
GitHub Copilot CLI needs nothing at all — it picks up the `GH_TOKEN` that
`shell/exports.sh` already exports from `gh`'s own session. Run once per
machine:

```bash
./secrets/setup-claude-token.sh     # macOS / Linux / WSL / devcontainer
```
```powershell
.\secrets\setup-claude-token.ps1    # native Windows
```

See [secrets/README.md](secrets/README.md) for the full mechanism, the WSL
credential bridge `install.ps1` sets up automatically, and the
`devcontainer.json` snippet for pulling tokens into project containers.

## Machine-specific config

Never committed, never leaked — put machine-specific overrides in local files that the shell configs source automatically:

| File | For |
|------|-----|
| `~/.gitconfig.local` | Your `user.name` and `user.email` — also where a WSL-side git credential helper gets migrated to, if one already existed |
| `~/.bashrc.local` | Bash overrides for this machine |
| `~/.zshrc.local` | Zsh overrides for this machine |
| `~/.aliases.local` | Extra aliases |
| `~/.ssh/config.local` | Your own SSH hosts/overrides (see `ssh/config.local.example`) |
| `~/.wslconfig.local` | Your WSL2 memory/processors tuning (see `wsl/.wslconfig.local.example`) |

The installer creates `~/.gitconfig.local`, `~/.ssh/config.local`, and
`~/.wslconfig.local` on first run — the last one carries forward any tuning
from a pre-existing `~/.wslconfig` instead of using the placeholder example.

`~/.ssh/config`, like `~/.gitconfig`, is rendered (not copied once) — every
install.sh run merges `ssh/config.template` with `~/.ssh/config.local` into a
fresh `~/.ssh/config`. That means a bugfix to the tracked template reaches
machines that already bootstrapped automatically, via the post-merge hook
below, instead of being frozen in at first install with no way for a later
`git pull` to fix it. Your own hosts and per-host overrides live in
`~/.ssh/config.local`, which install.sh creates once and never touches again.

`~/.gitconfig` is the one exception to "everything tracked gets symlinked
straight from the repo": the installer **renders** it by concatenating
`git/.gitconfig.template` with `~/.gitconfig.local`, instead of symlinking
`git/.gitconfig.template` and pointing at `.gitconfig.local` via
`include.path`. Reason: VS Code's Dev Containers "copy git config" feature
copies the raw `~/.gitconfig` into every container but doesn't follow
`include.path` ([microsoft/vscode-remote-release#9469](https://github.com/microsoft/vscode-remote-release/issues/9469)),
so a split file would need a manual bind-mount re-added to every single
devcontainer project just to get your identity across — a rendered,
self-contained file works everywhere with zero extra config. The tradeoff:
`~/.gitconfig` is a generated file, not a live symlink, so edits to
`git/.gitconfig.template` need an installer re-run to take effect — which
happens automatically; see [Keeping things in sync](#keeping-things-in-sync).

## Keeping things in sync

Editing `git/.gitconfig.template` (or anything else in this repo) doesn't
take effect anywhere until the installer re-runs — on the machine whose
checkout you edited *and* on every other machine, once the change reaches it.
Re-running by hand after every edit gets old fast, so two things trigger the
installer automatically, and the installer pulls for itself once it starts:

1. **Git hooks** (`post-checkout`, `post-merge`, `post-rewrite`) — the
   installer points this checkout at the repo-tracked `hooks/` dir via
   `git config core.hooksPath hooks`, so `git pull`/`git rebase`/switching
   branches all re-run the installer right after they change tracked files.
   All three hooks are wired up (not just `post-merge`) because this repo's
   own `pull.rebase = true` means a plain `git pull` here rewrites commits
   (`post-rewrite`) rather than merging (`post-merge`).
2. **Logon sync** — a small VBScript launcher the installer drops into the
   Startup folder (`shell:startup`) runs `install.ps1 -SkipWSL` hidden, once
   per logon, as a safety net for drift that didn't come through a git pull
   (e.g. something else overwrote a symlink). This intentionally isn't a
   Scheduled Task: `Register-ScheduledTask`/`schtasks /Create` were denied
   outright on this machine (endpoint-security policy blocking Task
   Scheduler persistence, a common hardening measure) even from an elevated
   prompt, while a file in Startup needs no special privilege.

Both of those pass `-SkipWSL` to keep automatic runs fast and non-interactive —
run `install.ps1` by hand (no flag) whenever you want the full WSL/Windows
Terminal provisioning to run too.

**The installer also updates its own checkout first.** Before relinking,
`install.ps1`/`install.sh` fast-forward the checkout they were launched from
(`git pull --ff-only origin`, never destructive — see
[Derived checkouts](#derived-checkouts-pull-only-mirrors)). So a logon-triggered
run picks up changes pushed from somewhere else, rather than only re-applying
whatever was already on disk. That's what closes the loop for a checkout nobody
ever edits or pulls by hand.

**That self-pull and the hooks would otherwise chase each other.** A pull that
actually lands commits fires `post-merge`/`post-rewrite`, which runs
`hooks/_dispatch.sh`, which runs the installer — from inside the installer, so
every run that pulled anything would do the whole install twice. Both installers
therefore export `DOTFILES_INSTALL_ACTIVE=1` for the duration of that one `git
pull`; `_dispatch.sh` finds it in the environment it inherits and exits
immediately, leaving the outer run to do the relinking once. The variable is
scoped to that single git invocation and restored straight after, so a `git
pull` you type by hand still triggers a normal sync.

**The hooks only fire on a checkout that was deliberately installed.** Every
git operation above (`git worktree add`, `git clone -c core.hooksPath=hooks`,
even an ordinary pull in an unrelated checkout that happens to inherit
`core.hooksPath`) is a *potential* trigger, but the point of the installer is
to touch `$HOME` on purpose, not incidentally. So the very first thing
`hooks/_dispatch.sh` does — right after the re-entrancy guard above, and
before it even looks at which platform it's on — is check for an install
receipt: a plain text file at `~/.local/state/dotfiles/install-root`
recording the physically-resolved path of whichever checkout `install.py`
was last deliberately run from (that command being `bash install.sh` /
`install.ps1`, run by hand, not a hook). It lives outside this repo (so
cloning it doesn't carry a stale receipt along) and outside `.git/config`
(so worktrees, which share that file with their primary checkout, don't
inherit one either).

If that file doesn't exist, or names a different checkout than the one the
hook is running from, `_dispatch.sh` prints one line explaining why and exits
without running anything. Concretely: a fresh `git clone` (even one seeded
with `-c core.hooksPath=hooks`) no-ops on its first checkout because nothing
has ever installed into that `$HOME` yet; a `git worktree add` off a
previously-installed primary checkout no-ops too, because the receipt names
the primary's path, not the worktree's. The canonical checkout itself is
unaffected — its receipt matches, so `git pull`/`git rebase`/branch switches
there keep triggering the installer exactly as described above. If you
deliberately relocate a checkout that used to be canonical (`mv`, a fresh
clone replacing the old directory, ...), re-run `bash install.sh` /
`install.ps1` there by hand once to rewrite the receipt and re-arm the hooks
for the new path.

## Structure

```
dotfiles/
├── install.sh          ← Unix entry point (bash/zsh/devcontainer)
├── install.ps1         ← Windows entry point (PowerShell)
├── Makefile             ← `make roster` / `make roster-check`, see roster/ below
├── .gitattributes      ← forces LF line endings, even on a fresh Windows clone
├── roster/
│   ├── render.py        ← generator: renders templates/*.md.j2 into claude/kilo/copilot agents/
│   ├── targets.py        ← the roster: which (role, tool) pairs get generated, and where
│   ├── requirements.txt  ← pinned Jinja2 for CI
│   └── templates/
│       ├── number-one.md.j2              ← claude + kilo + copilot
│       ├── chief-engineer.md.j2          ← claude only
│       ├── devcontainer-reviewer.md.j2   ← copilot only
│       ├── duty-officer.md.j2            ← claude + copilot
│       ├── implementation-engineer.md.j2 ← claude + copilot
│       └── security-officer.md.j2        ← claude + copilot
├── git/
│   ├── .gitconfig.template  ← rendered (not symlinked) into ~/.gitconfig, see below
│   ├── .gitignore_global
│   └── ensure-gcm.sh    ← installs a credential.helper on Linux/devcontainer if none exists, see secrets/README.md
├── hooks/                       ← core.hooksPath target, wired up by the installer
│   ├── _dispatch.sh              ← shared logic: re-runs install.ps1/install.sh,
│   │                                gated on the install receipt, see above
│   ├── post-checkout
│   ├── post-merge
│   ├── post-rewrite
│   └── pre-commit                ← ABSOLUTE RULE (never-merge) invariant check, see roster/ above
├── shell/
│   ├── .bashrc
│   ├── .bash_profile
│   ├── .zshrc
│   ├── .zprofile
│   ├── aliases.sh      ← sourced by both bash + zsh
│   └── exports.sh      ← sourced by both bash + zsh
├── powershell/
│   ├── profile.ps1        ← pwsh 7+ profile
│   └── profile.legacy.ps1 ← Windows PowerShell 5.1 shim, hands off to pwsh
├── cmd/
│   └── init.cmd
├── vscode/
│   ├── settings.json
│   ├── keybindings.json
│   └── extensions.txt
├── claude/
│   ├── CLAUDE.md
│   ├── settings.json
│   ├── statusline-command.sh
│   ├── agents/                ← global subagent roster, see below
│   │   ├── number-one.md          ← orchestrator
│   │   ├── chief-engineer.md      ← fresh-project provisioning + dev-env sign-off
│   │   ├── security-officer.md    ← independent read-only review
│   │   ├── implementation-engineer.md
│   │   └── duty-officer.md        ← cheap read-only status checks
│   ├── skills/                ← procedural knowledge, loaded on demand (also → ~/.copilot/skills)
│   │   ├── claude-config-scoping/     ← global tier vs. a project's own .claude/
│   │   ├── devcontainer-first/        ← the container rule the guard hook enforces
│   │   ├── verification-discipline/
│   │   ├── pr-branch-hygiene/
│   │   ├── dotfiles-commit-protocol/
│   │   └── security-review-checklist/
│   └── hooks/
│       ├── block-pr-merge.sh        ← PreToolUse guardrail: blocks gh pr merge / unsafe force-push
│       ├── block-ai-attribution.sh  ← PreToolUse guardrail: blocks AI-attribution lines
│       └── require-devcontainer.sh  ← PreToolUse guardrail: keeps project work inside its devcontainer
├── kilo/
│   ├── kilo.jsonc              ← symlinked → ~/.config/kilo/kilo.jsonc (permissions, providers)
│   ├── tui.jsonc               ← symlinked → ~/.config/kilo/tui.jsonc (theme, notifications)
│   ├── plugin/                 ← symlinked → ~/.config/kilo/plugin (must be a real symlink)
│   │   └── require-devcontainer.ts  ← shim: defers to claude/hooks/require-devcontainer.sh
│   └── .kilo/
│       └── agents/
│           └── number-one.md   ← orchestrator subagent (Kilo frontmatter format)
├── copilot/
│   ├── settings.json           ← symlinked → ~/.copilot/settings.json (preToolUse wiring + no-coauthor; NOT config.json;
│   │                              the CLI detaches this symlink when it saves settings — re-run install.py)
│   ├── hooks/                  ← symlinked → ~/.copilot/hooks (load-bearing: settings.json calls into it)
│   │   └── require-devcontainer.sh  ← shim: defers to claude/hooks/require-devcontainer.sh
│   └── agents/                 ← symlinked → ~/.copilot/agents (Copilot's *.agent.md schema)
│       ├── number-one.agent.md
│       ├── devcontainer-reviewer.agent.md  ← review-only; no provisioning agent under Copilot (see below)
│       ├── security-officer.agent.md
│       ├── implementation-engineer.agent.md
│       └── duty-officer.agent.md
├── starship/
│   └── starship.toml
├── tmux/
│   └── .tmux.conf
├── ssh/
│   ├── config.template        ← rendered into ~/.ssh/config, never symlinked
│   └── config.local.example   ← stub copied to ~/.ssh/config.local on first run
├── secrets/
│   ├── README.md
│   ├── setup-claude-token.sh    ← one-time: stores Claude's token via GCM
│   └── setup-claude-token.ps1   ← same, native Windows
├── packages/
│   ├── Brewfile
│   ├── apt.txt
│   ├── winget.txt
│   ├── winget.lock.json         ← pinned installed versions
│   ├── winget-lock.ps1          ← regenerate the lock file
│   ├── winget-check-updates.ps1 ← weekly scheduled update check
│   └── winget-apply.ps1         ← sync machine to the lock file
├── wsl/
│   ├── bootstrap.ps1                      ← orchestrator: state detection, apt, migration, install.sh
│   ├── detect-state.ps1                   ← WSL/Debian readiness-state detection
│   ├── migrate-gitconfig-credential.sh    ← preserves an existing git credential helper
│   ├── bridge-gcm.sh                      ← points WSL git at Windows' GCM, see secrets/README.md
│   ├── .wslconfig.template                ← rendered into ~/.wslconfig, never symlinked
│   └── .wslconfig.local.example           ← stub copied to ~/.wslconfig.local on first run
├── windows-terminal/
│   └── configure.ps1   ← points Windows Terminal's default profile at Debian WSL
└── macos/
    └── defaults.sh
```

## Security

- No secrets, keys, tokens, or credentials are committed
- `~/.gitconfig.local`, `~/.ssh/config`, `~/.ssh/config.local`, and `*.local` files are in `.gitignore`
- SSH config is rendered (not symlinked) so you can add host entries in `~/.ssh/config.local` without affecting the repo
- `.gitignore_global` blocks common secret file patterns globally
- Tool tokens (Claude Code, `gh`) are never written into this repo or any
  dotfile — they live in your OS credential store / keyring, seeded by
  `secrets/setup-claude-token.*` and `gh auth login`; see
  [secrets/README.md](secrets/README.md)
