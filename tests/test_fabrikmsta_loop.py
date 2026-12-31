"""End-to-end integration test for bin/fabrikmsta loop across mocked providers."""

from __future__ import annotations

import http.server
import importlib.machinery
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import ISSUE_BODY, REAL_HUB, HubFixture
from tests.test_job import CRITERIA_BODY, ITEMS

sys.path.insert(0, str(REAL_HUB / "bin"))
import _board

# The records repo is new, so no repo config gives it an identity; CI has no global one.
GIT_ID = {
    "GIT_AUTHOR_NAME": "Test User",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test User",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}


def planner_to(real: Path) -> str:
    """Lines for a wrapping fake codex: hand the planner call to the real fake."""
    return (
        'if "**planner**" in sys.argv[-1].splitlines()[0]:\n'
        f"    os.execv({str(real)!r}, [{str(real)!r}, *sys.argv[1:]])\n"
    )


def git(cwd: Path, *args: str, check: bool = True) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=check, capture_output=True, text=True
    ).stdout.strip()


class TestFabrikmstaLoop(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = HubFixture()
        self.fx.register_project("demo", concurrency=2)
        self.fx.env.update(GIT_ID)
        for name in ("run-agent", "fabrikmsta", "doctor", "_skills.py"):
            shutil.copy(REAL_HUB / "bin" / name, self.fx.hub / "bin" / name)
            os.chmod(self.fx.hub / "bin" / name, 0o755)
        shutil.copytree(REAL_HUB / "prompts", self.fx.hub / "prompts")
        self._install_fake_providers()

    def tearDown(self) -> None:
        self.fx.cleanup()

    def _install_fake_providers(self) -> None:
        # Fake claude answers as any claude reviewer; `first` is the prompt's first line.
        claude_bin = self.fx.fake_bin / "claude"
        self.calls = self.fx.tmp / "provider-calls.jsonl"
        # As the verifier it writes one check per criterion into the worktree (its
        # cwd): `echo ok`, or the body in check-body.sh; verifier-extra.py, if
        # present, runs afterwards to touch other paths.
        self.check_body = self.fx.tmp / "check-body.sh"
        self.verifier_extra = self.fx.tmp / "verifier-extra.py"
        # As a reviewer it answers with the first queued text in review-queue.json
        # (and drops it), else a review with no findings.
        self.review_queue = self.fx.tmp / "review-queue.json"
        claude_bin.write_text(f"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
prompt = sys.argv[-1]
with open({str(self.calls)!r}, "a") as f:
    f.write(json.dumps({{"bin": "claude", "model": sys.argv[sys.argv.index("--model") + 1], "first": prompt.splitlines()[0], "env": dict(os.environ)}}) + "\\n")
if "**verifier**" in prompt.splitlines()[0]:
    job_dir = Path(sys.argv[sys.argv.index("--add-dir") + 1])
    checks = Path.cwd() / ".fabrikmsta" / "checks" / job_dir.name
    checks.mkdir(parents=True, exist_ok=True)
    body_file = Path({str(self.check_body)!r})
    body = body_file.read_text() if body_file.exists() else "echo ok\\n"
    for c in json.loads((job_dir / "criteria.json").read_text()):
        (checks / (c["id"] + ".sh")).write_text("#!/usr/bin/env bash\\n" + body)
    extra = Path({str(self.verifier_extra)!r})
    if extra.exists():
        exec(extra.read_text())
    print(json.dumps({{"result": "# Checks\\n\\n- Wrote one check per criterion.\\n", "total_cost_usd": 0.01}}))
    sys.exit(0)
queue_file = Path({str(self.review_queue)!r})
import fcntl  # parallel reviewers: one pop at a time, so each answer is used once
with open(str(queue_file) + ".lock", "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    queue = json.loads(queue_file.read_text()) if queue_file.exists() else []
    text = queue.pop(0) if queue else "## Summary\\n- Review ok.\\n\\n```json\\n[]\\n```\\n"
    if queue_file.exists():
        queue_file.write_text(json.dumps(queue))
print(json.dumps({{"result": text, "total_cost_usd": 0.02}}))
""")
        os.chmod(claude_bin, 0o755)

        # Fake codex is the planner (read-only: its plan is its last message, which
        # run-agent saves) and the builder (commits, pushes, writes build.md). The
        # runner, not the builder, opens the PR (#26).
        codex_bin = self.fx.fake_bin / "codex"
        codex_bin.write_text(f"""#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
with open({str(self.calls)!r}, "a") as f:
    f.write(json.dumps({{"bin": "codex", "model": args[args.index("-m") + 1], "sandbox": args[args.index("-s") + 1], "first": args[-1].splitlines()[0], "env": dict(os.environ)}}) + "\\n")
wt = Path(args[args.index("-C") + 1])
prompt = args[-1]
if "**planner**" in prompt.splitlines()[0]:
    criteria = json.loads((Path(args[args.index("--add-dir") + 1]) / "criteria.json").read_text())
    plan = "# Plan\\n\\n" + "".join(f"## {{c['id']}}\\n\\n- Do it.\\n\\n" for c in criteria)
    Path(args[args.index("-o") + 1]).write_text(plan)
    print(json.dumps({{"usage": {{"input_tokens": 5, "output_tokens": 5}}}}))
    sys.exit(0)
out_file = prompt.split("Write your final build report to `", 1)[1].split("`", 1)[0]
branch = subprocess.run(["git", "-C", str(wt), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
with (wt / "hello.txt").open("a") as f:  # a new commit in every round
    f.write("world\\n")
rnd = int(prompt.split("(Round ", 1)[1].split(")", 1)[0])
extra = Path({str(self.fx.tmp / "builder-extra.py")!r})
if extra.exists():  # a test's extra builder behaviour, given wt and rnd
    exec(extra.read_text())
subprocess.run(["git", "-C", str(wt), "add", "hello.txt"], check=True)
subprocess.run(["git", "-C", str(wt), "commit", "-m", "feat: add hello"], check=True, capture_output=True)
subprocess.run(["git", "-C", str(wt), "push", "-u", "origin", branch], check=True, capture_output=True)

Path(out_file).write_text("STATUS: READY\\n\\n# Build: Round 1\\n\\n## Summary\\n- Added hello.txt.\\n")
print(json.dumps({{"usage": {{"input_tokens": 50, "output_tokens": 25}}}}))
""")
        os.chmod(codex_bin, 0o755)

        # One cheap claude reviewer, so rapid-mlx and a second review are not needed
        cfg_path = self.fx.hub / "projects" / "demo.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["reviewers"] = {"code": {"account": "claude-a", "model": "haiku"}}
        cfg_path.write_text(json.dumps(cfg, indent=2))

        # The tests' own error texts, so they do not depend on config.json's placeholders.
        gcfg_path = self.fx.hub / "config.json"
        gcfg = json.loads(gcfg_path.read_text())
        gcfg["error_patterns"] = {
            "claude": {"quota": ["FAKE-QUOTA"], "model-unavailable": ["FAKE-NO-MODEL"]},
            "codex": {
                "quota": ["FAKE-QUOTA"],
                "auth": ["FAKE-AUTH"],
                "model-unavailable": ["FAKE-NO-MODEL"],
            },
        }
        gcfg_path.write_text(json.dumps(gcfg, indent=2))

    def _calls(self) -> list[dict]:
        if not self.calls.exists():
            return []
        return [json.loads(ln) for ln in self.calls.read_text().splitlines()]

    def test_fabrikmsta_run_drives_issue_end_to_end_to_ready(self) -> None:
        self.fx.set_issue(15, title="Create hello file")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)

        job_dir = self.fx.hub / "state" / "demo" / "jobs" / "001-create-hello-file"
        job = json.loads((job_dir / "job.json").read_text())
        self.assertEqual(job["stage"], "ready")
        self.assertEqual(job["pr"], 42)
        self.assertEqual(job["gate"], "PASS")
        self.assertEqual(
            job["reviews"],
            {"code": {"status": "done", "blocking": 0, "notes": 0, "findings": []}},
        )
        self.assertGreater(job["cost_usd"], 0.0)

        # AC-4: one records commit per stage end, newest first.
        log = git(self.fx.hub / "state" / "demo", "log", "--format=%s").splitlines()
        jid = "001-create-hello-file"
        self.assertEqual(
            log,
            [
                f"{jid} review r1 -> ready",
                f"{jid} verify r1 -> review",
                f"{jid} verify r1 -> verify",  # the checks commit, recorded at once
                f"{jid} gate r1 -> verify",
                f"{jid} build r1 -> gate",
                f"{jid} plan r1 -> build",
                f"{jid} create r0 -> plan",
            ],
        )
        for line in log:
            self.assertRegex(line, rf"^{jid} \S+ r\d+ -> \S+$")
        self.assertEqual(
            [(a["role"], a["outcome"]) for a in job["attempts"]],
            [("plan", "ok"), ("build", "ok"), ("verify", "ok"), ("review-code", "ok")],
        )
        # AC-7: the providers saw only the planner, builder, verifier and reviewer.
        self.assertEqual(
            [(c["bin"], c["first"].split("**")[1]) for c in self._calls()],
            [
                ("codex", "planner"),
                ("codex", "builder"),
                ("claude", "verifier"),
                ("claude", "code reviewer"),
            ],
        )
        self.assertEqual(
            (job_dir / "decision.md").read_text().splitlines()[0], "READY"
        )  # written by the runner, not by a model

    def test_ticket_without_criteria_waits_until_its_body_is_edited(self) -> None:
        # AC-2: needs-info at create with a comment naming the section; an edit moves it on.
        self.fx.set_issue(26, title="Needs criteria", body="Please build it.\n")
        jid = "001-needs-criteria"
        for args in ([], [], ["--issue", "26"]):
            res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo", *args)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
            self.assertEqual(self._job_by_id(jid)["stage"], "needs-info")
        self.assertIn("still waits for info", res.stdout)
        self.assertEqual(
            self._calls(), []
        )  # no model call for a ticket without criteria
        comments = [c for c in self._gh_calls() if c[:3] == ["issue", "comment", "26"]]
        self.assertEqual(len(comments), 1)
        self.assertIn("Acceptance criteria", comments[0][-1])

        self.fx.set_issue(26, title="Needs criteria", body=ISSUE_BODY)
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._job_by_id(jid)["stage"], "ready")
        log = git(self.fx.hub / "state" / "demo", "log", "--format=%s").splitlines()
        self.assertEqual(
            log[-2:],
            [f"{jid} needs-info r0 -> plan", f"{jid} create r0 -> needs-info"],
        )

    def test_builder_prompt_holds_every_criterion_unchanged(self) -> None:
        # AC-3: quotes, backticks, an own ID and `{{...}}` reach the builder as written.
        self.fx.set_issue(27, title="Criteria prompt", body=CRITERIA_BODY)
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job_dir = (self.fx.hub / "state/demo/jobs/001-criteria-prompt").resolve()
        prompt = (job_dir / "logs" / "build-r1.prompt.md").read_text()
        for item in ITEMS:
            self.assertIn(item, prompt)
        self.assertIn("### AC-2\n\n**AC-2** The `--json` flag", prompt)
        self.assertIn("Step to verify: `curl -s localhost/health` (AC-1)", prompt)
        self.assertIn(f"`{job_dir}/criteria.json`", prompt)
        self.assertIn("Never edit `.fabrikmsta/checks`", prompt)
        self.assertNotIn("spec.md", prompt)
        self.assertIn("- none: no earlier round left results", prompt)

    def test_round_three_builder_reads_every_earlier_round(self) -> None:
        # AC-4: the checks fail in rounds 1 and 2, so round 3 is the third build.
        marker = self.fx.tmp / "gate-runs"
        (self.fx.hub / "projects" / "demo.checks.sh").write_text(
            f"#!/usr/bin/env bash\necho x >> {marker}\n"
            f'[ "$(wc -l < {marker})" -ge 3 ] || {{ echo "not yet"; exit 1; }}\n'
        )
        self.fx.set_issue(28, title="Three rounds")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job_dir = (self.fx.hub / "state/demo/jobs/001-three-rounds").resolve()
        job = self._job_by_id("001-three-rounds")
        self.assertEqual((job["stage"], job["round"]), ("ready", 3))
        logs = job_dir / "logs"
        r3 = (logs / "build-r3.prompt.md").read_text()
        for n in (1, 2):
            self.assertIn(f"- `{job_dir}/round-{n}/checks.md`", r3)
            self.assertIn(f"- `{job_dir}/round-{n}/checks.log`", r3)
        self.assertNotIn("round-3/", r3)
        r2 = (logs / "build-r2.prompt.md").read_text()
        self.assertIn(f"`{job_dir}/round-1/checks.md`", r2)
        self.assertNotIn("round-2/", r2)

    # ---- verify stage (#28) -----------------------------------------------

    ONE_CRITERION = "Build it.\n\n## Acceptance criteria\n\n1. `hello.txt` exists.\n"

    def _verify_run(
        self, num: int, title: str, body: str = ONE_CRITERION
    ) -> tuple[dict, Path]:
        self.fx.set_issue(num, title=title, body=body)
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.last_run = res
        (job_dir,) = (self.fx.hub / "state" / "demo" / "jobs").iterdir()
        return json.loads((job_dir / "job.json").read_text()), job_dir

    def _evidence(self, job_dir: Path, n: int) -> list[dict]:
        return json.loads((job_dir / f"round-{n}" / "evidence.json").read_text())

    def test_one_criterion_ticket_reaches_the_end_with_one_passing_row(self) -> None:
        # AC-1
        job, job_dir = self._verify_run(70, "One criterion")
        self.assertEqual(self.last_run.returncode, 0, self.last_run.stderr)
        self.assertEqual((job["stage"], job["stop_reason"]), ("ready", "pr-ready"))
        (row,) = self._evidence(job_dir, 1)
        self.assertEqual((row["criterion"], row["exit_status"]), ("AC-1", 0))
        wt = Path(job["worktree"])
        self.assertEqual(row["commit"], job["checks_commit"])
        self.assertIn(f"(from checks_commit {job['checks_commit']})", row["command"])
        self.assertEqual(
            git(
                wt, "show", "--name-only", "--format=%s", job["checks_commit"]
            ).splitlines(),
            [
                "test: acceptance checks for #70",
                "",
                f".fabrikmsta/checks/{job['id']}/AC-1.sh",
            ],
        )
        self.assertIn("<!-- fabrikmsta:evidence -->", self._pr()["body"])
        tel = json.loads((job_dir / "logs" / "verify-r1.json").read_text())
        self.assertEqual((tel["mode"], tel["provider"]), ("workspace-write", "claude"))
        self.assertIn("VERIFY: PASS", (job_dir / "round-1" / "verify.log").read_text())

    def test_verifier_that_edits_readme_fails_the_step_naming_it(self) -> None:
        # AC-2
        self.verifier_extra.write_text(
            "Path('README.md').write_text('# Changed by the verifier\\n')\n"
        )
        job, job_dir = self._verify_run(71, "Verifier edits readme")
        self.assertIn("README.md", self.last_run.stderr)
        self.assertIn("outside .fabrikmsta/checks", self.last_run.stderr)
        self.assertEqual(
            (job["stage"], job["paused_from"], job["stop_reason"]),
            ("paused", "verify", "error"),
        )
        self.assertNotIn("checks_commit", {k for k, v in job.items() if v})
        self.assertFalse((job_dir / "round-1" / "evidence.json").exists())
        wt = Path(job["worktree"])
        self.assertEqual(
            (wt / "README.md").read_text(), "# Pilot\n"
        )  # reset; wip kept it
        self.assertIn(
            "README.md", git(wt, "show", "--name-only", f"{job['branch']}-wip-1")
        )
        # resume --account in verify changes the verifier's account, same provider only.
        target = f"demo/{job['id']}"
        res = self.fx.run_bin("fabrikmsta", "resume", target, "--account", "codex-a")
        self.assertEqual(res.returncode, 1)
        self.assertIn("this verify runs model opus on claude", res.stderr)
        # Resumed once the verifier keeps to checks_dir: it runs again and ends.
        self.verifier_extra.unlink()
        res = self.fx.run_bin("fabrikmsta", "resume", target)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job = self._job_by_id(job["id"])
        self.assertEqual((job["stage"], len(job["checks_commit"])), ("ready", 40))
        self.assertEqual(self._roles_called().count("verifier"), 2)

    def test_a_check_that_fails_twice_stops_with_no_progress(self) -> None:
        # AC-3
        self.check_body.write_text("echo 'observed: still broken'\nexit 1\n")
        job, job_dir = self._verify_run(72, "Never passes")
        self.assertEqual(self.last_run.returncode, 0, self.last_run.stderr)
        self.assertEqual(
            (job["stage"], job["stop_reason"], job["round"]),
            ("needs-human", "no-progress", 2),
        )
        self.assertEqual([r["exit_status"] for r in self._evidence(job_dir, 2)], [1])
        self.assertIn(
            "AC-1 failed in round 1 and round 2",
            (job_dir / "round-2/verify.log").read_text(),
        )
        status = [
            c["body"]
            for c in self.fx.issue_comments(72)
            if "fabrikmsta:status" in c["body"]
        ]
        self.assertIn("- Stop reason: no-progress", status[-1])
        log = git(self.fx.hub / "state" / "demo", "log", "--format=%s").splitlines()
        self.assertEqual(log[0], f"{job['id']} verify r2 -> needs-human")
        self.assertNotIn("review-code", [a["role"] for a in job["attempts"]])

    def test_round_two_builder_reads_round_one_failure_and_verifier_runs_once(
        self,
    ) -> None:
        # AC-4 and AC-6: the check passes once the builder's second round lands.
        self.check_body.write_text(
            'n=$(wc -l < hello.txt | tr -d " "); echo "hello lines: $n"; [ "$n" -ge 2 ]\n'
        )
        job, job_dir = self._verify_run(73, "Second round passes")
        self.assertEqual(self.last_run.returncode, 0, self.last_run.stderr)
        self.assertEqual((job["stage"], job["round"]), ("ready", 2))
        self.assertEqual(self._evidence(job_dir, 1)[0]["exit_status"], 1)
        self.assertEqual(self._evidence(job_dir, 2)[0]["exit_status"], 0)
        r2 = (job_dir / "logs" / "build-r2.prompt.md").read_text()
        self.assertIn("Round 1, AC-1 failed (exit 1)", r2)
        self.assertIn("hello lines: 1", r2)
        self.assertIn(
            "- none: no check has failed yet",
            (job_dir / "logs/build-r1.prompt.md").read_text(),
        )
        self.assertEqual(self._roles_called().count("verifier"), 1)
        self.assertEqual(
            self._roles_called(),
            ["planner", "builder", "verifier", "builder", "code reviewer"],
        )

    def test_last_round_failure_stops_with_rounds_exhausted(self) -> None:
        self._set_project(max_rounds=1)
        self.check_body.write_text("exit 1\n")
        job, _ = self._verify_run(74, "One round only")
        self.assertEqual(
            (job["stage"], job["stop_reason"]), ("needs-human", "rounds-exhausted")
        )

    def test_checks_the_builder_wrote_before_the_verifier_fail_the_step(self) -> None:
        (self.fx.tmp / "builder-extra.py").write_text(
            "(wt / '.fabrikmsta/checks').mkdir(parents=True, exist_ok=True)\n"
            "(wt / '.fabrikmsta/checks/AC-1.sh').write_text('exit 0\\n')\n"
            "subprocess.run(['git', '-C', str(wt), 'add', '.fabrikmsta'], check=True)\n"
        )
        job, _ = self._verify_run(75, "Builder writes checks")
        self.assertIn(
            "already held files before the verifier ran", self.last_run.stderr
        )
        self.assertIn(".fabrikmsta/checks/AC-1.sh", self.last_run.stderr)
        self.assertEqual((job["stage"], job["paused_from"]), ("paused", "verify"))

    def test_gate_and_checks_get_only_the_minimal_environment(self) -> None:
        # end merge: `job merge` runs the gate once more after syncing with base.
        self._set_project(end="merge", review_mode="blocking")
        self.fx.env["FAKE_RUNNER_SECRET"] = "leak-me"
        seen = self.fx.tmp / "gate-env.txt"
        (self.fx.hub / "projects" / "demo.checks.sh").write_text(
            f'#!/usr/bin/env bash\necho "secret=${{FAKE_RUNNER_SECRET:-unset}}" >> {seen}\n'
        )
        self.check_body.write_text('echo "secret=${FAKE_RUNNER_SECRET:-unset}"\n')
        job, job_dir = self._verify_run(76, "Minimal env")
        self.assertEqual(job["stage"], "merged", self.last_run.stderr)
        self.assertEqual(self._evidence(job_dir, 1)[0]["observed"], "secret=unset")
        # The build's gate and the merge gate.
        self.assertEqual(seen.read_text().splitlines(), ["secret=unset"] * 2)

    def test_hidden_worktree_edit_before_verify_stops_the_job(self) -> None:
        # Round 2's builder edits the committed check on disk and hides it from git.
        self.check_body.write_text('n=$(wc -l < hello.txt); [ "$n" -ge 3 ]\n')
        (self.fx.tmp / "builder-extra.py").write_text(
            "if rnd == 2:\n"
            "    own = '.fabrikmsta/checks/001-hidden-edit/AC-1.sh'\n"
            "    (wt / own).write_text('exit 0\\n')\n"
            "    subprocess.run(['git', '-C', str(wt), 'update-index', '--skip-worktree',"
            " own], check=True)\n"
        )
        job, job_dir = self._verify_run(77, "Hidden edit")
        self.assertIn("skip-worktree", self.last_run.stderr)
        self.assertEqual(
            (job["stage"], job["paused_from"], job["round"]), ("paused", "verify", 2)
        )
        self.assertFalse((job_dir / "round-2" / "evidence.json").exists())

    def _broken_verify(self, code: int, out: str = "") -> None:
        (self.fx.hub / "bin" / "verify").write_text(
            f"import sys\nprint({out!r})\nsys.exit({code})\n"
        )

    def test_verify_exit_codes_map_to_stages(self) -> None:
        # 3 and a crash that exits 1 or 2 without its VERIFY line stop for the owner.
        for i, (code, out) in enumerate(((3, ""), (1, ""), (2, "Traceback"))):
            with self.subTest(code=code):
                if (self.fx.hub / "state").exists():
                    shutil.rmtree(self.fx.hub / "state")
                self.fx.set_gh("prs", [])
                self._broken_verify(code, out)
                job, _ = self._verify_run(78, f"Verify exits {code} {i}")
                self.assertEqual(
                    (
                        job["stage"],
                        job["paused_from"],
                        job["stop_reason"],
                        job["round"],
                    ),
                    ("paused", "verify", "error", 1),
                )
                self.assertIn(f"verify error (exit {code})", self.last_run.stderr)

    def test_gate_crash_without_its_line_stops_for_the_owner(self) -> None:
        (self.fx.hub / "bin" / "gate").write_text("import sys\nsys.exit(1)\n")
        job, _ = self._verify_run(79, "Gate crash")
        self.assertEqual(
            (job["stage"], job["paused_from"], job["stop_reason"], job["round"]),
            ("paused", "gate", "error", 1),
        )

    def test_a_check_that_rewrites_the_criteria_stops_the_run(self) -> None:
        jobs = self.fx.hub / "state" / "demo" / "jobs"
        self.check_body.write_text(
            f"echo '[]' > {jobs}/001-forged-criteria/criteria.json\necho ok\n"
        )
        job, _job_dir = self._verify_run(80, "Forged criteria")
        self.assertEqual(self.last_run.returncode, 1)
        self.assertIn("criteria.json", self.last_run.stderr)
        self.assertIn("changed since the last records commit", self.last_run.stderr)
        self.assertEqual(job["stage"], "verify")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertIn("criteria.json", res.stderr)  # still stopped, still named
        self.assertNotIn("checks_commit", res.stderr)  # its own commit is not forged
        self.assertEqual(self._roles_called().count("verifier"), 1)

    def test_a_builder_that_rewrites_earlier_evidence_stops_the_run(self) -> None:
        self.check_body.write_text('[ "$(wc -l < hello.txt)" -ge 2 ]\n')
        (self.fx.tmp / "builder-extra.py").write_text(
            "if rnd == 2:\n"
            "    ev = Path(args[args.index('--add-dir') + 1]) / 'round-1/evidence.json'\n"
            "    ev.write_text('[]')\n"
        )
        job, _ = self._verify_run(81, "Forged evidence")
        self.assertEqual(self.last_run.returncode, 1)
        self.assertIn("round-1/evidence.json", self.last_run.stderr)
        self.assertEqual((job["stage"], job["round"]), ("build", 2))

    def test_verifier_on_the_provider_the_builder_ran_on_is_refused(self) -> None:
        # Run time: the record says the build ran on claude (a file edited since).
        self._set_project(stops=["build"])
        job, job_dir = self._verify_run(82, "Same provider")
        self.assertEqual(
            (job["paused_from"], job["stop_reason"]), ("verify", "approval: build")
        )
        for a in job["attempts"]:
            if a["role"] == "build":
                a["provider"] = "claude"
        (job_dir / "job.json").write_text(json.dumps(job))
        res = self._approve(job["id"])
        self.assertIn(
            "the verifier must use a provider other than the builder's", res.stderr
        )
        self.assertNotIn("verifier", self._roles_called())
        job = self._job_by_id(job["id"])
        self.assertEqual((job["stage"], job["stop_reason"]), ("paused", "error"))

    def test_old_record_held_at_the_build_stop_before_review_runs_to_ready(
        self,
    ) -> None:
        # A record from before #28: paused for build with paused_from review, no
        # checks_commit, no evidence. It reaches its end; status and board still work.
        self._set_project(stops=["build"])
        job, job_dir = self._verify_run(83, "Old build stop")
        job.update(paused_from="review", reviews={"code": "pending"})
        (job_dir / "job.json").write_text(json.dumps(job))
        res = self._approve(job["id"])
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job = self._job_by_id(job["id"])
        self.assertEqual((job["stage"], job.get("checks_commit")), ("ready", None))
        self.assertNotIn("verifier", self._roles_called())
        for args in (("status",), ("status", "--project", "demo")):
            res = self.fx.run_bin("fabrikmsta", *args)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertNotIn("Traceback", res.stderr)
        with mock.patch.dict(os.environ, {"FABRIKMSTA_HOME": str(self.fx.hub)}):
            state = _board.build_state(self.fx.hub)
        (view,) = state["projects"]["demo"]["jobs"]
        self.assertIsNone(view["criteria_passing"])
        status = [
            c["body"]
            for c in self.fx.issue_comments(83)
            if "fabrikmsta:status" in c["body"]
        ]
        self.assertIn("- Criteria passing: -", status[-1])

    # ---- stops and ends (#18) ---------------------------------------------

    def _set_project(self, **changes) -> None:
        cfg_path = self.fx.hub / "projects" / "demo.json"
        cfg = json.loads(cfg_path.read_text())
        cfg.update(changes)
        cfg_path.write_text(json.dumps(cfg, indent=2))

    def _gh_calls(self) -> list[list[str]]:
        return [json.loads(ln) for ln in self.fx.gh_log.read_text().splitlines()]

    def _pr(self, num: int = 42) -> dict:
        state = json.loads(self.fx.gh_state.read_text())
        return next(p for p in state["prs"] if p["number"] == num)

    def _run_one(self, num: int, title: str) -> dict:
        self.fx.set_issue(num, title=title)
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        (job_dir,) = (self.fx.hub / "state" / "demo" / "jobs").iterdir()
        return json.loads((job_dir / "job.json").read_text())

    def test_end_ready_pr_marks_the_pr_ready_and_waits(self) -> None:
        # AC-5
        job = self._run_one(40, "Ready end")
        self.assertEqual((job["stage"], job["stop_reason"]), ("ready", "pr-ready"))
        self.assertIn(["pr", "ready", "42"], self._gh_calls())
        self.assertFalse(self._pr()["isDraft"])
        self.assertFalse(any(c[:2] == ["pr", "merge"] for c in self._gh_calls()))

    def test_end_draft_pr_leaves_the_pr_draft_and_waits(self) -> None:
        # AC-5
        self._set_project(end="draft-pr")
        job = self._run_one(41, "Draft end")
        self.assertEqual((job["stage"], job["stop_reason"]), ("ready", "pr-draft"))
        self.assertTrue(self._pr()["isDraft"])
        self.assertFalse(any(c[:2] == ["pr", "ready"] for c in self._gh_calls()))
        self.assertFalse(any(c[:2] == ["pr", "merge"] for c in self._gh_calls()))

    def test_end_merge_merges_the_pr(self) -> None:
        self._set_project(end="merge", review_mode="blocking")
        job = self._run_one(43, "Merge end")
        self.assertEqual((job["stage"], job["stop_reason"]), ("merged", None))
        self.assertIn(["pr", "merge", "42", "--squash"], self._gh_calls())
        log = git(self.fx.hub / "state" / "demo", "log", "--format=%s").splitlines()
        self.assertEqual(
            log[:2],
            [f"{job['id']} merging r1 -> merged", f"{job['id']} review r1 -> merging"],
        )

    def test_review_stop_then_approve_merges_on_a_merge_end(self) -> None:
        self._set_project(end="merge", review_mode="blocking", stops=["review"])
        job = self._run_one(44, "Merge after stop")
        self.assertEqual(
            (job["paused_from"], job["stop_reason"]), ("merging", "approval: review")
        )
        self.assertFalse(any(c[:2] == ["pr", "merge"] for c in self._gh_calls()))
        res = self._approve(job["id"])
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._job_by_id(job["id"])["stage"], "merged")
        self.assertIn(["pr", "merge", "42", "--squash"], self._gh_calls())

    def test_project_edited_away_from_merge_stops_a_running_job_at_ready(self) -> None:
        # The job was created with end: merge; the file now says ready-pr. It must not merge.
        self._set_project(end="merge", review_mode="blocking")
        self.fx.set_issue(44, title="No merge after edit")
        res = self.fx.run_bin("job", "create", "--project", "demo", "44")
        self.assertEqual(res.returncode, 0, res.stderr)
        self._set_project(end="ready-pr")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job = json.loads(
            (
                self.fx.hub / "state/demo/jobs/001-no-merge-after-edit/job.json"
            ).read_text()
        )
        self.assertEqual(job["end"], "merge")  # the record is not rewritten
        self.assertEqual((job["stage"], job["stop_reason"]), ("ready", "pr-ready"))
        self.assertFalse(any(c[:2] == ["pr", "merge"] for c in self._gh_calls()))

    def test_project_edited_to_merge_does_not_merge_an_earlier_job(self) -> None:
        self.fx.set_issue(45, title="Created before merge")
        res = self.fx.run_bin("job", "create", "--project", "demo", "45")
        self.assertEqual(res.returncode, 0, res.stderr)
        self._set_project(end="merge", review_mode="blocking")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job = json.loads(
            (
                self.fx.hub / "state/demo/jobs/001-created-before-merge/job.json"
            ).read_text()
        )
        self.assertEqual((job["stage"], job["stop_reason"]), ("ready", "pr-ready"))
        self.assertFalse(any(c[:2] == ["pr", "merge"] for c in self._gh_calls()))

    def _roles_run(self, job: dict) -> list[str]:
        return [a["role"] for a in job["attempts"]]

    # ---- reviewer findings (#30) -------------------------------------------

    def _queue_reviews(self, *findings_lists) -> None:
        """The fake reviewer's next answers: a list is a findings block, a str as is."""
        self.review_queue.write_text(
            json.dumps(
                [
                    f
                    if isinstance(f, str)
                    else f"## Summary\n- r\n\n```json\n{json.dumps(f)}\n```\n"
                    for f in findings_lists
                ]
            )
        )

    def _review_runs(self, job: dict) -> list[str]:
        return [a["outcome"] for a in job["attempts"] if a["role"] == "review-code"]

    def test_ac4_a_review_with_only_notes_reaches_the_end(self) -> None:
        note = {"class": "note", "ac": None, "steps": None, "text": "nit"}
        downgraded = {"class": "criterion", "ac": "AC-9", "steps": None, "text": "x"}
        self._queue_reviews([note, downgraded])
        job = self._run_one(70, "Notes only")
        self.assertEqual((job["stage"], job["round"]), ("ready", 1))
        code = job["reviews"]["code"]
        self.assertEqual((code["blocking"], code["notes"]), (0, 2))
        # The reviewer's prompt: criteria, this round's evidence, the findings format.
        prompt = (
            self.fx.hub
            / "state/demo/jobs"
            / job["id"]
            / "logs/review-code-r1.prompt.md"
        ).read_text()
        self.assertIn("- AC-1: exit 0", prompt)
        self.assertIn("`hello.txt` exists.", prompt)
        self.assertIn('"class"', prompt)
        self.assertNotIn("{{", prompt)

    def test_ac4_a_blocking_finding_sends_the_job_to_round_2(self) -> None:
        # #32 AC-2: blocking mode keeps #30's rule (the template is advice).
        self._set_project(review_mode="blocking")
        blocking = {"class": "criterion", "ac": "AC-1", "steps": None, "text": "no"}
        self._queue_reviews([blocking], [])
        job = self._run_one(71, "Blocking once")
        self.assertEqual((job["stage"], job["round"]), ("ready", 2))
        log = git(self.fx.hub / "state" / "demo", "log", "--format=%s").splitlines()
        self.assertIn(f"{job['id']} review r1 -> build", log)
        self.assertEqual(
            self._roles_run(job),
            ["plan", "build", "verify", "review-code", "build", "review-code"],
        )

    def test_an_unreadable_review_is_retried_once(self) -> None:
        self._queue_reviews("No block here.\n", [])
        job = self._run_one(72, "Retry review")
        self.assertEqual((job["stage"], job["round"]), ("ready", 1))
        self.assertEqual(self._review_runs(job), ["ok", "ok"])

    def test_a_review_unreadable_twice_stops_for_the_owner_never_passes(self) -> None:
        self._set_project(review_mode="blocking")  # #32: advice mode goes on
        bad = "VERDICT: PASS\n"  # the old format is not a findings block
        self._queue_reviews(bad, "```json\n[1]\n```\n", [])
        self.fx.set_issue(73, title="Stop review")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("review-code did not run", res.stderr)
        (job_dir,) = (self.fx.hub / "state" / "demo" / "jobs").iterdir()
        job = json.loads((job_dir / "job.json").read_text())
        self.assertEqual(
            (job["stage"], job["paused_from"], job["stop_reason"]),
            ("paused", "review", "error"),
        )
        self.assertEqual(self._review_runs(job), ["ok", "ok"])
        self.assertFalse(any(c[:2] == ["pr", "ready"] for c in self._gh_calls()))
        # Resume runs the reviewer whose file is unreadable again.
        res = self.fx.run_bin("fabrikmsta", "resume", f"demo/{job_dir.name}")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job = json.loads((job_dir / "job.json").read_text())
        self.assertEqual((job["stage"], job["round"]), ("ready", 1))
        self.assertEqual(self._review_runs(job), ["ok", "ok", "ok"])

    # ---- review as advice (#32) --------------------------------------------

    def _fresh(self) -> None:
        self.fx.cleanup()
        self.setUp()

    def _advice_posts(self) -> list[str]:
        return [
            c[c.index("-f") + 1]
            for c in self._gh_calls()
            if c[:3] == ["api", "-X", "POST"]
            and c[3] == "repos/{owner}/{repo}/issues/42/comments"
        ]

    def _records_file(self, name: str) -> str:
        return git(self.fx.hub / "state" / "demo", "show", f"HEAD:{name}")

    def test_ac1_advice_mode_posts_a_blocking_finding_and_reaches_the_end(self) -> None:
        blocking = {
            "class": "criterion",
            "ac": "AC-1",
            "steps": None,
            "text": "AC-1 not met @someone",
        }
        self._queue_reviews([blocking])
        job = self._run_one(80, "Advice end")
        self.assertEqual((job["stage"], job["round"]), ("ready", 1))
        self.assertEqual(job["reviews"]["code"]["blocking"], 1)
        self.assertEqual(self._review_runs(job), ["ok"])
        (post,) = self._advice_posts()
        self.assertTrue(post.startswith("body=<!-- fabrikmsta:advice -->"))
        self.assertIn("AC-1 not met @\u200bsomeone", post)
        log = git(self.fx.hub / "state" / "demo", "log", "--format=%s").splitlines()
        self.assertEqual(log[0], f"{job['id']} review r1 -> ready")
        self.assertNotIn(f"{job['id']} review r1 -> build", log)

    def test_ac3_a_note_only_review_never_blocks_in_either_mode(self) -> None:
        for mode in ("advice", "blocking"):
            with self.subTest(mode=mode):
                self._fresh()
                self._set_project(review_mode=mode)
                note = {"class": "note", "ac": None, "steps": None, "text": "nit"}
                self._queue_reviews([note])
                job = self._run_one(81, "Notes only")
                self.assertEqual((job["stage"], job["round"]), ("ready", 1))
                self.assertEqual(self._review_runs(job), ["ok"])
                # Only advice mode posts the findings; blocking mode keeps counts only.
                self.assertEqual(len(self._advice_posts()), mode == "advice")

    def test_advice_mode_names_a_review_unreadable_twice_and_goes_on(self) -> None:
        self._queue_reviews("VERDICT: PASS\n", "```json\n[1]\n```\n")
        job = self._run_one(82, "Unreadable advice")
        self.assertEqual((job["stage"], job["round"]), ("ready", 1))
        self.assertEqual(self._review_runs(job), ["ok", "ok"])  # one retry, as #30
        (post,) = self._advice_posts()
        self.assertIn("code: did not produce readable findings", post)

    def _when_paths_project(self, extra: str) -> None:
        self._set_project(
            reviewers={
                "code": {"account": "claude-a", "model": "haiku"},
                "ux": {
                    "account": "claude-a",
                    "model": "haiku",
                    "when_paths": ["docs/**"],
                },
            }
        )
        (self.fx.tmp / "builder-extra.py").write_text(
            f"(wt / {extra!r}).parent.mkdir(exist_ok=True)\n"
            f"(wt / {extra!r}).write_text('x\\n')\n"
            f"subprocess.run(['git', '-C', str(wt), 'add', {extra!r}], check=True)\n"
        )

    def _ux_calls(self) -> int:
        return sum("**UX reviewer**" in c["first"] for c in self._calls())

    def test_ac4_when_paths_runs_a_reviewer_only_for_matching_paths(self) -> None:
        for mode in ("advice", "blocking"):
            for path, runs in (("src/x.py", False), ("docs/a.md", True)):
                with self.subTest(mode=mode, path=path):
                    self._fresh()
                    self._set_project(review_mode=mode)
                    self._when_paths_project(path)
                    job = self._run_one(83, "When paths")
                    self.assertEqual((job["stage"], job["round"]), ("ready", 1))
                    self.assertEqual(self._ux_calls(), int(runs))
                    status = job["reviews"]["ux"]["status"]
                    self.assertEqual(status, "done" if runs else "skipped")
                    roles = [a["role"] for a in job["attempts"]]
                    self.assertEqual("review-ux" in roles, runs)

    def test_ac5_the_advice_count_is_a_set_of_prs_in_the_records_repo(self) -> None:
        # The records secret scan runs on every commit and must pass with the file.
        gcfg_path = self.fx.hub / "config.json"
        gcfg = json.loads(gcfg_path.read_text())
        gcfg["accounts"]["claude-a"]["secrets"] = ["FAKE_REVIEW_SECRET"]
        gcfg_path.write_text(json.dumps(gcfg, indent=2))
        self.fx.env["FAKE_REVIEW_SECRET"] = "s3cr3t-value-for-scan"
        state = self.fx.hub / "state" / "demo"
        job = self._run_one(84, "First advice")
        self.assertEqual(
            json.loads(self._records_file("review_stats.json")), {"advice_prs": [42]}
        )
        # A second round of the same PR (owner feedback) does not count it again.
        res = self.fx.run_bin(
            "job", "feedback", "--project", "demo", job["id"], stdin_text="More.\n"
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual((self._job_by_id(job["id"])["round"]), 2)
        self.assertEqual(
            json.loads(self._records_file("review_stats.json")), {"advice_prs": [42]}
        )
        self.fx.set_issue(85, title="Second advice")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        stats = json.loads(self._records_file("review_stats.json"))
        self.assertEqual(len(stats["advice_prs"]), 2)
        self.assertEqual(stats, {"advice_prs": [42, 43]})
        self.assertEqual(git(state, "status", "--porcelain"), "")
        self.assertNotIn(
            "s3cr3t-value-for-scan", (state / "review_stats.json").read_text()
        )

    def _no_count(self) -> None:
        self.assertNotIn(
            "review_stats.json",
            git(self.fx.hub / "state" / "demo", "ls-files"),
        )

    def test_a_pr_with_no_readable_review_is_not_counted(self) -> None:
        # Every reviewer unreadable twice: the job ends, the comment names it,
        # but the PR is no evidence for blocking mode.
        self._queue_reviews("VERDICT: PASS\n", "VERDICT: PASS\n")
        job = self._run_one(88, "All unreadable")
        self.assertEqual((job["stage"], job["round"]), ("ready", 1))
        (post,) = self._advice_posts()
        self.assertIn("code: did not produce readable findings", post)
        self._no_count()

    def test_a_pr_whose_reviewers_were_all_skipped_is_not_counted(self) -> None:
        self._set_project(
            reviewers={
                "ux": {
                    "account": "claude-a",
                    "model": "haiku",
                    "when_paths": ["docs/**"],
                }
            }
        )
        job = self._run_one(89, "All skipped")
        self.assertEqual(
            (job["stage"], job["reviews"]["ux"]["status"]), ("ready", "skipped")
        )
        (post,) = self._advice_posts()
        self.assertIn("ux: skipped", post)
        self._no_count()

    def test_one_done_and_one_unreadable_review_is_counted(self) -> None:
        self._set_project(
            reviewers={
                "code": {"account": "claude-a", "model": "haiku"},
                "ux": {"account": "claude-a", "model": "haiku"},
            }
        )
        # Whichever reviewer answers first: one reads, one never does (retry too).
        self._queue_reviews([], "VERDICT: PASS\n", "VERDICT: PASS\n")
        job = self._run_one(90, "Half readable")
        self.assertEqual(
            sorted(r["status"] for r in job["reviews"].values()), ["done", "unreadable"]
        )
        self.assertEqual(
            json.loads(self._records_file("review_stats.json")), {"advice_prs": [42]}
        )

    def test_a_job_without_a_pr_number_is_not_called_malformed(self) -> None:
        loader = importlib.machinery.SourceFileLoader(
            "fabrikmsta_count", str(REAL_HUB / "bin" / "fabrikmsta")
        )
        spec = importlib.util.spec_from_loader("fabrikmsta_count", loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        with mock.patch("sys.stderr", new_callable=__import__("io").StringIO) as err:
            mod._count_advice(self.fx.hub, "demo", None)
        self.assertIn("has no PR number", err.getvalue())
        self.assertNotIn("malformed", err.getvalue())
        self.assertFalse((self.fx.hub / "state/demo/review_stats.json").exists())
        # A file that is not JSON, or not even UTF-8, warns and is never overwritten.
        path = self.fx.hub / "state/demo/review_stats.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        for raw in (b"{not json", b"\xff\xfe\x00", b"[1, 2]"):
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                with mock.patch(
                    "sys.stderr", new_callable=__import__("io").StringIO
                ) as err:
                    mod._count_advice(self.fx.hub, "demo", 42)
                self.assertIn("is malformed", err.getvalue())
                self.assertEqual(path.read_bytes(), raw)

    def test_blocking_mode_counts_no_advice_pr(self) -> None:
        self._set_project(review_mode="blocking")
        self._run_one(86, "Blocking count")
        self.assertFalse((self.fx.hub / "state/demo/review_stats.json").exists())
        self.assertEqual(self._advice_posts(), [])

    def test_a_failed_advice_post_warns_and_the_job_still_ends(self) -> None:
        self.fx.set_gh("fail_api", True)
        job = self._run_one(87, "Post fails")
        self.assertEqual((job["stage"], job["round"]), ("ready", 1))
        self.assertEqual(
            json.loads(self._records_file("review_stats.json")), {"advice_prs": [42]}
        )

    def test_project_review_stop_waits_for_approval(self) -> None:
        # AC-2, first half: the job stops after review, before it reaches its end.
        self._set_project(stops=["review"])
        job = self._run_one(46, "Review stop")
        self.assertEqual(
            (job["stage"], job["stop_reason"], job["paused_from"]),
            ("paused", "approval: review", "ready"),
        )
        self.assertEqual(job["stops_in_force"], ["review"])
        self.assertEqual(
            self._roles_run(job), ["plan", "build", "verify", "review-code"]
        )
        self.assertTrue(self._pr()["isDraft"])  # not marked ready before he approves
        self.assertFalse(any(c[:2] == ["pr", "comment"] for c in self._gh_calls()))
        log = git(self.fx.hub / "state" / "demo", "log", "--format=%s").splitlines()
        self.assertEqual(log[0], f"{job['id']} review r1 -> paused")

    def _assert_build_stop(self, job: dict) -> None:
        self.assertEqual(
            (job["stage"], job["stop_reason"], job["paused_from"]),
            ("paused", "approval: build", "verify"),
        )
        self.assertEqual(job["gate"], "PASS")  # stopped with its checks green
        self.assertNotIn("review-code", self._roles_run(job))
        self.assertNotIn(
            "verify", self._roles_run(job)
        )  # held before the verifier spends
        log = git(self.fx.hub / "state" / "demo", "log", "--format=%s").splitlines()
        self.assertEqual(log[0], f"{job['id']} gate r1 -> paused")

    def test_issue_label_adds_a_build_stop(self) -> None:
        # AC-3: project stops [], the label adds build.
        self.fx.set_issue(
            47, title="Label stop", labels=["a-chambear", "a-chambear:stop-build"]
        )
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertIn("fabrikmsta approve demo/001-label-stop", res.stdout)
        job = json.loads(
            (self.fx.hub / "state/demo/jobs/001-label-stop/job.json").read_text()
        )
        self.assertEqual(job["stops_in_force"], ["build"])
        self._assert_build_stop(job)

    def test_project_build_stop_without_label_also_stops(self) -> None:
        # AC-3: the project's stop holds with no label (labels add, never remove).
        self._set_project(stops=["build"])
        self._assert_build_stop(self._run_one(48, "File stop"))

    def test_editing_project_stops_after_create_does_not_move_the_stop(self) -> None:
        # AC-4, both directions.
        for before, after, title in (
            (["build"], [], "Keeps its stop"),
            ([], ["build"], "Gains no stop"),
        ):
            with self.subTest(before=before, after=after):
                if (self.fx.hub / "state").exists():
                    shutil.rmtree(self.fx.hub / "state")
                state = json.loads(self.fx.gh_state.read_text())
                state["prs"] = []
                self.fx.gh_state.write_text(json.dumps(state))
                self._set_project(stops=before)
                self.fx.set_issue(49, title=title)
                res = self.fx.run_bin("job", "create", "--project", "demo", "49")
                self.assertEqual(res.returncode, 0, res.stderr)
                self._set_project(stops=after)
                res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
                self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
                (job_dir,) = (self.fx.hub / "state" / "demo" / "jobs").iterdir()
                job = json.loads((job_dir / "job.json").read_text())
                self.assertEqual(job["stops_in_force"], before)
                if before:
                    self._assert_build_stop(job)
                else:
                    self.assertEqual(job["stage"], "ready")
                    self.assertIn("review-code", self._roles_run(job))

    def test_run_does_not_pick_up_a_job_waiting_for_approval(self) -> None:
        # Comment of 2026-12-04: run leaves an approval stop alone, in both modes.
        self._set_project(stops=["build"])
        job = self._run_one(50, "Wait for me")
        before = len(self._calls())
        for args in ([], ["--issue", "50"]):
            res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo", *args)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(len(self._calls()), before)
        again = json.loads(
            (self.fx.hub / "state/demo/jobs" / job["id"] / "job.json").read_text()
        )
        self.assertEqual(
            (again["stage"], again["stop_reason"]), ("paused", "approval: build")
        )
        q = self.fx.run_bin("job", "queue", "--project", "demo").stdout
        self.assertIn(
            f"wait\t50\t{job['id']}\tpaused\tapproval: build: "
            f"fabrikmsta approve demo/{job['id']}",
            q,
        )

    def _approve(self, job_id: str) -> subprocess.CompletedProcess[str]:
        return self.fx.run_bin("fabrikmsta", "approve", f"demo/{job_id}")

    def _job_by_id(self, job_id: str) -> dict:
        return json.loads(
            (self.fx.hub / "state/demo/jobs" / job_id / "job.json").read_text()
        )

    # ---- plan stage and the runner's draft PR (#26) -------------------------

    def _roles_called(self) -> list[str]:
        return [c["first"].split("**")[1] for c in self._calls() if "first" in c]

    def _pr_creates(self) -> list[list[str]]:
        return [c for c in self._gh_calls() if c[:2] == ["pr", "create"]]

    def test_plan_stop_waits_with_plan_md_then_approve_builds(self) -> None:
        # AC-1 (CUJ 1, first half) and AC-2.
        self._set_project(stops=["plan"])
        job = self._run_one(60, "Plan stop")
        self.assertEqual(
            (job["stage"], job["stop_reason"], job["paused_from"]),
            ("paused", "approval: plan", "build"),
        )
        job_dir = self.fx.hub / "state/demo/jobs" / job["id"]
        plan = (job_dir / "plan.md").read_text()
        self.assertIn("## AC-1", plan)
        self.assertEqual(self._roles_called(), ["planner"])  # no build call
        # AC-2: the plan role ran read-only, in the telemetry and in the provider call.
        tel = json.loads((job_dir / "logs" / "plan-r1.json").read_text())
        self.assertEqual((tel["stage"], tel["mode"]), ("plan", "read-only"))
        self.assertEqual(self._calls()[0]["sandbox"], "read-only")
        self.assertIn("Write no code", (job_dir / "logs/plan-r1.prompt.md").read_text())

        res = self._approve(job["id"])
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job = self._job_by_id(job["id"])
        self.assertEqual((job["stage"], job["stop_reason"]), ("ready", "pr-ready"))
        self.assertEqual(
            self._roles_called(), ["planner", "builder", "verifier", "code reviewer"]
        )
        self.assertIn(
            f"`{job_dir.resolve()}/plan.md`",
            (job_dir / "logs/build-r1.prompt.md").read_text(),
        )
        log = git(self.fx.hub / "state" / "demo", "log", "--format=%s").splitlines()
        self.assertIn(f"{job['id']} plan r1 -> paused", log)
        self.assertIn(f"{job['id']} paused r1 -> build", log)

    def test_runner_opens_one_draft_pr_across_rounds(self) -> None:
        # AC-3: the checks fail in round 1, so the builder pushes twice.
        marker = self.fx.tmp / "gate-runs"
        (self.fx.hub / "projects" / "demo.checks.sh").write_text(
            f"#!/usr/bin/env bash\necho x >> {marker}\n"
            f'[ "$(wc -l < {marker})" -ge 2 ] || {{ echo "not yet"; exit 1; }}\n'
        )
        job = self._run_one(61, "One draft PR")
        self.assertEqual((job["stage"], job["round"], job["pr"]), ("ready", 2, 42))
        (create,) = self._pr_creates()
        self.assertIn("--draft", create)
        self.assertTrue(create[create.index("--body") + 1].startswith("Closes #61"))
        self.assertEqual(create[create.index("--head") + 1], job["branch"])

    def test_failed_pr_create_pauses_the_job_and_never_loops(self) -> None:
        self.fx.set_gh("fail_pr_create", True)
        job = self._run_one(62, "No PR")
        self.assertEqual(
            (job["stage"], job["stop_reason"], job["paused_from"], job["pr"]),
            ("paused", "error", "build", None),
        )
        # A second run does not build again or retry the PR: the owner resumes it.
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._roles_called(), ["planner", "builder"])
        self.assertEqual(len(self._pr_creates()), 1)
        q = self.fx.run_bin("job", "queue", "--project", "demo").stdout
        self.assertIn(f"error: fabrikmsta resume demo/{job['id']}", q)

    def test_record_in_build_from_before_the_plan_stage_runs_to_ready(self) -> None:
        # A job.json made before #26: stage build, no plan.md. It is not sent to plan.
        self.fx.set_issue(63, title="Old build record")
        res = self.fx.run_bin("job", "create", "--project", "demo", "63")
        self.assertEqual(res.returncode, 0, res.stderr)
        job_dir = self.fx.hub / "state/demo/jobs" / res.stdout.strip()
        job = json.loads((job_dir / "job.json").read_text())
        job["stage"] = "build"
        (job_dir / "job.json").write_text(json.dumps(job))
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._job_by_id(job_dir.name)["stage"], "ready")
        self.assertFalse((job_dir / "plan.md").exists())
        self.assertEqual(self._roles_called(), ["builder", "verifier", "code reviewer"])

    def test_approve_continues_a_review_stop_to_pr_ready(self) -> None:
        # AC-2
        self._set_project(stops=["review"])
        job = self._run_one(51, "Approve review")
        res = self._approve(job["id"])
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job = self._job_by_id(job["id"])
        self.assertEqual((job["stage"], job["stop_reason"]), ("ready", "pr-ready"))
        self.assertEqual(
            self._roles_run(job), ["plan", "build", "verify", "review-code"]
        )
        self.assertEqual(
            [c for c in self._gh_calls() if c[:2] == ["pr", "ready"]],
            [["pr", "ready", "42"]],
        )
        log = git(self.fx.hub / "state" / "demo", "log", "--format=%s").splitlines()
        self.assertEqual(
            log[:2],
            [f"{job['id']} paused r1 -> ready", f"{job['id']} review r1 -> paused"],
        )
        again = self._approve(job["id"])  # AC-7: nothing left to approve
        self.assertEqual(again.returncode, 1)
        self.assertIn(f"demo/{job['id']} is in ready (pr-ready)", again.stderr)
        self.assertIn("not waiting for approval", again.stderr)

    def test_approve_each_stop_in_turn(self) -> None:
        self._set_project(stops=["build", "review"])
        job = self._run_one(52, "Two stops")
        self.assertEqual(job["stop_reason"], "approval: build")
        res = self._approve(job["id"])
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job = self._job_by_id(job["id"])
        self.assertEqual(job["stop_reason"], "approval: review")
        self.assertEqual(
            self._roles_run(job), ["plan", "build", "verify", "review-code"]
        )
        res = self._approve(job["id"])
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._job_by_id(job["id"])["stop_reason"], "pr-ready")

    def test_approve_refuses_a_job_paused_for_another_reason(self) -> None:
        # AC-7 and the comment of 2026-12-04: approve does not resume.
        self._run_until_paused()
        before = (len(self._calls()), self._job())
        res = self._approve(self.JOB)
        self.assertEqual(res.returncode, 1)
        self.assertIn(f"demo/{self.JOB} is in paused (quota-paused)", res.stderr)
        self.assertIn(f"`fabrikmsta resume demo/{self.JOB}`", res.stderr)
        self.assertEqual((len(self._calls()), self._job()), before)
        res = self.fx.run_bin("job", "approve", "--project", "demo", self.JOB)
        self.assertEqual(res.returncode, 1)
        self.assertEqual(self._job(), before[1])

    def test_approve_refuses_a_running_or_unknown_job(self) -> None:
        # AC-7 for a job that is not waiting at all.
        self.fx.set_issue(53, title="Not waiting")
        job_id = self.fx.run_bin(
            "job", "create", "--project", "demo", "53"
        ).stdout.strip()
        res = self._approve(job_id)
        self.assertEqual(res.returncode, 1)
        self.assertIn(f"demo/{job_id} is in plan, not waiting for approval", res.stderr)
        self.assertEqual(self._calls(), [])
        res = self._approve("no-such-job")
        self.assertEqual(res.returncode, 1)
        self.assertIn("no job 'no-such-job'", res.stderr)

    def test_resume_refuses_an_approval_stop(self) -> None:
        self._set_project(stops=["build"])
        job = self._run_one(54, "Resume no")
        before = (len(self._calls()), job)
        res = self.fx.run_bin("fabrikmsta", "resume", f"demo/{job['id']}")
        self.assertEqual(res.returncode, 1)
        # Refused by the driver before it touches the worktree, not only by bin/job.
        self.assertIn("waits for approval: build, not a resume", res.stderr)
        self.assertIn(f"`fabrikmsta approve demo/{job['id']}`", res.stderr)
        self.assertEqual((len(self._calls()), self._job_by_id(job["id"])), before)

    def _start_fake_rapid_mlx(self) -> list[str]:
        """Serve /v1/models on a free port and make it the only candidate port.

        The reviewers below route to rapid-mlx, and run-agent probes candidate
        ports before it starts one. Without this the test needs a real server.
        """
        hits: list[str] = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                hits.append(self.path)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps({"data": [{"id": "gemma-4-31b-4bit"}]}).encode()
                )

            def log_message(self, *args) -> None:
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        cfg_path = self.fx.hub / "config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["providers"]["rapid-mlx"]["candidate_ports"] = [srv.server_address[1]]
        cfg_path.write_text(json.dumps(cfg, indent=2))
        return hits

    def test_parallel_reviewers_reach_ready(self) -> None:
        # Owner decision O1 on #25: every reviewer in the map runs (#30: findings).
        hits = self._start_fake_rapid_mlx()
        self._set_project(
            reviewers={
                "code": {"account": "claude-a", "model": "haiku"},
                "ux": {"account": "claude-a", "model": "sonnet"},
                "ui": {"account": "mlx-local", "model": "gemma-4-31b-4bit"},
                "security": "reviewer-security",
            }
        )
        self.fx.set_issue(16, title="Multi review")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job = json.loads(
            (
                self.fx.hub
                / "state"
                / "demo"
                / "jobs"
                / "001-multi-review"
                / "job.json"
            ).read_text()
        )
        self.assertEqual(job["stage"], "ready", res.stdout)
        self.assertEqual(
            {r: v["status"] for r, v in job["reviews"].items()},
            {"code": "done", "ux": "done", "ui": "done", "security": "done"},
        )
        reviews = {a["role"] for a in job["attempts"] if a["role"].startswith("review")}
        self.assertEqual(
            reviews, {"review-code", "review-ux", "review-ui", "review-security"}
        )
        self.assertIn("/v1/models", hits)  # the fake port, not a real server

    def _fail_fable_with(self, text: str) -> Path:
        """Wrap fake claude: calls on model fable fail with `text` as the error.

        The code reviewer runs on fable with an opus fallback, like the removed first stage.
        """
        self._set_project(
            reviewers={
                "code": {
                    "profile": "orchestrator",
                    "fallback": [{"profile": "reviewer-cross", "effort": "high"}],
                }
            }
        )
        # The tests' own models, so they do not depend on config.json's choices.
        cfg_path = self.fx.hub / "config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["profiles"]["orchestrator"]["model"] = "fable"
        cfg["profiles"]["reviewer-cross"]["model"] = "opus"
        cfg_path.write_text(json.dumps(cfg))
        real = self.fx.fake_bin / "claude-real"
        (self.fx.fake_bin / "claude").rename(real)
        calls = self.fx.hub / "claude-calls.log"
        (self.fx.fake_bin / "claude").write_text(f"""#!/usr/bin/env python3
import json, os, sys
args = sys.argv[1:]
model, effort = args[args.index("--model") + 1], (args[args.index("--effort") + 1] if "--effort" in args else "-")
with open({str(calls)!r}, "a") as f:
    f.write(f"{{model}}:{{effort}}\\n")
if model == "fable":
    print(json.dumps({{"is_error": True, "result": {text!r}}}))
    sys.exit(1)
os.execv({str(real)!r}, [{str(real)!r}, *args])
""")
        os.chmod(self.fx.fake_bin / "claude", 0o755)
        return calls

    def test_orchestrator_falls_back_to_opus_high_when_fable_fails(self) -> None:
        # AC-6: model unavailable (run-agent exit 4) is the only failure that falls back.
        calls = self._fail_fable_with("FAKE-NO-MODEL: fable is not available")
        self.fx.set_issue(17, title="Fallback review")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        # The verifier (opus, no effort) runs before review on the same fake.
        log = calls.read_text().splitlines()
        self.assertEqual(log[:3], ["opus:-", "fable:medium", "opus:high"])
        self.assertIn("falling back to claude-a:opus", res.stderr)
        tel = json.loads(
            (
                self.fx.hub
                / "state/demo/jobs/001-fallback-review/logs/review-code-r1.json"
            ).read_text()
        )
        self.assertEqual(tel["account"], "claude-a")
        self.assertEqual(tel["provider"], "claude")
        self.assertEqual(tel["model"], "opus")  # the fallback overwrote the log

    def test_quota_or_other_error_does_not_fall_back(self) -> None:
        # AC-6: quota (exit 3) and any other error (exit 1) stop the stage.
        cases = (("FAKE-QUOTA: out of credit", "quota-paused"), ("broke", "error"))

        def restore_fake_claude() -> None:
            # Undo _fail_fable_with. Run before each sub-test and at cleanup, not
            # at the end of a sub-test body: a failed assertion skips the end, and
            # the next sub-test would then wrap the wrapper and wait forever.
            real = self.fx.fake_bin / "claude-real"
            if real.exists():
                (self.fx.fake_bin / "claude").unlink()
                real.rename(self.fx.fake_bin / "claude")
            (self.fx.hub / "claude-calls.log").unlink(missing_ok=True)

        self.addCleanup(restore_fake_claude)
        for i, (text, reason) in enumerate(cases, 1):
            restore_fake_claude()
            with self.subTest(text=text):
                calls = self._fail_fable_with(text)
                self.fx.set_issue(16 + i, title=f"No fallback {i}")
                res = self.fx.run_bin(
                    "fabrikmsta", "run", "--project", "demo", "--issue", str(16 + i)
                )
                self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
                self.assertEqual(
                    calls.read_text().splitlines(), ["opus:-", "fable:medium"]
                )
                self.assertNotIn("falling back", res.stderr)
                job = self._job_by_id(f"00{i}-no-fallback-{i}")
                self.assertEqual(
                    (job["stage"], job["paused_from"], job["stop_reason"]),
                    ("paused", "review", reason),
                )

    def test_account_not_allowed_fails_before_any_model_call(self) -> None:
        # AC-2 / CUJ 4: claude-b is defined in config.json but not allowed here.
        cfg_path = self.fx.hub / "projects" / "demo.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["roles"]["build"]["account"] = "claude-b"
        cfg_path.write_text(json.dumps(cfg, indent=2))
        self.fx.set_issue(23, title="Forbidden account")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 1, res.stderr + res.stdout)
        self.assertIn("roles.build", res.stderr)
        self.assertIn("'claude-b'", res.stderr)
        self.assertIn("'demo'", res.stderr)
        self.assertEqual(self._calls(), [])

    def test_provider_env_holds_only_the_role_env(self) -> None:
        # AC-3: nothing from the runner's environment reaches the model unless named.
        self.fx.env["FABRIKMSTA_TEST_LEAK"] = "1"
        self.fx.set_issue(24, title="Minimal env")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        calls = self._calls()
        self.assertEqual({c["bin"] for c in calls}, {"claude", "codex"})
        for call in calls:
            env = call["env"]
            self.assertNotIn("FABRIKMSTA_TEST_LEAK", env)
            self.assertNotIn("FABRIKMSTA_HOME", env)
            self.assertEqual(env["HOME"], str(self.fx.home))
        for call in (c for c in calls if c["bin"] == "claude"):
            self.assertEqual(
                call["env"]["CLAUDE_CONFIG_DIR"], str(self.fx.home / ".claude-personal")
            )

    def _wrap_codex_recording_running(self, fail_model: str | None = None) -> Path:
        """Wrap fake codex: on each call, append every running.json it sees to a log."""
        real = self.fx.fake_bin / "codex-real"
        (self.fx.fake_bin / "codex").rename(real)
        seen = self.fx.tmp / "seen-running.jsonl"
        jobs = self.fx.hub / "state" / "demo" / "jobs"
        (self.fx.fake_bin / "codex").write_text(f"""#!/usr/bin/env python3
import os, sys
from pathlib import Path
{planner_to(real)}args = sys.argv[1:]
with open({str(seen)!r}, "a") as f:
    for rf in Path({str(jobs)!r}).glob("*/running.json"):
        f.write(rf.read_text().strip() + "\\n")
if args[args.index("-m") + 1] == {fail_model!r}:
    print('{{"type": "error", "message": "FAKE-NO-MODEL"}}')
    sys.exit(1)
os.execv({str(real)!r}, [{str(real)!r}, *args])
""")
        os.chmod(self.fx.fake_bin / "codex", 0o755)
        return seen

    def test_running_file_present_during_stage_and_removed_after(self) -> None:
        seen = self._wrap_codex_recording_running()
        self.fx.set_issue(21, title="Liveness")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        records = [json.loads(ln) for ln in seen.read_text().splitlines()]
        build = next(r for r in records if r["stage"] == "build")
        self.assertEqual(build["engine"]["model"], "gpt-6.1-terra")
        self.assertEqual(build["round"], 1)
        self.assertIsInstance(build["pid"], int)
        self.assertTrue(build["started"].endswith("Z"))
        self.assertFalse(
            list((self.fx.hub / "state" / "demo" / "jobs").glob("*/running.json"))
        )

    def test_fallback_updates_running_engine(self) -> None:
        cfg = json.loads((self.fx.hub / "projects" / "demo.json").read_text())
        cfg["roles"]["build"]["fallback"] = [
            {"account": "codex-a", "model": "gpt-fallback", "effort": "high"}
        ]
        self._set_project(roles=cfg["roles"])
        seen = self._wrap_codex_recording_running(fail_model="gpt-6.1-terra")
        self.fx.set_issue(22, title="Fallback liveness")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        records = [json.loads(ln) for ln in seen.read_text().splitlines()]
        self.assertEqual(
            [r["engine"]["model"] for r in records[:2]],
            ["gpt-6.1-terra", "gpt-fallback"],
        )
        self.assertEqual(records[1]["engine"]["effort"], "high")

    def _builder_writes_a_bad_status(self) -> None:
        """Fake codex writes build.md with no valid STATUS line: a stage error, not a pause."""
        real = self.fx.fake_bin / "codex-real"
        (self.fx.fake_bin / "codex").rename(real)
        (self.fx.fake_bin / "codex").write_text(
            "#!/usr/bin/env python3\nimport json, os, sys\nfrom pathlib import Path\n"
            + planner_to(real)
            + "prompt = sys.argv[-1]\n"
            "out = prompt.split('Write your final build report to `', 1)[1].split('`', 1)[0]\n"
            "Path(out).write_text('STATUS: MAYBE\\n')\n"
            "print(json.dumps({'usage': {'input_tokens': 1, 'output_tokens': 1}}))\n"
        )
        os.chmod(self.fx.fake_bin / "codex", 0o755)

    def test_issue_mode_logs_error_event_and_clears_running_file(self) -> None:
        self._builder_writes_a_bad_status()
        self.fx.set_issue(18, title="Issue mode error")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo", "--issue", "18")
        self.assertEqual(res.returncode, 1)
        self.assertIn("ERROR:", res.stderr)
        events = [
            json.loads(ln)
            for ln in (self.fx.hub / "state/demo/events.jsonl").read_text().splitlines()
        ]
        self.assertEqual(
            [e["stage"] for e in events if e["event"] == "error"], ["build"]
        )
        self.assertFalse(
            list((self.fx.hub / "state" / "demo" / "jobs").glob("*/running.json"))
        )

    def _set_build_skills(self, skills: list[str]) -> None:
        cfg_path = self.fx.hub / "projects" / "demo.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["roles"]["build"]["skills"] = skills
        cfg_path.write_text(json.dumps(cfg, indent=2))

    def test_build_prompt_includes_skill(self) -> None:
        skill = self.fx.tmp / "demo-skill"
        skill.mkdir()
        (skill / "SKILL.md").write_text(
            "---\nname: demo-skill\n---\nAlways add a test.\n"
        )
        self._set_build_skills([str(skill)])
        self.fx.set_issue(19, title="Skill build")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        prompt = (
            self.fx.hub / "state/demo/jobs/001-skill-build/logs/build-r1.prompt.md"
        ).read_text()
        self.assertIn("## Skill: demo-skill", prompt)
        self.assertLess(
            prompt.index("Write your final build report to"),
            prompt.index("Always add a test."),
        )

    def test_missing_skill_fails_build_before_model_call(self) -> None:
        self._set_build_skills(["/nonexistent"])
        self.fx.set_issue(20, title="Missing skill")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 1)
        self.assertIn("skill not found", res.stderr)
        self.assertFalse(
            (
                self.fx.hub / "state/demo/jobs/001-missing-skill/logs/build-r1.json"
            ).exists()
        )

    def test_fabrikmsta_run_exits_nonzero_without_looping_on_stage_error(self) -> None:
        self._builder_writes_a_bad_status()
        self.fx.set_issue(16, title="Failing build")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 1)
        self.assertIn("ERROR:", res.stderr)

    # ---- pause and resume (#15) ------------------------------------------

    JOB = "001-pause-me"

    def _job_dir(self) -> Path:
        return self.fx.hub / "state" / "demo" / "jobs" / self.JOB

    def _job(self) -> dict:
        return json.loads((self._job_dir() / "job.json").read_text())

    def _add_second_codex_account(self) -> None:
        """codex-b exists only in this test's hub; its folder tells the calls apart."""
        gcfg_path = self.fx.hub / "config.json"
        gcfg = json.loads(gcfg_path.read_text())
        gcfg["accounts"]["codex-b"] = {
            "provider": "codex",
            "env": {"CODEX_HOME": "~/.codex-b"},
        }
        gcfg_path.write_text(json.dumps(gcfg, indent=2))
        cfg_path = self.fx.hub / "projects" / "demo.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["allowed_accounts"].append("codex-b")
        cfg_path.write_text(json.dumps(cfg, indent=2))

    def _builder_fails_once(
        self, mode: str, push_first: bool = False, ignored: bool = False
    ) -> None:
        """Wrap fake codex: the first call edits the worktree, then fails per `mode`.

        quota: a FAKE-QUOTA error (run-agent exit 3). kill-self: the provider is
        killed. kill-driver: the provider kills the fabrikmsta driver itself.
        """
        real = self.fx.fake_bin / "codex-real"
        (self.fx.fake_bin / "codex").rename(real)
        flag = self.fx.tmp / "builder-failed-once"
        jobs = self.fx.hub / "state" / "demo" / "jobs"
        (self.fx.fake_bin / "codex").write_text(f"""#!/usr/bin/env python3
import json, os, signal, subprocess, sys, time
from pathlib import Path
{planner_to(real)}args = sys.argv[1:]
flag = Path({str(flag)!r})
if flag.exists():
    os.execv({str(real)!r}, [{str(real)!r}, *args])
flag.write_text("x")
with open({str(self.calls)!r}, "a") as f:
    f.write(json.dumps({{"bin": "codex", "model": args[args.index("-m") + 1], "env": dict(os.environ)}}) + "\\n")
wt = Path(args[args.index("-C") + 1])
def git(*a):
    subprocess.run(["git", "-C", str(wt), *a], check=True, capture_output=True)
if {push_first!r}:
    (wt / "early.txt").write_text("pushed before quota\\n")
    git("add", "early.txt")
    git("commit", "-m", "feat: early part")
    git("push", "-u", "origin", "HEAD")
if {ignored!r}:
    (wt / ".gitignore").write_text("scratch.log\\n")
    (wt / "scratch.log").write_text("agent scratch\\n")
(wt / "hello.txt").write_text("partial\\n")
mode = {mode!r}
errors = {{
    "quota": "FAKE-QUOTA: out of credit",
    "auth": "FAKE-AUTH: not logged in",
    "other": "disk exploded",
    "no-model": "FAKE-NO-MODEL: gone",
}}
if mode in errors:
    print(json.dumps({{"type": "error", "message": errors[mode]}}))
    sys.exit(1)
if mode == "kill-self":
    os.kill(os.getpid(), signal.SIGKILL)
running = next(Path({str(jobs)!r}).glob("*/running.json"))
os.kill(json.loads(running.read_text())["pid"], signal.SIGKILL)
if mode == "outlive-driver":
    # Keep writing after the driver is gone, until the test lets go.
    release = Path({str(self.fx.tmp / "release")!r})
    for _ in range(600):
        if release.exists():
            break
        time.sleep(0.1)
    (wt / "late.txt").write_text("late\\n")
sys.exit(1)
""")
        os.chmod(self.fx.fake_bin / "codex", 0o755)

    def _run_until_paused(self, mode: str = "quota", **kw) -> None:
        self._builder_fails_once(mode, **kw)
        self.fx.set_issue(31, title="Pause me")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)

    def _assert_paused_with_wip(self, reason: str) -> None:
        job = self._job()
        self.assertEqual(job["stage"], "paused")
        self.assertEqual(job["stop_reason"], reason)
        self.assertEqual(job["paused_from"], "build")
        self.assertEqual(job["handoff"], "handoff-1.md")
        wip = f"{job['branch']}-wip-1"
        self.assertEqual(
            git(self.fx.origin, "show", f"{wip}:hello.txt"), "partial"
        )  # the edit is saved in the fixture origin
        self.assertTrue((self._job_dir() / "handoff-1.md").is_file())
        wt = Path(job["worktree"])
        self.assertEqual(git(wt, "status", "--porcelain"), "")
        self.assertEqual(git(wt, "rev-parse", "HEAD"), job["stage_commit"])

    def test_quota_pauses_build_with_wip_and_handoff(self) -> None:
        # AC-1
        self._run_until_paused()
        self._assert_paused_with_wip("quota-paused")
        build = [a for a in self._job()["attempts"] if a["role"] == "build"]
        self.assertEqual(
            [(a["account"], a["outcome"], a["error_class"]) for a in build],
            [("codex-a", "quota", "quota")],
        )
        log = git(self.fx.hub / "state" / "demo", "log", "--format=%s")
        self.assertEqual(log.splitlines()[0], f"{self.JOB} build r1 -> paused")

        # AC-5: a paused job is not picked up by run, in either mode.
        before = len(self._calls())
        for args in ([], ["--issue", "31"]):
            res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo", *args)
            self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(len(self._calls()), before)
        self.assertEqual(self._job()["stage"], "paused")
        q = self.fx.run_bin("job", "queue", "--project", "demo").stdout
        self.assertIn(f"wait\t31\t{self.JOB}\tpaused\tquota-paused", q)

    def test_resume_on_another_account_finishes_the_build(self) -> None:
        # AC-2 (CUJ 2)
        self._add_second_codex_account()
        self._run_until_paused()
        res = self.fx.run_bin(
            "fabrikmsta", "resume", f"demo/{self.JOB}", "--account", "codex-b"
        )
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job = self._job()
        self.assertEqual(job["stage"], "ready")
        self.assertEqual(job["stop_reason"], "pr-ready")  # quota-paused is gone
        build = [a for a in job["attempts"] if a["role"] == "build"]
        self.assertEqual(
            [(a["account"], a["outcome"]) for a in build],
            [("codex-a", "quota"), ("codex-b", "ok")],
        )
        codex = [c for c in self._calls() if c["bin"] == "codex"]
        self.assertEqual(
            codex[-1]["env"]["CODEX_HOME"], str(self.fx.home / ".codex-b")
        )  # the resumed call really ran on codex-b
        prompt = (self._job_dir() / "logs" / "build-r1.prompt.md").read_text()
        self.assertIn("Handoff from an interrupted attempt", prompt)
        self.assertIn(str(self._job_dir() / "handoff-1.md"), prompt)
        log = git(self.fx.hub / "state" / "demo", "log", "--format=%s").splitlines()
        self.assertIn(f"{self.JOB} paused r1 -> build", log)
        self.assertIn(f"{self.JOB} build r1 -> gate", log)

        # Resume twice: the job is no longer paused, so nothing runs.
        before = len(self._calls())
        again = self.fx.run_bin("fabrikmsta", "resume", f"demo/{self.JOB}")
        self.assertEqual(again.returncode, 1)
        self.assertIn("is in ready, not paused", again.stderr)
        self.assertEqual(len(self._calls()), before)

    def test_resume_refuses_an_account_the_project_does_not_allow(self) -> None:
        # AC-3 (CUJ 4): claude-b is defined in config.json, not allowed in demo.
        self._run_until_paused()
        before = len(self._calls())
        for name in ("claude-b", "no-such-account"):
            with self.subTest(account=name):
                res = self.fx.run_bin(
                    "fabrikmsta", "resume", f"demo/{self.JOB}", "--account", name
                )
                self.assertNotEqual(res.returncode, 0)
                self.assertIn(f"'{name}'", res.stderr)
                self.assertIn("'demo'", res.stderr)
        # An allowed account on another provider: the build's model would not exist there.
        res = self.fx.run_bin(
            "fabrikmsta", "resume", f"demo/{self.JOB}", "--account", "claude-a"
        )
        self.assertNotEqual(res.returncode, 0)
        self.assertIn("pick a codex account", res.stderr)
        self.assertEqual(len(self._calls()), before)
        self.assertEqual(self._job()["stage"], "paused")

    def test_resume_continues_from_commits_the_builder_already_pushed(self) -> None:
        self._run_until_paused(push_first=True)
        self._assert_paused_with_wip("quota-paused")
        branch = self._job()["branch"]
        early = git(self.fx.origin, "rev-parse", branch)
        self.assertNotEqual(early, self._job()["stage_commit"])  # remote is ahead
        res = self.fx.run_bin("fabrikmsta", "resume", f"demo/{self.JOB}")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._job()["stage"], "ready")
        # No force-push: the early commit is still in the branch's history.
        git(self.fx.origin, "merge-base", "--is-ancestor", early, branch)
        self.assertEqual(
            git(self.fx.origin, "show", f"{branch}:early.txt"), "pushed before quota"
        )
        handoff = (self._job_dir() / "handoff-1.md").read_text()
        self.assertIn(f"## Resumed from origin/{branch}", handoff)
        self.assertIn(early, handoff)

    def test_resume_refuses_when_the_remote_branch_diverged(self) -> None:
        self._run_until_paused(push_first=True)
        branch = self._job()["branch"]
        # Someone else rewrites the remote branch (the test, not the runner).
        other = self.fx.tmp / "other"
        git(self.fx.tmp, "clone", "-q", str(self.fx.origin), str(other))
        git(other, "checkout", "-q", "--orphan", "rewritten")
        (other / "x.txt").write_text("x\n")
        git(other, "add", "x.txt")
        git(other, "-c", "user.name=T", "-c", "user.email=t@e", "commit", "-qm", "x")
        git(other, "push", "-q", "--force", "origin", f"HEAD:{branch}")
        before = len(self._calls())
        res = self.fx.run_bin("fabrikmsta", "resume", f"demo/{self.JOB}")
        self.assertEqual(res.returncode, 1)
        self.assertIn("have diverged", res.stderr)
        self.assertEqual(len(self._calls()), before)
        self.assertEqual(self._job()["stage"], "paused")

    def test_pause_logs_ignored_files_left_in_the_worktree(self) -> None:
        self._run_until_paused(ignored=True)
        job = self._job()
        self.assertEqual(job["stage"], "paused")
        wt = Path(job["worktree"])
        self.assertEqual(git(wt, "status", "--porcelain"), "?? scratch.log")
        events = [
            json.loads(ln)
            for ln in (self.fx.hub / "state/demo/events.jsonl").read_text().splitlines()
        ]
        paused = [e for e in events if e["event"] == "paused"]
        self.assertEqual(paused[0]["left_untracked"], ["scratch.log"])

    def test_killed_provider_pauses_as_interrupted(self) -> None:
        self._run_until_paused("kill-self")
        self._assert_paused_with_wip("interrupted")
        build = [a for a in self._job()["attempts"] if a["role"] == "build"]
        self.assertEqual([a["outcome"] for a in build], ["interrupted"])

    def _kill_driver_mid_build(self) -> None:
        self._builder_fails_once("kill-driver")
        self.fx.set_issue(31, title="Pause me")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo", "--issue", "31")
        self.assertLess(res.returncode, 0, res.stderr + res.stdout)  # killed
        self.assertEqual(self._job()["stage"], "build")
        self.assertTrue((self._job_dir() / "running.json").exists())
        for g in self._agent_groups():
            self._wait_group_gone(g)  # run-agent finishes its telemetry after the kill

    def _agent_groups(self) -> list[int]:
        running = json.loads((self._job_dir() / "running.json").read_text())
        return running.get("agent_groups", [])

    def _wait_group_gone(self, pgid: int) -> None:
        for _ in range(300):
            try:
                os.killpg(pgid, 0)
            except ProcessLookupError:
                return
            time.sleep(0.1)
        self.fail(f"process group {pgid} did not end")

    def _assert_failed_run_pauses(self, mode: str, reason: str) -> None:
        self._run_until_paused(mode)
        job = self._job()
        self.assertEqual((job["stage"], job["stop_reason"]), ("paused", reason))
        self._assert_paused_with_wip(reason)
        before = len(self._calls())
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(len(self._calls()), before)  # no automatic retry
        self.assertEqual(self._job()["stop_reason"], reason)

    def test_auth_failure_pauses_with_stop_reason_auth(self) -> None:
        # AC-8
        self._assert_failed_run_pauses("auth", "auth")
        build = [a for a in self._job()["attempts"] if a["role"] == "build"]
        self.assertEqual([a["outcome"] for a in build], ["auth"])

    def test_other_failure_pauses_with_stop_reason_error(self) -> None:
        # AC-8
        self._assert_failed_run_pauses("other", "error")

    def test_model_unavailable_without_fallback_pauses_with_error(self) -> None:
        # AC-8: build has no fallback in the template, so exit 4 is the last try.
        self._assert_failed_run_pauses("no-model", "error")
        build = [a for a in self._job()["attempts"] if a["role"] == "build"]
        self.assertEqual([a["outcome"] for a in build], ["model-unavailable"])

    def test_provider_that_outlives_its_driver_is_left_alone(self) -> None:
        # AC-9
        self._builder_fails_once("outlive-driver")
        self.fx.set_issue(31, title="Pause me")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo", "--issue", "31")
        self.assertLess(res.returncode, 0, res.stderr + res.stdout)
        groups = self._agent_groups()
        self.assertEqual(len(groups), 1)
        before = len(self._calls())
        for args in (["status", "--project", "demo"], ["run", "--project", "demo"]):
            res = self.fx.run_bin("fabrikmsta", *args)
            self.assertIn(
                f"agent process group {groups[0]} is still running", res.stderr
            )
            self.assertIn(f"`kill -TERM -{groups[0]}`", res.stderr)
            self.assertEqual(self._job()["stage"], "build")
            self.assertTrue((self._job_dir() / "running.json").exists())
        self.assertEqual(len(self._calls()), before)

        (self.fx.tmp / "release").write_text("go")
        self._wait_group_gone(groups[0])
        res = self.fx.run_bin("fabrikmsta", "status", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr)
        self._assert_paused_with_wip("interrupted")
        wip = f"{self._job()['branch']}-wip-1"
        self.assertEqual(git(self.fx.origin, "show", f"{wip}:late.txt"), "late")

    def test_recycled_group_id_does_not_hold_the_job(self) -> None:
        # AC-9 guard: a live group whose processes do not name the job is not its agent.
        self._kill_driver_mid_build()
        other = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)"],
            start_new_session=True,
        )
        self.addCleanup(other.wait)
        self.addCleanup(other.kill)
        running = self._job_dir() / "running.json"
        record = json.loads(running.read_text())
        running.write_text(json.dumps({**record, "agent_groups": [other.pid]}))
        res = self.fx.run_bin("fabrikmsta", "status", "--project", "demo")
        self.assertNotIn("still running", res.stderr)
        self._assert_paused_with_wip("interrupted")

    def test_second_round_builder_that_writes_nothing_fails_the_stage(self) -> None:
        # AC-10: round 1's build.md must not pass for round 2's empty run.
        real = self.fx.fake_bin / "codex-real"
        (self.fx.fake_bin / "codex").rename(real)
        flag = self.fx.tmp / "builder-ran-once"
        (self.fx.fake_bin / "codex").write_text(f"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
{planner_to(real)}flag = Path({str(flag)!r})
if not flag.exists():
    flag.write_text("x")
    os.execv({str(real)!r}, [{str(real)!r}, *sys.argv[1:]])
with open({str(self.calls)!r}, "a") as f:
    f.write(json.dumps({{"bin": "codex", "model": "-", "env": {{}}}}) + "\\n")
print(json.dumps({{"usage": {{"input_tokens": 1, "output_tokens": 1}}}}))
""")
        os.chmod(self.fx.fake_bin / "codex", 0o755)
        marker = self.fx.tmp / "gate-failed-once"
        (self.fx.hub / "projects" / "demo.checks.sh").write_text(
            f"#!/usr/bin/env bash\nif [ ! -f {marker} ]; then touch {marker}; exit 1; fi\n"
        )
        self.fx.set_issue(31, title="Pause me")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job = self._job()
        self.assertEqual(
            (job["stage"], job["paused_from"], job["stop_reason"], job["round"]),
            ("paused", "build", "error", 2),
        )
        self.assertFalse((self._job_dir() / "build.md").exists())
        build = [a["outcome"] for a in job["attempts"] if a["role"] == "build"]
        self.assertEqual(build, ["ok", "other"])

    def test_killed_driver_is_paused_by_the_next_run(self) -> None:
        # Owner decision O3: detected on the next run, without a provider call.
        self._kill_driver_mid_build()
        before = len(self._calls())
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(len(self._calls()), before)
        self._assert_paused_with_wip("interrupted")
        self.assertFalse((self._job_dir() / "running.json").exists())
        build = [a for a in self._job()["attempts"] if a["role"] == "build"]
        self.assertEqual(
            [(a["account"], a["outcome"]) for a in build], [("codex-a", "interrupted")]
        )

    def test_status_pauses_a_dead_worker_but_not_a_live_one(self) -> None:
        self._kill_driver_mid_build()
        running = self._job_dir() / "running.json"
        record = json.loads(running.read_text())
        # A live process whose command line names fabrikmsta stands in for a worker.
        live = subprocess.Popen(
            [sys.executable, "-c", "import time; time.sleep(60)", "fabrikmsta"]
        )
        self.addCleanup(live.wait)
        self.addCleanup(live.kill)
        running.write_text(json.dumps({**record, "pid": live.pid}))
        res = self.fx.run_bin("fabrikmsta", "status", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self._job()["stage"], "build")
        self.assertTrue(running.exists())

        live.kill()
        live.wait()
        res = self.fx.run_bin("fabrikmsta", "status", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr)
        self._assert_paused_with_wip("interrupted")
        self.assertIn("demo: records not pushed: records_remote is empty", res.stdout)

    def test_failed_pause_is_retried_without_a_second_attempt(self) -> None:
        self._kill_driver_mid_build()
        wt = Path(self._job()["worktree"])
        wip = f"{self._job()['branch']}-wip-1"
        git(wt, "branch", wip)  # save_wip refuses an existing wip branch
        res = self.fx.run_bin("fabrikmsta", "status", "--project", "demo")
        self.assertIn("was interrupted but could not pause", res.stderr)
        self.assertEqual(self._job()["stage"], "build")
        self.assertEqual(git(wt, "status", "--porcelain"), "?? hello.txt")  # untouched
        git(wt, "branch", "-D", wip)
        res = self.fx.run_bin("fabrikmsta", "status", "--project", "demo")
        self._assert_paused_with_wip("interrupted")
        build = [a for a in self._job()["attempts"] if a["role"] == "build"]
        self.assertEqual([a["outcome"] for a in build], ["interrupted"])

    def test_unreadable_running_file_is_reported_not_paused(self) -> None:
        self._kill_driver_mid_build()
        (self._job_dir() / "running.json").write_text("not json")
        res = self.fx.run_bin("fabrikmsta", "status", "--project", "demo")
        self.assertIn("running.json is unreadable", res.stderr)
        self.assertEqual(self._job()["stage"], "build")
        self.assertFalse((self._job_dir() / "running.json").exists())

    def test_paused_review_resumes_one_reviewer_on_a_named_account(self) -> None:
        # Comment of 2026-12-04: --account on a paused review needs --reviewer.
        real = self.fx.fake_bin / "claude-real"
        (self.fx.fake_bin / "claude").rename(real)
        flag = self.fx.tmp / "reviewer-failed-once"
        (self.fx.fake_bin / "claude").write_text(f"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
flag = Path({str(flag)!r})
if args[args.index("--model") + 1] == "haiku" and not flag.exists():
    flag.write_text("x")
    print(json.dumps({{"is_error": True, "result": "FAKE-QUOTA: out of credit"}}))
    sys.exit(1)
os.execv({str(real)!r}, [{str(real)!r}, *args])
""")
        os.chmod(self.fx.fake_bin / "claude", 0o755)
        self.fx.set_issue(31, title="Pause me")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job = self._job()
        self.assertEqual((job["stage"], job["paused_from"]), ("paused", "review"))

        before = len(self._calls())
        res = self.fx.run_bin(
            "fabrikmsta", "resume", f"demo/{self.JOB}", "--account", "claude-a"
        )
        self.assertEqual(res.returncode, 1)
        self.assertIn("--reviewer (code)", res.stderr)
        self.assertEqual(len(self._calls()), before)

        res = self.fx.run_bin(
            "fabrikmsta",
            "resume",
            f"demo/{self.JOB}",
            "--account",
            "claude-a",
            "--reviewer",
            "code",
        )
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        job = self._job()
        self.assertEqual(job["stage"], "ready")
        reviews = [a["outcome"] for a in job["attempts"] if a["role"] == "review-code"]
        self.assertEqual(reviews, ["quota", "ok"])

    def test_resume_help_shows_account(self) -> None:
        res = self.fx.run_bin("fabrikmsta", "resume", "--help")
        self.assertEqual(res.returncode, 0)
        self.assertIn("--account", res.stdout)

    # ---- waiting status and the cap on waiting PRs (#19) ------------------

    def _set_cap(self, value) -> None:
        path = self.fx.hub / "config.json"
        cfg = json.loads(path.read_text())
        if value is None:
            cfg.pop("max_waiting_prs", None)
        else:
            cfg["max_waiting_prs"] = value
        path.write_text(json.dumps(cfg, indent=2))

    def _jobs_elsewhere(self, *waits: tuple[str, str | None]) -> list[str]:
        """Write jobs of project `other` at (stage, stop_reason); return their names."""
        self.fx.register_project("other")
        names = []
        for i, (stage, reason) in enumerate(waits, 1):
            d = self.fx.hub / "state/other/jobs" / f"{i:03d}-waits"
            d.mkdir(parents=True)
            job = {"id": d.name, "issue": 900 + i, "stage": stage}
            job.update(stop_reason=reason, round=1, ended="2026-12-01T00:00:00Z")
            (d / "job.json").write_text(json.dumps(job))
            names.append(f"other/{d.name}")
        return names

    def _demo_jobs(self) -> list[str]:
        root = self.fx.hub / "state/demo/jobs"
        return sorted(p.name for p in root.iterdir()) if root.exists() else []

    def _issue_viewed(self, num: int) -> bool:
        calls = self._gh_calls() if self.fx.gh_log.exists() else []
        return ["issue", "view", str(num)] in [c[:3] for c in calls]

    def _cap_lines(self, out: str) -> list[str]:
        return [ln for ln in out.splitlines() if "max_waiting_prs" in ln]

    def test_cap_holds_a_new_job_and_drives_a_started_one(self) -> None:
        # AC-3
        self._set_cap(1)
        (waiting,) = self._jobs_elsewhere(("ready", "pr-ready"))
        self.fx.set_issue(61, title="Already started")
        started = self.fx.run_bin("job", "create", "--project", "demo", "61")
        self.assertEqual(started.returncode, 0, started.stderr)
        self.fx.set_issue(60, title="Held back")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._demo_jobs(), [started.stdout.strip()])
        self.assertEqual(self._job_by_id(started.stdout.strip())["stage"], "ready")
        self.assertFalse(self._issue_viewed(60))
        (line,) = self._cap_lines(res.stdout)
        self.assertIn("max_waiting_prs is 1", line)
        self.assertIn(waiting, line)

    def test_cap_counts_a_pr_this_run_opened(self) -> None:
        self._set_cap(1)
        self._set_project(concurrency=1)
        self.fx.set_issue(60, title="First")
        self.fx.set_issue(61, title="Second")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._demo_jobs(), ["001-first"])
        self.assertFalse(self._issue_viewed(61))
        (line,) = self._cap_lines(res.stdout)
        self.assertIn("demo/001-first", line)

    def test_cap_counts_only_prs_waiting(self) -> None:
        self._set_cap(1)
        self._jobs_elsewhere(
            ("needs-human", None), ("paused", "approval: build"), ("merged", None)
        )
        self.fx.set_issue(60, title="Goes ahead")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._demo_jobs(), ["001-goes-ahead"])
        self.assertEqual(self._cap_lines(res.stdout), [])

    def test_cap_zero_starts_no_new_job(self) -> None:
        self._set_cap(0)
        self.fx.set_issue(60, title="Never")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._demo_jobs(), [])
        self.assertEqual(len(self._cap_lines(res.stdout)), 1)
        self.assertNotIn("no runnable", res.stdout)
        (line,) = self._cap_lines(res.stdout)
        self.assertIn("max_waiting_prs is 0 in config.json", line)
        self.assertNotIn("merge or reject", line)

    def test_cap_counts_a_project_whose_file_fails_to_load(self) -> None:
        self._set_cap(1)
        (waiting,) = self._jobs_elsewhere(("ready", "pr-ready"))
        (self.fx.hub / "projects" / "other.json").write_text("{broken")
        corrupt = self.fx.hub / "state/other/jobs/009-corrupt"
        corrupt.mkdir()
        (corrupt / "job.json").write_text("[")  # left out of the count, no crash
        self.fx.set_issue(60, title="Still held")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._demo_jobs(), [])
        (line,) = self._cap_lines(res.stdout)
        self.assertIn(waiting, line)

    def test_cap_skips_a_record_whose_stop_reason_is_not_a_string(self) -> None:
        self._set_cap(1)
        self._jobs_elsewhere(("ready", ["pr-ready"]), ("ready", 5))
        self.fx.set_issue(60, title="Not held by a bad record")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertNotIn("Traceback", res.stderr + res.stdout)
        self.assertEqual(self._demo_jobs(), ["001-not-held-by-a"])
        self.assertEqual(self._cap_lines(res.stdout), [])

    def test_cap_missing_from_config_is_three(self) -> None:
        self._set_cap(None)
        self._jobs_elsewhere(*[("ready", "pr-draft")] * 3)
        self.fx.set_issue(60, title="Held by default")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._demo_jobs(), [])
        (line,) = self._cap_lines(res.stdout)
        self.assertIn("max_waiting_prs is 3", line)

    def test_malformed_cap_is_refused_before_any_job(self) -> None:
        self.fx.set_issue(60, title="Not with a bad cap")
        for value in ("3", True, -1, 1.5):
            with self.subTest(value=value):
                self._set_cap(value)
                res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
                self.assertEqual(res.returncode, 1)
                self.assertIn("config.json max_waiting_prs must be", res.stderr)
                self.assertEqual(self._demo_jobs(), [])

    def test_cap_holds_run_issue_for_a_new_job(self) -> None:
        self._set_cap(1)
        self._jobs_elsewhere(("ready", "pr-ready"))
        self.fx.set_issue(60, title="Asked for by number")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo", "--issue", "60")
        self.assertEqual(res.returncode, 1)
        self.assertEqual(self._demo_jobs(), [])
        self.assertFalse(self._issue_viewed(60))
        self.assertEqual(len(self._cap_lines(res.stdout)), 1)

    def _status_command(self, issue: int) -> list[str]:
        """The last column of `fabrikmsta status` for one issue, as argv."""
        res = self.fx.run_bin("fabrikmsta", "status")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        (row,) = [
            re.split(r"\s{2,}", ln)
            for ln in res.stdout.splitlines()
            if re.split(r"\s{2,}", ln)[1:2] == [f"#{issue}"]
        ]
        command = row[8].rpartition(", or ")[2]  # a PR row names the merge first
        return shlex.split(command)

    def test_status_command_moves_an_approval_stop_then_a_ready_pr(self) -> None:
        self._set_project(stops=["build"])
        job = self._run_one(70, "Approve from status")
        argv = self._status_command(70)
        self.assertEqual(argv, ["fabrikmsta", "approve", f"demo/{job['id']}"])
        res = self.fx.run_bin(*argv)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._job_by_id(job["id"])["stop_reason"], "pr-ready")

        argv = self._status_command(70)
        self.assertEqual(argv[:2], ["fabrikmsta", "feedback"])
        res = self.fx.run_bin(*argv)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._job_by_id(job["id"])["stage"], "build")

    def test_status_command_resumes_a_quota_pause(self) -> None:
        self._run_until_paused()
        argv = self._status_command(31)
        self.assertEqual(argv, ["fabrikmsta", "resume", f"demo/{self.JOB}"])
        res = self.fx.run_bin(*argv)
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        self.assertEqual(self._job()["stage"], "ready")


