#!/usr/bin/env python3
"""
install.py -- Layer 2 of the three-layer provisioning split (see issue #35):
the dotfiles symlink farm. No Ansible dependency. Called by install.sh and
install.ps1; not meant to be run directly.

Scope, deliberately narrow:
  * Pure symlinking of this repo's tracked config files into $HOME.
  * Profile-gated linking of the AI config directory (~/.claude) -- see resolve_ai_gate() below and
    profile/README.md for the contract.
  * The install receipt (~/.local/state/dotfiles/install-root), preserved
    here rather than deleted, because hooks/_dispatch.sh's #54 security fix
    depends on it naming this checkout. See the "install receipt" section
    below for the full reasoning.
  * The git identity / git-credential-manager prerequisite chain that has to
    run, in order, *before* ~/.gitconfig can be rendered correctly on a
    fresh machine. See the "git" section below for why this one chunk of
    otherwise machine-provisioning-shaped code stays here instead of moving
    to legacy/provision_legacy.py.

Everything else this repo used to do from install.py that is *not* one of
the above -- package/binary installs, CLI installs, credential-store writes,
credential-forwarding checks -- has moved to
legacy/provision_legacy.py, invoked once near the end of this script. See
that module's docstring for why it exists and when each chunk it carries is
expected to go away.

Usage (via wrappers):
    ./install.sh [--dry-run]
    .\\install.ps1 [-DryRun]
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

# Never crash on a glyph the output can't encode. Log lines carry ▶ ✔ ⚠ ✖ and
# arrows; when stdout/stderr is a pipe or file on Windows (git hooks, captured
# output) Python encodes with the ANSI code page (cp1252), which has none of
# them, so the very first log() raised UnicodeEncodeError and aborted the
# install. Keep whatever encoding the stream has and substitute '?' instead.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(errors="replace")

DOTFILES = Path(__file__).parent.resolve()
HOME = Path.home()

# ── profile reader ───────────────────────────────────────────────────────────
# profile/profile.py is the ONE shared implementation of the profile contract
# (profile/README.md) -- the shell reader, this linker, and Ansible all defer
# to it rather than each parsing the file themselves. Imported by path, same
# pattern profile/test_profile.py already uses, and aliased away from the
# stdlib `profile` module (cProfile-adjacent) that this shadows on sys.path.
sys.path.insert(0, str(DOTFILES / "profile"))
import profile as _profile_mod  # noqa: E402  (profile/profile.py, not stdlib `profile`)

# ── args ──────────────────────────────────────────────────────────────────────
parser = argparse.ArgumentParser(add_help=False)
parser.add_argument("--dry-run", action="store_true")
ARGS = parser.parse_args()
DRY_RUN = ARGS.dry_run

# ── helpers ───────────────────────────────────────────────────────────────────
BLUE = "\033[0;34m"; GREEN = "\033[0;32m"; YELLOW = "\033[0;33m"; RED = "\033[0;31m"; RESET = "\033[0m"

def log(m):     print(f"{BLUE}▶{RESET} {m}")
def success(m): print(f"{GREEN}✔{RESET} {m}")
def warn(m):    print(f"{YELLOW}⚠{RESET} {m}")
def error(m):   print(f"{RED}✖{RESET} {m}", file=sys.stderr)

def link(src: Path, dst: Path) -> bool:
    """Symlink dst -> src. Returns True iff this changed dst on disk (or would,
    under --dry-run) -- i.e. dst wasn't already correctly linked to src. Callers
    use this to tell a real change from a no-op re-link, e.g. to decide whether
    a shell-init file actually changed and a new shell is needed."""
    src, dst = Path(src), Path(dst)
    already_linked = dst.is_symlink() and dst.readlink() == src
    if DRY_RUN:
        print(f"  {'up to date' if already_linked else 'link'}: {src} → {dst}")
        return not already_linked
    if already_linked:
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink():
        dst.unlink()
    elif dst.exists():
        warn(f"Backing up {dst} → {dst}.bak"); dst.replace(str(dst) + ".bak")
    dst.symlink_to(src)
    success(f"linked {dst}")
    return True

def unlink_gated(dst: Path) -> None:
    """Remove dst iff it is a symlink pointing INTO this checkout.

    Used when a profile switch narrows and a previously-linked AI config
    path (~/.claude, or something under it) needs to come back out. Deliberately conservative in both
    directions required by #39: never touches a non-symlink (a user's own
    real file/directory there is left alone, same as link()'s backup-to-.bak
    behaviour would suggest, but here there is nothing to install in its
    place, so there is nothing to even back up), and never touches a
    symlink that resolves outside this checkout (some other tool's or the
    user's own symlink, unrelated to dotfiles).
    """
    dst = Path(dst)
    if not dst.is_symlink():
        return
    target = dst.readlink()
    target_abs = target if target.is_absolute() else (dst.parent / target)
    try:
        target_abs = target_abs.resolve(strict=False)
    except OSError:
        return  # can't resolve -- be conservative, don't touch it
    dotfiles_resolved = DOTFILES.resolve()
    inside_repo = target_abs == dotfiles_resolved or dotfiles_resolved in target_abs.parents
    if not inside_repo:
        return
    if DRY_RUN:
        print(f"  unlink (profile-gated off): {dst} → {target}")
        return
    dst.unlink()
    success(f"unlinked {dst} (profile-gated off)")

def apply_gated_links(action: bool | None, entries) -> None:
    """Apply the AI-gate tri-state to every (src, dst) pair.

    `action` is the tri-state resolve_ai_gate() returns as its second element,
    not a plain bool -- do not coerce it with `if action:` at a new call site,
    that silently collapses `None` (leave alone) into the unlink branch:

      * True  -> link every entry.
      * False -> unlink every entry (via unlink_gated() -- see its docstring
        for the safety rules on removal).
      * None  -> touch NOTHING. This is the invalid-profile state: there is no
        basis to decide add or remove, so every dst is left exactly as it is
        on disk, whether that's linked, unlinked, or something else entirely.
    """
    if action is None:
        return
    for src, dst in entries:
        if action:
            link(src, dst)
        else:
            unlink_gated(dst)

def render(content: str, dst: Path, marker: str):
    dst = Path(dst)
    if DRY_RUN:
        print(f"  render: → {dst}"); return
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink():
        dst.unlink()
    elif dst.exists():
        try:
            existing = dst.read_text(errors="replace")
        except OSError:
            existing = ""
        if not existing.startswith(marker):
            warn(f"Backing up {dst} → {dst}.bak"); dst.replace(str(dst) + ".bak")
    dst.write_text(content, encoding="utf-8")
    success(f"rendered {dst}")

def render_ssh_template(template: str, windows: bool) -> str:
    """Resolve ssh/config.template's `# >>> unix-only` ... `# <<< unix-only`
    blocks: keep their contents everywhere except Windows, where they're
    dropped (Windows OpenSSH can't do Unix-socket connection sharing). The
    marker lines themselves are always removed. Self-contained on purpose --
    tests/test_ssh_config_render.py extracts and runs this function alone."""
    out, inside, skipping = [], False, False
    for n, line in enumerate(template.splitlines(keepends=True), 1):
        tag = line.strip()
        if tag == "# >>> unix-only":
            # Unbalanced or nested markers would silently drop the rest of
            # the file on Windows, so refuse them on every platform.
            if inside:
                raise ValueError(f"ssh/config.template:{n}: nested '# >>> unix-only'")
            inside, skipping = True, windows
        elif tag == "# <<< unix-only":
            if not inside:
                raise ValueError(f"ssh/config.template:{n}: '# <<< unix-only' without an opening marker")
            inside, skipping = False, False
        elif not skipping:
            out.append(line)
    if inside:
        raise ValueError("ssh/config.template: '# >>> unix-only' is never closed")
    return "".join(out)

_EMPTY = subprocess.CompletedProcess([], 1, stdout="", stderr="")

def run(*cmd, timeout=30, **kw):
    try:
        return subprocess.run(list(cmd), capture_output=True, text=True, timeout=timeout, **kw)
    except subprocess.TimeoutExpired:
        warn(f"Command timed out ({timeout}s): {' '.join(str(c) for c in cmd)}")
        return _EMPTY

def _no_gui_env():
    e = os.environ.copy()
    e["GCM_INTERACTIVE"] = "never"   # Git Credential Manager: suppress all GUI dialogs
    e["GCM_NO_UI"] = "true"          # older GCM builds
    # git's own fallback prompt, for when no helper has the credential. Older
    # git (e.g. 2.39 on Debian 12) ignores credential.interactive=never and
    # asks via $GIT_ASKPASS (a VS Code popup in devcontainers) or /dev/tty.
    # Set-but-empty also stops the core.askPass / $SSH_ASKPASS fallbacks.
    e["GIT_ASKPASS"] = ""
    e["GIT_TERMINAL_PROMPT"] = "0"
    return e

def git_credential_fill(protocol, host, username=None):
    inp = f"protocol={protocol}\nhost={host}\n"
    if username:
        inp += f"username={username}\n"
    try:
        r = subprocess.run(
            ["git", "-c", "credential.interactive=never", "credential", "fill"],
            input=inp, capture_output=True, text=True, timeout=5, env=_no_gui_env(),
        )
        return dict(line.split("=", 1) for line in r.stdout.splitlines() if "=" in line)
    except Exception:
        return {}

# ── context detection ─────────────────────────────────────────────────────────
def is_devcontainer():
    return any([
        os.environ.get("REMOTE_CONTAINERS"), os.environ.get("CODESPACES"),
        os.environ.get("DEVCONTAINER"), Path("/.dockerenv").exists(),
    ])

is_linux   = sys.platform.startswith("linux")
is_windows = sys.platform == "win32"

if DRY_RUN: warn("DRY RUN — no changes will be made")

log(f"Dotfiles dir: {DOTFILES}")
if is_devcontainer(): log("Context: devcontainer")
if is_linux:          log("Context: Linux")
if is_windows:        log("Context: Windows")

IDENTITY_HOST = "dotfiles-identity.local"

# ── AI profile gating ─────────────────────────────────────────────────────────
# See profile/README.md for the full contract. Absent file -> agentic
# (preserves pre-profile behaviour). Invalid file -> hard stop for
# AI-related linking specifically, never a silent fall-open to agentic and
# never a silent fall-closed to bare -- the reader's own rule, just enforced
# here at the point where this linker would otherwise act on it.
def resolve_ai_gate():
    """Return (profile_name_or_None, ai_enabled: bool | None).

    profile_name is None iff the profile file is present but invalid, in
    which case ai_enabled is also None -- a genuine third state, not False --
    meaning nothing AI-related is linked or unlinked -- whatever is already on
    disk is left exactly as it is, since an error state gives no basis for
    deciding what should be there. Every gated call site (apply_gated_links()) must treat
    None as "leave alone", distinct from False's "actively unlink" -- collapsing
    the two by testing `if ai_enabled:` alone is exactly the bug this tri-state
    exists to prevent from coming back. The caller is responsible for making
    that failure loud and for making the process exit non-zero once the rest
    of the (unrelated) linking work is done -- see the bottom of this file.
    """
    try:
        active = _profile_mod.resolve_profile()
    except _profile_mod.ProfileError as exc:
        error(f"Invalid dotfiles profile: {exc}")
        error("Refusing to link OR unlink any AI configuration (~/.claude) "
              "until this is fixed -- leaving "
              "whatever is currently there untouched. Every other symlink in "
              "this run still applies normally.")
        return None, None
    # Only `agentic` links the full AI config directories today. `inline` is
    # deliberately kept conservative (originally #39, re-evaluated and kept
    # this way by #40's own brief and PR description): this repo's current
    # ~/.claude layout doesn't cleanly separate
    # "one-shot CLI" files from "agentic roster / skills / MCP / orchestrator"
    # files (CLAUDE.md mixes guardrail text -- no-AI-attribution,
    # devcontainer-first -- with orchestrator-steering text -- delegate to
    # `number-one` -- in the SAME file; settings.json and hooks/ are pure
    # guardrail enforcement but forking CLAUDE.md to split them out is real
    # restructuring, not a linking change). Rather than guess at a partial
    # split that could leak agentic-only capability into `inline`, nothing
    # AI-related is linked for `inline` -- see #40's PR description for the
    # concrete proposed inline link set left open for the Captain to decide.
    enabled = _profile_mod.profile_at_least(active, "agentic")
    return active, enabled

ACTIVE_PROFILE, AI_ENABLED = resolve_ai_gate()
if ACTIVE_PROFILE is not None:
    log(f"AI profile: {ACTIVE_PROFILE} ({'linking' if AI_ENABLED else 'not linking'} "
        "~/.claude)")

# ── git ───────────────────────────────────────────────────────────────────────
# NOTE on scope: everything in this section stays here rather than moving to
# legacy/provision_legacy.py, even though ensure-gcm.sh and the credential
# forwarding read below look exactly like the "gcm, credential-forwarding
# checks" examples #39's brief calls out to relocate. They don't move because
# they are a genuine prerequisite CHAIN for rendering ~/.gitconfig correctly
# on a fresh machine in a single pass:
#   ensure-gcm.sh (a credential.helper must be active)
#     -> git credential fill (devcontainer identity carry-forward READS it)
#     -> ~/.gitconfig.local gets its content
#     -> render() combines the template with that content into ~/.gitconfig
# legacy/provision_legacy.py is invoked once, near the end of this script
# (i.e. after linking). Moving any link in this chain there would mean it
# runs too late to affect *this* run's render() -- a fresh devcontainer's
# very first install would render ~/.gitconfig without the identity that
# credential forwarding would otherwise have supplied, and only pick it up
# on a *second* run. That is a real behaviour regression, not a refactor, so
# this chain is kept intact. What DOES move is everything that only WRITES
# to the credential store and that nothing downstream in this same run reads
# back (the identity/gh-token credential-store seeding) -- see
# legacy/provision_legacy.py's git-credential section.
log("Git...")
link(DOTFILES / "git" / ".gitignore_global", HOME / ".gitignore_global")

if is_linux and not is_windows:
    if DRY_RUN:
        print("  would check/install git-credential-manager (git/ensure-gcm.sh)")
    else:
        subprocess.run(["bash", str(DOTFILES / "git" / "ensure-gcm.sh")], check=True)

# jq: the Claude PreToolUse guards (claude/hooks/*.sh) parse their input with
# jq and are fail-closed, so a container without it blocks every Bash/Edit/Write
# call. Host package lists don't reach devcontainers (no sudo here), so ensure a
# pinned, checksum-verified binary in ~/.local/bin. Failure policy mirrors
# git/ensure-gcm.sh: ordinary failures (no curl, network, unsupported arch; exit
# 1) warn and continue, since the hooks' own "jq not found" message names the
# same remedy; a checksum mismatch (exit 3) is a tamper signal and aborts.
JQ_EXIT_CHECKSUM_MISMATCH = 3
if is_devcontainer() and is_linux:
    if DRY_RUN:
        print("  would check/install jq (tools/ensure-jq.sh)")
    else:
        _jq_rc = subprocess.run(["bash", str(DOTFILES / "tools" / "ensure-jq.sh")]).returncode
        if _jq_rc == JQ_EXIT_CHECKSUM_MISMATCH:
            error("jq download failed its SHA256 check (possible tampering) -- aborting install.")
            sys.exit(1)
        elif _jq_rc != 0:
            warn("jq could not be installed -- the Claude hook guards will block every tool call until it is on PATH."
                 " Re-run: bash " + str(DOTFILES / "tools" / "ensure-jq.sh"))

gitconfig_local = HOME / ".gitconfig.local"
if not gitconfig_local.exists():
    existing_gitconfig = HOME / ".gitconfig"
    existing_name  = run("git", "config", "--file", str(existing_gitconfig), "--get", "user.name").stdout.strip()
    existing_email = run("git", "config", "--file", str(existing_gitconfig), "--get", "user.email").stdout.strip()

    if is_devcontainer() and (not existing_name or existing_name == "Your Name"
                               or not existing_email or existing_email == "you@example.com"):
        creds = git_credential_fill("https", IDENTITY_HOST)
        fwd_name, fwd_email = creds.get("username", ""), creds.get("password", "")
        if fwd_name and fwd_email:
            existing_name, existing_email = fwd_name, fwd_email
            success(f"Pulled real git identity ({existing_name} <{existing_email}>) via credential forwarding")

    placeholder = lambda s: not s or s in ("Your Name", "you@example.com")
    if not placeholder(existing_name) and not placeholder(existing_email):
        if not DRY_RUN:
            gitconfig_local.write_text(
                "# ~/.gitconfig.local — machine-specific overrides, NOT committed to dotfiles\n"
                f"[user]\n\tname  = {existing_name}\n\temail = {existing_email}\n",
                encoding="utf-8",
            )
        success(f"Carried forward existing git identity ({existing_name} <{existing_email}>) into ~/.gitconfig.local")
    else:
        if not DRY_RUN:
            gitconfig_local.write_text(
                "# ~/.gitconfig.local — machine-specific overrides, NOT committed to dotfiles\n"
                "# No identity could be auto-detected. Fill in your name and email, e.g.:\n"
                "#[user]\n#\tname  = Your Name\n#\temail = you@example.com\n",
                encoding="utf-8",
            )
        warn("Created ~/.gitconfig.local with no git identity set — run: "
             "git config user.name \"Your Name\" && git config user.email you@example.com "
             "(then re-run install, or edit ~/.gitconfig.local directly).")

MARKER = "# Managed by dotfiles install.py — do not edit directly.\n"
gitconfig_marker  = MARKER + "# Edit git/.gitconfig.template or ~/.gitconfig.local, then re-run install.py.\n\n"
gitconfig_local_content = gitconfig_local.read_text(encoding="utf-8") if gitconfig_local.exists() else ""
gitconfig_template      = (DOTFILES / "git" / ".gitconfig.template").read_text(encoding="utf-8")
gitconfig_rendered = gitconfig_marker + gitconfig_template
if is_windows:
    # tools/smart-editor.sh is a POSIX shell script with no native-Windows
    # counterpart (and per README.md, a .cmd shim can't safely wrap it -
    # cmd.exe re-scans a batch file's %* with no working escape, which is
    # exactly the injection class that got windows/claude.cmd removed).
    # powershell/profile.ps1 already keeps native Windows on a hardcoded
    # `code --wait` for $env:EDITOR for the same reason; match that here so
    # core.editor doesn't diverge onto a script this platform can't run.
    # Inserted between the template and ~/.gitconfig.local (not after) so a
    # user's own override there still wins, same as everywhere else.
    gitconfig_rendered += "\n[core]\n\teditor = code --wait\n"
gitconfig_rendered += "\n" + gitconfig_local_content
render(gitconfig_rendered, HOME / ".gitconfig", gitconfig_marker)

effective_name  = run("git", "config", "--file", str(HOME / ".gitconfig"), "--get", "user.name").stdout.strip()
effective_email = run("git", "config", "--file", str(HOME / ".gitconfig"), "--get", "user.email").stdout.strip()

if not effective_name or not effective_email:
    warn("No git identity set — run: git config user.name \"Your Name\" && git config user.email you@example.com "
         "(or edit ~/.gitconfig.local and re-run install).")

# ── git hooks ─────────────────────────────────────────────────────────────────
# core.hooksPath is written as the ABSOLUTE path of this checkout's hooks/
# dir, never the bare relative "hooks". A relative value resolves against the
# git process's current working directory, so a git operation on a linked
# worktree (which shares this .git/config) can make the hook fire out of
# whichever tree git happened to run from — the defect behind issue #54. An
# absolute path pins the hook to the checkout that installed it.
# hooks/_dispatch.sh still validates the working tree against the receipt
# regardless of this; the absolute path is defence in depth.
#
# issue #70: an absolute path is not enough on its own. `git -C <DOTFILES>
# config ...` still has to discover a REPOSITORY before it can write to it,
# and that discovery can land somewhere other than <DOTFILES> two ways: (1)
# GIT_DIR / GIT_WORK_TREE / GIT_INDEX_FILE / etc., if inherited from the
# calling process (for example when install.py runs from inside a git hook),
# override discovery outright; (2) <DOTFILES> may simply not be its own repo
# root -- a plain copy of the tree nested inside another repo walks up and
# finds THAT repo instead. Either way the write lands in a different
# repository's config. This is exactly how it happened for real: the
# canonical checkout's core.hooksPath got silently repointed at a deleted
# /tmp scratch directory, and git then silently skipped every hook (including
# the never-merge pre-commit guard) with no error at all.
#
# So every git subprocess call below that writes or reads config for THIS
# checkout runs with scrubbed_git_env() (env stripped of every repo-selecting
# GIT_* var), and the write itself is gated on a verification that `git -C
# <DOTFILES> rev-parse --show-toplevel` actually resolves back to <DOTFILES>
# under that scrubbed environment. A linked worktree passes that check (its
# own toplevel IS itself) but still shares its PRIMARY checkout's
# .git/config, so it gets a second, deliberate check below (--git-dir vs
# --git-common-dir) and is refused too -- writing core.hooksPath from a
# worktree would repoint hooks for every worktree of that repo, including the
# primary one, from a tree that may be unreviewed or transient.
#
# On any of this, warn clearly (naming both paths), SKIP the write, and let
# the rest of the install continue -- never abort. --dry-run never reaches
# any of these subprocess calls, so it stays side-effect-free exactly as
# before.
_GIT_REPO_ENV_VARS = (
    "GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
    "GIT_OBJECT_DIRECTORY", "GIT_CONFIG", "GIT_CONFIG_PARAMETERS",
    "GIT_CONFIG_COUNT", "GIT_CEILING_DIRECTORIES",
    "GIT_DISCOVERY_ACROSS_FILESYSTEM", "GIT_NAMESPACE", "GIT_CONFIG_GLOBAL",
    "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM",
)

def scrubbed_git_env() -> dict[str, str]:
    """A fresh copy of the environment with every repo-selecting GIT_* var
    removed, so a `git -C <DOTFILES> ...` call can't be redirected at a
    different repository by something inherited from the calling process."""
    env = dict(os.environ)
    for var in _GIT_REPO_ENV_VARS:
        env.pop(var, None)
    for var in [k for k in env if k.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))]:
        env.pop(var, None)
    return env

def _resolve_git_path(raw: str) -> Path | None:
    """Resolve a path `git rev-parse` printed (--git-dir/--git-common-dir can
    be relative to DOTFILES) to an absolute, symlink-resolved Path, or None."""
    raw = raw.strip()
    if not raw:
        return None
    p = Path(raw)
    if not p.is_absolute():
        p = DOTFILES / p
    try:
        return p.resolve()
    except OSError:
        return None

hooks_path = str(DOTFILES / "hooks")
log("Git hooks...")
if DRY_RUN:
    print(f"  git config core.hooksPath {hooks_path}")
else:
    _git_env = scrubbed_git_env()
    _toplevel = subprocess.run(
        ["git", "-C", str(DOTFILES), "rev-parse", "--show-toplevel"],
        capture_output=True, text=True, env=_git_env,
    )
    _dotfiles_resolved = DOTFILES.resolve()
    _toplevel_resolved = (
        _resolve_git_path(_toplevel.stdout) if _toplevel.returncode == 0 else None
    )

    if _toplevel_resolved != _dotfiles_resolved:
        warn(
            f"'git -C {DOTFILES} rev-parse --show-toplevel' resolved to "
            f"{_toplevel_resolved or '<nothing -- not a git repository>'}, not "
            f"{_dotfiles_resolved} itself (issue #70: this checkout is not its "
            "own git repo root, or a GIT_DIR/GIT_WORK_TREE/GIT_INDEX_FILE/etc. "
            "environment variable is redirecting git elsewhere). Refusing to "
            "write core.hooksPath so no OTHER repository's config gets "
            "touched -- hooks will NOT auto-sync here until this is fixed and "
            "install.py is re-run. The rest of this install continues."
        )
    else:
        _git_dir = subprocess.run(
            ["git", "-C", str(DOTFILES), "rev-parse", "--git-dir"],
            capture_output=True, text=True, env=_git_env,
        )
        _git_common_dir = subprocess.run(
            ["git", "-C", str(DOTFILES), "rev-parse", "--git-common-dir"],
            capture_output=True, text=True, env=_git_env,
        )
        _gd = _resolve_git_path(_git_dir.stdout) if _git_dir.returncode == 0 else None
        _gcd = _resolve_git_path(_git_common_dir.stdout) if _git_common_dir.returncode == 0 else None

        if _gd is None or _gcd is None:
            warn(
                f"Could not determine whether {DOTFILES} is a linked git "
                "worktree ('git rev-parse --git-dir'/'--git-common-dir' "
                "failed) -- refusing to write core.hooksPath. The rest of "
                "this install continues."
            )
        elif _gd != _gcd:
            warn(
                f"{DOTFILES} is a linked git worktree (--git-dir {_gd} != "
                f"--git-common-dir {_gcd}). core.hooksPath lives in the "
                "PRIMARY checkout's shared .git/config, which every worktree "
                "of this repo shares -- writing it from here would repoint "
                "hooks for all of them, including the primary checkout. "
                "Refusing (issue #70). Run install.sh from the primary "
                "checkout instead. The rest of this install continues."
            )
        else:
            subprocess.run(
                ["git", "-C", str(DOTFILES), "config", "core.hooksPath", hooks_path],
                check=True, env=_git_env,
            )
            for h in (DOTFILES / "hooks").glob("*"):
                h.chmod(h.stat().st_mode | 0o111)
            success(f"core.hooksPath -> {hooks_path}")

existing_global_hooks = run(
    "git", "config", "--global", "--get", "core.hooksPath", env=scrubbed_git_env()
).stdout.strip()
if existing_global_hooks == str(DOTFILES / "git" / "global-hooks"):
    if DRY_RUN:
        print("  git config --global --unset core.hooksPath")
    else:
        run("git", "config", "--global", "--unset", "core.hooksPath", env=scrubbed_git_env())
        success("Removed global core.hooksPath (identity guard retired in favor of shell/doctor.sh)")

# ── install receipt ──────────────────────────────────────────────────────────
# Records which checkout this $HOME was deliberately installed from, so
# hooks/_dispatch.sh can tell a real install from an incidental one.
#
# PRESERVED HERE DELIBERATELY -- this is a deviation from #39's literal text
# ("delete the receipt code"). See "Receipt retained (deviation from #39)" in
# this PR's description for the full reasoning; in short, hooks/_dispatch.sh
# (issue #54, PRs #59/#60) refuses hook-triggered installs unless this
# receipt names the current working tree, and that guard has no replacement
# yet. Deleting the writer would silently disarm hook auto-sync for every
# machine that has one, which is a real behaviour change dressed up as a
# refactor. Issue #30 (Windows receipt-path normalization) stays open and is
# unaffected by this move.
#
# A `git worktree add` shares the primary checkout's .git/config -- including
# the core.hooksPath just set above -- and since `hooks` is a relative path
# it resolves inside whichever checkout the hook actually fires from; without
# this, a branch switch inside a brand-new, possibly-unreviewed worktree
# would silently install that worktree's content into the real $HOME. Same
# for `git clone -c core.hooksPath=hooks`, which persists the setting into a
# fresh clone and fires on its first checkout. The receipt has to live
# outside the repo (a clone would copy an in-repo marker along with it) and
# outside .git/config (worktrees share that file), so ~/.local/state is the
# only location that's both durable and tied to this $HOME rather than to any
# one checkout. See hooks/_dispatch.sh for the guard that reads this back.
log("Install receipt...")

# _first_symlinked_ancestor() used to be defined here, locally -- one
# implementation of issue #29's ancestry-walk check per state-marker write
# site. #40 added a second write site (the `profile` file, via
# profile/profile.py's write_profile()) with the identical check, so rather
# than grow a third copy the walk now lives once in profile/profile.py and
# both this receipt write and write_profile() import it from there. Called
# the same way this file always called its own copy -- positionally, parent
# directory first, $HOME second -- so behaviour here is unchanged.
_first_symlinked_ancestor = _profile_mod._first_symlinked_ancestor

if DRY_RUN:
    print(f"  would record install root: {DOTFILES}")
else:
    receipt = HOME / ".local" / "state" / "dotfiles" / "install-root"
    # Refuse to write through a symlink. write_text() opens with plain
    # open(..., "w"), which follows symlinks and truncates whatever they
    # point at -- a symlink planted at the receipt path, at its immediate
    # parent dir, or at ANY ancestor dir up to $HOME before this runs would
    # turn a routine install into an attacker-chosen arbitrary-file
    # overwrite. A symlinked ancestor is just as dangerous as a symlinked
    # parent: receipt.parent.mkdir(parents=True) would happily create the
    # rest of the tree *inside* the redirected location and the write would
    # then land there undetected, so the check has to walk every component
    # from receipt.parent up to (and including) HOME, and must run before
    # the mkdir.
    #
    # A symlink anywhere on that path is a warn-and-skip, NOT an abort. The
    # receipt only arms the git-hook auto-sync convenience (see
    # hooks/_dispatch.sh); it is not load-bearing for the rest of this
    # install -- shell, editors, CLIs, SSH, VS Code and global config all
    # come afterward and must still run. Skipping the write leaves the guard
    # disarmed, which is the safe direction, but the user has to be told.
    symlinked_component = _first_symlinked_ancestor(receipt.parent, HOME)
    if symlinked_component is not None:
        warn(f"{symlinked_component} is a symlink — NOT writing the install receipt "
             f"through it (an ancestor symlink would redirect the write outside "
             f"~/.local/state). The git-hook auto-sync guard stays DISARMED: "
             f"hooks/_dispatch.sh will skip every hook-triggered install of this "
             f"checkout until you remove the symlinked component and re-run "
             f"'bash install.sh' by hand. The rest of this install continues.")
    else:
        receipt.parent.mkdir(parents=True, exist_ok=True)
        if receipt.is_symlink():
            receipt.unlink()
        receipt.write_text(f"{DOTFILES}\n", encoding="utf-8")
        success(f"Recorded install root ({DOTFILES}) -> {receipt}")

# ── shell ─────────────────────────────────────────────────────────────────────
# Only these files are sourced into a running shell's environment at startup, so
# only a change here means an already-open shell is stale. Everything else this
# script links (Claude config, git config, VS Code settings, ...) is read
# fresh by its own tool on every invocation and never needs a shell restart.
log("Shell...")
shell_changed = any([
    link(DOTFILES / "shell" / "aliases.sh",     HOME / ".aliases"),
    link(DOTFILES / "shell" / "exports.sh",     HOME / ".exports"),
    link(DOTFILES / "shell" / "doctor.sh",      HOME / ".doctor"),
    link(DOTFILES / "shell" / "self-heal.sh",   HOME / ".self-heal"),
    link(DOTFILES / "shell" / ".bashrc",        HOME / ".bashrc"),
    link(DOTFILES / "shell" / ".bash_profile",  HOME / ".bash_profile"),
    link(DOTFILES / "shell" / ".zshrc",         HOME / ".zshrc"),
    link(DOTFILES / "shell" / ".zprofile",      HOME / ".zprofile"),
])

# ── editor ────────────────────────────────────────────────────────────────────
# Read fresh from PATH on every invocation, like starship.toml below — doesn't
# need shell_changed / a shell restart. See tools/smart-editor.sh for why this
# exists instead of hardcoding `code --wait`.
log("Editor...")
link(DOTFILES / "tools" / "smart-editor.sh", HOME / ".local" / "bin" / "smart-editor")

# ── starship ──────────────────────────────────────────────────────────────────
# Binary install moved to legacy/provision_legacy.py (Phase 3 packages, #41);
# only the config symlink is pure Layer 2 linking.
log("Starship...")
link(DOTFILES / "starship" / "starship.toml", HOME / ".config" / "starship.toml")

# ── tmux ──────────────────────────────────────────────────────────────────────
link(DOTFILES / "tmux" / ".tmux.conf", HOME / ".tmux.conf")

# ── neovim ────────────────────────────────────────────────────────────────────
# Binary install moved to legacy/provision_legacy.py (Phase 3 packages, #41);
# only the config symlink is pure Layer 2 linking.
log("Neovim...")
link(DOTFILES / "nvim", HOME / ".config" / "nvim")

# ── lazygit ───────────────────────────────────────────────────────────────────
# Binary install moved to legacy/provision_legacy.py (Phase 3 packages, #41);
# only the config symlink is pure Layer 2 linking.
log("lazygit...")
link(DOTFILES / "lazygit" / "config.yml", HOME / ".config" / "lazygit" / "config.yml")

# ── yazi ──────────────────────────────────────────────────────────────────────
# Binary install moved to legacy/provision_legacy.py (Phase 3 packages, #41);
# only the config symlink is pure Layer 2 linking.
log("yazi...")
link(DOTFILES / "yazi", HOME / ".config" / "yazi")

# ── mise ──────────────────────────────────────────────────────────────────────
# The mise binary (signed apt repo) and Node itself are Layer 1
# (provision/roles/packages, #106); only the global config link is Layer 2. The
# Ansible role reads the same file directly, so Layer 1 does not depend on this
# link having happened first.
log("mise...")
link(DOTFILES / "mise" / "config.toml", HOME / ".config" / "mise" / "config.toml")

# rtk (a standalone-binary install, no linking of its own) lives in
# legacy/provision_legacy.py until #47; the devcontainer CLI is installed only by
# the Ansible packages role (#127).

log("start-project (sp)...")
link(DOTFILES / "tools" / "start-project.sh", HOME / ".local" / "bin" / "start-project")

# `dotfiles` CLI (#40) -- today just `dotfiles profile [<name>] [--dry-run]`,
# see tools/dotfiles.py. Linked the same way as smart-editor/start-project
# above: unconditionally, regardless of AI profile -- this is a general
# checkout-management command, not AI-gated content.
log("dotfiles CLI...")
link(DOTFILES / "tools" / "dotfiles.py", HOME / ".local" / "bin" / "dotfiles")

# ── SSH ───────────────────────────────────────────────────────────────────────
log("SSH...")
ssh_dir = HOME / ".ssh"
if not DRY_RUN:
    ssh_dir.mkdir(mode=0o700, parents=True, exist_ok=True)

ssh_config_local = ssh_dir / "config.local"
if not ssh_config_local.exists():
    if not DRY_RUN:
        shutil.copy(str(DOTFILES / "ssh" / "config.local.example"), str(ssh_config_local))
    warn("Created ~/.ssh/config.local — add machine-specific hosts there")

ssh_marker   = MARKER + "# Edit ssh/config.template or ~/.ssh/config.local, then re-run install.py.\n\n"
ssh_template = (DOTFILES / "ssh" / "config.template").read_text(encoding="utf-8")
ssh_template = render_ssh_template(ssh_template, windows=is_windows)
ssh_rendered = ssh_marker + "Include ~/.ssh/config.local\n\n" + ssh_template
render(ssh_rendered, ssh_dir / "config", ssh_marker)
if not DRY_RUN and not is_windows:
    (ssh_dir / "config").chmod(0o600)
    # ControlPath's directory. ssh never creates it, and without it every
    # connection fails ("unix_listener: cannot bind ... No such file or
    # directory", exit 255). A symlink there is left alone (mkdir/chmod
    # would follow it and re-mode its target), as is anything that isn't a
    # directory -- warn rather than abort the whole install.
    sockets_dir = ssh_dir / "sockets"
    if sockets_dir.is_symlink():
        warn(f"{sockets_dir} is a symlink - leaving it alone; make sure its target is a 0700 directory you own")
    elif sockets_dir.exists() and not sockets_dir.is_dir():
        warn(f"{sockets_dir} exists but is not a directory - SSH connection sharing will fail until it is removed")
    else:
        sockets_dir.mkdir(mode=0o700, exist_ok=True)
        if sockets_dir.stat().st_uid == os.getuid():
            sockets_dir.chmod(0o700)
        else:
            warn(f"{sockets_dir} is not owned by you - not changing its mode")

# ── VS Code ───────────────────────────────────────────────────────────────────
if not is_devcontainer():
    log("VS Code...")
    if is_windows:
        vscode_dir = Path(os.environ.get("APPDATA", HOME / "AppData" / "Roaming")) / "Code" / "User"
    else:
        vscode_dir = HOME / ".config" / "Code" / "User"
    link(DOTFILES / "vscode" / "settings.json",    vscode_dir / "settings.json")
    link(DOTFILES / "vscode" / "keybindings.json", vscode_dir / "keybindings.json")

    # Scoop-installed VS Code runs in portable mode and reads its user data from
    # <scoop app>/data/user-data/User, not %APPDATA%\Code\User above — so the
    # links just above silently do nothing for a Scoop install. `apps/vscode/
    # current` is a version junction Scoop repoints on every update, but
    # `persist/vscode` survives updates/reinstalls, so link there instead. Root
    # resolution matches Scoop's own: $env:SCOOP if set, else ~/scoop (Scoop's
    # documented default of $env:USERPROFILE\scoop). Gated on an actual Scoop
    # VS Code install so this is a no-op on any machine without one.
    if is_windows:
        scoop_root = Path(os.environ.get("SCOOP", str(HOME / "scoop")))
        if (scoop_root / "apps" / "vscode").is_dir():
            scoop_vscode_dir = scoop_root / "persist" / "vscode" / "data" / "user-data" / "User"
            link(DOTFILES / "vscode" / "settings.json",    scoop_vscode_dir / "settings.json")
            link(DOTFILES / "vscode" / "keybindings.json", scoop_vscode_dir / "keybindings.json")

# ── Claude Code ───────────────────────────────────────────────────────────────
log("Claude Code global config...")
claude_dir = HOME / ".claude"
apply_gated_links(AI_ENABLED, [
    (DOTFILES / "claude" / "CLAUDE.md",             claude_dir / "CLAUDE.md"),
    (DOTFILES / "claude" / "settings.json",          claude_dir / "settings.json"),
    (DOTFILES / "claude" / "statusline-command.sh",  claude_dir / "statusline-command.sh"),
    (DOTFILES / "claude" / "agents",                 claude_dir / "agents"),
    (DOTFILES / "claude" / "hooks",                  claude_dir / "hooks"),
    (DOTFILES / "claude" / "skills",                 claude_dir / "skills"),
    # rtk's command-rewrite hook (hooks/rtk-rewrite.sh) works with zero context
    # cost, so rtk-awareness.md is deliberately NOT pulled into CLAUDE.md. It's
    # linked here only so `@rtk-awareness.md` resolves on demand for the rtk meta
    # commands (`rtk gain`, `rtk discover`).
    (DOTFILES / "claude" / "rtk-awareness.md",       claude_dir / "rtk-awareness.md"),
])

# ── Stale Kilo / Copilot CLI link cleanup (one-time) ──────────────────────────
# Kilo and the GitHub Copilot CLI are no longer supported; this repo's kilo/
# and copilot/ directories are gone. Machines that ran an older install.py
# still have symlinks under ~/.config/kilo and ~/.copilot pointing into them.
# REMOVABLE once every existing machine has run this once.
#
# Deliberately narrow: only a direct child of those two directories that is
# itself a symlink (os.path.islink -- never a real file or directory) whose
# RAW os.readlink target lies inside <this repo>/kilo/ or <this repo>/copilot/
# is removed. Nothing is followed or resolved (a link pointing elsewhere --
# including at claude/ -- is left alone, as is anything a user put there), and
# if either directory is itself a symlink it is not entered. Honours --dry-run
# and the invalid-profile "leave AI configuration alone" state (AI_ENABLED is
# None); otherwise it runs for every valid profile, since it only ever removes.
def prune_stale_kilo_copilot_links() -> None:
    if AI_ENABLED is None:
        return
    removed_roots = [os.path.normpath(str(DOTFILES / "kilo")),
                     os.path.normpath(str(DOTFILES / "copilot"))]
    for d in (HOME / ".config" / "kilo", HOME / ".copilot"):
        if os.path.islink(d) or not os.path.isdir(d):
            continue
        try:
            names = sorted(os.listdir(d))
        except OSError:
            continue
        for name in names:
            entry = os.path.join(d, name)
            if not os.path.islink(entry):
                continue
            try:
                raw = os.readlink(entry)
            except OSError:
                continue
            target = os.path.normpath(os.path.join(d, raw))  # lexical only
            if not any(target == r or target.startswith(r + os.sep) for r in removed_roots):
                continue
            if DRY_RUN:
                print(f"  remove stale link: {entry} -> {raw}")
                continue
            try:
                os.unlink(entry)
            except OSError as exc:
                warn(f"Could not remove stale link {entry}: {exc}")
                continue
            success(f"removed stale link {entry}")

log("Cleaning up stale Kilo / Copilot CLI links...")
prune_stale_kilo_copilot_links()

# ── legacy machine-state provisioning ─────────────────────────────────────────
# Everything that is package/CLI installs, credential-store seeding,
# or credential-forwarding checks -- i.e. not linking -- lives
# in legacy/provision_legacy.py now, invoked here as a single step AFTER all
# of the above linking. See that module's docstring for the full inventory
# and which Phase 3 (#41-#45) issue is expected to retire each chunk. This
# call preserves a real dependency the pre-split script had: if this step
# fails hard (matching subprocess check=True calls the original script also
# had), install.py stops here too, before printing "Done!" -- same as the
# original single-process script would have via an uncaught exception.
log("Legacy machine-state provisioning (see legacy/provision_legacy.py)...")
_legacy_cmd = [sys.executable, str(DOTFILES / "legacy" / "provision_legacy.py")]
if DRY_RUN:
    _legacy_cmd.append("--dry-run")
_legacy_rc = subprocess.run(_legacy_cmd).returncode
if _legacy_rc != 0:
    error(f"legacy/provision_legacy.py exited {_legacy_rc} — stopping before completion, "
          "same as the pre-split installer would have on this failure.")
    sys.exit(_legacy_rc)

if shell_changed:
    success("Done! Shell config changed -- open a new shell or: source ~/.zshrc (or ~/.bashrc)")
else:
    success("Done! No shell-init files changed -- no new shell needed.")

# Restated last, on purpose: an error a few hundred lines up the scrollback is
# an error nobody reads. Non-zero exit so a caller (or CI) notices too, for an
# invalid profile file -- see resolve_ai_gate() above.
_exit_code = 0
if ACTIVE_PROFILE is None:
    error(f"{_profile_mod.profile_path()} holds an invalid profile — AI configuration"
          " was left untouched (neither linked nor unlinked). Fix it and re-run this script.")
    _exit_code = 1
sys.exit(_exit_code)
