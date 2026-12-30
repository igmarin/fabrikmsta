"""Tests for bin/gate checks execution and protected_paths guard."""

from __future__ import annotations

import json
import os
import subprocess
import time
import unittest
from pathlib import Path

from tests.helpers import HubFixture

# The checks folder of the job each TestGateChecksAndSecurity test creates.
OWN = ".fabrikmsta/checks/001-gate-checks-test"


class TestGate(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = HubFixture()
        self.fx.register_project("demo")
        self.fx.set_issue(1, title="Gate test")
        self.job_id = self.fx.run_bin(
            "job", "create", "--project", "demo", "1"
        ).stdout.strip()
        self.job_dir = self.fx.hub / "state" / "demo" / "jobs" / self.job_id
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


class TestGateChecksAndSecurity(unittest.TestCase):
    """Committed checks under checks_dir (#27) and the optional security_checks script."""

    def setUp(self) -> None:
        self.fx = HubFixture()
        self.fx.register_project("demo")
        self.fx.set_issue(1, title="Gate checks test")
        self.job_id = self.fx.run_bin(
            "job", "create", "--project", "demo", "1"
        ).stdout.strip()
        self.job_dir = self.fx.hub / "state" / "demo" / "jobs" / self.job_id
        self.wt = Path(self._job()["worktree"])
        self.checks = self.wt / OWN

    def tearDown(self) -> None:
        self.fx.cleanup()

    def _job(self) -> dict:
        return json.loads((self.job_dir / "job.json").read_text())

    def _set_job(self, **fields: object) -> None:
        job = self._job()
        job.update(fields)
        (self.job_dir / "job.json").write_text(json.dumps(job, indent=2))

    def _git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.wt), *args],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def _commit(self, msg: str) -> str:
        self._git("add", "-A")
        self._git("commit", "-m", msg)
        return self._git("rev-parse", "HEAD")

    def _verifier_commit(self) -> str:
        """Commit two checks the way the verifier would and record checks_commit."""
        self.checks.mkdir(parents=True)
        for ac in ("AC-1", "AC-2"):
            (self.checks / f"{ac}.sh").write_text(f"#!/usr/bin/env bash\necho {ac}\n")
        sha = self._commit("verifier: checks")
        self._set_job(checks_commit=sha)
        return sha

    def _gate(self, round_no: int = 1) -> tuple[int, str]:
        res = self.fx.run_bin("gate", "--project", "demo", self.job_id)
        md = self.job_dir / f"round-{round_no}" / "checks.md"
        return res.returncode, md.read_text() if md.exists() else res.stderr

    def _set_cfg(self, **fields: object) -> None:
        cfg_path = self.fx.hub / "projects" / "demo.json"
        cfg = json.loads(cfg_path.read_text())
        cfg.update(fields)
        cfg_path.write_text(json.dumps(cfg))

    def _security(self, body: str, executable: bool = True) -> None:
        script = self.fx.hub / "projects" / "demo.security.sh"
        script.write_text(f"#!/usr/bin/env bash\n{body}\n")
        os.chmod(script, 0o755 if executable else 0o644)
        self._set_cfg(security_checks="demo.security.sh")

    def _assert_tampered(self, *entries: str) -> None:
        code, md = self._gate()
        self.assertEqual(code, 1, md)
        self.assertTrue(md.startswith("GATE: FAIL"), md)
        section = md.split("## Protected paths\n", 1)[1].split("\n## ", 1)[0]
        for entry in entries:
            self.assertIn(entry, section)

    # AC-1
    def test_editing_a_committed_check_fails_the_gate(self) -> None:
        self._verifier_commit()
        (self.checks / "AC-1.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
        self._commit("builder: loosen AC-1")
        self._assert_tampered(f"M {OWN}/AC-1.sh")

    def test_deleting_a_committed_check_fails_the_gate(self) -> None:
        self._verifier_commit()
        (self.checks / "AC-1.sh").unlink()
        self._commit("builder: drop AC-1")
        self._assert_tampered(f"D {OWN}/AC-1.sh")

    def test_adding_a_check_fails_the_gate(self) -> None:
        self._verifier_commit()
        (self.checks / "AC-9.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
        self._commit("builder: add AC-9")
        self._assert_tampered(f"A {OWN}/AC-9.sh")

    # AC-2
    def test_non_check_changes_pass_with_checks_commit(self) -> None:
        self._verifier_commit()
        (self.wt / "feature.txt").write_text("work\n")
        self._commit("builder: feature")
        code, md = self._gate()
        self.assertEqual(code, 0, md)
        self.assertTrue(md.startswith("GATE: PASS"), md)
        self.assertIn("## Protected paths\nNone changed.", md)
        self.assertNotIn("SECURITY:", md)

    def test_no_checks_commit_leaves_checks_dir_unprotected(self) -> None:
        self.checks.mkdir(parents=True)
        (self.checks / "AC-1.sh").write_text("#!/usr/bin/env bash\necho ok\n")
        self._commit("round 1 before the verifier")
        code, md = self._gate()
        self.assertEqual(code, 0, md)

    # Ways around the check that a builder might try.
    def test_renaming_a_check_fails_the_gate(self) -> None:
        self._verifier_commit()
        self._git("mv", f"{OWN}/AC-1.sh", f"{OWN}/AC-1.sh.off")
        self._commit("builder: rename AC-1")
        self._assert_tampered(f"D {OWN}/AC-1.sh", f"A {OWN}/AC-1.sh.off")

    def test_moving_the_checks_dir_aside_fails_the_gate(self) -> None:
        self._verifier_commit()
        self._git("mv", ".fabrikmsta/checks", ".fabrikmsta/checks-old")
        self._commit("builder: move checks aside")
        self._assert_tampered(f"D {OWN}/AC-1.sh", f"D {OWN}/AC-2.sh")

    def test_replacing_a_check_with_a_symlink_fails_the_gate(self) -> None:
        self._verifier_commit()
        (self.wt / "pass.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
        (self.checks / "AC-1.sh").unlink()
        (self.checks / "AC-1.sh").symlink_to("../../pass.sh")
        self._commit("builder: symlink AC-1")
        self._assert_tampered(f"T {OWN}/AC-1.sh")

    def test_changing_a_check_mode_fails_the_gate(self) -> None:
        self._verifier_commit()
        self._git("update-index", "--chmod=+x", f"{OWN}/AC-1.sh")
        self._git("commit", "-m", "builder: chmod AC-1")
        self._assert_tampered(f"M {OWN}/AC-1.sh")

    def test_replace_refs_do_not_hide_a_changed_check(self) -> None:
        checks_commit = self._verifier_commit()
        (self.checks / "AC-1.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
        tampered = self._commit("builder: loosen AC-1")
        # Without --no-replace-objects, HEAD would read as the checks commit.
        self._git("replace", tampered, checks_commit)
        self._assert_tampered(f"M {OWN}/AC-1.sh")

    def test_check_change_in_a_later_round_fails_the_gate(self) -> None:
        self._verifier_commit()
        (self.wt / "feature.txt").write_text("work\n")
        self._commit("builder: round 1")
        self.assertEqual(self._gate()[0], 0)
        self._set_job(round=2)
        (self.checks / "AC-2.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
        self._commit("builder: round 2 loosens AC-2")
        code, md = self._gate(round_no=2)
        self.assertEqual(code, 1, md)
        self.assertIn(f"M {OWN}/AC-2.sh", md)

    def test_custom_checks_dir_is_protected(self) -> None:
        self._set_cfg(checks_dir="qa/checks/")
        custom = self.wt / "qa" / "checks" / self.job_id
        custom.mkdir(parents=True)
        (custom / "AC-1.sh").write_text("#!/usr/bin/env bash\necho ok\n")
        self._set_job(checks_commit=self._commit("verifier: checks"))
        (custom / "AC-1.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
        self._commit("builder: loosen")
        self._assert_tampered(f"M qa/checks/{self.job_id}/AC-1.sh")

    def test_another_jobs_checks_from_base_pass_until_edited(self) -> None:
        self._verifier_commit()
        rel = ".fabrikmsta/checks/000-earlier/AC-1.sh"
        earlier = self.fx.repo / rel
        earlier.parent.mkdir(parents=True)
        earlier.write_text("#!/usr/bin/env bash\necho ok\n")
        for args in (
            ("add", "-A"),
            ("commit", "-m", "another job"),
            ("push", "origin", "main"),
        ):
            subprocess.run(
                ["git", "-C", str(self.fx.repo), *args], check=True, capture_output=True
            )
        self._git("fetch", "origin", "main")
        self._git("merge", "--no-edit", "origin/main")
        code, md = self._gate()
        self.assertEqual(code, 0, md)
        (self.wt / rel).write_text("#!/usr/bin/env bash\nexit 0\n")
        self._commit("builder: loosen an earlier job's check")
        self._assert_tampered(f"M {rel}")

    def test_adding_a_file_outside_the_jobs_folder_fails_the_gate(self) -> None:
        self._verifier_commit()
        other = self.wt / ".fabrikmsta" / "checks" / "999-later"
        other.mkdir(parents=True)
        (other / "AC-1.sh").write_text("exit 0\n")
        (other.parent / "lib.sh").write_text("exit 0\n")
        self._commit("builder: plant checks")
        self._assert_tampered(
            "A .fabrikmsta/checks/999-later/AC-1.sh", "A .fabrikmsta/checks/lib.sh"
        )

    def test_a_non_ascii_helper_in_the_jobs_folder_passes(self) -> None:
        self.checks.mkdir(parents=True)
        (self.checks / "donnée.txt").write_text("x\n")
        self._set_job(checks_commit=self._commit("verifier: helper"))
        code, md = self._gate()
        self.assertEqual(code, 0, md)

    def test_unknown_checks_commit_is_a_gate_error(self) -> None:
        self._set_job(checks_commit="0" * 40)
        res = self.fx.run_bin("gate", "--project", "demo", self.job_id)
        self.assertEqual(res.returncode, 2)
        self.assertIn("checks_commit", res.stderr)

    # AC-6
    def _assert_rejected_checks_commit(self, value: str) -> None:
        self._set_job(checks_commit=value)
        (self.checks / "AC-1.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
        self._commit("builder: loosen AC-1")
        res = self.fx.run_bin("gate", "--project", "demo", self.job_id)
        self.assertEqual(res.returncode, 2, res.stdout)
        self.assertIn("must be a full commit SHA", res.stderr)
        self.assertFalse((self.job_dir / "round-1" / "checks.md").exists())

    def test_checks_commit_head_is_a_gate_error(self) -> None:
        self._verifier_commit()
        self._assert_rejected_checks_commit("HEAD")

    def test_checks_commit_branch_name_is_a_gate_error(self) -> None:
        self._verifier_commit()
        self._assert_rejected_checks_commit(self._git("branch", "--show-current"))

    def test_checks_commit_abbreviated_sha_is_a_gate_error(self) -> None:
        sha = self._verifier_commit()
        self._assert_rejected_checks_commit(sha[:7])

    def test_merge_mode_fails_on_a_changed_check(self) -> None:
        self._verifier_commit()
        (self.checks / "AC-1.sh").write_text("#!/usr/bin/env bash\nexit 0\n")
        self._commit("builder: loosen AC-1")
        res = self.fx.run_bin("gate", "--project", "demo", self.job_id, "--merge")
        self.assertEqual(res.returncode, 1, res.stderr)
        md = (self.job_dir / "round-1" / "merge-checks.md").read_text()
        self.assertTrue(md.startswith("GATE: FAIL"), md)
        self.assertIn(f"- M {OWN}/AC-1.sh", md)

    # #47: an error that is not a failed check exits 2, never 1, and writes no report.
    def _assert_gate_error(self, *needles: str) -> None:
        res = self.fx.run_bin("gate", "--project", "demo", self.job_id)
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        for needle in needles:
            self.assertIn(needle, res.stderr)
        self.assertEqual(list(self.job_dir.glob("round-*/checks.md")), [])

    def test_bad_checks_timeout_is_a_gate_error_naming_the_field(self) -> None:
        for value in ("1800s", None, 0, -5, True, 1.5):
            with self.subTest(value=value):
                self._set_cfg(checks_timeout=value)
                self._assert_gate_error("checks_timeout", "demo.json")

    def test_unexpected_exception_exits_2_with_internal_error(self) -> None:
        self._set_job(round=None)
        self._assert_gate_error("internal error")

    def test_unexpected_exception_prints_type_message_and_traceback(self) -> None:
        job = self._job()
        job["round"] = "one"
        (self.job_dir / "job.json").write_text(json.dumps(job))
        res = self.fx.run_bin("gate", "--project", "demo", self.job_id)
        self.assertEqual(res.returncode, 2, res.stderr)
        self.assertIn("gate: internal error: TypeError: ", res.stderr)
        self.assertIn("Traceback", res.stderr)

    def test_reports_keep_non_ascii_under_the_c_locale(self) -> None:
        checks = self.fx.hub / "projects" / "demo.checks.sh"
        checks.write_bytes("#!/usr/bin/env bash\necho '\u2192 caf\u00e9'\n".encode())
        os.chmod(checks, 0o755)
        self._security("echo '\u2192 sec'")
        env = dict(self.fx.env, LC_ALL="C", PYTHONUTF8="0")
        env.pop("LANG", None)
        res = subprocess.run(
            [
                "python3",
                str(self.fx.hub / "bin" / "gate"),
                "--project",
                "demo",
                self.job_id,
            ],
            env=env,
            capture_output=True,
        )
        self.assertEqual(res.returncode, 0, res.stderr.decode(errors="replace"))
        rd = self.job_dir / "round-1"
        for name, needle in (
            ("checks.log", "\u2192 caf\u00e9"),
            ("checks.md", "\u2192 caf\u00e9"),
            ("security.log", "\u2192 sec"),
            ("checks.md", "\u2192 sec"),
        ):
            self.assertIn(needle, (rd / name).read_bytes().decode("utf-8"), name)

    # AC-3
    def test_failing_security_checks_fail_the_gate(self) -> None:
        self._security("echo 'secret found'; exit 1")
        code, md = self._gate()
        self.assertEqual(code, 1, md)
        self.assertTrue(md.startswith("GATE: FAIL"), md)
        self.assertIn("SECURITY: FAIL", md)
        self.assertIn("secret found", md)

    def test_passing_security_checks_report_pass(self) -> None:
        self._security("echo clean")
        code, md = self._gate()
        self.assertEqual(code, 0, md)
        self.assertTrue(md.startswith("GATE: PASS"), md)
        self.assertIn("SECURITY: PASS", md)

    def test_security_checks_run_in_worktree_without_exec_bit(self) -> None:
        self._security("test -f protected.txt", executable=False)
        code, md = self._gate()
        self.assertEqual(code, 0, md)
        self.assertIn("SECURITY: PASS", md)

    def test_security_checks_time_out_and_fail(self) -> None:
        self._set_cfg(checks_timeout=1)
        self._security("sleep 30")
        start = time.monotonic()
        code, md = self._gate()
        self.assertLess(time.monotonic() - start, 10)
        self.assertEqual(code, 1, md)
        self.assertIn("SECURITY: FAIL", md)
        self.assertIn("timed out after 1s", md)

    def test_missing_security_checks_script_is_a_gate_error(self) -> None:
        self._set_cfg(security_checks="nope.sh")
        res = self.fx.run_bin("gate", "--project", "demo", self.job_id)
        self.assertEqual(res.returncode, 2)
        self.assertIn("security_checks", res.stderr)
        self.assertFalse((self.job_dir / "round-1" / "checks.md").exists())

    def test_security_checks_outside_projects_is_a_gate_error(self) -> None:
        self._set_cfg(security_checks="../bin/gate")
        res = self.fx.run_bin("gate", "--project", "demo", self.job_id)
        self.assertEqual(res.returncode, 2)
        self.assertIn("projects/", res.stderr)


if __name__ == "__main__":
    unittest.main()
