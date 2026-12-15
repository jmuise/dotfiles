#!/usr/bin/env python3
"""Regression tests for install.py's SSH config rendering.

Two bugs, one root (connection sharing in ssh/config.template's `Host *`):

1. Windows: the template's ControlMaster/ControlPath/ControlPersist were
   rendered into C:\\Users\\<you>\\.ssh\\config, and Windows OpenSSH can't do
   Unix-socket connection sharing -- every ssh.exe connection failed with
   "getsockname failed: Not a socket". render_ssh_template() now drops the
   `# >>> unix-only` block on Windows.
2. Linux/WSL/macOS: ControlPath points into ~/.ssh/sockets, which nothing
   created, so every connection failed with "unix_listener: cannot bind ...
   No such file or directory" (exit 255). install.py now creates it 0700.

The Windows case can't run install.py on this platform, so the first test
extracts render_ssh_template() from install.py with `ast` and runs it alone
(install.py runs its whole install at import time). The second runs
install.py for real against a scratch copy of the checkout and a scratch
$HOME, the same sandbox tests/test_install_ai_gate.py uses.

Run directly: ``python3 tests/test_ssh_config_render.py``
"""

from __future__ import annotations

import ast
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TEMPLATE = (REPO / "ssh" / "config.template").read_text(encoding="utf-8")
SHARING = ("ControlMaster", "ControlPath", "ControlPersist")


def _load_render_ssh_template():
    tree = ast.parse((REPO / "install.py").read_text(encoding="utf-8"))
    fn = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "render_ssh_template"
    )
    namespace: dict = {}
    exec(compile(ast.Module(body=[fn], type_ignores=[]), "install.py", "exec"), namespace)
    return namespace["render_ssh_template"]


def _directives(text: str) -> list[str]:
    return [
        line.split()[0] for line in text.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]


class RenderSshTemplateTest(unittest.TestCase):
    def setUp(self):
        self.render = _load_render_ssh_template()

    def test_windows_drops_connection_sharing(self):
        out = self.render(TEMPLATE, windows=True)
        for key in SHARING:
            self.assertNotIn(key, _directives(out), f"{key} must not reach Windows")
        # Everything else in Host * survives.
        for key in ("ServerAliveInterval", "IdentityFile", "Ciphers", "MACs"):
            self.assertIn(key, _directives(out))
        self.assertNotIn(">>> unix-only", out)
        self.assertNotIn("<<< unix-only", out)

    def test_unix_keeps_connection_sharing(self):
        out = self.render(TEMPLATE, windows=False)
        for key in SHARING:
            self.assertIn(key, _directives(out))
        self.assertNotIn(">>> unix-only", out)
        self.assertNotIn("<<< unix-only", out)

    def test_template_markers_are_balanced(self):
        depth, blocks = 0, 0
        for line in TEMPLATE.splitlines():
            if line.strip() == "# >>> unix-only":
                depth += 1
                blocks += 1
            elif line.strip() == "# <<< unix-only":
                depth -= 1
            self.assertIn(depth, (0, 1), "markers must not nest or close before opening")
        self.assertEqual(depth, 0, "every '>>>' must be closed")
        self.assertGreaterEqual(blocks, 1)

    def test_bad_markers_raise_on_every_platform(self):
        bad = {
            "unclosed": "Host *\n    # >>> unix-only\n    ControlMaster auto\n    Ciphers x\n",
            "stray close": "Host *\n    # <<< unix-only\n    Ciphers x\n",
            "nested": "# >>> unix-only\n# >>> unix-only\n# <<< unix-only\n# <<< unix-only\n",
        }
        for name, text in bad.items():
            for windows in (True, False):
                with self.subTest(name=name, windows=windows):
                    with self.assertRaises(ValueError):
                        self.render(text, windows=windows)


def _tracked_files() -> list[Path]:
    out = subprocess.run(
        ["git", "-C", str(REPO), "ls-files"],
        capture_output=True, text=True, check=True,
    ).stdout
    return [REPO / p for p in out.splitlines() if p]


@unittest.skipIf(sys.platform == "win32", "exercises the non-Windows install path")
class InstallCreatesSocketsDirTest(unittest.TestCase):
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
        # Same hermetic stubs as tests/test_install_ai_gate.py.
        (self.dotfiles / "legacy" / "provision_legacy.py").write_text(
            "#!/usr/bin/env python3\nimport sys\nsys.exit(0)\n", encoding="utf-8"
        )
        (self.home / ".gitconfig.local").write_text(
            "[credential]\n\thelper = cache\n", encoding="utf-8"
        )

    def _install(self):
        env = {"HOME": str(self.home), "PATH": os.environ.get("PATH", "")}
        return subprocess.run(
            [sys.executable, "install.py"], cwd=self.dotfiles, env=env,
            capture_output=True, text=True, timeout=120,
        )

    def test_symlinked_sockets_dir_is_left_alone(self):
        target = Path(self._tmp.name) / "elsewhere"
        target.mkdir(mode=0o755)
        target.chmod(0o755)
        (self.home / ".ssh").mkdir(mode=0o700)
        (self.home / ".ssh" / "sockets").symlink_to(target)
        result = self._install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.home / ".ssh" / "sockets").is_symlink())
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o755,
                         "install.py must not chmod through a symlink")

    def test_loose_sockets_dir_is_tightened(self):
        (self.home / ".ssh" / "sockets").mkdir(parents=True)
        (self.home / ".ssh" / "sockets").chmod(0o755)
        result = self._install()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(stat.S_IMODE((self.home / ".ssh" / "sockets").stat().st_mode), 0o700)

    def test_sockets_dir_created_private(self):
        result = self._install()
        self.assertEqual(result.returncode, 0, result.stderr)
        sockets = self.home / ".ssh" / "sockets"
        self.assertTrue(sockets.is_dir(), "install.py must create ~/.ssh/sockets")
        self.assertEqual(stat.S_IMODE(sockets.stat().st_mode), 0o700)
        config = (self.home / ".ssh" / "config").read_text(encoding="utf-8")
        self.assertIn("ControlPath", _directives(config))
        self.assertNotIn("unix-only", config)


if __name__ == "__main__":
    unittest.main()
