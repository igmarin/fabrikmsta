"""Tests for bin/gate checks execution and protected_paths guard."""

from __future__ import annotations

import json
import os
import subprocess
import time
import unittest
from pathlib import Path

from tests.helpers import HubFixture


class TestGate(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = HubFixture()
        self.fx.register_project("demo")
        self.fx.set_issue(1, title="Gate test")
        self.job_id = self.fx.run_bin(
            "job", "create", "--project", "demo", "1"
        ).stdout.strip()
        self.job_dir = self.fx.hub / "state" / "demo" / "jobs" / self.job_id
        (self.job_dir / "intake.md").write_text(
            "DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- Ok.\n"
        )
        self.fx.run_bin("route", "--project", "demo", self.job_id)
        self.fx.run_bin("job", "advance", "--project", "demo", self.job_id, "spec")
        (self.job_dir / "spec.md").write_text("# Spec\n")
        self.fx.run_bin("job", "advance", "--project", "demo", self.job_id, "build")
        self.job = json.loads((self.job_dir / "job.json").read_text())
        self.wt = Path(self.job["worktree"])

    def tearDown(self) -> None:
        self.fx.cleanup()

    def test_gate_fails_on_protected_path_even_if_checks_pass(self) -> None:
        (self.wt / "protected.txt").write_text("tampered\n")
        subprocess.run(["git", "-C", str(self.wt), "add", "protected.txt"], check=True)
        subprocess.run(
            ["git", "-C", str(self.wt), "commit", "-m", "touch protected"],
            check=True,
            capture_output=True,
        )

        res = self.fx.run_bin("gate", "--project", "demo", self.job_id)
        self.assertEqual(res.returncode, 1)
        checks_md = (self.job_dir / "round-1" / "checks.md").read_text()
        self.assertTrue(checks_md.startswith("GATE: FAIL"))
        self.assertIn("M protected.txt", checks_md)

    def test_gate_fails_when_checks_script_exits_nonzero(self) -> None:
        checks = self.fx.hub / "projects" / "demo.checks.sh"
        checks.write_text("#!/usr/bin/env bash\nexit 1\n")
        os.chmod(checks, 0o755)
        res = self.fx.run_bin("gate", "--project", "demo", self.job_id)
        self.assertEqual(res.returncode, 1)
        self.assertTrue(
            (self.job_dir / "round-1" / "checks.md")
            .read_text()
            .startswith("GATE: FAIL")
        )

    def test_gate_fails_fast_when_checks_hang(self) -> None:
        cfg_path = self.fx.hub / "projects" / "demo.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["checks_timeout"] = 1
        cfg_path.write_text(json.dumps(cfg))
        checks = self.fx.hub / "projects" / "demo.checks.sh"
        checks.write_text(
            "#!/usr/bin/env bash\necho started\nsleep 30\n"
        )  # sleep child holds the pipe open
        start = time.monotonic()
        res = self.fx.run_bin("gate", "--project", "demo", self.job_id)
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(res.returncode, 1, res.stderr)
        checks_md = (self.job_dir / "round-1" / "checks.md").read_text()
        self.assertTrue(checks_md.startswith("GATE: FAIL"))
        self.assertIn("timed out after 1s", checks_md)
        self.assertIn("started", checks_md)


if __name__ == "__main__":
    unittest.main()
