"""Tests for bin/_common.py load_project_config: required account fields and validation."""

from __future__ import annotations

import json
import sys
import unittest

from tests.helpers import REAL_HUB, HubFixture, pinned_config, pinned_template

sys.path.insert(0, str(REAL_HUB / "bin"))
from _common import FabrikmstaError, load_project_config


class TestLoadProjectConfig(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = HubFixture()
        self.fx.register_project("demo")
        self.path = self.fx.hub / "projects" / "demo.json"

    def tearDown(self) -> None:
        self.fx.cleanup()

    def _edit(self, **changes) -> dict:
        cfg = json.loads(self.path.read_text())
        for key, value in changes.items():
            if value is None:
                cfg.pop(key, None)
            else:
                cfg[key] = value
        self.path.write_text(json.dumps(cfg))
        return cfg

    def _load(self, project: str = "demo") -> dict:
        return load_project_config(self.fx.hub, project)

    def test_template_loads_with_defaults(self) -> None:
        self._edit(env_allow=None, name=None)
        cfg = self._load()
        self.assertEqual(cfg["name"], "demo")
        self.assertEqual(cfg["env_allow"], [])
        self.assertEqual(cfg["records_remote"], "")

    def test_missing_account_fields_are_named_in_one_message(self) -> None:
        # AC-1
        self._edit(allowed_accounts=None, records_remote=None)
        with self.assertRaises(FabrikmstaError) as cm:
            self._load()
        msg = str(cm.exception)
        self.assertIn("allowed_accounts", msg)
        self.assertIn("records_remote", msg)
        res = self.fx.run_bin("job", "queue", "--project", "demo")
        self.assertEqual(res.returncode, 1)
        self.assertIn("allowed_accounts", res.stderr)
        self.assertIn("records_remote", res.stderr)

    def test_file_cannot_claim_another_projects_name(self) -> None:
        # Review of #12, item 1: personal.json saying "clientx" must not get
        # the account only clientx may use.
        cfg_path = self.fx.hub / "config.json"
        gcfg = json.loads(cfg_path.read_text())
        gcfg["accounts"]["client-gw"] = {
            "provider": "claude-compatible",
            "base_url": "https://gateway.invalid",
            "secrets": ["FAKE_GATEWAY_KEY"],
            "only_projects": ["clientx"],
        }
        cfg_path.write_text(json.dumps(gcfg))
        cfg = json.loads(self.path.read_text())
        cfg["name"] = "clientx"
        cfg["allowed_accounts"] = ["client-gw"]
        cfg["roles"] = {"build": {"account": "client-gw", "model": "m"}}
        cfg["reviewers"] = {"code": {"account": "client-gw", "model": "m"}}
        (self.fx.hub / "projects" / "personal.json").write_text(json.dumps(cfg))
        with self.assertRaises(FabrikmstaError) as cm:
            self._load("personal")
        self.assertIn("projects/personal.json", str(cm.exception))
        self.assertIn("'clientx'", str(cm.exception))
        # Without the name, the file is "personal" and only_projects refuses it.
        cfg.pop("name")
        (self.fx.hub / "projects" / "personal.json").write_text(json.dumps(cfg))
        with self.assertRaises(FabrikmstaError) as cm:
            self._load("personal")
        self.assertIn("only_projects", str(cm.exception))

    def test_forbidden_role_account_is_refused_by_the_loader(self) -> None:
        cfg = json.loads(self.path.read_text())
        cfg["roles"]["build"]["account"] = "claude-b"
        self.path.write_text(json.dumps(cfg))
        with self.assertRaises(FabrikmstaError) as cm:
            self._load()
        self.assertTrue(
            str(cm.exception).startswith(
                "project 'demo' has account or environment problems:\n"
            )
        )
        self.assertIn("roles.build: account 'claude-b'", str(cm.exception))

    def test_reviewers_are_checked_like_roles(self) -> None:
        # Owner decision O1 on #25: reviewer entries name accounts, profiles allowed.
        cfg = json.loads(self.path.read_text())
        cfg["reviewers"] = {
            "code": {
                "profile": "reviewer-cross",
                "fallback": [{"account": "claude-b"}],
            },
            "ux": {"provider": "claude", "model": "x"},
            "ui": "no-such-profile",
            "security": {"account": "claude-b", "model": "opus"},
        }
        self.path.write_text(json.dumps(cfg))
        with self.assertRaises(FabrikmstaError) as cm:
            self._load()
        self.assertIn(
            "reviewers.ui: unknown profile 'no-such-profile'", str(cm.exception)
        )
        cfg["reviewers"].pop("ui")
        self.path.write_text(json.dumps(cfg))
        with self.assertRaises(FabrikmstaError) as cm:
            self._load()
        msg = str(cm.exception)
        self.assertIn("reviewers.code.fallback[0]: account 'claude-b'", msg)
        self.assertIn('reviewers.ux: no "account" set', msg)
        self.assertIn("reviewers.security: account 'claude-b'", msg)
        cfg["reviewers"] = {"code": "reviewer-cross"}
        self.path.write_text(json.dumps(cfg))
        self.assertEqual(self._load()["reviewers"]["code"]["account"], "claude-a")

    def test_project_without_reviewers_does_not_load(self) -> None:
        # Owner decision O1 on #25: an empty review stage would pass every PR unreviewed.
        for value in (None, {}, [], "code"):
            with self.subTest(reviewers=value):
                cfg = json.loads(self.path.read_text())
                cfg.pop("reviewers", None)
                if value is not None:
                    cfg["reviewers"] = value
                self.path.write_text(json.dumps(cfg))
                with self.assertRaises(FabrikmstaError) as cm:
                    self._load()
                self.assertIn("projects/demo.json has no reviewers", str(cm.exception))
                res = self.fx.run_bin("job", "queue", "--project", "demo")
                self.assertEqual(res.returncode, 1)
                self.assertIn("has no reviewers", res.stderr)
                self.assertNotIn("Traceback", res.stderr)

    def test_registered_projects_load_in_the_new_shape(self) -> None:
        # #25 entry 29: roles plan, build, verifier; reviewers; checks_dir; ticket_sections.
        cfg_path = self.fx.hub / "config.json"
        for path in sorted((REAL_HUB / "projects").glob("*.json")):
            name = path.stem.lstrip("_")
            with self.subTest(project=name):
                data = json.loads(path.read_text())
                data["name"] = name
                if path.name == "_template.json":
                    # cross_provider true on the Claude-only config is refused by
                    # design (#79), so the template's shape is loaded on the suite's.
                    data["allowed_accounts"] = pinned_template()["allowed_accounts"]
                    cfg_path.write_text(json.dumps(pinned_config()))
                else:
                    cfg_path.write_text((REAL_HUB / "config.json").read_text())
                (self.fx.hub / "projects" / f"{name}.json").write_text(json.dumps(data))
                cfg = self._load(name)
                self.assertEqual(sorted(cfg["roles"]), ["build", "plan", "verifier"])
                self.assertEqual(sorted(cfg["reviewers"]), ["code", "security"])
                self.assertEqual(cfg["checks_dir"], ".fabrikmsta/checks")
                self.assertEqual(
                    cfg["ticket_sections"],
                    {"criteria": "Acceptance criteria", "steps": "Steps to verify"},
                )
                self.assertNotIn("security_checks", cfg)  # optional, absent by default
                for gone in ("routing", "surface_reviewers"):
                    self.assertNotIn(gone, cfg)

    def test_env_allow_refuses_provider_variables(self) -> None:
        # AC-10: these would override the named account's folder, token or URL.
        for var in (
            "ANTHROPIC_BASE_URL",
            "CLAUDE_CODE_OAUTH_TOKEN",
            "CODEX_HOME",
            "OPENAI_API_KEY",
        ):
            with self.subTest(var=var):
                self._edit(env_allow=[var])
                with self.assertRaises(FabrikmstaError) as cm:
                    self._load()
                self.assertIn(
                    f"env_allow: {var} selects or authenticates", str(cm.exception)
                )
        self._edit(env_allow=["DATABASE_URL", "SSH_AUTH_SOCK"])
        self.assertEqual(self._load()["env_allow"], ["DATABASE_URL", "SSH_AUTH_SOCK"])

    def test_project_name_must_be_plain(self) -> None:
        # AC-11: refused before any file is read; projects/demo.json exists.
        for name in ("x/../demo", "../projects/demo", ".", "..", "", "demo/"):
            with self.subTest(name=name):
                with self.assertRaises(FabrikmstaError) as cm:
                    self._load(name)
                self.assertIn("invalid project name", str(cm.exception))
        self.assertEqual(self._load("demo")["name"], "demo")


if __name__ == "__main__":
    unittest.main()
