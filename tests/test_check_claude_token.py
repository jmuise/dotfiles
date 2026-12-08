#!/usr/bin/env python3
"""Tests for tools/check-claude-token.sh and its doctor.sh warning.

A fake ``curl`` on PATH returns a chosen HTTP status, so nothing here touches
the network. Checks that 200 records "ok", 401/403 record "rejected", any
other status (offline, 5xx) leaves the previous result alone, the token never
reaches curl's command line, and doctor.sh warns only on "rejected".

Run directly: ``python3 tests/test_check_claude_token.py``
"""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CHECK = REPO / "tools" / "check-claude-token.sh"
DOCTOR = REPO / "shell" / "doctor.sh"
TOKEN = "sk-ant-oat01-test-token-value"

FAKE_CURL = """#!/usr/bin/env bash
printf '%s\\n' "$@" > "$FAKE_CURL_ARGS"
cat > "$FAKE_CURL_STDIN"
printf '%s' "$FAKE_CURL_CODE"
"""


class CheckClaudeTokenTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.cache = self.tmp / "cache"
        (self.cache / "dotfiles").mkdir(parents=True)
        self.state = self.cache / "dotfiles" / "claude-token.health"
        bindir = self.tmp / "bin"
        bindir.mkdir()
        curl = bindir / "curl"
        curl.write_text(FAKE_CURL)
        curl.chmod(0o755)
        self.env = {
            "PATH": f"{bindir}:/usr/bin:/bin",
            "HOME": str(self.tmp),
            "XDG_CACHE_HOME": str(self.cache),
            "CLAUDE_CODE_OAUTH_TOKEN": TOKEN,
            "FAKE_CURL_ARGS": str(self.tmp / "args"),
            "FAKE_CURL_STDIN": str(self.tmp / "stdin"),
        }

    def run_check(self, code: str) -> int:
        env = dict(self.env, FAKE_CURL_CODE=code)
        return subprocess.run([str(CHECK)], env=env, capture_output=True).returncode

    def test_ok(self) -> None:
        self.assertEqual(self.run_check("200"), 0)
        self.assertTrue(self.state.read_text().startswith("ok "))

    def test_rejected(self) -> None:
        for code in ("401", "403"):
            self.assertEqual(self.run_check(code), 1)
            self.assertTrue(self.state.read_text().startswith("rejected "))

    def test_unknown_keeps_previous(self) -> None:
        self.state.write_text("rejected 1 401\n")
        for code in ("000", "500", "404"):
            self.assertEqual(self.run_check(code), 2)
            self.assertEqual(self.state.read_text(), "rejected 1 401\n")

    def test_token_not_in_argv(self) -> None:
        self.run_check("200")
        self.assertNotIn(TOKEN, (self.tmp / "args").read_text())
        self.assertIn(TOKEN, (self.tmp / "stdin").read_text())

    def test_no_token(self) -> None:
        env = dict(self.env, FAKE_CURL_CODE="200")
        del env["CLAUDE_CODE_OAUTH_TOKEN"]
        r = subprocess.run([str(CHECK)], env=env, capture_output=True)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(self.state.exists())

    def doctor_output(self) -> str:
        env = dict(self.env, PATH="/usr/bin:/bin")
        r = subprocess.run(["bash", "-c", f"source {DOCTOR}"], env=env,
                           capture_output=True, text=True, cwd=self.tmp)
        return r.stdout + r.stderr

    def test_doctor_warns_only_when_rejected(self) -> None:
        self.state.write_text("rejected 1 401\n")
        self.assertIn("Claude Code token was rejected", self.doctor_output())
        self.state.write_text("ok 1\n")
        self.assertNotIn("Claude Code token was rejected", self.doctor_output())


if __name__ == "__main__":
    unittest.main()
