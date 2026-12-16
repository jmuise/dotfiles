#!/usr/bin/env python3
"""Regression test for issue #76: install.sh's self-update must ignore leaked
repo-selecting GIT_* variables.

install.sh fast-forwards its own checkout with ``git -C "$DOTFILES_DIR" pull
--ff-only origin``. It is run from git hooks (hooks/_dispatch.sh), where git
exports GIT_DIR / GIT_WORK_TREE / GIT_INDEX_FILE for the *calling* repo. Left
inherited, those override ``-C`` and the pull fast-forwards some OTHER
repository (same class as #70, which fixed install.py with scrubbed_git_env()).

Everything is scratch: a scratch HOME, a scratch "remote", a scratch clone that
holds a copy of install.sh as the dotfiles checkout, and a decoy repo (with its
own upstream that is ahead) that the poisoned variables point at. python3 on
PATH is a stub, so install.py never runs. Nothing touches the real checkout or
the real $HOME.

Run directly: ``python3 tests/test_install_sh_git_env.py``
To demonstrate failure against another install.sh, set INSTALL_SH_UNDER_TEST.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
INSTALL_SH = Path(os.environ.get("INSTALL_SH_UNDER_TEST") or REPO / "install.sh")
TOOLS = ["bash", "sh", "dirname", "env", "cat", "grep", "git"]


class Sandbox:
    def __init__(self):
        self.root = Path(tempfile.mkdtemp(prefix="install-sh-gitenv-test-"))
        self.home = self.root / "home"
        self.bin = self.root / "bin"
        self.home.mkdir()
        self.bin.mkdir()
        for t in TOOLS:
            p = shutil.which(t)
            if p:
                (self.bin / t).symlink_to(p)
        py = self.bin / "python3"
        py.write_text('#!/bin/sh\necho "install.py ran"\n')
        py.chmod(0o755)
        self.base_env = {"PATH": str(self.bin), "HOME": str(self.home)}

    def git(self, *args, cwd=None):
        return subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid",
             "-c", "commit.gpgsign=false", "-c", "init.defaultBranch=main", *args],
            cwd=cwd, env={**self.base_env, "PATH": os.environ["PATH"]},
            capture_output=True, text=True, check=True).stdout.strip()

    def make_pair(self, name, with_install_sh):
        """A bare upstream, a work repo pushing to it, and a clone of it.
        Returns (work, clone). The clone is behind: work gets a new commit."""
        bare = self.root / f"{name}-origin.git"
        work = self.root / f"{name}-work"
        clone = self.root / f"{name}-clone"
        self.git("init", "--bare", str(bare))
        self.git("clone", str(bare), str(work))
        (work / "f.txt").write_text(f"{name}-one\n")
        if with_install_sh:
            shutil.copy2(INSTALL_SH, work / "install.sh")
            self.git("add", "install.sh", cwd=work)
        self.git("add", "f.txt", cwd=work)
        self.git("commit", "-m", "one", cwd=work)
        self.git("push", "origin", "HEAD:main", cwd=work)
        self.git("clone", str(bare), str(clone))
        (work / "f.txt").write_text(f"{name}-two\n")
        self.git("commit", "-am", "two", cwd=work)
        self.git("push", "origin", "HEAD:main", cwd=work)
        return work, clone

    def head(self, repo):
        return self.git("rev-parse", "HEAD", cwd=repo)

    def cleanup(self):
        shutil.rmtree(self.root, ignore_errors=True)


class InstallShGitEnvScrub(unittest.TestCase):
    def setUp(self):
        self.sb = Sandbox()
        self.addCleanup(self.sb.cleanup)
        self.work, self.dot = self.sb.make_pair("dot", with_install_sh=True)
        self.decoy_work, self.decoy = self.sb.make_pair("decoy", with_install_sh=False)
        self.dot_before = self.sb.head(self.dot)
        self.decoy_before = self.sb.head(self.decoy)
        self.dot_target = self.sb.head(self.work)
        self.decoy_target = self.sb.head(self.decoy_work)
        self.assertNotEqual(self.dot_before, self.dot_target)
        self.assertNotEqual(self.decoy_before, self.decoy_target)

    def run_install(self, **extra_env):
        env = {**self.sb.base_env, **extra_env}
        return subprocess.run(
            [str(self.sb.bin / "bash"), str(self.dot / "install.sh")],
            capture_output=True, text=True, env=env, timeout=120)

    def assert_pulled_right_repo(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("install.py ran", r.stdout)
        self.assertEqual(self.sb.head(self.decoy), self.decoy_before,
                         "decoy repo was fast-forwarded by the poisoned env")
        self.assertEqual((self.decoy / "f.txt").read_text(), "decoy-one\n")
        self.assertEqual(self.sb.head(self.dot), self.dot_target,
                         "the dotfiles checkout did not self-update\n" + r.stderr)

    def test_baseline_clean_env_updates(self):
        self.assert_pulled_right_repo(self.run_install())

    def test_poisoned_git_dir_and_work_tree(self):
        r = self.run_install(GIT_DIR=str(self.decoy / ".git"),
                             GIT_WORK_TREE=str(self.decoy))
        self.assert_pulled_right_repo(r)

    def test_poisoned_git_index_file(self):
        r = self.run_install(GIT_DIR=str(self.decoy / ".git"),
                             GIT_WORK_TREE=str(self.decoy),
                             GIT_INDEX_FILE=str(self.decoy / ".git" / "index"))
        self.assert_pulled_right_repo(r)

    def test_leaked_config_injection_ignored(self):
        # Injected config (url.<decoy>.insteadOf) that would redirect the pull
        # from the real origin to the decoy's upstream.
        r = self.run_install(
            GIT_CONFIG_COUNT="1",
            GIT_CONFIG_KEY_0=f"url.{self.sb.root / 'decoy-origin.git'}.insteadOf",
            GIT_CONFIG_VALUE_0=str(self.sb.root / "dot-origin.git"))
        self.assert_pulled_right_repo(r)

    def test_scrub_does_not_leak_to_install_py(self):
        # The scrub is scoped to self_update; the later install.py hand-off
        # still sees the caller's environment (install.py scrubs its own).
        py = self.sb.bin / "python3"
        py.write_text('#!/bin/sh\necho "install.py ran GIT_NAMESPACE=$GIT_NAMESPACE"\n')
        r = self.run_install(GIT_NAMESPACE="keepme")
        self.assertIn("GIT_NAMESPACE=keepme", r.stdout)


class InstallShNestedCopy(unittest.TestCase):
    def test_nested_copy_without_own_git_does_not_pull_outer_repo(self):
        sb = Sandbox()
        self.addCleanup(sb.cleanup)
        work, outer = sb.make_pair("outer", with_install_sh=False)
        before = sb.head(outer)
        self.assertNotEqual(before, sb.head(work))
        nested = outer / "vendor" / "dotfiles"
        nested.mkdir(parents=True)
        shutil.copy2(INSTALL_SH, nested / "install.sh")
        r = subprocess.run([str(sb.bin / "bash"), str(nested / "install.sh")],
                           capture_output=True, text=True, env=sb.base_env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sb.head(outer), before, "outer repo was fast-forwarded")
        self.assertIn("not the top of its own git work tree", r.stderr)
        self.assertIn("install.py ran", r.stdout)


if __name__ == "__main__":
    unittest.main()
