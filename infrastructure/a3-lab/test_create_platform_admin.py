"""Regression tests for infrastructure/a3-lab/create-platform-admin.sh.

They prove the wrapper resolves the repository root from the script's own
location (not the current working directory) and locates backend/manage.py.
The tests never touch a database, create a user, or run createsuperuser: a
stub `python` on PATH records the working directory and arguments instead.
"""
from __future__ import annotations

import os
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_REL = Path("infrastructure") / "a3-lab" / "create-platform-admin.sh"
DUMMY_PASSWORD = "test-dummy-not-a-secret"


class CreatePlatformAdminScriptTests(unittest.TestCase):
    def setUp(self):
        self.repo_script = REPO_ROOT / SCRIPT_REL
        if not self.repo_script.is_file():
            self.skipTest(f"missing {self.repo_script}")

    def _skeleton(self, tmp: str) -> Path:
        root = Path(tmp) / "repo"
        a3 = root / "infrastructure" / "a3-lab"
        a3.mkdir(parents=True)
        shutil.copy2(self.repo_script, a3 / SCRIPT_REL.name)
        backend = root / "backend"
        backend.mkdir()
        (backend / "manage.py").write_text("# test stub; never executed\n")
        return root

    def _python_stub(self, tmp: str) -> Path:
        bindir = Path(tmp) / "stub-bin"
        bindir.mkdir()
        stub = bindir / "python"
        stub.write_text('#!/usr/bin/env bash\nprintf "PWD=%s\\nARGS=%s\\n" "$PWD" "$*"\n')
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        return bindir

    def _run(self, script: Path, cwd: str, bindir: Path):
        env = {
            "PATH": f"{bindir}:{os.environ.get('PATH', '')}",
            "HOME": os.environ.get("HOME", "/tmp"),
            "POSTGRES_APP_PASSWORD": DUMMY_PASSWORD,
        }
        return subprocess.run(
            ["bash", str(script)],
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            timeout=30,
        )

    def test_root_is_derived_from_script_location_not_cwd(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._skeleton(tmp)
            bindir = self._python_stub(tmp)
            script = root / SCRIPT_REL
            expected_pwd = os.path.realpath(root / "backend")
            for cwd in ("/", tmp, str(root), str(root / "backend")):
                with self.subTest(cwd=cwd):
                    result = self._run(script, cwd, bindir)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    pwd_line = next(
                        (line for line in result.stdout.splitlines() if line.startswith("PWD=")),
                        "",
                    )
                    self.assertEqual(os.path.realpath(pwd_line[len("PWD="):]), expected_pwd)
                    self.assertIn("manage.py createsuperuser", result.stdout)

    def test_missing_backend_manage_py_fails_clearly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._skeleton(tmp)
            (root / "backend" / "manage.py").unlink()
            bindir = self._python_stub(tmp)
            result = self._run(root / SCRIPT_REL, "/", bindir)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("backend/manage.py", result.stderr)

    def test_script_has_no_escaped_expansions_or_machine_paths(self):
        content = self.repo_script.read_text()
        self.assertNotIn("\\${", content, "escaped expansions break root resolution")
        self.assertIn("${BASH_SOURCE[0]}", content)
        self.assertNotIn("/mnt/data", content)


if __name__ == "__main__":
    unittest.main()
