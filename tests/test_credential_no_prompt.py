#!/usr/bin/env python3
"""Credential lookups must never prompt, even on git that ignores
``credential.interactive=never`` (e.g. 2.39 on Debian 12).

A stub ``git`` stands in for that older git with no stored credential: it
records a prompt whenever its environment would let git ask for one (a
non-empty/unset GIT_ASKPASS, or GIT_TERMINAL_PROMPT other than 0). A stub is
used because the real git on a dev machine or CI runner is usually new enough
to hide the bug.

Run directly: ``python3 tests/test_credential_no_prompt.py``
"""

from __future__ import annotations

import ast
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parent.parent
STUB = r"""#!/bin/sh
case " $* " in *" credential "*) ;; *) exit 0 ;; esac
cat >/dev/null
echo "$*" >> "$STUB_LOG.calls"
[ "${GIT_ASKPASS-unset}" = "" ] || echo "askpass: $*" >> "$STUB_LOG.prompts"
[ "${GIT_TERMINAL_PROMPT-}" = "0" ] || echo "terminal: $*" >> "$STUB_LOG.prompts"
exit 128
"""


class NoPrompt(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="cred-no-prompt-"))
        self.addCleanup(shutil.rmtree, self.root)
        # exports.sh prepends this directory last, so the stubs stay ahead of
        # any real git/gh in /usr/local/bin, which it also prepends.
        self.bin = self.root / ".local" / "share" / "mise" / "shims"
        self.bin.mkdir(parents=True)
        self.stub("git", STUB)
        # No gh session and no network, whatever the host has.
        self.stub("gh", "#!/bin/sh\nexit 1\n")
        self.stub("curl", "#!/bin/sh\nexit 1\n")
        cache = self.root / ".cache" / "dotfiles"
        cache.mkdir(parents=True)
        for name in ("openrouter", "claude", "gh"):
            (cache / f"{name}-token.configured").touch()
        self.env = {
            "PATH": f"{self.bin}:/usr/bin:/bin",
            "HOME": str(self.root),
            "XDG_CACHE_HOME": str(self.root / ".cache"),
            "REMOTE_CONTAINERS": "true",
            "GIT_ASKPASS": "/vscode/askpass.sh",
            "STUB_LOG": str(self.root / "log"),
        }

    def stub(self, name, body):
        f = self.bin / name
        f.write_text(body)
        f.chmod(0o755)

    def lines(self, suffix):
        f = self.root / f"log.{suffix}"
        return f.read_text().splitlines() if f.exists() else []

    def check(self, calls):
        self.assertEqual(len(self.lines("calls")), calls)
        self.assertEqual(self.lines("prompts"), [])

    def python_helpers(self, rel):
        # Neither script can be imported without running it, so lift out just
        # the credential helpers.
        tree = ast.parse((REPO / rel).read_text(encoding="utf-8"))
        tree.body = [n for n in tree.body if isinstance(n, ast.FunctionDef)
                     and (n.name == "_no_gui_env" or n.name.startswith("git_credential_"))]
        ns = {"os": os, "subprocess": subprocess}
        exec(compile(tree, rel, "exec"), ns)
        return ns

    def test_install_py(self):
        ns = self.python_helpers("install.py")
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.assertEqual(ns["git_credential_fill"]("https", "x.local", "u"), {})
        self.check(1)

    def test_provision_legacy_py(self):
        ns = self.python_helpers("legacy/provision_legacy.py")
        with mock.patch.dict(os.environ, self.env, clear=True):
            self.assertEqual(ns["git_credential_fill"]("https", "x.local", "u"), {})
            ns["git_credential_approve"]("https", "x.local", "u", "p")
        self.check(2)

    def test_exports_sh(self):
        # Leave the stub dir for exports.sh to prepend (path_prepend skips
        # directories already on PATH, which would leave it behind).
        self.env["PATH"] = "/usr/bin:/bin"
        r = subprocess.run(
            ["bash", "--norc", "--noprofile", "-c",
             'source "$1"; printf "askpass=%s" "$GIT_ASKPASS"', "_",
             str(REPO / "shell" / "exports.sh")],
            env=self.env, capture_output=True, text=True, timeout=30)
        self.check(3)
        # The override is per-lookup: interactive git keeps its askpass.
        self.assertIn("askpass=/vscode/askpass.sh", r.stdout)

    def test_check_claude_token_sh(self):
        subprocess.run(["bash", str(REPO / "tools" / "check-claude-token.sh")],
                       env=self.env, capture_output=True, text=True, timeout=30)
        self.check(1)


if __name__ == "__main__":
    unittest.main()
