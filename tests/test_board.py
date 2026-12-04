"""Tests for bin/_board.py: the /api/state payload and the serve path allowlist."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from tests.helpers import REAL_HUB

sys.path.insert(0, str(REAL_HUB / "bin"))
import _accounts
import _board

T0 = "2026-12-02T10:00:00Z"


def _epoch(ts: str) -> float:
    return (
        datetime.fromisoformat(ts.replace("Z", "+00:00"))
        .replace(tzinfo=timezone.utc)
        .timestamp()
    )


class TestBoard(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.hub = Path(self._td.name)
        shutil.copy(REAL_HUB / "config.json", self.hub / "config.json")
        (self.hub / "projects").mkdir()
        self.pcfg = json.loads((REAL_HUB / "projects" / "_template.json").read_text())
        self.pcfg.update({"name": "demo", "repo_path": str(self.hub), "concurrency": 3})
        self.pcfg["roles"]["build"]["skills"] = ["~/.agents/skills/rust-best-practices"]
        (self.hub / "projects" / "demo.json").write_text(json.dumps(self.pcfg))
        # The loader hands the board expanded entries; do the same for the raw template.
        gcfg = json.loads((self.hub / "config.json").read_text())
        self.pcfg = _accounts.expand_profiles(gcfg, self.pcfg)
        self.jobs = self.hub / "state" / "demo" / "jobs"

    def tearDown(self) -> None:
        self._td.cleanup()

    def _job(
        self, job_id: str = "001-ok", stage: str = "build", rnd: int = 1, **extra
    ) -> Path:
        d = self.jobs / job_id
        (d / "logs").mkdir(parents=True, exist_ok=True)
        job = {
            "id": job_id,
            "issue": 1,
            "title": "Add flag",
            "stage": stage,
            "round": rnd,
            "round_limit": 3,
            "pr": None,
            "cost_usd": 0.0,
            "agents": {},
            **extra,
        }
        (d / "job.json").write_text(json.dumps(job))
        return d

    def _event(self, line: str) -> None:
        ev = self.hub / "state" / "demo" / "events.jsonl"
        with ev.open("a") as f:
            f.write(line + "\n")

    def _view(self, job_id: str = "001-ok") -> dict:
        job = json.loads((self.jobs / job_id / "job.json").read_text())
        accounts = json.loads((self.hub / "config.json").read_text())["accounts"]
        return _board.job_view(self.hub, "demo", self.pcfg, job, accounts)

    def test_is_alive_checks_command_line_marker(self) -> None:
        self.assertTrue(_board.is_alive(os.getpid(), marker="python"))
        self.assertFalse(_board.is_alive(os.getpid(), marker="fabrikmsta-nope"))
        self.assertFalse(_board.is_alive(999999))

    def test_running_only_with_live_pid(self) -> None:
        d = self._job()
        engine = {
            "account": "codex-a",
            "provider": "codex",
            "model": "gpt-6.1-terra",
            "effort": "medium",
        }
        (d / "running.json").write_text(
            json.dumps(
                {
                    "pid": os.getpid(),
                    "stage": "build",
                    "round": 1,
                    "started": T0,
                    "engine": engine,
                }
            )
        )
        with mock.patch.object(_board, "is_alive", lambda *a, **k: True):
            v = self._view()
        self.assertTrue(v["running"])
        self.assertEqual(v["current_engine"], engine)
        self.assertEqual(v["stage_started"], T0)
        with mock.patch.object(_board, "is_alive", lambda *a, **k: False):
            v = self._view()
        self.assertFalse(v["running"])
        self.assertEqual(v["current_engine"], engine)

    def test_current_engine_for_review_is_per_reviewer(self) -> None:
        reviewers = {
            "code": {
                "account": "codex-a",
                "model": "gpt-6.1-terra",
                "effort": "medium",
            },
            "security": {"account": "claude-a", "model": "opus", "skills": ["x"]},
        }
        d = self._job(stage="review", agents={"reviewers": reviewers})
        v = self._view()
        self.assertEqual(
            v["current_engine"]["security"],
            {
                "account": "claude-a",
                "provider": "claude",
                "model": "opus",
                "effort": None,
            },
        )
        (d / "running.json").write_text(
            json.dumps(
                {
                    "pid": 1,
                    "stage": "review",
                    "round": 1,
                    "started": T0,
                    "engine": {"account": "codex-a", "model": "gpt-6.1-terra"},
                }
            )
        )
        with mock.patch.object(_board, "is_alive", lambda *a, **k: True):
            v = self._view()
        self.assertTrue(v["running"])
        self.assertEqual(set(v["current_engine"]), {"code", "security"})

    def test_last_error_from_telemetry_newer_than_stage_start(self) -> None:
        d = self._job()
        self._event(
            json.dumps(
                {
                    "ts": T0,
                    "job": "001-ok",
                    "stage": "build",
                    "round": 1,
                    "event": "stage_start",
                }
            )
        )
        tel = d / "logs" / "build-r1.json"
        tel.write_text(
            json.dumps(
                {"stage": "build", "exit_code": 1, "error": "model not supported"}
            )
        )
        os.utime(tel, (_epoch(T0) + 300, _epoch(T0) + 300))
        self.assertEqual(
            self._view()["last_error"],
            {"stage": "build", "error": "model not supported"},
        )
        os.utime(tel, (_epoch(T0) - 300, _epoch(T0) - 300))
        self.assertIsNone(self._view()["last_error"])

    def test_last_error_from_error_event_after_stage_start(self) -> None:
        self._job()
        self._event(
            json.dumps(
                {
                    "ts": T0,
                    "job": "001-ok",
                    "stage": "build",
                    "round": 1,
                    "event": "stage_start",
                }
            )
        )
        self._event(
            json.dumps(
                {
                    "ts": T0,
                    "job": "001-ok",
                    "stage": "build",
                    "round": 1,
                    "event": "error",
                    "detail": "skill not found: /x/SKILL.md\nmore",
                }
            )
        )
        self.assertEqual(
            self._view()["last_error"],
            {"stage": "build", "error": "skill not found: /x/SKILL.md"},
        )
        self._event(
            json.dumps(
                {
                    "ts": T0,
                    "job": "001-ok",
                    "stage": "build",
                    "round": 1,
                    "event": "stage_start",
                }
            )
        )
        self.assertIsNone(self._view()["last_error"])

    def test_waiting_stage_started_from_job_json_mtime(self) -> None:
        d = self._job(stage="needs-info")
        os.utime(d / "job.json", (_epoch(T0), _epoch(T0)))
        self.assertEqual(self._view()["stage_started"], T0)

    def test_waiting_reasons(self) -> None:
        d = self._job(stage="needs-info")
        (d / "intake.md").write_text(
            "DECISION: NEEDS-INFO\n\n## Questions\n- Which DB?\n"
        )
        self.assertEqual(self._view()["waiting_reason"], "Which DB?")
        d = self._job(stage="needs-human")
        (d / "decision.md").write_text(
            "ESCALATE\n\n## Why\nRisky.\n\n## For the Human\nApprove the CI change.\n"
        )
        self.assertEqual(self._view()["waiting_reason"], "Approve the CI change.")
        (d / "decision.md").write_text("ESCALATE\n\n## Why\nTouches billing.\n")
        self.assertEqual(self._view()["waiting_reason"], "Touches billing.")
        (d / "decision.md").unlink()
        (d / "build.md").write_text(
            "STATUS: BLOCKED\n\n## Summary\n- Needs a product decision on output format.\n"
        )
        self.assertEqual(
            self._view()["waiting_reason"], "Needs a product decision on output format."
        )
        (d / "build.md").write_text(
            "STATUS: BLOCKED\n\n## Summary\n- Tried two formats.\n\n## Blocked\n- No schema for --json.\n"
        )
        self.assertEqual(self._view()["waiting_reason"], "No schema for --json.")

    def test_review_status_from_files(self) -> None:
        reviewers = {
            "code": {"account": "codex-a", "model": "m"},
            "security": {"account": "claude-a", "model": "opus"},
        }
        d = self._job(stage="review", agents={"reviewers": reviewers})
        (d / "round-1").mkdir()
        (d / "round-1" / "review-code.md").write_text(
            "VERDICT: PASS\n\n## Summary\n- ok\n"
        )
        self.assertEqual(
            self._view()["review_status"], {"code": "PASS", "security": "pending"}
        )

    def test_roles_summary_lists_fallback_and_skill_names(self) -> None:
        rows = _board.roles_summary(self.pcfg, {"claude-a": {"provider": "claude"}})
        intake = next(r for r in rows if r["role"] == "intake")
        self.assertEqual(
            (intake["account"], intake["provider"]), ("claude-a", "claude")
        )
        self.assertEqual(
            (intake["model"], intake["effort"], intake["fallback"]),
            ("fable", "medium", ["opus"]),
        )
        build = next(r for r in rows if r["role"] == "build")
        self.assertEqual(build["skills"], ["rust-best-practices"])
        roles = [r["role"] for r in rows]
        self.assertIn("review:low", roles)
        self.assertIn("ui→ux", roles)
        self.assertIn("security→security", roles)

    def test_state_roles_carry_resolved_values_and_profile_name(self) -> None:
        # AC-8: through the loader, as /api/state does.
        state = _board.build_state(self.hub)
        rows = {r["role"]: r for r in state["projects"]["demo"]["roles"]}
        build = rows["build"]
        self.assertEqual(
            (build["account"], build["model"], build["effort"], build["profile"]),
            ("codex-a", "gpt-6.1-terra", "medium", "builder"),
        )
        self.assertEqual(rows["spec"]["profile"], None)  # spelled out, no profile
        self.assertEqual(rows["spec"]["model"], "sonnet")

    def test_build_state_skips_unreadable_jobs(self) -> None:
        self._job("001-ok")
        (self.jobs / "002-empty").mkdir(parents=True)
        bad = self.jobs / "003-bad"
        bad.mkdir(parents=True)
        (bad / "job.json").write_text('{"id": ')
        state = _board.build_state(self.hub)
        proj = state["projects"]["demo"]
        self.assertEqual([j["id"] for j in proj["jobs"]], ["001-ok"])
        self.assertEqual(proj["concurrency"], 3)
        self.assertEqual(proj["running_count"], 0)
        self.assertTrue(proj["roles"])

    def test_stage_started_ignores_malformed_event_lines(self) -> None:
        self._job()
        self._event(
            json.dumps(
                {
                    "ts": T0,
                    "job": "001-ok",
                    "stage": "build",
                    "round": 1,
                    "event": "stage_start",
                }
            )
        )
        self._event('{"job": "001-ok", "ev')
        self.assertEqual(self._view()["stage_started"], T0)

    def test_serve_route_is_the_checked_path(self) -> None:
        self.assertEqual(_board.serve_route("/./"), "/")
        self.assertEqual(_board.serve_route("/#x"), "/")
        self.assertEqual(_board.serve_route("/api/state?x=1"), "/api/state")
        self.assertEqual(
            _board.serve_route("/state/demo/a/../b.md"), "/state/demo/b.md"
        )
        self.assertIsNone(_board.serve_route("/projects/demo.json#/../../state/x"))

    def test_serve_path_allowed(self) -> None:
        for ok in (
            "/",
            "/dashboard.html",
            "/api/state",
            "/state/demo/jobs/001/intake.md",
        ):
            self.assertTrue(_board.serve_path_allowed(ok), ok)
        for bad in (
            "/projects/demo.json",
            "/bin/job",
            "/state/../projects/demo.json",
            "/state/%2e%2e/config.json",
            "/projects/demo.json#/../../state/x",
            "/.git/config",
            "/README.md",
            "/state",
        ):
            self.assertFalse(_board.serve_path_allowed(bad), bad)


if __name__ == "__main__":
    unittest.main()
