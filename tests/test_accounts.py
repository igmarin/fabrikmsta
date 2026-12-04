"""Tests for bin/_accounts.py: account resolution, role environment, error classes."""

from __future__ import annotations

import os
import sys
import unittest
from unittest import mock

from tests.helpers import REAL_HUB

sys.path.insert(0, str(REAL_HUB / "bin"))
import _accounts
from _common import FabrikmstaError


def _gcfg() -> dict:
    return {
        "accounts": {
            "claude-a": {
                "provider": "claude",
                "env": {"CLAUDE_CONFIG_DIR": "~/.claude-a"},
            },
            "codex-a": {"provider": "codex", "env": {"CODEX_HOME": "~/.codex-a"}},
            "tokengate": {
                "provider": "claude-compatible",
                "base_url": "https://gateway.invalid",
                "secrets": ["FAKE_GATEWAY_KEY"],
                "only_projects": ["client-x"],
            },
        },
        "error_patterns": {
            "claude": {
                "quota": ["usage limit reached", r"quota\s+exceeded"],
                "auth": ["invalid api key"],
                "model-unavailable": ["model .* not available"],
            },
        },
    }


def _pcfg(name: str = "client-x", allowed: list[str] | None = None) -> dict:
    return {
        "name": name,
        "allowed_accounts": ["claude-a", "tokengate"] if allowed is None else allowed,
        "env_allow": ["FAKE_ALLOWED_VAR"],
        "roles": {
            "build": {
                "account": "claude-a",
                "fallback": [{"account": "tokengate"}],
            },
        },
        "reviewers": {"security": {"account": "tokengate"}},
    }


FAKE_ENV = {
    "PATH": "/usr/bin",
    "HOME": "/home/fake",
    "LANG": "C.UTF-8",
    "FABRIKMSTA_TEST_LEAK": "x",
    "FAKE_ALLOWED_VAR": "allowed",
    "FAKE_GATEWAY_KEY": "made-up-key",
    "CLAUDE_CONFIG_DIR": "/operator/own/claude",
    "CLAUDE_CODE_OAUTH_TOKEN": "made-up-token",
}


class TestResolve(unittest.TestCase):
    def test_returns_allowed_account(self) -> None:
        gcfg = _gcfg()
        self.assertIs(
            _accounts.resolve(gcfg, _pcfg(), "claude-a"), gcfg["accounts"]["claude-a"]
        )

    def test_refuses_account_not_in_allowed_accounts(self) -> None:
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.resolve(_gcfg(), _pcfg(), "codex-a")
        self.assertIn("codex-a", str(cm.exception))
        self.assertIn("client-x", str(cm.exception))

    def test_refuses_account_whose_only_projects_excludes_project(self) -> None:
        pcfg = _pcfg(name="own-repo", allowed=["tokengate"])
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.resolve(_gcfg(), pcfg, "tokengate")
        self.assertIn("tokengate", str(cm.exception))
        self.assertIn("own-repo", str(cm.exception))

    def test_refuses_unknown_account(self) -> None:
        pcfg = _pcfg(allowed=["ghost"])
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.resolve(_gcfg(), pcfg, "ghost")
        self.assertIn("ghost", str(cm.exception))
        self.assertIn("client-x", str(cm.exception))

    def test_missing_allowed_accounts_refuses(self) -> None:
        pcfg = _pcfg()
        del pcfg["allowed_accounts"]
        with self.assertRaises(FabrikmstaError):
            _accounts.resolve(_gcfg(), pcfg, "claude-a")

    def test_string_instead_of_list_is_refused(self) -> None:
        # "claude-ab" as a string would otherwise contain "claude-a".
        with self.assertRaises(FabrikmstaError):
            _accounts.resolve(_gcfg(), _pcfg(allowed="claude-ab"), "claude-a")
        gcfg = _gcfg()
        gcfg["accounts"]["tokengate"]["only_projects"] = "client-xy"
        with self.assertRaises(FabrikmstaError):
            _accounts.resolve(gcfg, _pcfg(), "tokengate")


