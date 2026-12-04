"""Tests for bin/doctor helpers."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import shutil
import unittest

from tests.helpers import REAL_HUB, HubFixture


def load_doctor_mod():
    path = REAL_HUB / "bin" / "doctor"
    loader = importlib.machinery.SourceFileLoader("doctor_mod", str(path))
    spec = importlib.util.spec_from_loader("doctor_mod", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class TestDoctor(unittest.TestCase):
    def setUp(self) -> None:
        self.mod = load_doctor_mod()

    def test_check_cli_reports_silent_failure_without_crashing(self) -> None:
        ok, detail = self.mod._check_cli("false", ["false"])
        self.assertFalse(ok)
        self.assertEqual(detail, "exit 1")

    def test_used_providers_walks_roles_routing_and_fallbacks(self) -> None:
        accounts = {
            "claude-a": {"provider": "claude"},
            "codex-a": {"provider": "codex"},
            "mlx-local": {"provider": "rapid-mlx"},
            "gw": {"provider": "claude-compatible"},
        }
        pcfg = {
            "roles": {
                "intake": {
                    "account": "claude-a",
                    "model": "fable",
                    "fallback": [{"account": "gw", "model": "opus"}],
                },
                "build": {"account": "codex-a", "model": "gpt-6.1-terra"},
            },
            "routing": {"low": {"code": {"account": "mlx-local", "model": "q"}}},
            "surface_reviewers": {
                "ui": {"ux": {"account": "claude-a", "model": "sonnet"}}
            },
        }
        self.assertEqual(
            self.mod.used_providers([pcfg], accounts),
            {"claude", "codex", "rapid-mlx", "claude-compatible"},
        )
        self.assertEqual(
            self.mod.used_providers(
                [{"roles": {"intake": {"account": "claude-a", "model": "fable"}}}],
                accounts,
            ),
            {"claude"},
        )


class TestDoctorProfiles(unittest.TestCase):
    def test_profile_checks_lists_each_profile_and_flags_bad_ones(self) -> None:
        mod = load_doctor_mod()
        gcfg = {
            "accounts": {"claude-a": {"provider": "claude"}},
            "profiles": {
                "builder": {"account": "claude-a", "model": "opus", "effort": "high"},
                "lost": {"account": "ghost", "model": "m"},
                "broken": {"account": "claude-a"},
            },
        }
        rows = {label: (ok, detail) for label, ok, detail in mod.profile_checks(gcfg)}
        self.assertEqual(rows["profile:builder"], (True, "claude-a opus high"))
        ok, detail = rows["profile:lost"]
        self.assertFalse(ok)
        self.assertIn("account 'ghost' is not defined", detail)
        self.assertFalse(rows["profile:broken"][0])
        self.assertEqual(
            mod.profile_checks({"profiles": 3})[0][:2], ("profiles", False)
        )
        # An accounts section of the wrong type must not crash the report.
        broken = {"accounts": None, "profiles": gcfg["profiles"]}
        self.assertTrue(all(not ok for _, ok, _ in mod.profile_checks(broken)))

    def test_doctor_output_lists_profiles_and_reports_undefined_account(self) -> None:
        fx = HubFixture()
        try:
            fx.register_project("demo")
            shutil.copy(REAL_HUB / "bin" / "doctor", fx.hub / "bin" / "doctor")
            os.chmod(fx.hub / "bin" / "doctor", 0o755)
            res = fx.run_bin("doctor")
            self.assertIn("profile:builder", res.stdout)
            self.assertIn("codex-a gpt-6.1-terra medium", res.stdout)
            cfg_path = fx.hub / "config.json"
            cfg = json.loads(cfg_path.read_text())
            cfg["profiles"]["orphan"] = {"account": "ghost", "model": "m"}
            cfg_path.write_text(json.dumps(cfg))
            res = fx.run_bin("doctor")
            self.assertEqual(res.returncode, 2)
            line = next(x for x in res.stdout.splitlines() if "profile:orphan" in x)
            self.assertTrue(line.startswith("[fail]"))
            self.assertIn("account 'ghost' is not defined", line)
        finally:
            fx.cleanup()


class TestDoctorSkills(unittest.TestCase):
    def test_doctor_flags_missing_skill(self) -> None:
        fx = HubFixture()
        try:
            fx.register_project("demo")
            shutil.copy(REAL_HUB / "bin" / "doctor", fx.hub / "bin" / "doctor")
            os.chmod(fx.hub / "bin" / "doctor", 0o755)
            cfg_path = fx.hub / "projects" / "demo.json"
            cfg = json.loads(cfg_path.read_text())
            cfg["roles"]["build"]["skills"] = ["/nonexistent/skill"]
            cfg_path.write_text(json.dumps(cfg))
            res = fx.run_bin("doctor")
            self.assertEqual(res.returncode, 2)
            self.assertIn("skill not found: /nonexistent/skill/SKILL.md", res.stdout)
        finally:
            fx.cleanup()


if __name__ == "__main__":
    unittest.main()
