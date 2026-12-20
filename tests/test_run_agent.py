"""Tests for bin/run-agent multi-provider command assembly and execution."""

from __future__ import annotations

import http.server
import importlib.machinery
import importlib.util
import json
import os
import shutil
import socket
import subprocess
import threading
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import REAL_HUB, HubFixture


def load_run_agent_mod():
    path = REAL_HUB / "bin" / "run-agent"
    loader = importlib.machinery.SourceFileLoader("run_agent_mod", str(path))
    spec = importlib.util.spec_from_loader("run_agent_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestRunAgent(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = HubFixture()
        self.fx.register_project("demo")
        shutil.copy(REAL_HUB / "bin" / "run-agent", self.fx.hub / "bin" / "run-agent")
        os.chmod(self.fx.hub / "bin" / "run-agent", 0o755)
        # No criteria: the job waits at needs-info, so it has no worktree yet.
        self.fx.set_issue(10, title="Runner test", body="No criteria yet.\n")
        self.job_id = self.fx.run_bin(
            "job", "create", "--project", "demo", "10"
        ).stdout.strip()
        self.job_dir = self.fx.hub / "state" / "demo" / "jobs" / self.job_id
        self.mod = load_run_agent_mod()

    def tearDown(self) -> None:
        self.fx.cleanup()

    def _invoke(
        self,
        account: dict,
        model: str = "fable",
        mode: str = "read-only",
        env: dict | None = None,
        gcfg: dict | None = None,
        **kw,
    ) -> tuple[list[str], dict, Path]:
        return self.mod.build_invocation(
            account,
            model,
            mode,
            "hi",
            self.fx.repo,
            self.job_dir,
            self.job_dir / "out.md",
            gcfg if gcfg is not None else {},
            self.job_dir / "last.txt",
            env if env is not None else {},
            name="test-account",
            **kw,
        )

    def test_build_invocation_all_providers(self) -> None:
        # Rewritten for accounts: the provider comes from the account, not an argument.
        argv_c, env_c, _ = self._invoke({"provider": "claude"})
        self.assertEqual(argv_c[:4], ["claude", "-p", "--model", "fable"])
        self.assertNotIn("ANTHROPIC_BASE_URL", env_c)
        # --add-dir is variadic in the claude CLI: the prompt must come after "--"
        self.assertEqual(argv_c[-2:], ["--", "hi"])
        tools = argv_c[argv_c.index("--allowedTools") + 1].split(",")
        self.assertIn(f"Edit(/{self.job_dir}/**)", tools)
        self.assertNotIn("Write", tools)
        self.assertNotIn("Bash", tools)
        self.assertIn("Bash(git diff:*)", tools)
        self.assertEqual(argv_c[argv_c.index("--permission-mode") + 1], "default")

        argv_x, _, _ = self._invoke(
            {"provider": "codex"}, "gpt-6.1-terra", "workspace-write"
        )
        self.assertEqual(argv_x[:5], ["codex", "exec", "-C", str(self.fx.repo), "-s"])
        self.assertIn("workspace-write", argv_x)

        with self.assertRaises(self.mod.FabrikmstaError):
            self._invoke({"provider": "gemini"})

        argv_m, env_m, _ = self._invoke(
            {"provider": "rapid-mlx"},
            "qwen3.6-35b-4bit",
            "workspace-write",
            rapid_base_url="http://127.0.0.1:8101",
        )
        self.assertEqual(argv_m[0], "claude")
        self.assertEqual(env_m["ANTHROPIC_BASE_URL"], "http://127.0.0.1:8101")
        self.assertEqual(env_m["ANTHROPIC_API_KEY"], "local")

    def test_claude_compatible_takes_base_url_and_key_from_account(self) -> None:
        # AC-7
        account = {
            "provider": "claude-compatible",
            "base_url": "https://gateway.invalid",
            "secrets": ["FAKE_GATEWAY_KEY"],
        }
        argv, env, _ = self._invoke(account, env={"FAKE_GATEWAY_KEY": "made-up"})
        self.assertEqual(argv[0], "claude")
        self.assertEqual(env["ANTHROPIC_BASE_URL"], "https://gateway.invalid")
        self.assertEqual(env["ANTHROPIC_API_KEY"], "made-up")
        for bad, env_in in (
            ({**account, "base_url": "gateway.invalid"}, {"FAKE_GATEWAY_KEY": "k"}),
            ({**account, "secrets": ["A", "B"]}, {"A": "k", "B": "k"}),
            (account, {}),  # key not set in the shell
        ):
            with (
                self.subTest(bad=bad, env=env_in),
                self.assertRaises(self.mod.FabrikmstaError),
            ):
                self._invoke(bad, env=env_in)

    def test_env_is_exactly_role_env(self) -> None:
        # Rewritten: was "claude workers skip parent session env"; now nothing of the
        # operator's shell passes unless role_env lets it.
        gcfg = {
            "accounts": {
                "claude-a": {
                    "provider": "claude",
                    "env": {"CLAUDE_CONFIG_DIR": "~/.claude-a"},
                }
            }
        }
        pcfg = {"name": "demo", "allowed_accounts": ["claude-a"], "env_allow": []}
        parent = {
            "CLAUDECODE": "1",
            "CLAUDE_CODE_SESSION_ID": "abc",
            "CLAUDE_CODE_MESSAGING_TOKEN": "made-up",
            "CLAUDE_CONFIG_DIR": "/operator/cfg",
            "CLAUDE_CODE_OAUTH_TOKEN": "made-up",
            "FABRIKMSTA_TEST_LEAK": "1",
        }
        with mock.patch.dict(os.environ, parent):
            account = self.mod.resolve(gcfg, pcfg, "claude-a")
            expected = self.mod.role_env(account, pcfg)
            argv, env, _ = self._invoke(account, env=expected, gcfg=gcfg)
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "project,local")
        self.assertEqual(env, expected)
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(Path.home() / ".claude-a"))
        for k in parent:
            if k != "CLAUDE_CONFIG_DIR":
                self.assertNotIn(k, env)

    def test_extract_error_claude_uses_result_when_is_error(self) -> None:
        out = json.dumps(
            {
                "is_error": True,
                "result": "Fable 5.2 requires usage credits. Switch to another model.",
            }
        )
        self.assertEqual(
            self.mod._extract_error("claude", out, "", 1),
            "Fable 5.2 requires usage credits. Switch to another model.",
        )

    def test_extract_error_codex_uses_last_error_event(self) -> None:
        out = "\n".join(
            [
                json.dumps({"type": "thread.started"}),
                json.dumps(
                    {
                        "type": "error",
                        "message": "The 'gpt-5-codex' model is not supported when using Codex with a ChatGPT account.",
                    }
                ),
                json.dumps(
                    {
                        "type": "turn.failed",
                        "error": {
                            "message": "The 'gpt-5-codex' model is not supported when using Codex with a ChatGPT account."
                        },
                    }
                ),
            ]
        )
        self.assertEqual(
            self.mod._extract_error("codex", out, "rmcp noise\n", 1),
            "The 'gpt-5-codex' model is not supported when using Codex with a ChatGPT account.",
        )

    def test_extract_error_falls_back_to_last_stderr_line_then_exit_code(self) -> None:
        self.assertEqual(
            self.mod._extract_error("claude", "not json", "warn\nboom: disk full\n", 2),
            "boom: disk full",
        )
        self.assertEqual(self.mod._extract_error("codex", "", "", 3), "exit 3")
        self.assertIsNone(self.mod._extract_error("claude", "", "", 0))

    def _codex_env(self, codex_cfg: dict, account: dict | None = None) -> dict:
        _, env, _ = self._invoke(
            account or {"provider": "codex"},
            "gpt-6.1-terra",
            gcfg={"providers": {"codex": codex_cfg}},
        )
        return env

    def test_codex_home_from_config_expands_tilde(self) -> None:
        self.assertEqual(
            self._codex_env({"codex_home": "~/x"})["CODEX_HOME"],
            str(Path.home() / "x"),
        )

    def test_codex_home_absent_or_empty_sets_nothing(self) -> None:
        # Rewritten: the shell's CODEX_HOME no longer passes through at all.
        for cfg in ({}, {"codex_home": ""}):
            with (
                self.subTest(cfg=cfg),
                mock.patch.dict(os.environ, {"CODEX_HOME": "/personal/codex"}),
            ):
                self.assertNotIn("CODEX_HOME", self._codex_env(cfg))

    def test_account_codex_home_wins_over_provider_default(self) -> None:
        account = {"provider": "codex", "env": {"CODEX_HOME": "/acct/codex"}}
        _, env, _ = self._invoke(
            account,
            "gpt-6.1-terra",
            env={"CODEX_HOME": "/acct/codex"},
            gcfg={"providers": {"codex": {"codex_home": "/provider/codex"}}},
        )
        self.assertEqual(env["CODEX_HOME"], "/acct/codex")

    def test_relative_account_folder_is_refused(self) -> None:
        # A relative CODEX_HOME / CLAUDE_CONFIG_DIR would be resolved inside the
        # worktree: a fresh, logged-out folder instead of an error.
        with self.assertRaises(self.mod.FabrikmstaError) as cm:
            self._codex_env({"codex_home": "codex-home"})
        self.assertIn("providers.codex.codex_home", str(cm.exception))
        account = {"provider": "claude", "env": {"CLAUDE_CONFIG_DIR": "claude-dir"}}
        with self.assertRaises(self.mod.FabrikmstaError) as cm:
            self._invoke(account, env={"CLAUDE_CONFIG_DIR": "claude-dir"})
        self.assertIn("accounts.test-account.env.CLAUDE_CONFIG_DIR", str(cm.exception))
        with self.assertRaises(self.mod.FabrikmstaError) as cm:
            self._invoke({"provider": "claude"}, env={"CLAUDE_CONFIG_DIR": "rel"})
        self.assertIn("env_allow", str(cm.exception))
        # A literal `~` from the shell (via env_allow) reaches the child expanded.
        _, env, _ = self._invoke(
            {"provider": "claude"}, env={"CLAUDE_CONFIG_DIR": "~/c"}
        )
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], str(Path.home() / "c"))

    def test_non_string_codex_home_is_an_error_not_a_traceback(self) -> None:
        with self.assertRaises(self.mod.FabrikmstaError) as cm:
            self._codex_env({"codex_home": 5})
        self.assertIn("providers.codex.codex_home", str(cm.exception))
        cfg_path = self.fx.hub / "config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["providers"]["codex"]["codex_home"] = 5
        cfg_path.write_text(json.dumps(cfg))
        res = self._run("codex-a", model="gpt-6.1-terra")
        self.assertEqual(res.returncode, 1)
        self.assertIn("providers.codex.codex_home", res.stderr)
        self.assertNotIn("Traceback", res.stderr)

    def test_build_invocation_passes_effort(self) -> None:
        argv_c, _, _ = self._invoke({"provider": "claude"}, effort="medium")
        self.assertEqual(argv_c[argv_c.index("--effort") + 1], "medium")
        argv_x, _, _ = self._invoke(
            {"provider": "codex"}, "gpt-6.1-terra", effort="high"
        )
        self.assertIn("model_reasoning_effort=high", argv_x)
        argv_n, _, _ = self._invoke({"provider": "claude"}, "sonnet")
        self.assertNotIn("--effort", argv_n)

    def _fake_claude(self, body: str) -> Path:
        """Install a fake claude that logs each call, then runs `body`."""
        calls = self.fx.tmp / "claude-calls.log"
        claude_bin = self.fx.fake_bin / "claude"
        claude_bin.write_text(
            "#!/usr/bin/env python3\nimport json, sys\n"
            f"open({str(calls)!r}, 'a').write('call\\n')\n" + body
        )
        os.chmod(claude_bin, 0o755)
        return calls

    def _run(
        self,
        account: str,
        stage: str = "plan",
        model: str = "opus",
        job: str | None = None,
        worktree: Path | None = None,
        mode: str = "read-only",
    ) -> subprocess.CompletedProcess[str]:
        prompt_file = self.job_dir / "prompt.md"
        prompt_file.write_text("Test prompt")
        return self.fx.run_bin(
            "run-agent",
            "--project",
            "demo",
            "--job",
            job or self.job_id,
            "--stage",
            stage,
            "--account",
            account,
            "--model",
            model,
            "--mode",
            mode,
            "--prompt-file",
            str(prompt_file),
            "--output-file",
            str(self.job_dir / f"{stage}.md"),
            "--worktree",
            str(worktree or self.fx.repo),
        )

    def test_refuses_a_job_or_worktree_that_does_not_match(self) -> None:
        # Comment of 2026-12-04 on #15, from the review of #14.
        calls = self._fake_claude("print(json.dumps({'result': 'x'}))\n")
        for job in ("999-missing", "../../other", ".."):
            with self.subTest(job=job):
                res = self._run("claude-a", job=job)
                self.assertEqual(res.returncode, 1, res.stderr)
                self.assertIn("no job", res.stderr)
                self.assertIn("'demo'", res.stderr)
        res = self._run("claude-a", worktree=self.fx.tmp)
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertIn("is not the worktree of job", res.stderr)
        # The repo fallback before the worktree exists is for read-only runs only.
        res = self._run("claude-a", mode="workspace-write")
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertIn("is not the worktree of job", res.stderr)
        self.assertFalse(calls.exists())

        # Once the job has its worktree, the project repo is refused too.
        Path(json.loads((self.job_dir / "job.json").read_text())["worktree"]).mkdir(
            parents=True
        )
        res = self._run("claude-a")
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertIn("is not the worktree of job", res.stderr)
        self.assertFalse(calls.exists())

    def test_exit_code_follows_error_class(self) -> None:
        # AC-4, and AC-5 for the failing case.
        cfg_path = self.fx.hub / "config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["error_patterns"] = {
            "claude": {"quota": ["FAKE-QUOTA"], "model-unavailable": ["FAKE-NO-MODEL"]}
        }
        cfg_path.write_text(json.dumps(cfg))
        for text, code, cls in (
            ("FAKE-QUOTA reached", 3, "quota"),
            ("FAKE-NO-MODEL here", 4, "model-unavailable"),
            ("disk full", 1, "other"),
        ):
            with self.subTest(cls=cls):
                self._fake_claude(
                    f"print(json.dumps({{'is_error': True, 'result': {text!r}}}))\n"
                    "sys.exit(1)\n"
                )
                res = self._run("claude-a")
                self.assertEqual(res.returncode, code, res.stderr)
                tel = json.loads((self.job_dir / "logs" / "plan-r0.json").read_text())
                self.assertEqual(tel["error_class"], cls)
                self.assertEqual(tel["account"], "claude-a")
                self.assertEqual(tel["provider"], "claude")

    def test_forbidden_account_in_project_file_stops_before_provider(self) -> None:
        # Review of #12, item 2: even a call naming an allowed account is refused
        # while the project file names a forbidden one.
        calls = self._fake_claude("print(json.dumps({'result': 'x'}))\n")
        cfg_path = self.fx.hub / "projects" / "demo.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["roles"]["build"]["account"] = "claude-b"
        cfg_path.write_text(json.dumps(cfg))
        res = self._run("claude-a")
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertIn("'claude-b'", res.stderr)
        self.assertFalse(calls.exists())

    def test_account_from_command_line_is_checked_against_project(self) -> None:
        calls = self._fake_claude("print(json.dumps({'result': 'x'}))\n")
        cfg_path = self.fx.hub / "config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["accounts"]["client-gw"] = {
            "provider": "claude-compatible",
            "base_url": "https://gateway.invalid",
            "secrets": ["FAKE_GATEWAY_KEY"],
            "only_projects": ["clientx"],
        }
        cfg_path.write_text(json.dumps(cfg))
        for name in ("claude-b", "client-gw", "no-such-account"):
            with self.subTest(account=name):
                res = self._run(name)
                self.assertEqual(res.returncode, 1, res.stderr)
                self.assertIn(f"'{name}'", res.stderr)
                self.assertIn("'demo'", res.stderr)
        self.assertFalse(calls.exists())

    def test_rapid_mlx_server_down_is_model_unavailable(self) -> None:
        # AC-12: exit 4, so the driver tries the role's fallback.
        calls = self._fake_claude("print(json.dumps({'result': 'x'}))\n")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]  # free once closed: nothing listens there
        cfg_path = self.fx.hub / "config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["providers"]["rapid-mlx"]["candidate_ports"] = [port]
        cfg_path.write_text(json.dumps(cfg))
        res = self._run("mlx-local", model="qwen3.6-35b-4bit")
        self.assertEqual(res.returncode, 4, res.stderr)
        self.assertIn("no running rapid-mlx server found", res.stderr)
        self.assertFalse(calls.exists())

    def test_reported_model_comes_from_provider_output(self) -> None:
        out = json.dumps(
            {
                "result": "ok",
                "modelUsage": {
                    "claude-haiku-5-5": {"outputTokens": 10},
                    "claude-opus-5-5": {"outputTokens": 900},
                },
            }
        )
        self.assertEqual(self.mod._reported_model("claude", out), "claude-opus-5-5")
        self.assertIsNone(self.mod._reported_model("claude", '{"result": "ok"}'))
        self.assertIsNone(self.mod._reported_model("codex", "not json"))

    def test_timeout_and_cache_writes_are_recorded(self) -> None:
        claude_bin = self.fx.fake_bin / "claude"
        prompt_file = self.job_dir / "prompt.md"
        prompt_file.write_text("Test prompt")
        log = self.job_dir / "logs" / "plan-r0.json"
        args = [
            "run-agent",
            *("--project", "demo", "--job", self.job_id, "--stage", "plan"),
            *("--account", "claude-a", "--model", "opus", "--mode", "read-only"),
            *("--prompt-file", str(prompt_file)),
            *("--output-file", str(self.job_dir / "plan.md")),
            *("--worktree", str(self.fx.repo)),
        ]

        claude_bin.write_text("#!/usr/bin/env python3\nimport time\ntime.sleep(30)\n")
        os.chmod(claude_bin, 0o755)
        res = self.fx.run_bin(*args, "--timeout", "1")
        self.assertEqual(res.returncode, 1, res.stderr)
        self.assertNotIn("Traceback", res.stderr)
        tel = json.loads(log.read_text())
        self.assertEqual(tel["error_class"], "timeout")
        self.assertEqual(tel["error"], "timed out after 1s")
        self.assertEqual(tel["exit_code"], 1)

        claude_bin.write_text(
            '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"result": "ok", "usage": {"cache_creation_input_tokens": 7}}))\n'
        )
        res = self.fx.run_bin(*args)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(json.loads(log.read_text())["tokens"]["cache_write"], 7)

    def test_run_agent_executes_fake_providers_and_writes_telemetry(self) -> None:
        # Install fake claude and codex executables
        claude_bin = self.fx.fake_bin / "claude"
        claude_bin.write_text(
            '#!/usr/bin/env python3\nimport json\nprint(json.dumps({"result": "# Spec\\n\\n## Summary\\n- Built by claude", "usage": {"input_tokens": 100, "output_tokens": 50}}))\n'
        )
        os.chmod(claude_bin, 0o755)

        codex_bin = self.fx.fake_bin / "codex"
        codex_bin.write_text(
            '#!/usr/bin/env python3\nimport json, sys\nfrom pathlib import Path\nargs = sys.argv[1:]\nout = Path(args[args.index("-o") + 1])\nout.write_text("VERDICT: PASS\\n\\n## Summary\\n- Clean code\\n")\nprint(json.dumps({"usage": {"input_tokens": 20, "output_tokens": 10}}))\n'
        )
        os.chmod(codex_bin, 0o755)

        prompt_file = self.job_dir / "prompt.md"
        prompt_file.write_text("Test prompt")
        plan_out = self.job_dir / "plan.md"
        res1 = self.fx.run_bin(
            "run-agent",
            "--project",
            "demo",
            "--job",
            self.job_id,
            "--stage",
            "plan",
            "--account",
            "claude-a",
            "--model",
            "opus",
            "--effort",
            "high",
            "--mode",
            "read-only",
            "--prompt-file",
            str(prompt_file),
            "--output-file",
            str(plan_out),
            "--worktree",
            str(self.fx.repo),
        )
        self.assertEqual(res1.returncode, 0, res1.stderr)
        self.assertIn("Built by claude", plan_out.read_text())
        tel1 = json.loads((self.job_dir / "logs" / "plan-r0.json").read_text())
        self.assertEqual(tel1["tokens"]["input"], 100)
        self.assertEqual(tel1["effort"], "high")
        self.assertIsNone(tel1["error"])
        # AC-5
        self.assertEqual(tel1["account"], "claude-a")
        self.assertEqual(tel1["provider"], "claude")
        self.assertIsNone(tel1["error_class"])
        self.assertIn("reported_model", tel1)

        rev_out = self.job_dir / "round-1" / "review-code.md"
        res2 = self.fx.run_bin(
            "run-agent",
            "--project",
            "demo",
            "--job",
            self.job_id,
            "--stage",
            "review-code",
            "--account",
            "codex-a",
            "--model",
            "gpt-6.1-terra",
            "--mode",
            "read-only",
            "--prompt-file",
            str(prompt_file),
            "--output-file",
            str(rev_out),
            "--worktree",
            str(self.fx.repo),
            "--round",
            "1",
        )
        self.assertEqual(res2.returncode, 0, res2.stderr)
        self.assertTrue(rev_out.read_text().startswith("VERDICT: PASS"))

    def test_probe_rapid_mlx_selects_matching_model_port(self) -> None:
        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(
                    json.dumps({"data": [{"id": "qwen3.6-35b-4bit"}]}).encode()
                )

            def log_message(self, *args) -> None:
                pass

        srv = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            gcfg = {"providers": {"rapid-mlx": {"candidate_ports": [port]}}}
            url = self.mod.probe_rapid_mlx(gcfg, "qwen3.6-35b-4bit")
            self.assertEqual(url, f"http://127.0.0.1:{port}")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