class TestRoleEnv(unittest.TestCase):
    def setUp(self) -> None:
        patcher = mock.patch.dict(os.environ, FAKE_ENV, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_leak_variable_excluded_and_env_allow_included(self) -> None:
        os.environ["FABRIKMSTA_TEST_LEAK"] = "x"
        env = _accounts.role_env(_gcfg()["accounts"]["claude-a"], _pcfg())
        self.assertNotIn("FABRIKMSTA_TEST_LEAK", env)
        self.assertEqual(env["FAKE_ALLOWED_VAR"], "allowed")

    def test_exact_contents_for_claude_account(self) -> None:
        env = _accounts.role_env(_gcfg()["accounts"]["claude-a"], _pcfg())
        self.assertEqual(
            env,
            {
                "PATH": "/usr/bin",
                "HOME": "/home/fake",
                "LANG": "C.UTF-8",
                "CLAUDE_CONFIG_DIR": os.path.expanduser("~/.claude-a"),
                "FAKE_ALLOWED_VAR": "allowed",
            },
        )
        # Another account's secret and the operator's own auth token stay out.
        self.assertNotIn("FAKE_GATEWAY_KEY", env)
        self.assertNotIn("CLAUDE_CODE_OAUTH_TOKEN", env)

    def test_secrets_read_by_name(self) -> None:
        env = _accounts.role_env(_gcfg()["accounts"]["tokengate"], _pcfg())
        self.assertEqual(env["FAKE_GATEWAY_KEY"], "made-up-key")
        self.assertNotIn("CLAUDE_CONFIG_DIR", env)

    def test_unset_names_are_skipped(self) -> None:
        account = {"provider": "claude", "secrets": ["FAKE_UNSET_SECRET"]}
        pcfg = {"name": "p", "env_allow": ["FAKE_UNSET_ALLOWED"]}
        env = _accounts.role_env(account, pcfg)
        self.assertNotIn("FAKE_UNSET_SECRET", env)
        self.assertNotIn("FAKE_UNSET_ALLOWED", env)
        self.assertNotIn("TERM", env)

    def test_account_variable_wins_over_env_allow(self) -> None:
        pcfg = {"name": "p", "env_allow": ["CLAUDE_CONFIG_DIR"]}
        env = _accounts.role_env(_gcfg()["accounts"]["claude-a"], pcfg)
        self.assertEqual(env["CLAUDE_CONFIG_DIR"], os.path.expanduser("~/.claude-a"))

    def test_returns_new_dict(self) -> None:
        env = _accounts.role_env(_gcfg()["accounts"]["claude-a"], _pcfg())
        self.assertIsNot(env, os.environ)
        env["PATH"] = "changed"
        self.assertEqual(os.environ["PATH"], "/usr/bin")


class TestClassify(unittest.TestCase):
    def test_each_class_matches_sample_text(self) -> None:
        gcfg = _gcfg()
        cases = {
            "Error: Usage limit reached, try later": "quota",
            "QUOTA   exceeded for this month": "quota",
            "401: Invalid API key provided": "auth",
            "The model fable-9 is not available right now": "model-unavailable",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(_accounts.classify("claude", text, gcfg), expected)

    def test_unmatched_text_is_other(self) -> None:
        self.assertEqual(
            _accounts.classify("claude", "segmentation fault", _gcfg()), "other"
        )

    def test_provider_without_patterns_is_other(self) -> None:
        self.assertEqual(
            _accounts.classify("codex", "usage limit reached", _gcfg()), "other"
        )
        self.assertEqual(
            _accounts.classify("claude", "usage limit reached", {}), "other"
        )

    def test_stopping_class_wins_over_fallback_class(self) -> None:
        text = "model x not available: usage limit reached"
        self.assertEqual(_accounts.classify("claude", text, _gcfg()), "quota")

    def test_invalid_pattern_raises(self) -> None:
        gcfg = {"error_patterns": {"claude": {"auth": ["("]}}}
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.classify("claude", "anything", gcfg)
        self.assertIn("error_patterns.claude.auth", str(cm.exception))


class TestValidateProject(unittest.TestCase):
    def test_valid_project_passes(self) -> None:
        self.assertIsNone(_accounts.validate_project(_gcfg(), _pcfg()))

    def test_reports_bad_fallback_with_path(self) -> None:
        pcfg = _pcfg()
        pcfg["roles"]["build"]["fallback"].append({"account": "codex-a"})
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.validate_project(_gcfg(), pcfg)
        msg = str(cm.exception)
        self.assertIn("roles.build.fallback[1]", msg)
        self.assertIn("codex-a", msg)
        self.assertNotIn("fallback[0]", msg)

    def test_lists_every_bad_entry(self) -> None:
        pcfg = _pcfg(name="own-repo", allowed=["claude-a", "tokengate"])
        pcfg["roles"]["plan"] = {"account": "codex-a"}
        pcfg["roles"]["verify"] = {"provider": "claude"}
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.validate_project(_gcfg(), pcfg)
        msg = str(cm.exception)
        for path in (
            "roles.build.fallback[0]",
            "roles.plan",
            "roles.verify",
            "reviewers.security",
        ):
            self.assertIn(path, msg)
        self.assertNotIn("roles.build:", msg)

    def test_env_allow_naming_foreign_secret_is_refused(self) -> None:
        # AC-7: the leak reproduced in review of PR #39.
        gcfg = {
            "accounts": {
                "mine": {"provider": "claude"},
                "client": {
                    "provider": "claude-compatible",
                    "secrets": ["OTHER_SECRET"],
                    "only_projects": ["clientx"],
                },
            }
        }
        pcfg = {
            "name": "personal",
            "allowed_accounts": ["mine"],
            "env_allow": ["OTHER_SECRET"],
            "roles": {"build": {"account": "mine"}},
        }
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.validate_project(gcfg, pcfg)
        msg = str(cm.exception)
        for part in ("OTHER_SECRET", "'client'", "'personal'", "env_allow"):
            self.assertIn(part, msg)

    def test_env_allow_naming_secret_of_allowed_account_is_accepted(self) -> None:
        pcfg = _pcfg()
        pcfg["env_allow"] = ["FAKE_GATEWAY_KEY"]  # secret of tokengate, allowed here
        self.assertIsNone(_accounts.validate_project(_gcfg(), pcfg))

    def test_role_that_is_not_an_object_is_reported(self) -> None:
        pcfg = _pcfg()
        pcfg["roles"]["plan"] = "claude-a"
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.validate_project(_gcfg(), pcfg)
        self.assertIn("roles.plan: must be a JSON object", str(cm.exception))

    def test_reviewer_that_is_not_an_object_is_reported(self) -> None:
        pcfg = _pcfg()
        pcfg["reviewers"]["ux"] = ["claude-a"]
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.validate_project(_gcfg(), pcfg)
        self.assertIn("reviewers.ux: must be a JSON object", str(cm.exception))

    def test_fallback_that_is_not_a_list_of_objects_is_reported(self) -> None:
        pcfg = _pcfg()
        pcfg["roles"]["build"]["fallback"] = "tokengate"
        pcfg["reviewers"]["security"]["fallback"] = ["tokengate"]
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.validate_project(_gcfg(), pcfg)
        msg = str(cm.exception)
        self.assertIn("roles.build.fallback: must be a JSON list", msg)
        self.assertIn("reviewers.security.fallback[0]: must be a JSON object", msg)

    def test_account_env_value_not_a_string_is_reported(self) -> None:
        gcfg = _gcfg()
        gcfg["accounts"]["claude-a"]["env"] = {"CLAUDE_CONFIG_DIR": 7}
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.validate_project(gcfg, _pcfg())
        self.assertIn("roles.build:", str(cm.exception))
        self.assertIn("env.CLAUDE_CONFIG_DIR", str(cm.exception))
        with self.assertRaises(FabrikmstaError):
            _accounts.role_env(gcfg["accounts"]["claude-a"], _pcfg())


if __name__ == "__main__":
    unittest.main()
