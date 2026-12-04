"""Tests for bin/route risk + surface provider/model resolution."""

from __future__ import annotations

import json
import unittest

from tests.helpers import HubFixture


class TestRoute(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = HubFixture()
        self.fx.register_project("demo")
        self.fx.set_issue(5, title="Auth UI")
        self.job_id = self.fx.run_bin(
            "job", "create", "--project", "demo", "5"
        ).stdout.strip()
        self.job_dir = self.fx.hub / "state" / "demo" / "jobs" / self.job_id

    def tearDown(self) -> None:
        self.fx.cleanup()

    def test_route_combines_risk_and_multiple_surfaces(self) -> None:
        (self.job_dir / "intake.md").write_text(
            "DECISION: ACCEPT\nRISK: medium\nSURFACES: ui, security\nRESCOPED: no\n\n## Summary\n- Auth form.\n"
        )
        res = self.fx.run_bin("route", "--project", "demo", self.job_id)
        self.assertEqual(res.returncode, 0, res.stderr)
        job = json.loads((self.job_dir / "job.json").read_text())
        self.assertEqual(
            job["agents"]["reviewers"],
            {
                "code": {
                    "account": "codex-a",
                    "model": "gpt-6.1-terra",
                    "effort": "medium",
                },
                "ux": {"account": "claude-a", "model": "sonnet"},
                "ui": {"account": "mlx-local", "model": "gemma-4-31b-4bit"},
                "security": {"account": "claude-a", "model": "opus"},
            },
        )


if __name__ == "__main__":
    unittest.main()