class TestOldRecords(unittest.TestCase):
    """#25: job.json files written before intake, spec and approve were removed."""

    def setUp(self) -> None:
        self.fx = HubFixture()
        self.addCleanup(self.fx.cleanup)
        self.fx.register_project("demo")
        self.fx.env.update(GIT_ID)
        for name in ("run-agent", "fabrikmsta"):
            shutil.copy(REAL_HUB / "bin" / name, self.fx.hub / "bin" / name)
        shutil.copytree(REAL_HUB / "prompts", self.fx.hub / "prompts")
        old = {
            "agents": {"reviewers": {"code": {"provider": "claude", "model": "opus"}}},
            "intake": {"decision": "ACCEPT", "risk": "low", "surfaces": []},
        }
        # One per removed stage, and one at a stage that stays but has old keys
        # and no criteria.json (the real rs-nightshift job 001).
        for i, (stage, rnd) in enumerate(
            (("intake", 0), ("spec", 0), ("approve", 1), ("build", 1)), 1
        ):
            self.fx.set_issue(80 + i, title=f"Old {stage}")
            d = self.fx.hub / "state/demo/jobs" / f"00{i}-old-{stage}"
            (d / f"round-{rnd}").mkdir(parents=True)
            job = {
                "id": d.name, "project": "demo", "issue": 80 + i, "title": "old",
                "issue_url": "", "pr": None, "pr_url": None,
                "branch": f"fabrikmsta/{d.name}",
                "worktree": str(self.fx.hub / "worktrees/demo" / d.name),
                "stage": stage, "round": rnd, "round_limit": 3, "gate": None,
                "reviews": {}, "cost_usd": 0.0, "stop_reason": None,
                "paused_from": None, "handoff": None, "stage_commit": None,
                "attempts": [], "started": "2026-12-01T00:00:00Z", "ended": None,
                **old,
            }  # fmt: skip
            (d / "job.json").write_text(json.dumps(job))

    def _ok(self, *args: str) -> subprocess.CompletedProcess[str]:
        res = self.fx.run_bin(*args)
        self.assertNotIn("Traceback", res.stderr + res.stdout)
        return res

    def test_status_board_and_queue_show_old_records_without_a_traceback(self) -> None:
        res = self._ok("fabrikmsta", "status")
        self.assertEqual(res.returncode, 0, res.stderr)
        res = self._ok("fabrikmsta", "status", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr)
        for jid in (
            "001-old-intake",
            "002-old-spec",
            "003-old-approve",
            "004-old-build",
        ):
            self.assertIn(jid, res.stdout)
        q = self._ok("job", "queue", "--project", "demo")
        self.assertEqual(q.returncode, 0, q.stderr)
        for i, stage in enumerate(("intake", "spec", "approve"), 1):
            self.assertIn(
                f"skip\t{80 + i}\t00{i}-old-{stage}\t{stage}\tstage {stage} was removed",
                q.stdout,
            )
        self.assertIn("resume\t84\t004-old-build\tbuild", q.stdout)
        with mock.patch.dict(os.environ, {"FABRIKMSTA_HOME": str(self.fx.hub)}):
            state = _board.build_state(self.fx.hub)
        jobs = {j["id"]: j for j in state["projects"]["demo"]["jobs"]}
        self.assertEqual(
            set(jobs),
            {"001-old-intake", "002-old-spec", "003-old-approve", "004-old-build"},
        )
        self.assertEqual(
            jobs["003-old-approve"]["review_status"],
            {"code": "pending", "security": "pending"},
        )

    def test_records_paused_at_review_with_old_verdict_files_do_not_crash(
        self,
    ) -> None:
        # #30: review files and `reviews` values from before findings existed.
        old_line = "VERDICT: PASS\n\n## Summary\n- ok\n"
        made = {}
        for i, (paused_from, reason) in enumerate(
            (("review", "quota-paused"), ("ready", "approval: review")), 5
        ):
            self.fx.set_issue(80 + i, title=f"Old review {i}")
            d = self.fx.hub / "state/demo/jobs" / f"00{i}-old-review"
            (d / "round-1").mkdir(parents=True)
            for r in ("code", "security"):
                (d / "round-1" / f"review-{r}.md").write_text(old_line)
            (d / "decision.md").write_text("READY\n\n## Summary\n- Old review.\n")
            (d / "criteria.json").write_text('[{"id": "AC-1", "text": "x"}]')
            job = {
                "id": d.name, "project": "demo", "issue": 80 + i, "title": "old",
                "issue_url": "", "pr": None, "pr_url": None,
                "branch": f"fabrikmsta/{d.name}",
                "worktree": str(self.fx.hub / "worktrees/demo" / d.name),
                "stage": "paused", "round": 1, "round_limit": 3, "gate": "PASS",
                "reviews": {"code": "PASS", "security": "CHANGES"},
                "cost_usd": 0.0, "stop_reason": reason, "paused_from": paused_from,
                "handoff": None, "stage_commit": None, "attempts": [],
                "started": "2026-12-01T00:00:00Z", "ended": None,
            }  # fmt: skip
            (d / "job.json").write_text(json.dumps(job))
            made[paused_from] = d
        for args in (
            ("fabrikmsta", "status"),
            ("fabrikmsta", "status", "--project", "demo"),
            ("job", "sync", "--project", "demo", made["review"].name),
        ):
            res = self._ok(*args)
            self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("code: -", res.stdout)  # job sync: no verdict, no crash
        with mock.patch.dict(os.environ, {"FABRIKMSTA_HOME": str(self.fx.hub)}):
            state = _board.build_state(self.fx.hub)
        jobs = {j["id"]: j for j in state["projects"]["demo"]["jobs"]}
        self.assertEqual(
            jobs[made["review"].name]["review_status"],
            {"code": "unreadable", "security": "unreadable"},
        )
        # Approving a review stop taken before #30 continues to its end.
        res = self._ok("job", "approve", "--project", "demo", made["ready"].name)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(self._job(made["ready"].name)["stage"], "ready")

    def test_run_on_a_removed_stage_says_so_and_runs_nothing(self) -> None:
        res = self._ok("fabrikmsta", "run", "--project", "demo", "--issue", "81")
        self.assertEqual(res.returncode, 1)
        self.assertIn("001-old-intake: stage intake no longer exists", res.stderr)
        self.assertEqual(self._job("001-old-intake")["stage"], "intake")

    def _job(self, job_id: str) -> dict:
        return json.loads(
            (self.fx.hub / "state/demo/jobs" / job_id / "job.json").read_text()
        )

    def test_removed_stages_take_no_slot(self) -> None:
        # concurrency 2 in the template: three old records must not hold it full.
        self.fx.set_issue(90, title="New one")
        res = self._ok("job", "create", "--project", "demo", "90")
        self.assertEqual(res.returncode, 0, res.stderr)


