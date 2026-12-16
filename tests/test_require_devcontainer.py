#!/usr/bin/env python3
"""Classification smoke test for claude/hooks/require-devcontainer.sh (issue #112).

The hook is a Claude Code PreToolUse guard: it reads the tool-call JSON on
stdin and, when the session is NOT inside a container, refuses edits and
non-read-only commands against a git working tree. Its contract is:

  * allow -> exit 0, nothing on stdout or stderr
  * deny  -> exit 2, stderr starting "BLOCKED by claude/hooks/require-devcontainer.sh"

Anything else (a different non-zero exit) would be a non-blocking error to
Claude Code, i.e. a silent allow, so the test asserts the exact codes.

Hermetic: every case runs the real hook via subprocess against scratch git
repos created in a temp dir (a guarded repo, a repo carrying the
.no-auto-provision marker, and a plain non-repo dir), with the container
signals the hook reads (REMOTE_CONTAINERS, CODESPACES) stripped from the
environment. The hook also reads /.dockerenv and /proc/1/cgroup, which a test
cannot control; if either says "container" the bare-host cases are skipped
locally with a clear reason, but FAIL under CI (GITHUB_ACTIONS=true or a truthy
CI), so a container-like runner cannot turn the job into a silent green no-op.
GitHub's ubuntu-latest runners are not containers, so there the test runs in full.

Run directly: ``python3 tests/test_require_devcontainer.py -v``
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
HOOK = REPO / "claude" / "hooks" / "require-devcontainer.sh"
BLOCKED = "BLOCKED by claude/hooks/require-devcontainer.sh"


def _host_container_reason() -> str | None:
    """Why the bare-host cases cannot run here, or None if they can."""
    if os.path.exists("/.dockerenv"):
        return "/.dockerenv exists: this machine looks like a container, so the hook always allows"
    try:
        cgroup = Path("/proc/1/cgroup").read_text()
    except OSError:
        return None
    if re.search(r"(docker|containerd)", cgroup):
        return "/proc/1/cgroup mentions docker/containerd: the hook always allows"
    return None


def _running_in_ci() -> bool:
    return (os.environ.get("GITHUB_ACTIONS") == "true"
            or os.environ.get("CI", "").strip().lower() not in ("", "0", "false", "no"))


def _clean_env(**extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("GIT_") and k not in ("REMOTE_CONTAINERS", "CODESPACES")}
    env.update(extra)
    return env


def _git(*args: str, cwd: Path) -> None:
    subprocess.run(["git", *args], cwd=cwd, env=_clean_env(), check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _run_hook(payload: dict, env: dict[str, str]) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(HOOK)], input=json.dumps(payload),
                          capture_output=True, text=True, env=env, timeout=60)


class RequireDevcontainerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="require-devcontainer-")).resolve()
        cls.guarded = cls.tmp / "guarded"
        cls.exempt = cls.tmp / "exempt"
        cls.plain = cls.tmp / "plain"
        for d in (cls.guarded, cls.exempt, cls.plain):
            d.mkdir()
        _git("init", "-q", cwd=cls.guarded)
        _git("init", "-q", cwd=cls.exempt)
        (cls.exempt / ".no-auto-provision").write_text("")
        cls.env = _clean_env()

    @classmethod
    def tearDownClass(cls) -> None:
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def _assert_decision(self, payload: dict, allow: bool, env=None) -> None:
        r = _run_hook(payload, env or self.env)
        detail = f"payload={payload!r} rc={r.returncode} stdout={r.stdout!r} stderr={r.stderr!r}"
        if allow:
            self.assertEqual(r.returncode, 0, detail)
            self.assertEqual((r.stdout, r.stderr), ("", ""), detail)
        else:
            self.assertEqual(r.returncode, 2, detail)
            self.assertTrue(r.stderr.startswith(BLOCKED), detail)

    def _bash(self, command: str, cwd: Path, **extra) -> dict:
        return {"tool_name": "Bash", "cwd": str(cwd),
                "tool_input": {"command": command}, **extra}

    def _file(self, tool: str, path: Path, **extra) -> dict:
        return {"tool_name": tool, "cwd": str(self.guarded),
                "tool_input": {"file_path": str(path), "content": "x"}, **extra}

    def setUp(self) -> None:
        reason = _host_container_reason()
        if reason:
            if _running_in_ci():
                self.fail(f"{reason}; this job needs a non-container runner")
            self.skipTest(reason)

    # ---- Bash, read-only: allowed -------------------------------------
    def test_bash_allowed(self) -> None:
        for cmd in ("ls", "cat README.md", "grep -r foo .", "git status",
                    "git log --oneline", "git diff", "gh pr view 1"):
            with self.subTest(cmd=cmd):
                self._assert_decision(self._bash(cmd, self.guarded), allow=True)

    # ---- Bash, mutating or uninspectable: denied ----------------------
    def test_bash_denied(self) -> None:
        for cmd in ("npm ci", "git commit -m x", "echo hi > out.txt",
                    "echo $(npm ci)", "echo `id`",
                    "find . -exec rm {} \\;", "ls\nrm x"):
            with self.subTest(cmd=cmd):
                self._assert_decision(self._bash(cmd, self.guarded), allow=False)

    def test_bash_denied_cases_are_allowed_where_exempt(self) -> None:
        for where, cwd in (("marker repo", self.exempt), ("non-repo", self.plain)):
            with self.subTest(where=where):
                self._assert_decision(self._bash("npm ci", cwd), allow=True)

    # ---- Edit / Write -------------------------------------------------
    def test_file_tools(self) -> None:
        rows = (
            ("Edit", self.guarded / "a.txt", False),
            ("Write", self.guarded / "a.txt", False),
            ("Write", self.guarded / "not" / "yet" / "a.txt", False),
            ("Edit", self.exempt / "a.txt", True),
            ("Write", self.exempt / "a.txt", True),
            ("Write", self.plain / "a.txt", True),
        )
        for tool, path, allow in rows:
            with self.subTest(tool=tool, path=str(path.relative_to(self.tmp))):
                self._assert_decision(self._file(tool, path), allow=allow)

    # ---- agent_type / tool scope --------------------------------------
    def test_chief_engineer_exempt(self) -> None:
        with self.subTest(case="bash"):
            self._assert_decision(self._bash("npm ci", self.guarded, agent_type="chief-engineer"), allow=True)
        with self.subTest(case="write"):
            self._assert_decision(self._file("Write", self.guarded / "a.txt", agent_type="chief-engineer"), allow=True)
        with self.subTest(case="other agent still denied"):
            self._assert_decision(self._bash("npm ci", self.guarded, agent_type="general-purpose"), allow=False)

    def test_unrelated_tool_ignored(self) -> None:
        self._assert_decision({"tool_name": "Read", "cwd": str(self.guarded),
                               "tool_input": {"file_path": str(self.guarded / "a")}}, allow=True)

    # ---- containerized-allows counter-check ---------------------------
    def test_container_signals_allow(self) -> None:
        for var, val in (("REMOTE_CONTAINERS", "true"), ("CODESPACES", "true")):
            env = _clean_env(**{var: val})
            with self.subTest(signal=var, case="bash"):
                self._assert_decision(self._bash("npm ci", self.guarded), allow=True, env=env)
            with self.subTest(signal=var, case="write"):
                self._assert_decision(self._file("Write", self.guarded / "a.txt"), allow=True, env=env)


if __name__ == "__main__":
    unittest.main()
