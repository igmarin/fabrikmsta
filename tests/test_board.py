"""Tests for bin/_board.py: the /api/state payload and the serve path allowlist."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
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
        (d / "needs-info.md").write_text(
            "# Needs info\n\n## Why\nno 'Acceptance criteria' heading in the issue body\n"
        )
        self.assertEqual(
            self._view()["waiting_reason"],
            "no 'Acceptance criteria' heading in the issue body",
        )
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
        self.pcfg["roles"]["verifier"]["fallback"] = [
            {"account": "claude-a", "model": "sonnet"}
        ]
        rows = _board.roles_summary(self.pcfg, {"claude-a": {"provider": "claude"}})
        verifier = next(r for r in rows if r["role"] == "verifier")
        self.assertEqual(
            (verifier["account"], verifier["provider"]), ("claude-a", "claude")
        )
        self.assertEqual(
            (verifier["model"], verifier["profile"], verifier["fallback"]),
            ("opus", "reviewer-cross", ["sonnet"]),
        )
        build = next(r for r in rows if r["role"] == "build")
        self.assertEqual(build["skills"], ["rust-best-practices"])
        reviewers = {r["role"]: r for r in rows if r["role"].startswith("review:")}
        self.assertEqual(list(reviewers), ["review:code", "review:security"])
        self.assertEqual(
            (reviewers["review:code"]["model"], reviewers["review:code"]["profile"]),
            ("opus", "reviewer-cross"),
        )

    def test_state_roles_carry_resolved_values_and_profile_name(self) -> None:
        # AC-8: through the loader, as /api/state does.
        state = _board.build_state(self.hub)
        rows = {r["role"]: r for r in state["projects"]["demo"]["roles"]}
        build = rows["build"]
        self.assertEqual(
            (build["account"], build["model"], build["effort"], build["profile"]),
            ("codex-a", "gpt-6.1-terra", "medium", "builder"),
        )
        self.assertEqual(rows["review:code"]["profile"], "reviewer-cross")
        self.assertEqual(rows["review:code"]["model"], "opus")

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

    # ---- #20: stop reason, account, criteria passing, waiting list ----------

    def _evidence(self, d: Path, rnd: int, rows: object) -> None:
        (d / f"round-{rnd}").mkdir(exist_ok=True)
        text = rows if isinstance(rows, str) else json.dumps(rows)
        (d / f"round-{rnd}" / "evidence.json").write_text(text)

    @staticmethod
    def _rows(*codes: object) -> list[dict]:
        return [
            {
                "criterion": f"AC-{i}",
                "command": "true",
                "expected": "x",
                "observed": "y",
                "exit_status": c,
                "commit": "abc",
            }
            for i, c in enumerate(codes, 1)
        ]

    def _attempt(self, account: str) -> dict:
        return {
            "role": "build",
            "account": account,
            "provider": "claude",
            "model": "m",
            "reported_model": "m",
            "start": T0,
            "end": T0,
            "outcome": "ok",
            "error_class": None,
        }

    def _second_project(self) -> Path:
        """Register project `other`; return its job dir for 009-x."""
        cfg = json.loads((self.hub / "projects" / "demo.json").read_text())
        (self.hub / "projects" / "other.json").write_text(
            json.dumps(cfg | {"name": "other"})
        )
        d = self.hub / "state" / "other" / "jobs" / "009-x"
        (d / "logs").mkdir(parents=True)
        return d

    def test_ac1_stop_reason_account_and_criteria_passing(self) -> None:
        d = self._job(
            stage="paused",
            stop_reason="approval: build",
            paused_from="build",
            attempts=[self._attempt("claude-a"), self._attempt("claude-b")],
            ended=T0,
        )
        self._evidence(d, 1, self._rows(0, 0, 1))
        view = _board.build_state(self.hub)["projects"]["demo"]["jobs"][0]
        self.assertEqual(view["stop_reason"], "approval: build")
        self.assertEqual(view["account"], "claude-b")
        self.assertEqual(view["criteria_passing"], "2/3")
        self.assertEqual(view["waiting_since"], T0)

    def test_criteria_passing_reads_the_newest_round(self) -> None:
        d = self._job(stage="build", rnd=10)
        self._evidence(d, 2, self._rows(0, 0))
        self._evidence(d, 10, self._rows(0, 1))  # numeric, not "round-10" < "round-2"
        (d / "round-11").mkdir()  # no evidence file yet: skipped
        self.assertEqual(self._view()["criteria_passing"], "1/2")

    def test_criteria_passing_none_without_evidence(self) -> None:
        self._job(stage="build")
        self.assertIsNone(self._view()["criteria_passing"])

    def test_criteria_passing_counts_none_exit_status_as_not_passing(self) -> None:
        d = self._job(stage="build")
        self._evidence(
            d, 1, self._rows(0, None)
        )  # verify writes None when a check cannot run
        self.assertEqual(self._view()["criteria_passing"], "1/2")

    def test_malformed_evidence_is_null_not_a_crash(self) -> None:
        good = self._rows(0)
        no_status = self._rows(0)
        del no_status[0]["exit_status"]
        cases = {
            "not json": "{nope",
            "dict": {"rows": good},
            "empty list": [],
            "row not a dict": [0, 1],
            "no exit_status": no_status,
            "bool exit_status": self._rows(True),
            "false exit_status": self._rows(False),
            "string exit_status": self._rows("0"),
            "float exit_status": self._rows(0.0),
        }
        d = self._job(stage="build")
        for name, content in cases.items():
            with self.subTest(name):
                self._evidence(d, 1, content)
                self.assertIsNone(self._view()["criteria_passing"])
                _board.build_state(self.hub)  # the board must not raise

    def test_account_is_none_for_odd_attempts(self) -> None:
        for attempts in ([], None, "x", ["x"], [{"role": "build"}], [{"account": 5}]):
            with self.subTest(attempts=attempts):
                self._job(stage="build", attempts=attempts)
                self.assertIsNone(self._view()["account"])
        self._job(stage="build")  # no attempts key at all
        self.assertIsNone(self._view()["account"])

    def test_stop_reason_none_when_missing_or_not_text(self) -> None:
        self._job(stage="build")
        self.assertIsNone(self._view()["stop_reason"])
        self._job(stage="build", stop_reason=7)
        self.assertIsNone(self._view()["stop_reason"])

    def test_waiting_since_null_for_missing_or_bad_timestamp(self) -> None:
        for extra in ({}, {"ended": None}, {"ended": "yesterday"}, {"ended": 5}):
            with self.subTest(extra=extra):
                self._job(stage="paused", stop_reason="error", **extra)
                self.assertIsNone(self._view()["waiting_since"])
                state = _board.build_state(self.hub)
                self.assertEqual(len(state["waiting"]), 1)
                self.assertIsNone(state["waiting"][0]["waiting_since"])

    def test_waiting_since_null_when_not_waiting(self) -> None:
        self._job(stage="build", ended=T0)
        self.assertIsNone(self._view()["waiting_since"])

    def test_ac2_waiting_list_spans_projects_oldest_first(self) -> None:
        other = self._second_project()
        self._job(
            "001-new",
            stage="paused",
            stop_reason="quota-paused",
            ended="2026-12-02T12:00:00Z",
        )
        self._job(
            "002-old",
            stage="ready",
            stop_reason="pr-draft",
            ended="2026-12-02T08:00:00Z",
        )
        self._job("003-none", stage="needs-info")  # waiting, no timestamp: last
        self._job("004-busy", stage="build")  # not waiting
        self._job("005-done", stage="merged", ended=T0)  # terminal, not waiting
        (other / "job.json").write_text(
            json.dumps(
                {
                    "id": "009-x",
                    "issue": 9,
                    "title": "T",
                    "stage": "needs-human",
                    "round": 1,
                    "round_limit": 3,
                    "pr": None,
                    "cost_usd": 0,
                    "agents": {},
                    "ended": "2026-12-02T09:00:00Z",
                }
            )
        )
        waiting = _board.build_state(self.hub)["waiting"]
        self.assertEqual(
            [(w["project"], w["id"]) for w in waiting],
            [
                ("demo", "002-old"),
                ("other", "009-x"),
                ("demo", "001-new"),
                ("demo", "003-none"),
            ],
        )
        first = waiting[0]
        self.assertEqual(first["stop_reason"], "pr-draft")
        for key in (
            "issue",
            "title",
            "stage",
            "account",
            "criteria_passing",
            "waiting_reason",
        ):
            self.assertIn(key, first)

    def test_waiting_list_skips_a_project_that_fails_to_load(self) -> None:
        self._job("001-w", stage="paused", stop_reason="auth", ended=T0)
        (self.hub / "projects" / "broken.json").write_text("{not json")
        state = _board.build_state(self.hub)
        self.assertIn("error", state["projects"]["broken"])
        self.assertEqual([w["id"] for w in state["waiting"]], ["001-w"])

    def test_running_job_is_not_waiting(self) -> None:
        d = self._job("001-r", stage="paused", stop_reason="interrupted", ended=T0)
        (d / "running.json").write_text(json.dumps({"pid": os.getpid(), "started": T0}))
        with mock.patch.object(_board, "is_alive", return_value=True):
            self.assertEqual(_board.build_state(self.hub)["waiting"], [])

    def test_build_state_leaves_the_hub_untouched(self) -> None:
        d = self._job("001-w", stage="paused", stop_reason="error", ended=T0)
        self._evidence(d, 1, self._rows(0))

        def snapshot() -> dict:
            return {
                str(p): (p.stat().st_mtime_ns, p.stat().st_size)
                for p in self.hub.rglob("*")
                if p.is_file()
            }

        before = snapshot()
        _board.build_state(self.hub)
        self.assertEqual(snapshot(), before)

    @unittest.skipUnless(shutil.which("node"), "node is needed to run the page script")
    def test_dashboard_renders_and_escapes_the_new_fields(self) -> None:
        """Run the page's own script under node with a stub DOM and read what it writes."""
        html = (REAL_HUB / "dashboard.html").read_text()
        script = html.split("<script>")[1].split("</script>")[0]
        evil = '<script>alert(1)</script>"x'
        job = {
            "id": "001-a",
            "issue": 1,
            "title": "T",
            "stage": "paused",
            "round": 1,
            "round_limit": 3,
            "cost_usd": 0,
            "stop_reason": evil,
            "account": evil,
            "criteria_passing": "2/3",
            "waiting_since": T0,
        }
        bare = dict(
            job, id="002-b", stop_reason=None, account=None, criteria_passing=None
        )
        bare["waiting_since"] = None
        state = {
            "projects": {
                evil: {
                    "jobs": [job, bare],
                    "roles": [],
                    "concurrency": 1,
                    "running_count": 0,
                }
            },
            "waiting": [
                {**job, "project": evil, "waiting_reason": None},
                {**bare, "project": evil, "waiting_reason": None},
            ],
        }
        harness = (
            "const els = {};\n"
            "const el = id => els[id] || (els[id] = { value: 'all', innerHTML: '', textContent: '', options: [],"
            " addEventListener() {} });\n"
            "global.document = { getElementById: el, querySelectorAll: () => [] };\n"
            "global.localStorage = { getItem: () => null, setItem() {} };\n"
            "global.setInterval = () => 0;\n"
            "global.fetch = async () => ({ json: async () => STATE_IN });\n"
            "const STATE_IN = "
            + json.dumps(state)
            + ";\n"
            + script
            + "\nloadState().then(() => console.log(els.board.innerHTML));\n"
        )
        out = subprocess.run(
            ["node", "-e", harness], capture_output=True, text=True, check=True
        ).stdout
        self.assertNotIn("<script>alert", out)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;&quot;x", out)
        self.assertIn("criteria: 2/3", out)
        self.assertIn("stop: - · account: - · criteria: -", out)
        self.assertIn('Waiting on me<span class="count">2</span>', out)
        # The same job appears in the waiting column and in its stage column.
        self.assertEqual(out.count('data-job="001-a"'), 2)
        self.assertIn("waiting -", out)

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
            "/state/demo/jobs/001/criteria.json",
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


class TestDashboardGrid(unittest.TestCase):
    def test_the_board_grid_has_no_hard_coded_column_count(self) -> None:
        # The page renders one <section class="col"> per stage column. A number in
        # the CSS drifts when a stage is added or removed; auto flow follows the
        # sections the script emits.
        page = (REAL_HUB / "dashboard.html").read_text()
        rule = re.search(r"\.board\s*\{([^}]*)\}", page)
        self.assertIsNotNone(rule)
        body = rule.group(1)
        self.assertIsNone(re.search(r"repeat\(\s*\d", body), body)
        self.assertIn("grid-auto-flow: column", body)
        self.assertIn("grid-auto-columns", body)
        self.assertNotIn("grid-template-columns", body)


if __name__ == "__main__":
    unittest.main()
