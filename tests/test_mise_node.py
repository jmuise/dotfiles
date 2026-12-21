#!/usr/bin/env python3
"""Regression test for the mise-as-Node-source wiring (#106).

  * mise/config.toml pins node to a major, uses no asdf/auto-update settings
  * install.py links it to ~/.config/mise/config.toml (real run, scratch $HOME,
    legacy/provision_legacy.py stubbed -- same harness as test_install_stale_links.py)
  * packages/apt.txt and packages/scoop.txt no longer list nodejs/npm
  * the Ansible role's pinned mise key fingerprint is the verified one
  * shell/exports.sh puts the mise shims dir on PATH and no longer sources nvm

Run directly: ``python3 tests/test_mise_node.py``
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent


def _manifest(name: str) -> list[str]:
    out = []
    for line in (REPO / "packages" / name).read_text(encoding="utf-8").splitlines():
        line = re.sub(r"#.*$", "", line).strip()
        if line:
            out.append(line)
    return out


class MiseConfigTest(unittest.TestCase):
    def setUp(self):
        self.cfg = tomllib.loads((REPO / "mise" / "config.toml").read_text(encoding="utf-8"))

    def test_node_pinned_to_a_major(self):
        self.assertRegex(self.cfg["tools"]["node"], r"^\d+(\.\d+){0,2}$")

    def test_only_node_and_no_auto_update(self):
        self.assertEqual(set(self.cfg["tools"]), {"node"})
        text = (REPO / "mise" / "config.toml").read_text(encoding="utf-8")
        active = "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))
        for forbidden in ("global_auto", "asdf:", "self_update"):
            self.assertNotIn(forbidden, active)

    def test_shims_never_auto_install(self):
        # #126: project files must not trigger downloads through shims.
        self.assertIs(self.cfg["settings"]["auto_install"], False)

    def test_shims_never_fall_back_to_system_binaries(self):
        # #126 / PR #129 review: an unresolved pin must fail, not run e.g. a
        # leftover Debian /usr/bin/node.
        self.assertIs(self.cfg["settings"]["not_found_system_fallback"], False)

    def test_backend_allowlist_is_exact(self):
        # An allowlist, not a denylist: named vfox plugins bypass a
        # `disable_backends = ["vfox"]` entry (#126 / PR #129 review).
        self.assertEqual(self.cfg["settings"]["enable_backends"], ["core", "aqua", "github"])
        self.assertNotIn("disable_backends", self.cfg["settings"])

    def test_paranoid_not_enabled(self):
        # Deliberately off (#126); flipping it needs a decision, not a drive-by.
        self.assertNotIn("paranoid", self.cfg["settings"])


class ManifestTest(unittest.TestCase):
    def test_apt_has_no_node(self):
        self.assertFalse({"nodejs", "npm"} & set(_manifest("apt.txt")))

    def test_apt_has_libatomic_for_mise_node(self):
        self.assertIn("libatomic1", _manifest("apt.txt"))

    def test_scoop_has_no_node(self):
        self.assertFalse([l for l in _manifest("scoop.txt") if "nodejs" in l])

    def test_role_pins_verified_fingerprint(self):
        d = (REPO / "provision/roles/packages/defaults/main.yml").read_text(encoding="utf-8")
        self.assertIn('packages_mise_apt_key_fingerprint: "24853EC9F655CE80B48E6C3A8B81C9D17413A06D"', d)
        self.assertIn('packages_mise_apt_repo_url: "https://mise.jdx.dev/deb"', d)

    def test_no_nvm_left_in_launchers_or_docs(self):
        # #127: nvm is gone; nothing may source or document it as a fallback.
        for rel in ("powershell/profile.ps1", "README.md", "shell/exports.sh"):
            self.assertNotIn("nvm", (REPO / rel).read_text(encoding="utf-8").lower(), rel)

    def test_legacy_no_longer_installs_devcontainer_cli(self):
        # #127: owned by provision/roles/packages/tasks/devcontainer_cli.yml.
        legacy = (REPO / "legacy" / "provision_legacy.py").read_text(encoding="utf-8")
        self.assertNotIn("@devcontainers/cli", legacy)
        self.assertNotIn("DEVCONTAINERS_CLI_VERSION", legacy)

    def test_exports_use_mise_shims_not_nvm(self):
        e = (REPO / "shell" / "exports.sh").read_text(encoding="utf-8")
        self.assertIn('path_prepend "$XDG_DATA_HOME/mise/shims"', e)
        self.assertNotIn("nvm.sh", e)


class InstallLinkTest(unittest.TestCase):
    def test_install_py_links_global_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dotfiles, home = root / "dotfiles", root / "home"
            home.mkdir()
            tracked = subprocess.run(
                ["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, check=True
            ).stdout.splitlines()
            for rel in tracked:
                src = REPO / rel
                if src.is_file():
                    (dotfiles / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src, dotfiles / rel)
            subprocess.run(["git", "init", "-q"], cwd=dotfiles, check=True)
            (dotfiles / "legacy" / "provision_legacy.py").write_text(
                "#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n", encoding="utf-8"
            )
            (home / ".gitconfig.local").write_text("[credential]\n\thelper = cache\n", encoding="utf-8")
            env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
            env["HOME"] = str(home)
            subprocess.run(["python3", str(dotfiles / "install.py")], env=env, cwd=dotfiles,
                           capture_output=True, text=True)
            link = home / ".config" / "mise" / "config.toml"
            self.assertTrue(link.is_symlink(), "mise config not linked")
            self.assertEqual(link.resolve(), (dotfiles / "mise" / "config.toml").resolve())


if __name__ == "__main__":
    unittest.main()
