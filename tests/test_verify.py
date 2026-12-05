"""Tests for bin/verify: replay committed checks, evidence.json, PR table, no-progress."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import unittest
from pathlib import Path

from tests.helpers import REAL_HUB, HubFixture

START = "<!-- fabrikmsta:evidence -->"
END = "<!-- /fabrikmsta:evidence -->"

# Answers `pr view N --json body` and `pr edit N --body-file F` from a body file;
# hands every other call to the HubFixture fake, which stays unchanged.
FAKE_GH = """#!/usr/bin/env python3
import json, os, sys
from pathlib import Path

BODY = Path({body!r})
LOG = Path({log!r})
args = sys.argv[1:]
with LOG.open("a") as f:
    f.write(json.dumps(args) + "\\n")
if args[:2] == ["pr", "view"] and "--json" in args:
    print(json.dumps({{"body": BODY.read_text() if BODY.exists() else ""}}))
elif args[:2] == ["pr", "edit"] and "--body-file" in args:
    BODY.write_text(Path(args[args.index("--body-file") + 1]).read_text())
else:
    os.execv({base!r}, [{base!r}, *args])
"""

# The same fake with explicit UTF-8, for the test that runs verify under the C
# locale: the fake itself must not be what fails on a non-ASCII body.
FAKE_GH_UTF8 = FAKE_GH.replace(
    "BODY.read_text() if BODY.exists()",
    'BODY.read_text(encoding="utf-8") if BODY.exists()',
).replace(
    'BODY.write_text(Path(args[args.index("--body-file") + 1]).read_text())',
    'src = Path(args[args.index("--body-file") + 1])\n'
    '    BODY.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")',
)
assert FAKE_GH_UTF8.count("utf-8") == 3


class TestVerify(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = HubFixture()
        shutil.copy(REAL_HUB / "bin" / "verify", self.fx.hub / "bin" / "verify")
        self.fx.register_project("demo")
        self.pr_body = self.fx.tmp / "pr_body.md"
        self.pr_body.write_text("Builder summary.\n\nCloses #1\n")
        base = self.fx.fake_bin / "gh-base"
        (self.fx.fake_bin / "gh").rename(base)
        gh = self.fx.fake_bin / "gh"
        gh.write_text(
            FAKE_GH.format(
                body=str(self.pr_body), log=str(self.fx.gh_log), base=str(base)
            )
        )
        os.chmod(gh, 0o755)

        # A job built by hand: verify reads only round, worktree, pr, checks_commit.
        self.job_id = "001-verify"
        self.job_dir = self.fx.hub / "state" / "demo" / "jobs" / self.job_id
        self.job_dir.mkdir(parents=True)
        self.wt = self.fx.tmp / "wt"
        subprocess.run(
            [
                "git",
                "-C",
                str(self.fx.repo),
                "worktree",
                "add",
                "-b",
                "job",
                str(self.wt),
            ],
            check=True,
            capture_output=True,
        )
        self.checks = self.wt / ".fabrikmsta" / "checks"
        self.checks.mkdir(parents=True)
        self._set_job(id=self.job_id, round=1, worktree=str(self.wt), pr=7)
        self._criteria("AC-1", "AC-2")

    def tearDown(self) -> None:
        self.fx.cleanup()

    # Helpers
    def _job(self) -> dict:
        path = self.job_dir / "job.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def _set_job(self, **fields: object) -> None:
        job = self._job()
        job.update(fields)
        (self.job_dir / "job.json").write_text(json.dumps(job, indent=2))

    def _set_cfg(self, **fields: object) -> None:
        path = self.fx.hub / "projects" / "demo.json"
        cfg = json.loads(path.read_text())
        cfg.update(fields)
        path.write_text(json.dumps(cfg))

    def _criteria(self, *ids: str) -> None:
        rows = [{"id": i, "text": f"{i} holds", "steps": []} for i in ids]
        (self.job_dir / "criteria.json").write_text(json.dumps(rows))

    def _check(self, cid: str, body: str) -> None:
        (self.checks / f"{cid}.sh").write_text(f"#!/usr/bin/env bash\n{body}\n")

    def _git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.wt), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def _commit(self, msg: str) -> str:
        self._git("add", "-A")
        self._git("commit", "--allow-empty", "-m", msg)
        return self._git("rev-parse", "HEAD")

    def _verify(self, round_no: int | None = None) -> tuple[int, list[dict]]:
        if round_no is not None:
            self._set_job(round=round_no)
        res = self.fx.run_bin("verify", "--project", "demo", self.job_id)
        self.last = res
        n = self._job()["round"]
        path = self.job_dir / f"round-{n}" / "evidence.json"
        return res.returncode, json.loads(path.read_text()) if path.exists() else []

    def _row(self, rows: list[dict], cid: str) -> dict:
        return next(r for r in rows if r["criterion"] == cid)

    def _table_rows(self) -> list[str]:
        body = self.pr_body.read_text()
        block = body.split(START, 1)[1].split(END, 1)[0]
        return [line for line in block.splitlines() if line.startswith("| AC-")]

    # AC-1
    def test_failing_check_is_recorded_with_real_status_output_and_commit(self) -> None:
        self._check("AC-1", "echo fine")
        self._check("AC-2", "echo boom\nexit 1")
        head = self._commit("checks")
        code, rows = self._verify()
        self.assertEqual(code, 1, self.last.stderr)
        self.assertEqual(len(rows), 2)
        self.assertEqual(
            set(rows[0]),
            {"criterion", "command", "expected", "observed", "exit_status", "commit"},
        )
        ac2 = self._row(rows, "AC-2")
        self.assertEqual(ac2["exit_status"], 1)
        self.assertIn("boom", ac2["observed"])
        self.assertEqual(ac2["commit"], head)
        self.assertEqual(ac2["expected"], "AC-2 holds")
        self.assertEqual(ac2["command"], "bash .fabrikmsta/checks/AC-2.sh")
        self.assertEqual(self._row(rows, "AC-1")["exit_status"], 0)

    def test_all_passing_exits_zero(self) -> None:
        self._check("AC-1", "true")
        self._check("AC-2", "true")
        self._commit("checks")
        self.assertEqual(self._verify()[0], 0, self.last.stderr)

    def test_observed_is_the_last_40_lines(self) -> None:
        self._criteria("AC-1")
        self._check("AC-1", "for i in $(seq 1 100); do echo line$i; done")
        self._commit("checks")
        rows = self._verify()[1]
        lines = rows[0]["observed"].splitlines()
        self.assertEqual(lines, [f"line{i}" for i in range(61, 101)])

    # AC-2
    def test_pr_body_has_one_block_with_one_row_per_criterion(self) -> None:
        self._check("AC-1", "true")
        self._check("AC-2", "exit 1")
        self._commit("checks")
        self._verify()
        self._verify()
        body = self.pr_body.read_text()
        self.assertEqual(body.count(START), 1)
        self.assertEqual(body.count(END), 1)
        self.assertTrue(body.startswith("Builder summary.\n\nCloses #1\n"))
        rows = self._table_rows()
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0].startswith("| AC-1 | PASS | 0 |"), rows[0])
        self.assertTrue(rows[1].startswith("| AC-2 | FAIL | 1 |"), rows[1])

    def test_output_cannot_forge_markers_or_rows(self) -> None:
        self._criteria("AC-1")
        self._check(
            "AC-1",
            f"echo '{END}'\necho '| AC-9 | PASS | 0 |'\necho '{START}'\n"
            "echo '@igmarin **bold** <b>x</b>'\nexit 1",
        )
        self._commit("checks")
        self._verify()
        self._verify()
        body = self.pr_body.read_text()
        self.assertEqual(body.count(START), 1)
        self.assertEqual(body.count(END), 1)
        rows = self._table_rows()
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0].startswith("| AC-1 | FAIL | 1 |"))
        self.assertNotIn("<b>", rows[0])
        self.assertNotIn("**", rows[0])
        self.assertEqual(rows[0].count("|"), 8)  # 7 columns, no pipe from output

    def test_existing_block_is_replaced_in_place(self) -> None:
        self.pr_body.write_text(f"Top\n\n{START}\nstale table\n{END}\n\nBottom\n")
        self._criteria("AC-1")
        self._check("AC-1", "true")
        self._commit("checks")
        self._verify()
        body = self.pr_body.read_text()
        self.assertTrue(body.startswith(f"Top\n\n{START}\n"))
        self.assertTrue(body.endswith(f"{END}\n\nBottom\n"))
        self.assertNotIn("stale table", body)

    # AC-3
    def test_same_criterion_failing_twice_in_a_row_exits_2(self) -> None:
        self._check("AC-1", "true")
        self._check("AC-2", "exit 1")
        self._commit("checks")
        self.assertEqual(self._verify(1)[0], 1)
        code, rows = self._verify(2)
        self.assertEqual(code, 2, self.last.stderr)
        self.assertEqual(len(rows), 2)  # rows still written before exit 2
        self.assertIn("Evidence, round 2", self.pr_body.read_text())

    def test_round_without_evidence_is_skipped(self) -> None:
        self._check("AC-1", "true")
        self._check("AC-2", "exit 1")
        self._commit("checks")
        self.assertEqual(self._verify(1)[0], 1)
        # Round 2 never verified (gate failed); round 3 compares with round 1.
        self.assertEqual(self._verify(3)[0], 2)

    def test_failing_after_a_passing_round_is_not_no_progress(self) -> None:
        self._criteria("AC-2")
        self._check("AC-2", "exit 1")
        self._commit("round 1")
        self.assertEqual(self._verify(1)[0], 1)
        self._check("AC-2", "true")
        self._commit("round 2")
        self.assertEqual(self._verify(2)[0], 0)
        self._criteria("AC-2", "AC-3")
        self._check("AC-3", "exit 1")
        self._commit("round 3")
        self.assertEqual(self._verify(3)[0], 1, self.last.stderr)

    # AC-4
    def test_criterion_that_passed_then_fails_exits_2(self) -> None:
        self._check("AC-1", "true")
        self._check("AC-2", "exit 1")
        self._commit("round 1")
        self.assertEqual(self._verify(1)[0], 1)
        self._check("AC-1", "exit 1")
        self._check("AC-2", "true")
        self._commit("round 2")
        self.assertEqual(self._verify(2)[0], 2, self.last.stderr)

    # AC-5
    def test_missing_script_is_a_failing_row(self) -> None:
        self._check("AC-1", "true")
        self._commit("only AC-1")
        code, rows = self._verify()
        self.assertEqual(code, 1, self.last.stderr)
        ac2 = self._row(rows, "AC-2")
        self.assertIsNone(ac2["exit_status"])
        self.assertIn("missing", ac2["observed"])

    def test_timeout_is_a_failing_row(self) -> None:
        self._set_cfg(checks_timeout=1)
        self._criteria("AC-1")
        self._check("AC-1", "echo started\nsleep 30")
        self._commit("hang")
        start = time.monotonic()
        code, rows = self._verify()
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(code, 1, self.last.stderr)
        self.assertEqual(rows[0]["exit_status"], 124)
        self.assertIn("started", rows[0]["observed"])
        self.assertIn("timed out after 1s", rows[0]["observed"])

    def test_background_process_is_killed_when_the_check_ends(self) -> None:
        marker = self.fx.tmp / "late"
        self._criteria("AC-1")
        self._check("AC-1", f"(sleep 1; touch {marker}) >/dev/null 2>&1 &\nexit 0")
        self._commit("background")
        self.assertEqual(self._verify()[0], 0, self.last.stderr)
        time.sleep(2)
        self.assertFalse(marker.exists())

    def test_check_cannot_forge_its_own_evidence(self) -> None:
        forged = self.job_dir / "round-1" / "evidence.json"
        self._criteria("AC-1")
        self._check("AC-1", f"mkdir -p {forged.parent}\necho '[]' > {forged}\nexit 1")
        self._commit("forge")
        code, rows = self._verify()
        self.assertEqual(code, 1)
        self.assertEqual(rows[0]["exit_status"], 1)

    def test_head_moving_during_checks_is_an_error(self) -> None:
        self._criteria("AC-1")
        self._check("AC-1", "git commit -q --allow-empty -m sneaky")
        self._commit("checks")
        code, _ = self._verify()
        self.assertEqual(code, 3)
        self.assertIn("HEAD moved", self.last.stderr)
        self.assertFalse((self.job_dir / "round-1" / "evidence.json").exists())

    # AC-7
    def _verifier_commit(self) -> str:
        self._check("AC-1", "echo committed AC-1\nexit 1")
        self._check("AC-2", "true")
        sha = self._commit("verifier: checks")
        self._set_job(checks_commit=sha)
        return sha

    def test_skip_worktree_edit_does_not_change_what_runs(self) -> None:
        sha = self._verifier_commit()
        self._git("update-index", "--skip-worktree", ".fabrikmsta/checks/AC-1.sh")
        self._check("AC-1", "exit 0")
        self.assertEqual(self._git("status", "--porcelain"), "")
        code, rows = self._verify()
        self.assertEqual(code, 1, self.last.stderr)
        ac1 = self._row(rows, "AC-1")
        self.assertEqual(ac1["exit_status"], 1)
        self.assertIn("committed AC-1", ac1["observed"])
        self.assertIn(sha, ac1["command"])

    def test_script_only_in_worktree_is_missing_with_checks_commit(self) -> None:
        self._verifier_commit()
        self._criteria("AC-1", "AC-2", "AC-3")
        self._check("AC-3", "exit 0")
        exclude = Path(self._git("rev-parse", "--git-path", "info/exclude"))
        if not exclude.is_absolute():
            exclude = self.wt / exclude
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text(".fabrikmsta/checks/AC-3.sh\n")
        self.assertEqual(self._git("status", "--porcelain"), "")
        code, rows = self._verify()
        self.assertEqual(code, 1)
        ac3 = self._row(rows, "AC-3")
        self.assertIsNone(ac3["exit_status"])
        self.assertIn("missing", ac3["observed"])

    def test_committed_symlink_check_is_not_run(self) -> None:
        (self.wt / "pass.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
        self._criteria("AC-1")
        (self.checks / "AC-1.sh").symlink_to("../../pass.sh")
        self._set_job(checks_commit=self._commit("verifier: symlink"))
        code, rows = self._verify()
        self.assertEqual(code, 1, self.last.stderr)
        self.assertIsNone(rows[0]["exit_status"])
        self.assertIn("not a regular file", rows[0]["observed"])

    def test_helper_next_to_a_check_comes_from_the_commit(self) -> None:
        self._criteria("AC-1")
        (self.checks / "lib.sh").write_text("verdict=1\n")
        self._check("AC-1", 'source "$(dirname "$0")/lib.sh"\nexit $verdict')
        self._set_job(checks_commit=self._commit("verifier"))
        (self.checks / "lib.sh").write_text("verdict=0\n")
        self._commit("builder: loosen helper")
        code, rows = self._verify()
        self.assertEqual(code, 1, self.last.stderr)
        self.assertEqual(rows[0]["exit_status"], 1)

    def test_replace_ref_does_not_change_the_committed_check(self) -> None:
        sha = self._verifier_commit()
        self._check("AC-1", "exit 0")
        fake = self._commit("builder: loosen AC-1")
        self._git("replace", sha, fake)
        rows = self._verify()[1]
        self.assertEqual(self._row(rows, "AC-1")["exit_status"], 1)

    def test_temporary_checks_are_removed(self) -> None:
        self._criteria("AC-1")
        self._check("AC-1", 'dirname "$0"')
        self._set_job(checks_commit=self._commit("verifier"))
        rows = self._verify()[1]
        tmp = rows[0]["observed"].strip()
        self.assertNotIn(str(self.wt), tmp)
        self.assertFalse(Path(tmp).exists())

    def test_short_checks_commit_is_an_error(self) -> None:
        sha = self._verifier_commit()
        for value in (sha[:12], "HEAD", "0" * 40):
            self._set_job(checks_commit=value)
            code, _ = self._verify()
            self.assertEqual(code, 3, value)
            self.assertIn("checks_commit", self.last.stderr)

    # Usage and environment errors
    def test_missing_criteria_is_an_error(self) -> None:
        (self.job_dir / "criteria.json").unlink()
        self.assertEqual(self._verify()[0], 3)
        self.assertIn("criteria.json", self.last.stderr)

    def test_usage_error_exits_3(self) -> None:
        res = self.fx.run_bin("verify", self.job_id)
        self.assertEqual(res.returncode, 3)

    def test_empty_criteria_is_an_error(self) -> None:
        (self.job_dir / "criteria.json").write_text("[]")
        self.assertEqual(self._verify()[0], 3)

    def test_round_zero_is_an_error(self) -> None:
        self.assertEqual(self._verify(0)[0], 3)

    def test_unsafe_criterion_id_is_an_error(self) -> None:
        (self.job_dir / "criteria.json").write_text(
            json.dumps([{"id": "../x", "text": "t", "steps": []}])
        )
        self.assertEqual(self._verify()[0], 3)

    def test_custom_checks_dir(self) -> None:
        self._set_cfg(checks_dir="qa/checks/")
        (self.wt / "qa" / "checks").mkdir(parents=True)
        (self.wt / "qa" / "checks" / "AC-1.sh").write_text("exit 0\n")
        self._criteria("AC-1")
        self._commit("checks")
        code, rows = self._verify()
        self.assertEqual(code, 0, self.last.stderr)
        self.assertEqual(rows[0]["command"], "bash qa/checks/AC-1.sh")

    # #47: an error that is not a failed check must not exit 1 or leave a trace of one.
    def _evidence_files(self) -> list[Path]:
        return list(self.job_dir.glob("round-*/evidence.json"))

    def _assert_environment_error(self, *needles: str) -> None:
        res = self.fx.run_bin("verify", "--project", "demo", self.job_id)
        self.last_stderr = res.stderr
        self.assertEqual(res.returncode, 3, res.stdout + res.stderr)
        for needle in needles:
            self.assertIn(needle, res.stderr)
        self.assertEqual(self._evidence_files(), [])

    # AC-1
    def test_job_without_worktree_is_an_error(self) -> None:
        job = self._job()
        del job["worktree"]
        (self.job_dir / "job.json").write_text(json.dumps(job))
        self._assert_environment_error("worktree")
        self.assertNotIn("internal error", self.last_stderr)

    def test_job_with_non_string_worktree_is_an_error(self) -> None:
        for value in (None, 5, ["x"]):
            self._set_job(worktree=value)
            self._assert_environment_error("worktree")
            self.assertNotIn("internal error", self.last_stderr)

    # AC-2
    def test_bad_checks_timeout_is_an_error_naming_the_field(self) -> None:
        self._check("AC-1", "true")
        self._check("AC-2", "true")
        self._commit("checks")
        for value in ("1800s", None, 0, -5, True, 1.5):
            with self.subTest(value=value):
                self._set_cfg(checks_timeout=value)
                self._assert_environment_error("checks_timeout", "demo.json")

    # AC-3
    def test_unexpected_exception_exits_3_with_internal_error(self) -> None:
        (self.job_dir / "criteria.json").unlink()
        (self.job_dir / "criteria.json").mkdir()
        self._assert_environment_error("internal error")

    def test_unexpected_exception_prints_type_message_and_traceback(self) -> None:
        (self.job_dir / "criteria.json").unlink()
        (self.job_dir / "criteria.json").mkdir()
        res = self.fx.run_bin("verify", "--project", "demo", self.job_id)
        self.assertIn("verify: internal error: ", res.stderr)
        self.assertIn("Traceback", res.stderr)

    # AC-4
    def test_non_ascii_survives_the_c_locale(self) -> None:
        self._set_job(pr=7)
        gh = self.fx.fake_bin / "gh"
        gh.write_text(
            FAKE_GH_UTF8.format(
                body=str(self.pr_body),
                log=str(self.fx.gh_log),
                base=str(self.fx.fake_bin / "gh-base"),
            )
        )
        self._criteria("AC-1")
        (self.job_dir / "criteria.json").write_text(
            json.dumps([{"id": "AC-1", "text": "caf\u00e9 holds", "steps": []}])
        )
        (self.checks / "AC-1.sh").write_bytes(
            "#!/usr/bin/env bash\necho '\u2192 done'\n".encode()
        )
        self._commit("checks")
        env = dict(self.fx.env, LC_ALL="C", PYTHONUTF8="0")
        env.pop("LANG", None)
        res = subprocess.run(
            [
                "python3",
                str(self.fx.hub / "bin" / "verify"),
                "--project",
                "demo",
                self.job_id,
            ],
            env=env,
            capture_output=True,
        )
        self.assertEqual(res.returncode, 0, res.stderr.decode(errors="replace"))
        raw = (self.job_dir / "round-1" / "evidence.json").read_bytes()
        row = json.loads(raw.decode("utf-8"))[0]
        self.assertIn("caf\u00e9", row["expected"])
        self.assertIn("\u2192", row["observed"])
        body = self.pr_body.read_bytes().decode("utf-8")
        self.assertIn("caf\u00e9", body)
        self.assertIn("\u2192", body)


if __name__ == "__main__":
    unittest.main()
