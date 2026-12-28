#!/usr/bin/env python3
"""Docker Engine sourcing, and tools/backup-docker-volumes.sh.

Static checks: Docker comes only from Docker's signed apt repo, and an
ordinary provisioning run cannot replace an existing engine.

Backup tests run against a real Docker engine, using volumes and containers
they create and remove themselves. Without Docker they are skipped, unless
REQUIRE_DOCKER is set (CI), where a missing engine is a failure.

Run directly: ``python3 tests/test_docker_engine.py``
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
import uuid
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "tools" / "backup-docker-volumes.sh"
IMAGE = "debian:trixie"


def entries(rel):
    lines = (REPO / rel).read_text(encoding="utf-8").splitlines()
    return [e for e in (line.split("#")[0].strip() for line in lines) if e]


class Sourcing(unittest.TestCase):
    def test_package_lists_have_no_docker(self):
        self.assertEqual([p for p in entries("packages/apt.txt") if "docker" in p], [])
        self.assertEqual([p for p in entries("packages/winget.txt") if "Docker" in p], [])
        lock = json.loads((REPO / "packages/winget.lock.json").read_text(encoding="utf-8"))
        self.assertEqual([p["id"] for p in lock if "Docker" in p["id"]], [])

    def test_migration_is_opt_in(self):
        d = (REPO / "provision/roles/packages/defaults/main.yml").read_text(encoding="utf-8")
        self.assertIn("\npackages_docker_ce_migrate: false\n", d)
        self.assertIn('"9DC858229FC7DD38854AE2D88D81803C0EBFCD88"', d)

    def test_distro_packages_are_never_purged(self):
        t = (REPO / "provision/roles/packages/tasks/docker_ce_apt.yml").read_text(encoding="utf-8")
        self.assertIn("purge: false", t)
        self.assertNotIn("purge: true", t)


def docker(*args, **kw):
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=90, **kw)


def have_docker():
    return bool(shutil.which("docker")) and docker("info").returncode == 0


@unittest.skipUnless(os.environ.get("REQUIRE_DOCKER") or have_docker(), "no Docker engine")
class Backup(unittest.TestCase):
    def setUp(self):
        self.tag = "bkptest-" + uuid.uuid4().hex[:8]
        self.dest = Path(tempfile.mkdtemp(prefix="docker-backup-test-"))
        self.addCleanup(shutil.rmtree, self.dest)

    def volume(self, suffix, script=None):
        name = f"{self.tag}-{suffix}"
        self.assertEqual(docker("volume", "create", name).returncode, 0)
        self.addCleanup(docker, "volume", "rm", name)
        if script:
            self.in_volume(name, script)
        return name

    def in_volume(self, name, script):
        r = docker("run", "--rm", "--network", "none", "-v", f"{name}:/volume", IMAGE, "bash", "-ec", script)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout

    def backup(self, *args):
        return subprocess.run([str(SCRIPT), "--dest", str(self.dest), *args],
                              capture_output=True, text=True, timeout=120)

    def test_round_trip_keeps_content_owner_and_mode(self):
        v = self.volume("pg", "cd /volume; echo 16 > PG_VERSION; mkdir -p 'a b'; "
                              "head -c 300000 /dev/urandom > 'a b/data'; ln -s data 'a b/link'; "
                              "touch $'new\\nline'; perl -MIO::Socket::UNIX -e 'IO::Socket::UNIX->new(Local=>q(sock),Listen=>1)'; chown -R 999:999 .; chmod 700 . ; chmod 640 PG_VERSION")
        show = ("cd /volume; find . ! -type s -printf '%p %U:%G %m %l\\n' | LC_ALL=C sort; "
                "find . -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum")
        before = self.in_volume(v, show)
        r = self.backup(v)
        self.assertEqual(r.returncode, 0, r.stderr)
        archive = self.dest / f"{v}.tar.gz"
        self.assertEqual(archive.stat().st_mode & 0o077, 0, "backup readable by others")
        self.assertIn("postgres-16", (self.dest / "MANIFEST.txt").read_text())

        # The restore command from the script's header.
        new = self.volume("restored")
        subprocess.run(f"gunzip -c {archive} | docker run --rm -i --network none -v {new}:/volume "
                       f"{IMAGE} tar -xpf - --numeric-owner -C /volume",
                       shell=True, check=True, timeout=90)
        self.assertEqual(self.in_volume(new, show), before)

        # A second run must not overwrite the first backup.
        stamp = archive.stat().st_mtime_ns
        self.assertEqual(self.backup(v).returncode, 1)
        self.assertEqual(archive.stat().st_mtime_ns, stamp)

    def test_volume_in_use_is_refused_and_others_continue(self):
        busy, idle = self.volume("busy"), self.volume("idle", "echo x > /volume/f")
        name = f"{self.tag}-holder"
        self.addCleanup(docker, "rm", "-f", name)
        self.assertEqual(docker("run", "-d", "--name", name, "--network", "none",
                                "-v", f"{busy}:/x", IMAGE, "sleep", "80").returncode, 0)
        r = self.backup(busy, idle)
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"in use by running container(s) {name}", r.stderr)
        self.assertEqual([p.name for p in self.dest.glob("*.gz*")], [f"{idle}.tar.gz"])
        self.assertEqual(docker("inspect", "-f", "{{.State.Running}}", name).stdout.strip(), "true")

    def test_list_and_databases_modes(self):
        db = self.volume("db", "echo 16 > /volume/PG_VERSION")
        plain = self.volume("plain", "echo x > /volume/f")
        # Both modes look at every volume, so show them only this test's own.
        stub = self.dest / "bin"
        stub.mkdir()
        (stub / "docker").write_text(
            f'#!/bin/sh\n[ "$*" != "volume ls -q" ] || {{ printf "{db}\\n{plain}\\n"; exit 0; }}\n'
            f'exec {shutil.which("docker")} "$@"\n')
        (stub / "docker").chmod(0o755)
        env = {**os.environ, "PATH": f"{stub}:{os.environ['PATH']}"}

        def run(*args):
            return subprocess.run([str(SCRIPT), "--dest", str(self.dest), *args],
                                  capture_output=True, text=True, timeout=90, env=env)
        r = run("--list")
        self.assertEqual(r.returncode, 0, r.stderr)
        rows = {line.split()[0]: line.split()[2] for line in r.stdout.splitlines()}
        self.assertEqual(rows, {"VOLUME": "KIND", db: "postgres-16", plain: "-"})
        self.assertEqual(list(self.dest.glob("*.gz*")), [])
        r = run("--databases")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual([p.name for p in self.dest.glob("*.gz*")], [f"{db}.tar.gz"])
        r = run("--all", "--dest", str(self.dest / "all"))
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(p.name for p in (self.dest / "all").glob("*.gz*")),
                         [f"{db}.tar.gz", f"{plain}.tar.gz"])

    def test_missing_volume_is_not_created(self):
        v = f"{self.tag}-nope"
        self.assertEqual(self.backup(v).returncode, 2)
        self.assertNotEqual(docker("volume", "inspect", v).returncode, 0)

    def test_failed_backup_leaves_no_archive(self):
        v = self.volume("fail", "echo x > /volume/f")
        # A docker that fails partway through writing the archive.
        stub = self.dest / "bin"
        stub.mkdir()
        real = shutil.which("docker")
        (stub / "docker").write_text(
            f'#!/bin/sh\ncase " $* " in *" tar "*) echo partial; exit 1 ;; esac\nexec {real} "$@"\n')
        (stub / "docker").chmod(0o755)
        r = subprocess.run([str(SCRIPT), "--dest", str(self.dest), v], capture_output=True, text=True,
                           timeout=90, env={**os.environ, "PATH": f"{stub}:{os.environ['PATH']}"})
        self.assertEqual(r.returncode, 1, r.stderr)
        self.assertEqual(list(self.dest.glob("*.gz*")), [])


if __name__ == "__main__":
    unittest.main()
