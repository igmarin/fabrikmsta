"""Tests for bin/doctor helpers."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import unittest

from tests.helpers import REAL_HUB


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
        pcfg = {
            "roles": {
                "intake": {"provider": "claude", "model": "fable",
                           "fallback": [{"provider": "claude", "model": "opus"}]},
                "build": {"provider": "codex", "model": "gpt-6.1-terra"},
            },
            "routing": {"low": {"code": {"provider": "rapid-mlx", "model": "q"}}},
            "surface_reviewers": {"ui": {"ux": {"provider": "claude", "model": "sonnet"}}},
        }
        self.assertEqual(self.mod.used_providers([pcfg]), {"claude", "codex", "rapid-mlx"})
        self.assertEqual(
            self.mod.used_providers([{"roles": {"intake": {"provider": "claude", "model": "fable"}}}]),
            {"claude"},
        )


if __name__ == "__main__":
    unittest.main()