class TestCrossProvider(unittest.TestCase):
    """#28: the run-time verifier/builder provider rule."""

    def test_an_attempt_without_a_provider_matches_nothing(self) -> None:
        loader = importlib.machinery.SourceFileLoader(
            "fabrikmsta_cross", str(REAL_HUB / "bin" / "fabrikmsta")
        )
        spec = importlib.util.spec_from_loader("fabrikmsta_cross", loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        gcfg = {"accounts": {"claude-a": {"provider": "claude"}, "odd": {}}}
        job = {
            "id": "001-x",
            "attempts": [{"role": "build", "outcome": "ok", "provider": None}],
        }
        mod._cross_provider(gcfg, job, "verify", {"account": "odd"})  # no raise
        job["attempts"][0]["provider"] = "claude"
        with self.assertRaises(mod.Paused):
            mod._cross_provider(gcfg, job, "verify", {"account": "claude-a"})
        # #79: a project that opted out runs the verifier on the builder's provider.
        spec = {"account": "claude-a"}
        mod._cross_provider(gcfg, job, "verify", spec, {"cross_provider": False})
        for pcfg in ({}, {"cross_provider": True}):
            with self.subTest(pcfg=pcfg), self.assertRaises(mod.Paused):
                mod._cross_provider(gcfg, job, "verify", spec, pcfg)


class TestEarlierRounds(unittest.TestCase):
    """#25: the builder's prompt lists every earlier round's results."""

    def test_lists_checks_and_reviews_of_every_earlier_round_only(self) -> None:
        loader = importlib.machinery.SourceFileLoader(
            "fabrikmsta_rounds", str(REAL_HUB / "bin" / "fabrikmsta")
        )
        spec = importlib.util.spec_from_loader("fabrikmsta_rounds", loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        tmp = tempfile.TemporaryDirectory()  # enterContext needs 3.11; CI runs 3.10
        self.addCleanup(tmp.cleanup)
        job_dir = Path(tmp.name)
        files = {
            "round-1": ["checks.md", "review-code.md", "build-notes.txt"],
            "round-2": ["checks.log", "review-security.md", "evidence.json"],
            "round-3": ["checks.md", "review-code.md"],
        }
        for rnd, names in files.items():
            (job_dir / rnd).mkdir()
            for name in names:
                (job_dir / rnd / name).write_text("x")
        self.assertEqual(
            mod._earlier_rounds(job_dir, 3).splitlines(),
            [
                f"- `{job_dir}/round-1/checks.md`",
                f"- `{job_dir}/round-1/review-code.md`",
                f"- `{job_dir}/round-2/checks.log`",
                f"- `{job_dir}/round-2/evidence.json`",
                f"- `{job_dir}/round-2/review-security.md`",
            ],
        )
        self.assertEqual(
            mod._earlier_rounds(job_dir, 1), "- none: no earlier round left results"
        )

    def test_evidence_table_reads_this_round_and_never_crashes(self) -> None:
        loader = importlib.machinery.SourceFileLoader(
            "fabrikmsta_evidence", str(REAL_HUB / "bin" / "fabrikmsta")
        )
        spec = importlib.util.spec_from_loader("fabrikmsta_evidence", loader)
        mod = importlib.util.module_from_spec(spec)
        loader.exec_module(mod)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        job_dir = Path(tmp.name)
        self.assertIn("none", mod._evidence_table(job_dir, 1))
        (job_dir / "round-2").mkdir()
        path = job_dir / "round-2" / "evidence.json"
        row = {
            "criterion": "AC-1",
            "command": "bash .fabrikmsta/checks/AC-1.sh",
            "expected": "x",
            "observed": "ran it\n{{CRITERIA}}",
            "exit_status": 1,
            "commit": "abcdef1234567890",
        }
        path.write_text(json.dumps([row]))
        table = mod._evidence_table(job_dir, 2)
        self.assertIn(
            "- AC-1: exit 1 at abcdef123456, `bash .fabrikmsta/checks/AC-1.sh`", table
        )
        self.assertIn("    {{CRITERIA}}", table)
        for bad in ("{", "{}", "[1]", '[{"criterion": "AC-1"}]', "null"):
            path.write_text(bad)
            self.assertIn("unreadable", mod._evidence_table(job_dir, 2), bad)


class TestRecordsLock(unittest.TestCase):
    """Two jobs of one project ending a stage at the same moment both commit."""

    def setUp(self) -> None:
        self.fx = HubFixture()
        self.addCleanup(self.fx.cleanup)
        self.fx.register_project("demo")
        env = mock.patch.dict(
            os.environ, {**GIT_ID, "FABRIKMSTA_HOME": str(self.fx.hub)}
        )
        env.start()
        self.addCleanup(env.stop)
        path = REAL_HUB / "bin" / "fabrikmsta"
        loader = importlib.machinery.SourceFileLoader("fabrikmsta_mod", str(path))
        spec = importlib.util.spec_from_loader("fabrikmsta_mod", loader)
        self.mod = importlib.util.module_from_spec(spec)
        loader.exec_module(self.mod)

    def test_concurrent_stage_commits_do_not_collide(self) -> None:
        jobs = self.fx.hub / "state" / "demo" / "jobs"
        errors: list[BaseException] = []

        def worker(job_id: str) -> None:
            (jobs / job_id).mkdir(parents=True)
            try:
                for i in range(5):
                    (jobs / job_id / "job.json").write_text(json.dumps({"i": i}))
                    self.mod._commit_stage(
                        self.fx.hub, "demo", job_id, f"{job_id} build r{i} -> gate"
                    )
            except BaseException as exc:  # reported by the assert below
                errors.append(exc)

        threads = [
            threading.Thread(target=worker, args=(j,)) for j in ("001-a", "002-b")
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        log = git(self.fx.hub / "state" / "demo", "log", "--format=%s").splitlines()
        # One commit may carry both jobs' files (a known limit), so up to 10.
        self.assertLessEqual(len(log), 10)
        self.assertEqual(
            git(self.fx.hub / "state" / "demo", "status", "--porcelain"), ""
        )
        for j in ("001-a", "002-b"):
            self.assertEqual(
                git(self.fx.hub / "state" / "demo", "show", f"HEAD:jobs/{j}/job.json"),
                '{"i": 4}',
            )
        self.assertTrue(all(re.fullmatch(r"\S+ build r\d -> gate", ln) for ln in log))


if __name__ == "__main__":
    unittest.main()
