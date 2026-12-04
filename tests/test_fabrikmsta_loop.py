"""End-to-end integration test for bin/fabrikmsta loop across mocked providers."""

from __future__ import annotations

import http.server
import json
import os
import shutil
import threading
import unittest
from pathlib import Path

from tests.helpers import REAL_HUB, HubFixture


class TestFabrikmstaLoop(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = HubFixture()
        self.fx.register_project("demo", auto_merge=False, concurrency=2)
        for name in ("run-agent", "fabrikmsta", "doctor", "_skills.py"):
            shutil.copy(REAL_HUB / "bin" / name, self.fx.hub / "bin" / name)
            os.chmod(self.fx.hub / "bin" / name, 0o755)
        shutil.copytree(REAL_HUB / "prompts", self.fx.hub / "prompts")
        self._install_fake_providers()

    def tearDown(self) -> None:
        self.fx.cleanup()

    def _install_fake_providers(self) -> None:
        # Fake claude handles intake + approver (fable), spec-writer, and any claude reviewer
        claude_bin = self.fx.fake_bin / "claude"
        self.calls = self.fx.tmp / "provider-calls.jsonl"
        claude_bin.write_text(f"""#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
with open({str(self.calls)!r}, "a") as f:
    f.write(json.dumps({{"bin": "claude", "model": sys.argv[sys.argv.index("--model") + 1], "env": dict(os.environ)}}) + "\\n")
prompt = sys.argv[-1]
if "**intake** gatekeeper" in prompt:
    out = prompt.split("Write exactly one file: `", 1)[1].split("`", 1)[0]
    Path(out).write_text("DECISION: ACCEPT\\nRISK: low\\nSURFACES: none\\nRESCOPED: no\\n\\n## Summary\\n- Small valid ask.\\n")
    print(json.dumps({{"result": "ACCEPT", "total_cost_usd": 0.02}}))
elif "final **approver**" in prompt:
    out = prompt.split("Write exactly one file: `", 1)[1].split("`", 1)[0]
    Path(out).write_text("APPROVE\\n\\n## Summary\\n- All checks and reviews passed.\\n")
    print(json.dumps({{"result": "APPROVE", "total_cost_usd": 0.03}}))
elif "**spec-writer**" in prompt:
    print(json.dumps({{"result": "# Spec\\n\\n## Summary\\n- Add hello.txt\\n\\n## Acceptance Criteria\\n1. hello.txt exists.\\n"}}))
else:
    print(json.dumps({{"result": "VERDICT: PASS\\n\\n## Summary\\n- Local MLX review ok.\\n"}}))
""")
        os.chmod(claude_bin, 0o755)

        # Fake codex handles builder: commits, pushes branch, creates draft PR in gh_state, writes build.md
        codex_bin = self.fx.fake_bin / "codex"
        codex_bin.write_text(f"""#!/usr/bin/env python3
import json, os, subprocess, sys
from pathlib import Path

args = sys.argv[1:]
with open({str(self.calls)!r}, "a") as f:
    f.write(json.dumps({{"bin": "codex", "model": args[args.index("-m") + 1], "env": dict(os.environ)}}) + "\\n")
wt = Path(args[args.index("-C") + 1])
prompt = args[-1]
out_file = prompt.split("Write your final build report to `", 1)[1].split("`", 1)[0]
branch = subprocess.run(["git", "-C", str(wt), "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
(wt / "hello.txt").write_text("world\\n")
subprocess.run(["git", "-C", str(wt), "add", "hello.txt"], check=True)
subprocess.run(["git", "-C", str(wt), "commit", "-m", "feat: add hello"], check=True, capture_output=True)
subprocess.run(["git", "-C", str(wt), "push", "-u", "origin", branch], check=True, capture_output=True)

gh_state_path = Path({str(self.fx.gh_state)!r})
gh_state = json.loads(gh_state_path.read_text())
gh_state["prs"].append({{"number": 42, "url": "https://github.com/igmarin/demo/pull/42", "head": branch, "isDraft": True, "state": "OPEN"}})
gh_state_path.write_text(json.dumps(gh_state))

Path(out_file).write_text("STATUS: READY\\n\\n# Build: Round 1\\n\\n## Summary\\n- Added hello.txt.\\n")
print(json.dumps({{"usage": {{"input_tokens": 50, "output_tokens": 25}}}}))
""")
        os.chmod(codex_bin, 0o755)

        # Update demo project's low reviewer to use codex or claude so rapid-mlx live server isn't required
        cfg_path = self.fx.hub / "projects" / "demo.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["routing"]["low"] = {"code": {"account": "claude-a", "model": "haiku"}}
        cfg_path.write_text(json.dumps(cfg, indent=2))

        # The tests' own error texts, so they do not depend on config.json's placeholders.
        gcfg_path = self.fx.hub / "config.json"
        gcfg = json.loads(gcfg_path.read_text())
        gcfg["error_patterns"] = {
            "claude": {"quota": ["FAKE-QUOTA"], "model-unavailable": ["FAKE-NO-MODEL"]}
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
        self.assertEqual(job["reviews"], {"code": "PASS"})
        self.assertGreater(job["cost_usd"], 0.0)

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
        hits = self._start_fake_rapid_mlx()
        claude = self.fx.fake_bin / "claude"
        claude.write_text(
            claude.read_text().replace("SURFACES: none", "SURFACES: ui, security")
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
        self.assertEqual(set(job["reviews"]), {"code", "ux", "ui", "security"})
        self.assertIn("/v1/models", hits)  # the fake port, not a real server

    def _fail_fable_with(self, text: str) -> Path:
        """Wrap fake claude: calls on model fable fail with `text` as the error."""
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
        self.fx.set_issue(17, title="Fallback intake")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        log = calls.read_text().splitlines()
        self.assertEqual(log[:2], ["fable:medium", "opus:high"])
        self.assertIn("falling back to claude-a:opus", res.stderr)
        tel = json.loads(
            (
                self.fx.hub / "state/demo/jobs/001-fallback-intake/logs/intake-r0.json"
            ).read_text()
        )
        self.assertEqual(tel["account"], "claude-a")
        self.assertEqual(tel["provider"], "claude")
        self.assertEqual(tel["model"], "opus")  # the fallback overwrote the log

    def test_quota_or_other_error_does_not_fall_back(self) -> None:
        # AC-6: quota (exit 3) and any other error (exit 1) stop the stage.
        for text in ("FAKE-QUOTA: out of credit", "something else broke"):
            with self.subTest(text=text):
                calls = self._fail_fable_with(text)
                self.fx.set_issue(17, title="No fallback")
                res = self.fx.run_bin(
                    "fabrikmsta", "run", "--project", "demo", "--issue", "17"
                )
                self.assertEqual(res.returncode, 1, res.stderr + res.stdout)
                self.assertEqual(calls.read_text().splitlines(), ["fable:medium"])
                self.assertNotIn("falling back", res.stderr)
                # reset for the next subtest
                (self.fx.fake_bin / "claude").unlink()
                (self.fx.fake_bin / "claude-real").rename(self.fx.fake_bin / "claude")
                calls.unlink()
                shutil.rmtree(self.fx.hub / "state")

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

    def _wrap_claude_recording_running(self, fail_fable: bool = False) -> Path:
        """Wrap fake claude: on each call, append every running.json it sees to a log."""
        real = self.fx.fake_bin / "claude-real"
        (self.fx.fake_bin / "claude").rename(real)
        seen = self.fx.tmp / "seen-running.jsonl"
        jobs = self.fx.hub / "state" / "demo" / "jobs"
        (self.fx.fake_bin / "claude").write_text(f"""#!/usr/bin/env python3
import os, sys
from pathlib import Path
args = sys.argv[1:]
with open({str(seen)!r}, "a") as f:
    for rf in Path({str(jobs)!r}).glob("*/running.json"):
        f.write(rf.read_text().strip() + "\\n")
if {fail_fable!r} and args[args.index("--model") + 1] == "fable":
    print('{{"is_error": true, "result": "FAKE-NO-MODEL"}}')
    sys.exit(1)
os.execv({str(real)!r}, [{str(real)!r}, *args])
""")
        os.chmod(self.fx.fake_bin / "claude", 0o755)
        return seen

    def test_running_file_present_during_stage_and_removed_after(self) -> None:
        seen = self._wrap_claude_recording_running()
        self.fx.set_issue(21, title="Liveness")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        records = [json.loads(ln) for ln in seen.read_text().splitlines()]
        intake = next(r for r in records if r["stage"] == "intake")
        self.assertEqual(intake["engine"]["model"], "fable")
        self.assertEqual(intake["round"], 0)
        self.assertIsInstance(intake["pid"], int)
        self.assertTrue(intake["started"].endswith("Z"))
        self.assertFalse(
            list((self.fx.hub / "state" / "demo" / "jobs").glob("*/running.json"))
        )

    def test_fallback_updates_running_engine(self) -> None:
        seen = self._wrap_claude_recording_running(fail_fable=True)
        self.fx.set_issue(22, title="Fallback liveness")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 0, res.stderr + res.stdout)
        records = [json.loads(ln) for ln in seen.read_text().splitlines()]
        self.assertEqual([r["engine"]["model"] for r in records[:2]], ["fable", "opus"])
        self.assertEqual(records[1]["engine"]["effort"], "high")

    def test_issue_mode_logs_error_event_and_clears_running_file(self) -> None:
        (self.fx.fake_bin / "claude").write_text(
            "#!/usr/bin/env python3\nimport sys\nsys.exit(1)\n"
        )
        os.chmod(self.fx.fake_bin / "claude", 0o755)
        self.fx.set_issue(18, title="Issue mode error")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo", "--issue", "18")
        self.assertEqual(res.returncode, 1)
        self.assertIn("ERROR:", res.stderr)
        events = [
            json.loads(ln)
            for ln in (self.fx.hub / "state/demo/events.jsonl").read_text().splitlines()
        ]
        self.assertEqual(
            [e["stage"] for e in events if e["event"] == "error"], ["intake"]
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
        (self.fx.fake_bin / "claude").write_text(
            "#!/usr/bin/env python3\nimport sys\nsys.exit(1)\n"
        )
        os.chmod(self.fx.fake_bin / "claude", 0o755)
        self.fx.set_issue(16, title="Failing intake")
        res = self.fx.run_bin("fabrikmsta", "run", "--project", "demo")
        self.assertEqual(res.returncode, 1)
        self.assertIn("ERROR:", res.stderr)


if __name__ == "__main__":
    unittest.main()
