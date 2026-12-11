"""Tests for bin/_board.py: the /api/state payload and the serve path allowlist."""

from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

from tests.helpers import REAL_HUB, HubFixture, pinned_config, pinned_template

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


def _write_review(path: Path, findings, prose: str = "## Summary\n- ok\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"{prose}\n```json\n{json.dumps(findings)}\n```\n")


class TestBoard(unittest.TestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.hub = Path(self._td.name)
        (self.hub / "config.json").write_text(json.dumps(pinned_config()))
        (self.hub / "projects").mkdir()
        self.pcfg = pinned_template()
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
        # job.json holds the findings' text as `job sync` stores it.
        note = {"class": "note", "ac": None, "steps": None, "text": "<script>x"}
        stored = {"status": "done", "blocking": 0, "notes": 1, "findings": [note]}
        d = self._job(
            stage="review",
            agents={"reviewers": reviewers},
            reviews={"code": stored},
        )
        (d / "round-1").mkdir()
        (d / "criteria.json").write_text(json.dumps([{"id": "AC-1", "text": "x"}]))
        _write_review(
            d / "round-1" / "review-code.md",
            [
                {"class": "criterion", "ac": "AC-1", "steps": None, "text": "no"},
                {"class": "note", "ac": None, "steps": None, "text": "<script>x"},
            ],
        )
        view = self._view()
        self.assertEqual(
            view["review_status"],
            {"code": "1 blocking, 1 notes", "security": "pending"},
        )
        # Counts only: no finding text reaches /api/state.
        self.assertNotIn("<script>", json.dumps(view))
        self.assertNotIn("reviews", view)
        # A review file from before #30 has no findings block: the review did not run.
        (d / "round-1" / "review-security.md").write_text("VERDICT: PASS\n")
        self.assertEqual(self._view()["review_status"]["security"], "unreadable")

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

    def test_waiting_rows_carry_the_command_that_moves_them_on(self) -> None:
        # Same table as `fabrikmsta status`: the board tells the owner what to run.
        self._job("001-p", stage="paused", stop_reason="error", ended=T0)
        self._job("002-a", stage="paused", stop_reason="approval: build", ended=T0)
        self._job("003-i", stage="needs-info", issue=7, ended=T0)
        self._job("004-r", stage="ready", pr=12, ended=T0)
        self._job("005-h", stage="needs-human", ended=T0)
        waiting = _board.build_state(self.hub)["waiting"]
        steps = {w["id"]: w["next_step"] for w in waiting}
        fb = 'fabrikmsta feedback --project demo {} "<what to change>"'
        self.assertEqual(
            steps,
            {
                "001-p": "fabrikmsta resume demo/001-p",
                "002-a": "fabrikmsta approve demo/002-a",
                "003-i": "answer on issue #7, then fabrikmsta run --project demo",
                "004-r": "merge PR #12, or " + fb.format("004-r"),
                "005-h": fb.format("005-h")
                + ', or fabrikmsta reject --project demo 005-h "<why>"',
            },
        )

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
        # Waiting jobs only render in "Waiting on me"; a stage-column card shows the meta line.
        building = dict(bare, id="003-c", stage="build", stop_reason=evil)
        # The server leaves a job with a live worker out of "waiting"; the page must
        # still draw it in the waiting column, or it vanishes from the board.
        answering = dict(bare, id="004-d", stage="needs-human", running=True)
        # Only 001-a has a PR, so "PR #7" can come only from its waiting card.
        job["pr"] = 7
        state = {
            "projects": {
                evil: {
                    "jobs": [job, bare, building, answering],
                    "roles": [],
                    "concurrency": 1,
                    "running_count": 0,
                }
            },
            "waiting": [
                {**job, "project": evil, "waiting_reason": None, "next_step": evil},
                {**bare, "project": evil, "waiting_reason": None},
            ],
        }
        harness = (
            "const els = {};\n"
            "const el = id => els[id] || (els[id] = { value: 'all', innerHTML: '', textContent: '', options: [],"
            " addEventListener() {} });\n"
            "global.document = { getElementById: el, querySelectorAll: () => [],"
            " addEventListener() {} };\n"
            "global.localStorage = { getItem: () => null, setItem() {} };\n"
            "global.setInterval = () => 0;\n"
            "global.fetch = async () => ({ ok: true, json: async () => STATE_IN });\n"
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
        # Empty fields are left out, never printed as "label: -".
        for empty in ("stop: -", "account: -", "criteria: -"):
            self.assertNotIn(empty, out)
        self.assertIn("stop: &lt;script&gt;", out)
        self.assertIn('Waiting on me<span class="count">3</span>', out)
        # The running one is drawn once, inside the waiting column, as a running card.
        waiting_col = out.split('<section class="col">')[1].split("</section>")[0]
        self.assertEqual(out.count('data-job="004-d"'), 1)
        running_card = waiting_col.split('data-job="004-d"')[1]
        self.assertIn('<div class="tag">needs-human</div>', running_card)
        self.assertIn('class="line state running"', running_card)
        # A waiting job is drawn once, in the waiting column, with its round line.
        self.assertEqual(out.count('data-job="001-a"'), 1)
        self.assertEqual(out.count("round 1/3 · PR #7 · $0.00"), 1)
        self.assertNotIn("waiting -", out)
        self.assertEqual(out.count("waiting "), 1)  # only 001-a has waiting_since
        # The command line shows once, escaped; a row without one shows none.
        self.assertEqual(out.count('class="line next"'), 1)
        self.assertIn("<code>&lt;script&gt;alert(1)", out)

    @unittest.skipUnless(shutil.which("node"), "node is needed to run the page script")
    def test_hidden_tab_skips_polls_and_refreshes_on_return(self) -> None:
        """A hidden tab must not poll /api/state; becoming visible polls at once."""
        html = (REAL_HUB / "dashboard.html").read_text()
        script = html.split("<script>")[1].split("</script>")[0]
        harness = (
            "const els = {};\n"
            "const el = id => els[id] || (els[id] = { value: 'all', innerHTML: '', textContent: '', options: [],"
            " addEventListener() {} });\n"
            "const intervals = []; const onVisible = [];\n"
            "global.document = { hidden: false, getElementById: el, querySelectorAll: () => [],"
            " addEventListener: (ev, fn) => ev === 'visibilitychange' && onVisible.push(fn) };\n"
            "global.localStorage = { getItem: () => null, setItem() {} };\n"
            "global.setInterval = (fn, ms) => intervals.push([fn, ms]);\n"
            "let polls = 0;\n"
            "global.fetch = async () => { polls++; return { ok: true, json: async () => ({ projects: {}, waiting: [] }) }; };\n"
            + script
            + "\n(async () => {\n"
            "  await new Promise(r => setTimeout(r, 0));\n"
            "  const poll = intervals.find(([, ms]) => ms === 3000)[0];\n"
            "  const start = polls;\n"
            "  document.hidden = true; poll(); poll();\n"
            "  const hidden = polls - start;\n"
            "  document.hidden = false; onVisible.forEach(fn => fn());\n"
            "  console.log(JSON.stringify({ hidden, onReturn: polls - start - hidden }));\n"
            "})();\n"
        )
        out = subprocess.run(
            ["node", "-e", harness], capture_output=True, text=True, check=True
        ).stdout
        self.assertEqual(json.loads(out), {"hidden": 0, "onReturn": 1})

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


class TestServePortInUse(unittest.TestCase):
    def test_busy_port_is_a_clear_error_not_a_traceback(self) -> None:
        fx = HubFixture()
        self.addCleanup(fx.cleanup)
        shutil.copy(REAL_HUB / "bin" / "fabrikmsta", fx.hub / "bin" / "fabrikmsta")
        with socket.socket() as held:
            held.bind(("127.0.0.1", 0))
            held.listen()
            port = held.getsockname()[1]
            fabrikmsta = str(fx.hub / "bin" / "fabrikmsta")
            res = subprocess.run(
                ["python3", fabrikmsta, "serve", "--port", str(port)],
                env=fx.env,
                capture_output=True,
                text=True,
                timeout=20,
            )
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertNotIn("Traceback", res.stderr)
        self.assertIn(f"port {port} is already in use", res.stderr)
        self.assertIn(f"http://127.0.0.1:{port}/", res.stderr)
        self.assertIn("--port", res.stderr)


IDS = {"AC-1", "AC-2"}
FENCE = "```"


class TestParseReview(unittest.TestCase):
    """The finding list comes from a model: every malformed shape is handled."""

    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.path = Path(self._td.name) / "review-code.md"

    def _parse(self, text: str, ids=IDS) -> dict:
        self.path.write_text(text)
        return _board.parse_review(self.path, ids)

    def _block(self, findings) -> str:
        return f"## Summary\n- x\n\n{FENCE}json\n{json.dumps(findings)}\n{FENCE}\n"

    def test_missing_file_is_pending(self) -> None:
        self.assertEqual(_board.parse_review(self.path, IDS), {"status": "pending"})

    def test_counts_blocking_and_notes(self) -> None:
        rec = self._parse(
            self._block(
                [
                    {"class": "criterion", "ac": "AC-2", "steps": None, "text": "a"},
                    {"class": "security", "ac": None, "steps": "curl x", "text": "b"},
                    {"class": "regression", "ac": None, "steps": "run y", "text": "c"},
                    {"class": "note", "ac": None, "steps": None, "text": "d"},
                ]
            )
        )
        self.assertEqual((rec["status"], rec["blocking"], rec["notes"]), ("done", 3, 1))
        self.assertEqual(
            [f["class"] for f in rec["findings"]],
            ["criterion", "security", "regression", "note"],
        )

    def test_empty_list_is_a_review_with_no_findings(self) -> None:
        rec = self._parse(self._block([]))
        self.assertEqual((rec["status"], rec["blocking"], rec["notes"]), ("done", 0, 0))

    def test_downgrades_keep_the_class_and_the_reason(self) -> None:
        cases = [
            ({"class": "criterion", "ac": "AC-9", "text": "t"}, "criterion"),
            ({"class": "criterion", "ac": None, "text": "t"}, "criterion"),
            ({"class": "criterion", "text": "t"}, "criterion"),
            ({"class": "criterion", "ac": 2, "text": "t"}, "criterion"),
            ({"class": "criterion", "ac": ["AC-1"], "text": "t"}, "criterion"),
            ({"class": "criterion", "ac": {"id": "AC-1"}, "text": "t"}, "criterion"),
            # Exact match after strip: case, spacing and trailing text do not match.
            ({"class": "criterion", "ac": "ac-1", "text": "t"}, "criterion"),
            ({"class": "criterion", "ac": "AC-1: x", "text": "t"}, "criterion"),
            ({"class": "criterion", "ac": "AC 1", "text": "t"}, "criterion"),
            ({"class": "regression", "steps": None, "text": "t"}, "regression"),
            ({"class": "regression", "text": "t"}, "regression"),
            ({"class": "regression", "steps": "  \n", "text": "t"}, "regression"),
            ({"class": "security", "steps": 3, "text": "t"}, "security"),
            ({"class": "security", "steps": ["a"], "text": "t"}, "security"),
        ]
        for finding, cls in cases:
            with self.subTest(finding=finding):
                rec = self._parse(self._block([finding]))
                self.assertEqual(
                    (rec["status"], rec["blocking"], rec["notes"]), ("done", 0, 1)
                )
                stored = rec["findings"][0]
                self.assertEqual(stored["class"], "note")
                self.assertEqual(stored["downgraded_from"], cls)
                self.assertTrue(stored["downgrade_reason"])

    def test_ac_with_spaces_around_it_matches(self) -> None:
        finding = {"class": "criterion", "ac": " AC-1 ", "text": "t"}
        rec = self._parse(self._block([finding]))
        self.assertEqual(rec["blocking"], 1)
        self.assertEqual(rec["findings"][0]["ac"], "AC-1")

    def test_stored_finding_keeps_only_known_keys(self) -> None:
        finding = {"class": "note", "text": "{{CRITERIA}}", "blocking": True, "x": 1}
        rec = self._parse(self._block([finding]))
        self.assertEqual(
            rec["findings"],
            [{"class": "note", "ac": None, "steps": None, "text": "{{CRITERIA}}"}],
        )

    def test_shapes_that_mean_the_review_did_not_run(self) -> None:
        ok = {"class": "note", "text": "t"}
        cases = {
            "no block (old format)": "VERDICT: PASS\n\n## Summary\n- fine\n",
            "empty file": "",
            "two blocks": self._block([]) + self._block([]),
            "invalid json": f"{FENCE}json\n[{{]\n{FENCE}\n",
            "not a list": f'{FENCE}json\n{{"class": "note"}}\n{FENCE}\n',
            "a string": f'{FENCE}json\n"[]"\n{FENCE}\n',
            "null": f"{FENCE}json\nnull\n{FENCE}\n",
            "entry not an object": self._block([ok, "note"]),
            "entry is a list": self._block([[ok]]),
            "unknown class": self._block([{"class": "nit", "text": "t"}]),
            "class wrong case": self._block(
                [{"class": "Criterion", "ac": "AC-1", "text": "t"}]
            ),
            "class missing": self._block([{"ac": "AC-1", "text": "t"}]),
            "class is a list": self._block([{"class": ["criterion"], "text": "t"}]),
            "text missing": self._block([{"class": "note"}]),
            "text a number": self._block([{"class": "note", "text": 5}]),
            "text empty": self._block([{"class": "note", "text": "  "}]),
            "block inside prose": f"Here: {FENCE}json [] {FENCE} done.\n",
            "unclosed block": f"{FENCE}json\n[]\n",
            "block nested in another fence": (
                f"````markdown\n{FENCE}json\n[]\n{FENCE}\n````\n"
            ),
            "other language only": f"{FENCE}python\n[]\n{FENCE}\n",
            "deep nesting": f"{FENCE}json\n{'[' * 100000}{']' * 100000}\n{FENCE}\n",
            "huge block": self._block([{"class": "note", "text": "x" * 300_000}]),
            "not utf-8": None,
        }
        for name, text in cases.items():
            with self.subTest(name):
                if text is None:
                    self.path.write_bytes(b"\xff\xfe```json\n[]\n```\n")
                    rec = _board.parse_review(self.path, IDS)
                else:
                    rec = self._parse(text)
                self.assertEqual(rec["status"], "unreadable", rec)
                self.assertTrue(rec["reason"])
                self.assertNotIn("blocking", rec)  # never a pass with zero blocking

    def test_prose_and_other_blocks_outside_are_ignored(self) -> None:
        text = (
            f"## Summary\n{FENCE}python\nprint(1)\n{FENCE}\n\n"
            '~~~json\n[{"class": "note", "text": "t"}]\n~~~\n'
        )
        rec = self._parse(text)
        self.assertEqual((rec["status"], rec["notes"]), ("done", 1))

    def test_unreadable_criteria_means_the_review_cannot_be_judged(self) -> None:
        rec = self._parse(self._block([]), ids=None)
        self.assertEqual(rec["status"], "unreadable")

    def test_review_summary_accepts_old_strings_and_records(self) -> None:
        self.assertEqual(_board.review_summary("PASS"), "-")
        self.assertEqual(_board.review_summary(None), "-")
        self.assertEqual(_board.review_summary({"status": "pending"}), "pending")
        self.assertEqual(_board.review_summary({"status": "unreadable"}), "unreadable")
        self.assertEqual(
            _board.review_summary({"status": "done", "blocking": 2, "notes": 0}),
            "2 blocking, 0 notes",
        )
        self.assertEqual(
            _board.review_summary({"status": "done", "blocking": "x"}), "-"
        )
        # A hand-edited job.json: an unhashable status must not crash the board.
        for status in (["x"], {"a": 1}, 3, None):
            self.assertEqual(_board.review_summary({"status": status}), "-", status)

    def test_criteria_ids_tolerates_a_missing_or_bad_file(self) -> None:
        d = Path(self._td.name)
        self.assertIsNone(_board.criteria_ids(d))
        for bad in ("{", "{}", "[1]", '[{"id": ["x"]}]', '[{"id": 3}]', "\xff"):
            (d / "criteria.json").write_text(bad)
            self.assertIsNone(_board.criteria_ids(d), bad)
        (d / "criteria.json").write_text('[{"id": "AC-1", "text": "x"}]')
        self.assertEqual(_board.criteria_ids(d), {"AC-1"})


if __name__ == "__main__":
    unittest.main()
