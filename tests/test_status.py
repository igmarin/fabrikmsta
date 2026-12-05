"""`fabrikmsta status` with no project: one waiting-on-me table across projects (#19)."""

from __future__ import annotations

import json
import os
import re
import shutil
import unittest
from datetime import datetime, timedelta, timezone

from tests.helpers import REAL_HUB, HubFixture

HEADER = [
    "project",
    "issue",
    "stage",
    "stop reason",
    "waiting",
    "criteria",
    "round",
    "account",
    "command",
]


def ago(minutes: int) -> str:
    t = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


class TestWaitingStatus(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = HubFixture()
        self.fx.register_project("demo")
        self.fx.register_project("other")
        shutil.copy(REAL_HUB / "bin" / "fabrikmsta", self.fx.hub / "bin" / "fabrikmsta")
        os.chmod(self.fx.hub / "bin" / "fabrikmsta", 0o755)

    def tearDown(self) -> None:
        self.fx.cleanup()

    def _job(self, project: str, job_id: str, **fields) -> dict:
        job = {
            "id": job_id,
            "project": project,
            "issue": int(job_id.split("-")[0]),
            "pr": None,
            "stage": "paused",
            "stop_reason": "approval: build",
            "paused_from": "review",
            "round": 1,
            "attempts": [],
            "agents": None,
            "intake": None,
            "gate": None,
            "reviews": {},
            "cost_usd": 0.0,
            "started": ago(600),
            "ended": ago(60),
        }
        job.update(fields)
        d = self.fx.hub / "state" / project / "jobs" / job_id
        d.mkdir(parents=True, exist_ok=True)
        (d / "job.json").write_text(json.dumps(job))
        return job

    def _status(self) -> tuple[list[list[str]], str]:
        res = self.fx.run_bin("fabrikmsta", "status")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        lines = res.stdout.splitlines()
        self.assertEqual(re.split(r"\s{2,}", lines[0]), HEADER, res.stdout)
        rows = [re.split(r"\s{2,}", ln) for ln in lines[1:] if ln[:1] != " "]
        return [r for r in rows if r[0] in ("demo", "other")], res.stdout

    def _row(self, rows: list[list[str]], issue: int) -> list[str]:
        (row,) = [r for r in rows if r[1] == f"#{issue}"]
        return row

    def test_one_table_across_projects_oldest_wait_first(self) -> None:
        # AC-1: different `ended` times, interleaved across the two projects.
        self._job("demo", "001-a", ended=ago(30))
        self._job("other", "002-b", ended=ago(300))
        self._job("demo", "003-c", ended=ago(5))
        self._job("other", "004-d", ended=ago(90))
        self._job("demo", "005-running", stage="build", stop_reason=None, ended=None)
        self._job("demo", "006-done", stage="merged", stop_reason=None)
        rows, _ = self._status()
        self.assertEqual(
            [(r[0], r[1]) for r in rows],
            [("other", "#2"), ("other", "#4"), ("demo", "#1"), ("demo", "#3")],
        )

    def test_row_has_all_nine_columns_from_the_job_record(self) -> None:
        # AC-2: every column comes from job.json or the round folder.
        job = self._job(
            "demo",
            "012-plan",
            stop_reason="approval: plan",
            round=2,
            ended=ago(125),
            attempts=[
                {"role": "build", "account": "claude-a"},
                {"role": "review-code", "account": "codex-b"},
            ],
        )
        rd = self.fx.hub / "state/demo/jobs" / job["id"] / "round-2"
        rd.mkdir()
        (rd / "evidence.json").write_text(
            json.dumps(
                [
                    {"criterion": "AC-1", "exit_status": 0},
                    {"criterion": "AC-2", "exit_status": 1},
                    {"criterion": "AC-3", "exit_status": 0},
                ]
            )
        )
        rows, _ = self._status()
        row = self._row(rows, 12)
        self.assertEqual(len(row), 9, row)
        self.assertEqual(row[:4], ["demo", "#12", "paused", "approval: plan"])
        self.assertRegex(row[4], r"^2h0[45]m$")
        self.assertEqual(
            row[5:], ["2/3", "2", "codex-b", "fabrikmsta approve demo/012-plan"]
        )

    def test_criteria_dash_without_evidence_and_account_dash_without_attempts(
        self,
    ) -> None:
        self._job("demo", "013-none", round=1)
        self._job("demo", "014-bad", round=1)
        bad = self.fx.hub / "state/demo/jobs/014-bad/round-1"
        bad.mkdir()
        (bad / "evidence.json").write_text("{not json")
        rows, _ = self._status()
        self.assertEqual(self._row(rows, 13)[5:8], ["-", "1", "-"])
        self.assertEqual(self._row(rows, 14)[5], "?")

    def test_waiting_time_in_days(self) -> None:
        self._job("demo", "015-old", ended=ago(3 * 1440 + 4 * 60 + 1))
        rows, _ = self._status()
        self.assertEqual(self._row(rows, 15)[4], "3d04h")

    def test_command_that_moves_each_reason_on(self) -> None:
        cases = {
            21: ({"stop_reason": "approval: review"}, "fabrikmsta approve demo/021-x"),
            22: ({"stop_reason": "quota-paused"}, "fabrikmsta resume demo/022-x"),
            23: ({"stop_reason": "interrupted"}, "fabrikmsta resume demo/023-x"),
            24: ({"stop_reason": "auth"}, "fabrikmsta resume demo/024-x"),
            25: ({"stop_reason": "error"}, "fabrikmsta resume demo/025-x"),
            26: (
                {"stage": "ready", "stop_reason": "pr-ready", "pr": 7},
                'merge PR #7, or fabrikmsta feedback --project demo 026-x "<what to change>"',
            ),
            27: (
                {"stage": "ready", "stop_reason": "pr-draft", "pr": 8},
                'merge PR #8, or fabrikmsta feedback --project demo 027-x "<what to change>"',
            ),
            28: (
                {"stage": "needs-human", "stop_reason": None},
                'fabrikmsta feedback --project demo 028-x "<what to change>", '
                'or fabrikmsta reject --project demo 028-x "<why>"',
            ),
            29: (
                {"stage": "needs-info", "stop_reason": None},
                "answer on issue #29, then fabrikmsta run --project demo",
            ),
            30: (
                {"stage": "ready", "stop_reason": "pr-ready", "pr": None},
                'fabrikmsta feedback --project demo 030-x "<what to change>"',
            ),
        }
        for n, (fields, _) in cases.items():
            self._job("demo", f"{n:03d}-x", **fields)
        rows, _ = self._status()
        for n, (fields, command) in cases.items():
            with self.subTest(issue=n):
                row = self._row(rows, n)
                self.assertEqual(row[8], command)
                self.assertEqual(row[2], fields.get("stage", "paused"))
                # needs-human and needs-info have no stop_reason: the stage stands in.
                self.assertEqual(row[3], fields["stop_reason"] or fields["stage"])

    def test_project_that_fails_to_load_is_an_error_row(self) -> None:
        self._job("demo", "031-ok")
        self._job("other", "032-kept")
        (self.fx.hub / "projects" / "other.json").write_text("{broken")
        bad = self.fx.hub / "state/demo/jobs/033-corrupt"
        bad.mkdir(parents=True)
        (bad / "job.json").write_text("[")
        rows, out = self._status()
        self.assertEqual(sorted(r[1] for r in rows), ["#31", "#32"])
        self.assertRegex(out, r"(?m)^other: ERROR: invalid JSON in .*other\.json")
        self.assertRegex(
            out, r"(?m)^demo: ERROR: invalid JSON in .*033-corrupt/job\.json"
        )

    def _assert_bad_record_is_one_error_line(self, **fields) -> None:
        self._job("demo", "061-ok")
        self._job("other", "062-bad", **fields)
        res = self.fx.run_bin("fabrikmsta", "status")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertNotIn("Traceback", res.stderr + res.stdout)
        rows, out = self._status()
        self.assertEqual([r[1] for r in rows], ["#61"])
        self.assertRegex(
            out, r"(?m)^other: ERROR: 062-bad: unreadable record \(\w+Error\)$"
        )

    def test_attempts_entry_not_an_object_is_an_error_line(self) -> None:
        self._assert_bad_record_is_one_error_line(attempts=[5])

    def test_attempts_entry_null_is_an_error_line(self) -> None:
        self._assert_bad_record_is_one_error_line(attempts=[None])

    def test_stop_reason_number_is_an_error_line(self) -> None:
        self._assert_bad_record_is_one_error_line(stop_reason=5)

    def test_stop_reason_list_is_an_error_line(self) -> None:
        self._assert_bad_record_is_one_error_line(stop_reason=["x"])

    def test_account_not_text_is_an_error_line(self) -> None:
        self._assert_bad_record_is_one_error_line(attempts=[{"account": 7}])

    def test_nothing_waiting(self) -> None:
        self._job("demo", "041-running", stage="build", stop_reason=None, ended=None)
        res = self.fx.run_bin("fabrikmsta", "status")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("Nothing is waiting on you.", res.stdout)
        self.assertNotIn("041-running", res.stdout)

    def test_project_flag_keeps_the_per_project_summary(self) -> None:
        self._job("demo", "051-x")
        res = self.fx.run_bin("fabrikmsta", "status", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("=== demo ===", res.stdout)
        self.assertRegex(
            res.stdout, r"(?m)^job\s+issue\s+stage\s+round\s+pr\s+cost\s+time$"
        )


if __name__ == "__main__":
    unittest.main()
