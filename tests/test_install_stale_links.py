#!/usr/bin/env python3
"""Regression test for install.py's one-time stale Kilo / Copilot CLI link cleanup.

Kilo and the GitHub Copilot CLI support was removed from this repo (kilo/ and
copilot/ no longer exist), but machines that ran an older install.py still carry
symlinks under ~/.config/kilo and ~/.copilot pointing into those directories.
install.py removes exactly those, and nothing else:

  * a symlink whose raw target lies inside <repo>/kilo/ or <repo>/copilot/  -> removed
  * a REAL file at a path under those directories                          -> left alone
  * a symlink pointing anywhere else                                       -> left alone
  * --dry-run                                                              -> removes nothing
  * an invalid profile (AI configuration is "leave alone")                 -> removes nothing

Same harness pattern as tests/test_install_ai_gate.py: install.py runs for real
against a throwaway `git init`-ed copy of this checkout's tracked files and a
scratch $HOME, with legacy/provision_legacy.py stubbed to a no-op.

Remove this test together with the cleanup in install.py once existing machines
have run it.

Run directly: ``python3 tests/test_install_stale_links.py``
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _tracked_files() -> list[Path]:
    out = subprocess.run(
        ["git", "-C", str(REPO), "ls-files"],
        capture_output=True, text=True, check=True,
    ).stdout
    return [REPO / p for p in out.splitlines() if p]


class StaleKiloCopilotLinkCleanupTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        root = Path(self._tmp.name)
        self.dotfiles = root / "dotfiles"
        self.home = root / "home"
        self.home.mkdir()
        for src in _tracked_files():
            if not src.is_file():
                continue
            dst = self.dotfiles / src.relative_to(REPO)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        subprocess.run(["git", "init", "-q"], cwd=self.dotfiles, check=True)
        (self.dotfiles / "legacy" / "provision_legacy.py").write_text(
            "#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n", encoding="utf-8"
        )
        (self.home / ".gitconfig.local").write_text(
            "[credential]\n\thelper = cache\n", encoding="utf-8"
        )

        # install.py resolves its own location; build link targets from the
        # resolved path so they match what an older install.py would have made.
        d = self.dotfiles.resolve()
        self.kilo_cfg = self.home / ".config" / "kilo"
        self.copilot_cfg = self.home / ".copilot"
        self.kilo_cfg.mkdir(parents=True)
        self.copilot_cfg.mkdir(parents=True)
        self.elsewhere = root / "elsewhere"
        self.elsewhere.mkdir()

        # Stale: raw targets inside the (now removed) kilo/ and copilot/ dirs.
        self.stale = [
            self.kilo_cfg / "kilo.jsonc",
            self.kilo_cfg / "plugin",
            self.copilot_cfg / "hooks",
            self.copilot_cfg / "settings.json",
        ]
        self.stale[0].symlink_to(d / "kilo" / "kilo.jsonc")
        self.stale[1].symlink_to(d / "kilo" / "plugin")
        self.stale[2].symlink_to(d / "copilot" / "hooks")
        self.stale[3].symlink_to(d / "copilot" / "settings.json")

        # (i) a real file at a path an old install would have linked.
        self.real_file = self.kilo_cfg / "tui.jsonc"
        self.real_file.write_text("user's own file\n", encoding="utf-8")
        # (ii) a symlink pointing elsewhere (outside the repo, and a lookalike
        # sibling name that merely shares the "kilo" prefix inside the repo).
        self.other_link = self.copilot_cfg / "agents"
        self.other_link.symlink_to(self.elsewhere)
        self.lookalike = self.copilot_cfg / "lookalike"
        self.lookalike.symlink_to(d / "kilo-not-really")

    def _run_install(self, *extra):
        env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", "")}
        return subprocess.run(
            [sys.executable, "install.py", *extra],
            cwd=self.dotfiles, env=env,
            capture_output=True, text=True, timeout=120,
        )

    def _assert_survivors_untouched(self):
        self.assertTrue(self.real_file.is_file() and not self.real_file.is_symlink())
        self.assertEqual(self.real_file.read_text(encoding="utf-8"), "user's own file\n")
        self.assertTrue(self.other_link.is_symlink())
        self.assertEqual(self.other_link.readlink(), self.elsewhere)
        self.assertTrue(self.lookalike.is_symlink())

    def test_removes_only_stale_links(self):
        result = self._run_install()
        self.assertEqual(result.returncode, 0, result.stderr)
        for link in self.stale:
            self.assertFalse(os.path.lexists(link), f"stale link survived: {link}")
        self._assert_survivors_untouched()

    def test_dry_run_removes_nothing(self):
        result = self._run_install("--dry-run")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("remove stale link", result.stdout)
        for link in self.stale:
            self.assertTrue(link.is_symlink(), f"--dry-run removed {link}")
        self._assert_survivors_untouched()

    def test_invalid_profile_removes_nothing(self):
        profile = self.home / ".config" / "dotfiles" / "profile"
        profile.parent.mkdir(parents=True, exist_ok=True)
        profile.write_text("full", encoding="utf-8")
        result = self._run_install()
        self.assertEqual(result.returncode, 1, result.stderr)
        for link in self.stale:
            self.assertTrue(link.is_symlink(), f"invalid profile removed {link}")
        self._assert_survivors_untouched()


if __name__ == "__main__":
    unittest.main()
