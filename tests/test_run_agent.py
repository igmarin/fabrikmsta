"""Tests for bin/run-agent multi-provider command assembly and execution."""

from __future__ import annotations

import http.server
import importlib.machinery
import importlib.util
import json
import os
import shutil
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
        self.fx.set_issue(10, title="Runner test")
        self.job_id = self.fx.run_bin(
            "job", "create", "--project", "demo", "10"
        ).stdout.strip()
        self.job_dir = self.fx.hub / "state" / "demo" / "jobs" / self.job_id
        self.mod = load_run_agent_mod()

    def tearDown(self) -> None:
        self.fx.cleanup()

    def test_build_invocation_all_providers(self) -> None:
        gcfg = json.loads((REAL_HUB / "config.json").read_text())
        out = self.job_dir / "intake.md"
        last = self.job_dir / "last.txt"

        argv_c, env_c, _ = self.mod.build_invocation(
            "claude",
            "fable",
            "read-only",
            "hi",
            self.fx.repo,
            self.job_dir,
            out,
            gcfg,
            last,
        )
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

        argv_x, _, _ = self.mod.build_invocation(
            "codex",
            "gpt-6.1-terra",
            "workspace-write",
            "hi",
            self.fx.repo,
            self.job_dir,
            out,
            gcfg,
            last,
        )
        self.assertEqual(argv_x[:5], ["codex", "exec", "-C", str(self.fx.repo), "-s"])
        self.assertIn("workspace-write", argv_x)

        with self.assertRaises(self.mod.FabrikmstaError):
            self.mod.build_invocation(
                "gemini",
                "x",
                "read-only",
                "hi",
                self.fx.repo,
                self.job_dir,
                out,
                gcfg,
                last,
            )

        argv_m, env_m, _ = self.mod.build_invocation(
            "rapid-mlx",
            "qwen3.6-35b-4bit",
            "workspace-write",
            "hi",
            self.fx.repo,
            self.job_dir,
            out,
            gcfg,
            last,
            rapid_base_url="http://127.0.0.1:8101",
        )
        self.assertEqual(argv_m[0], "claude")
        self.assertEqual(env_m["ANTHROPIC_BASE_URL"], "http://127.0.0.1:8101")
        self.assertEqual(env_m["ANTHROPIC_API_KEY"], "local")

    def test_claude_workers_skip_user_config_and_parent_session_env(self) -> None:
        gcfg = json.loads((REAL_HUB / "config.json").read_text())
        parent = {
            "CLAUDECODE": "1",
            "CLAUDE_CODE_SESSION_ID": "abc",
            "CLAUDE_EFFORT": "high",
            "CLAUDE_CODE_MESSAGING_TOKEN": "secret",
            "CLAUDE_CONFIG_DIR": "/cfg",
            "CLAUDE_CODE_OAUTH_TOKEN": "tok",
        }
        with mock.patch.dict(os.environ, parent):
            argv, env, _ = self.mod.build_invocation(
                "claude",
                "fable",
                "read-only",
                "hi",
                self.fx.repo,
                self.job_dir,
                self.job_dir / "o.md",
                gcfg,
                self.job_dir / "l",
            )
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "project,local")
        for k in (
            "CLAUDECODE",
            "CLAUDE_CODE_SESSION_ID",
            "CLAUDE_EFFORT",
            "CLAUDE_CODE_MESSAGING_TOKEN",
        ):
            self.assertNotIn(k, env)
        # auth location and unattended token must survive
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], "/cfg")
        self.assertEqual(env["CLAUDE_CODE_OAUTH_TOKEN"], "tok")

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

    def _codex_env(self, codex_cfg: dict) -> dict:
        _, env, _ = self.mod.build_invocation(
            "codex",
            "gpt-6.1-terra",
            "read-only",
            "hi",
            self.fx.repo,
            self.job_dir,
            self.job_dir / "intake.md",
            {"providers": {"codex": codex_cfg}},
            self.job_dir / "last.txt",
        )
        return env

    def test_codex_home_from_config_expands_tilde(self) -> None:
        with mock.patch.dict(os.environ, {"CODEX_HOME": "/personal/codex"}):
            env = self._codex_env({"codex_home": "~/x"})
        self.assertEqual(env["CODEX_HOME"], str(Path.home() / "x"))

    def test_codex_home_absent_or_empty_leaves_env_unchanged(self) -> None:
        for cfg in ({}, {"codex_home": ""}):
            with (
                self.subTest(cfg=cfg),
                mock.patch.dict(os.environ, {"CODEX_HOME": "/personal/codex"}),
            ):
                env = self._codex_env(cfg)
                self.assertEqual(env["CODEX_HOME"], os.environ.get("CODEX_HOME"))
        with mock.patch.dict(os.environ):
            os.environ.pop("CODEX_HOME", None)
            self.assertNotIn("CODEX_HOME", self._codex_env({}))

    def test_build_invocation_passes_effort(self) -> None:
        gcfg = json.loads((REAL_HUB / "config.json").read_text())
        out = self.job_dir / "intake.md"
        last = self.job_dir / "last.txt"
        argv_c, _, _ = self.mod.build_invocation(
            "claude",
            "fable",
            "read-only",
            "hi",
            self.fx.repo,
            self.job_dir,
            out,
            gcfg,
            last,
            effort="medium",
        )
        self.assertEqual(argv_c[argv_c.index("--effort") + 1], "medium")
        argv_x, _, _ = self.mod.build_invocation(
            "codex",
            "gpt-6.1-terra",
            "read-only",
            "hi",
            self.fx.repo,
            self.job_dir,
            out,
            gcfg,
            last,
            effort="high",
        )
        self.assertIn("model_reasoning_effort=high", argv_x)
        argv_n, _, _ = self.mod.build_invocation(
            "claude",
            "sonnet",
            "read-only",
            "hi",
            self.fx.repo,
            self.job_dir,
            out,
            gcfg,
            last,
        )
        self.assertNotIn("--effort", argv_n)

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
        spec_out = self.job_dir / "spec.md"
        res1 = self.fx.run_bin(
            "run-agent",
            "--project",
            "demo",
            "--job",
            self.job_id,
            "--stage",
            "spec",
            "--provider",
            "claude",
            "--model",
            "opus",
            "--effort",
            "high",
            "--mode",
            "read-only",
            "--prompt-file",
            str(prompt_file),
            "--output-file",
            str(spec_out),
            "--worktree",
            str(self.fx.repo),
        )
        self.assertEqual(res1.returncode, 0, res1.stderr)
        self.assertIn("Built by claude", spec_out.read_text())
        tel1 = json.loads((self.job_dir / "logs" / "spec-r0.json").read_text())
        self.assertEqual(tel1["tokens"]["input"], 100)
        self.assertEqual(tel1["effort"], "high")
        self.assertIsNone(tel1["error"])

        rev_out = self.job_dir / "round-1" / "review-code.md"
        res2 = self.fx.run_bin(
            "run-agent",
            "--project",
            "demo",
            "--job",
            self.job_id,
            "--stage",
            "review-code",
            "--provider",
            "codex",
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
