"""Tests for bin/_accounts.py: account resolution, role environment, error classes."""

from __future__ import annotations

import json
import os
import shutil
import sys
import unittest
from unittest import mock

from tests.helpers import REAL_HUB, HubFixture

sys.path.insert(0, str(REAL_HUB / "bin"))
import _accounts
from _common import FabrikmstaError, load_project_config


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
        "profiles": {
            "builder": {"account": "claude-a", "model": "opus", "effort": "medium"},
            "codex": {"account": "codex-a", "model": "gpt-x"},
            "gateway": {"account": "tokengate", "model": "m1"},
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
        # An account name is not a profile name: the loader says so...
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.expand_profiles(_gcfg(), pcfg)
        self.assertIn("roles.plan: unknown profile 'claude-a'", str(cm.exception))
        # ...and validate_project alone never accepts an unexpanded string.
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


def _expanded(role: object, gcfg: dict | None = None) -> dict:
    pcfg = _pcfg(name="own-repo", allowed=["claude-a", "codex-a", "tokengate"])
    pcfg["roles"] = {"build": role}
    return _accounts.expand_profiles(gcfg or _gcfg(), pcfg)["roles"]["build"]


class TestExpandProfiles(unittest.TestCase):
    def test_string_role_becomes_the_profiles_account_model_and_effort(self) -> None:
        # AC-1
        build = _expanded("builder")
        self.assertEqual(
            (build["account"], build["model"], build["effort"]),
            ("claude-a", "opus", "medium"),
        )
        self.assertNotIn("profile", build)  # same entry as a spelled-out file

    def test_changing_a_profile_changes_every_project_naming_it(self) -> None:
        # AC-2
        gcfg = _gcfg()
        one = _pcfg(name="one", allowed=["claude-a"])
        two = _pcfg(name="two", allowed=["claude-a"])
        for pcfg in (one, two):
            pcfg["roles"] = {"build": "builder"}
            pcfg["reviewers"] = {}
        gcfg["profiles"]["builder"]["model"] = "opus-next"
        models = [
            _accounts.expand_profiles(gcfg, p)["roles"]["build"]["model"]
            for p in (one, two)
        ]
        self.assertEqual(models, ["opus-next", "opus-next"])

    def test_object_entry_is_kept_and_profile_object_overrides(self) -> None:
        # AC-3
        full = {"account": "codex-a", "model": "mine", "effort": "high"}
        self.assertEqual(_expanded(dict(full)), full)
        over = _expanded({"profile": "builder", "effort": "low"})
        self.assertEqual(
            (over["account"], over["model"], over["effort"]),
            ("claude-a", "opus", "low"),
        )

    def test_unknown_profile_names_path_name_and_defined_profiles(self) -> None:
        # AC-4
        with self.assertRaises(FabrikmstaError) as cm:
            _expanded("nope")
        msg = str(cm.exception)
        for part in ("roles.build", "'nope'", "builder", "codex", "gateway"):
            self.assertIn(part, msg)

    def test_every_bad_name_is_listed_not_just_the_first(self) -> None:
        pcfg = _pcfg()
        pcfg["roles"]["build"] = "nope1"
        pcfg["reviewers"]["security"] = {"profile": "nope2"}
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.expand_profiles(_gcfg(), pcfg)
        msg = str(cm.exception)
        self.assertIn("roles.build", msg)
        self.assertIn("reviewers.security", msg)

    def test_profile_names_work_in_reviewers_and_fallback_lists(self) -> None:
        # AC-6
        pcfg = _pcfg()
        pcfg["reviewers"] = {"security": "gateway", "ux": {"profile": "codex"}}
        pcfg["roles"]["build"] = {
            "profile": "builder",
            "fallback": ["gateway", {"profile": "codex", "effort": "low"}],
        }
        out = _accounts.expand_profiles(_gcfg(), pcfg)
        self.assertEqual(out["reviewers"]["security"]["account"], "tokengate")
        self.assertEqual(out["reviewers"]["ux"]["model"], "gpt-x")
        self.assertEqual(
            out["profiles_used"],
            {
                "roles.build": "builder",
                "roles.build.fallback[0]": "gateway",
                "roles.build.fallback[1]": "codex",
                "reviewers.security": "gateway",
                "reviewers.ux": "codex",
            },
        )
        first, second = out["roles"]["build"]["fallback"]
        self.assertEqual((first["account"], first["model"]), ("tokengate", "m1"))
        self.assertEqual((second["account"], second["effort"]), ("codex-a", "low"))

    def test_reviewers_accept_profile_names(self) -> None:
        pcfg = _pcfg()
        pcfg["reviewers"] = {"code": "codex", "ux": {"profile": "builder"}}
        out = _accounts.expand_profiles(_gcfg(), pcfg)
        self.assertEqual(out["reviewers"]["code"]["account"], "codex-a")
        self.assertEqual(out["reviewers"]["ux"]["account"], "claude-a")
        self.assertEqual(
            out["profiles_used"], {"reviewers.code": "codex", "reviewers.ux": "builder"}
        )

    def test_input_is_not_changed_and_entries_are_independent_copies(self) -> None:
        gcfg = _gcfg()
        pcfg = _pcfg()
        pcfg["roles"] = {"a": "builder", "b": "builder"}
        out = _accounts.expand_profiles(gcfg, pcfg)
        self.assertEqual(pcfg["roles"], {"a": "builder", "b": "builder"})
        out["roles"]["a"]["model"] = "changed"
        self.assertEqual(out["roles"]["b"]["model"], "opus")
        self.assertEqual(gcfg["profiles"]["builder"]["model"], "opus")

    def test_profiles_used_cannot_be_written_by_the_project_file(self) -> None:
        pcfg = _pcfg()
        pcfg["profiles_used"] = {"roles.build": "builder"}
        self.assertNotIn("profiles_used", _accounts.expand_profiles(_gcfg(), pcfg))

    def test_a_group_or_malformed_value_is_left_for_validate_project(self) -> None:
        pcfg = _pcfg()
        pcfg["roles"]["plan"] = ["builder"]
        pcfg["reviewers"] = ["builder"]  # a list, not a map
        out = _accounts.expand_profiles(_gcfg(), pcfg)
        self.assertEqual(out["roles"]["plan"], ["builder"])
        self.assertEqual(out["reviewers"], ["builder"])
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.validate_project(_gcfg(), out)
        self.assertIn("reviewers: must be a JSON object", str(cm.exception))

    def test_names_that_are_not_non_empty_strings_are_refused(self) -> None:
        for bad in ("", None, 5, ["builder"], {"x": 1}, True):
            with self.subTest(name=bad), self.assertRaises(FabrikmstaError) as cm:
                _expanded({"profile": bad})
            self.assertIn("roles.build: unknown profile", str(cm.exception))
        with self.assertRaises(FabrikmstaError):
            _expanded("")

    def test_an_account_name_is_not_a_profile_name(self) -> None:
        # A string is only ever looked up in profiles, never in accounts.
        with self.assertRaises(FabrikmstaError) as cm:
            _expanded("claude-a")
        self.assertIn("unknown profile 'claude-a'", str(cm.exception))
        # Even when a profile of that name exists, the account is checked afterwards.
        gcfg = _gcfg()
        gcfg["profiles"]["tokengate"] = {"account": "claude-a", "model": "m"}
        self.assertEqual(_expanded("tokengate", gcfg)["account"], "claude-a")

    def test_a_profile_cannot_carry_fallback_or_name_another_profile(self) -> None:
        for extra in ({"fallback": [{"account": "tokengate"}]}, {"profile": "codex"}):
            gcfg = _gcfg()
            gcfg["profiles"]["builder"].update(extra)
            with self.subTest(extra=extra), self.assertRaises(FabrikmstaError) as cm:
                _expanded("builder", gcfg)
            self.assertIn("profile 'builder' is not usable", str(cm.exception))

    def test_malformed_profiles_are_refused_when_used(self) -> None:
        for bad in (
            "claude-a",
            {"account": "claude-a"},
            {"account": 3, "model": "m"},
            {"account": "claude-a", "model": "m", "effort": 1},
        ):
            gcfg = _gcfg()
            gcfg["profiles"]["builder"] = bad
            with self.subTest(bad=bad), self.assertRaises(FabrikmstaError):
                _expanded("builder", gcfg)

    def test_profiles_section_that_is_not_an_object_is_refused(self) -> None:
        gcfg = _gcfg()
        gcfg["profiles"] = ["builder"]
        with self.assertRaises(FabrikmstaError) as cm:
            _expanded("builder", gcfg)
        self.assertIn("profiles", str(cm.exception))

    def test_no_profiles_section_leaves_object_entries_alone(self) -> None:
        gcfg = _gcfg()
        del gcfg["profiles"]
        entry = {"account": "claude-a", "model": "m"}
        self.assertEqual(_expanded(dict(entry), gcfg), entry)


class TestProfilesThroughTheLoader(unittest.TestCase):
    """The account rules apply to what a profile brings in, on every load."""

    def setUp(self) -> None:
        self.fx = HubFixture()
        self.fx.register_project("demo")
        self.cfg_path = self.fx.hub / "config.json"
        self.path = self.fx.hub / "projects" / "demo.json"

    def tearDown(self) -> None:
        self.fx.cleanup()

    def _edit(self, path, fn) -> None:
        data = json.loads(path.read_text())
        fn(data)
        path.write_text(json.dumps(data))

    def _load(self, project: str = "demo") -> dict:
        return load_project_config(self.fx.hub, project)

    def test_template_uses_profiles_and_still_loads(self) -> None:
        # AC-9: fewer spelled-out models than on main (12), same roles.
        template = (REAL_HUB / "projects" / "_template.json").read_text()
        self.assertLess(template.count('"model"'), 12)
        cfg = self._load()
        build = cfg["roles"]["build"]
        self.assertEqual(
            (build["account"], build["model"], build["effort"]),
            ("codex-a", "gpt-6.1-terra", "medium"),
        )
        self.assertEqual(cfg["roles"]["verifier"]["model"], "opus")  # reviewer-cross

    def test_verifier_on_the_builders_provider_is_refused_naming_both_roles(
        self,
    ) -> None:
        # #28 AC-5: the template's verifier is claude; put the builder on claude too.
        self._edit(
            self.path, lambda c: c["roles"].update(build={"profile": "orchestrator"})
        )
        with self.assertRaises(FabrikmstaError) as cm:
            self._load()
        msg = str(cm.exception)
        self.assertIn("roles.verifier", msg)
        self.assertIn("roles.build", msg)
        self.assertIn("provider claude", msg)

    def test_a_build_fallback_on_the_verifiers_provider_is_refused(self) -> None:
        self._edit(
            self.path,
            lambda c: c["roles"]["build"].update(fallback=["reviewer-security"]),
        )
        with self.assertRaises(FabrikmstaError) as cm:
            self._load()
        self.assertIn("roles.build", str(cm.exception))

    def test_real_project_files_keep_the_verifier_off_the_builders_provider(
        self,
    ) -> None:
        # #28: both registered projects load. #79: on the real Claude-only
        # config they load only through cross_provider false, with the verifier
        # still on another account than the builder.
        shutil.copy(REAL_HUB / "config.json", self.cfg_path)
        for name in ("fabrikmsta", "rs-nightshift"):
            shutil.copy(
                REAL_HUB / "projects" / f"{name}.json",
                self.fx.hub / "projects" / f"{name}.json",
            )
            with self.subTest(project=name):
                cfg = self._load(name)
                self.assertIs(cfg["cross_provider"], False)
                self.assertEqual(cfg["roles"]["verifier"]["account"], "claude-b")
                self.assertEqual(cfg["roles"]["build"]["account"], "claude-a")
                self._edit(
                    self.fx.hub / "projects" / f"{name}.json",
                    lambda p: p.pop("cross_provider"),
                )
                with self.assertRaises(FabrikmstaError) as cm:
                    self._load(name)
                self.assertIn("roles.verifier", str(cm.exception))

    def test_two_projects_follow_one_profile_edit(self) -> None:
        # AC-2 through the loader, neither project file edited.
        self.fx.register_project("second")
        self._edit(
            self.cfg_path, lambda c: c["profiles"]["builder"].update(model="gpt-next")
        )
        for project in ("demo", "second"):
            self.assertEqual(self._load(project)["roles"]["build"]["model"], "gpt-next")

    def test_profile_account_not_in_allowed_accounts_is_refused(self) -> None:
        # AC-5
        self._edit(self.path, lambda p: p["allowed_accounts"].remove("codex-a"))
        with self.assertRaises(FabrikmstaError) as cm:
            self._load()
        msg = str(cm.exception)
        self.assertIn("roles.build: account 'codex-a' is not in allowed_accounts", msg)

    def test_profile_account_restricted_to_another_project_is_refused(self) -> None:
        # AC-5
        def setup(c):
            c["accounts"]["client-gw"] = {
                "provider": "claude-compatible",
                "only_projects": ["other"],
            }
            c["profiles"]["gw"] = {"account": "client-gw", "model": "m"}

        self._edit(self.cfg_path, setup)
        self._edit(self.path, lambda p: p["allowed_accounts"].append("client-gw"))
        self._edit(self.path, lambda p: p["roles"].update(build="gw"))
        with self.assertRaises(FabrikmstaError) as cm:
            self._load()
        self.assertIn("only_projects", str(cm.exception))
        self.assertIn("roles.build", str(cm.exception))

    def test_override_to_a_forbidden_account_is_refused(self) -> None:
        self._edit(
            self.path,
            lambda p: p["roles"].update(
                build={"profile": "builder", "account": "claude-b"}
            ),
        )
        with self.assertRaises(FabrikmstaError) as cm:
            self._load()
        self.assertIn("roles.build: account 'claude-b'", str(cm.exception))

    def test_forbidden_account_in_fallback_and_reviewers_is_refused(
        self,
    ) -> None:
        def setup(c):
            c["accounts"]["claude-b"]["only_projects"] = ["other"]
            c["profiles"]["b"] = {"account": "claude-b", "model": "m"}

        self._edit(self.cfg_path, setup)

        def use(p):
            p["roles"]["verifier"]["fallback"] = ["b"]
            p["reviewers"] = {
                "x": {"profile": "b"},
                "y": {"account": "claude-a", "model": "m", "fallback": ["b"]},
            }

        self._edit(self.path, use)
        with self.assertRaises(FabrikmstaError) as cm:
            self._load()
        msg = str(cm.exception)
        for path in (
            "roles.verifier.fallback[0]",
            "reviewers.x",
            "reviewers.y.fallback[0]",
        ):
            self.assertIn(f"- {path}: account 'claude-b'", msg)

    def test_checks_run_on_every_load_not_only_the_first(self) -> None:
        self._load()
        self._edit(self.path, lambda p: p["allowed_accounts"].remove("codex-a"))
        with self.assertRaises(FabrikmstaError):
            self._load()

    def test_profile_pointing_at_an_undefined_account_is_refused(self) -> None:
        self._edit(
            self.cfg_path, lambda c: c["profiles"]["builder"].update(account="ghost")
        )
        with self.assertRaises(FabrikmstaError) as cm:
            self._load()
        self.assertIn("account 'ghost'", str(cm.exception))

    def test_unknown_profile_in_a_project_file_is_refused_with_its_path(self) -> None:
        self._edit(self.path, lambda p: p["roles"].update(build="nope"))
        with self.assertRaises(FabrikmstaError) as cm:
            self._load()
        self.assertIn("roles.build", str(cm.exception))
        self.assertIn("'nope'", str(cm.exception))


class TestReviewerProvider(unittest.TestCase):
    """G6 (#31): a reviewer runs on another provider than the build role."""

    def _gcfg(self) -> dict:
        gcfg = _gcfg()
        gcfg["accounts"]["codex-b"] = {"provider": "codex"}
        return gcfg

    def _pcfg(self, build: dict, reviewers: dict) -> dict:
        return {
            "name": "client-x",
            "allowed_accounts": ["claude-a", "codex-a", "codex-b", "tokengate"],
            "roles": {"build": build},
            "reviewers": reviewers,
        }

    def test_same_provider_reviewer_is_refused_naming_reviewer_and_provider(
        self,
    ) -> None:  # AC-1
        pcfg = self._pcfg({"account": "codex-a"}, {"code": {"account": "codex-b"}})
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.validate_project(self._gcfg(), pcfg)
        msg = str(cm.exception)
        self.assertIn("reviewers.code", msg)
        self.assertIn("'codex'", msg)
        self.assertIn("roles.build", msg)

    def test_other_provider_reviewer_passes(self) -> None:
        pcfg = self._pcfg({"account": "codex-a"}, {"code": {"account": "claude-a"}})
        self.assertIsNone(_accounts.validate_project(self._gcfg(), pcfg))

    def test_a_reviewer_fallback_on_the_build_provider_is_refused(self) -> None:
        reviewer = {"account": "claude-a", "fallback": [{"account": "codex-b"}]}
        pcfg = self._pcfg({"account": "codex-a"}, {"code": reviewer})
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.validate_project(self._gcfg(), pcfg)
        self.assertIn("reviewers.code.fallback[0]", str(cm.exception))

    def test_a_build_fallback_on_a_reviewer_provider_is_refused_naming_both(
        self,
    ) -> None:
        build = {"account": "codex-a", "fallback": [{"account": "claude-a"}]}
        pcfg = self._pcfg(build, {"code": {"account": "claude-a"}})
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.validate_project(self._gcfg(), pcfg)
        msg = str(cm.exception)
        self.assertIn("reviewers.code", msg)
        self.assertIn("roles.build.fallback[0]", msg)
        self.assertIn("'claude'", msg)

    def test_a_gateway_reviewer_loads_with_a_warning_not_an_error(self) -> None:
        pcfg = self._pcfg({"account": "codex-a"}, {"sec": {"account": "tokengate"}})
        self.assertIsNone(_accounts.validate_project(self._gcfg(), pcfg))
        warnings = _accounts.reviewer_warnings(self._gcfg(), pcfg)
        self.assertEqual(len(warnings), 1)
        self.assertIn("reviewers.sec", warnings[0])
        self.assertIn("tokengate", warnings[0])

    def test_a_gateway_reviewer_on_a_gateway_build_is_only_warned_about(self) -> None:
        pcfg = self._pcfg({"account": "tokengate"}, {"sec": {"account": "tokengate"}})
        self.assertIsNone(_accounts.validate_project(self._gcfg(), pcfg))
        self.assertEqual(len(_accounts.reviewer_warnings(self._gcfg(), pcfg)), 1)

    def test_no_warning_for_a_real_provider_reviewer(self) -> None:
        pcfg = self._pcfg({"account": "codex-a"}, {"code": {"account": "claude-a"}})
        self.assertEqual(_accounts.reviewer_warnings(self._gcfg(), pcfg), [])

    def test_unknown_or_malformed_accounts_give_clear_errors_not_a_traceback(
        self,
    ) -> None:
        for reviewer in ({"account": "ghost"}, {"account": ["x"]}, {"model": "m"}):
            pcfg = self._pcfg({"account": "codex-a"}, {"code": reviewer})
            with self.assertRaises(FabrikmstaError) as cm:
                _accounts.validate_project(self._gcfg(), pcfg)
            self.assertIn("reviewers.code", str(cm.exception))
            self.assertEqual(_accounts.reviewer_warnings(self._gcfg(), pcfg), [])

    def test_a_malformed_build_role_does_not_crash_the_rule(self) -> None:
        pcfg = self._pcfg("codex-a", {"code": {"account": "claude-a"}})
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.validate_project(self._gcfg(), pcfg)
        self.assertIn("roles.build: must be a JSON object", str(cm.exception))


class TestCrossProviderOptOut(unittest.TestCase):
    """#79: cross_provider false turns G5 and G6 off for one project."""

    def _gcfg(self) -> dict:
        gcfg = _gcfg()
        gcfg["accounts"]["claude-b"] = {"provider": "claude"}
        return gcfg

    def _pcfg(self, **extra) -> dict:
        b = {"account": "claude-b"}
        return {
            "name": "client-x",
            "allowed_accounts": ["claude-a", "claude-b"],
            "roles": {"build": {"account": "claude-a"}, "verifier": dict(b)},
            "reviewers": {"code": dict(b), "security": dict(b)},
            **extra,
        }

    def test_claude_only_project_loads_with_cross_provider_false(self) -> None:
        # AC-1
        pcfg = self._pcfg(cross_provider=False)
        self.assertIsNone(_accounts.validate_project(self._gcfg(), pcfg))

    def test_claude_only_project_is_refused_when_the_field_is_absent_or_true(
        self,
    ) -> None:
        # AC-1: the current G5 and G6 messages, unchanged.
        for extra in ({}, {"cross_provider": True}):
            with self.subTest(extra=extra):
                with self.assertRaises(FabrikmstaError) as cm:
                    _accounts.validate_project(self._gcfg(), self._pcfg(**extra))
                msg = str(cm.exception)
                for reviewer in ("code", "security"):
                    self.assertIn(
                        f"reviewers.{reviewer}: account 'claude-b' runs on provider "
                        "'claude', the same as roles.build",
                        msg,
                    )
                self.assertIn(
                    "roles.verifier: account 'claude-b' and roles.build account "
                    "'claude-a' are both on provider claude",
                    msg,
                )

    def test_a_non_bool_value_is_refused_naming_the_field_and_values(self) -> None:
        # AC-2: and the provider rules still apply, so "no" cannot turn them off.
        for bad in ("no", 0, None, "false"):
            with self.subTest(value=bad):
                pcfg = self._pcfg(cross_provider=bad)
                with self.assertRaises(FabrikmstaError) as cm:
                    _accounts.validate_project(self._gcfg(), pcfg)
                msg = str(cm.exception)
                self.assertIn("cross_provider: must be true or false", msg)
                self.assertIn("roles.verifier", msg)

    def test_the_opt_out_keeps_every_other_check(self) -> None:
        pcfg = self._pcfg(cross_provider=False)
        pcfg["allowed_accounts"].remove("claude-b")
        with self.assertRaises(FabrikmstaError) as cm:
            _accounts.validate_project(self._gcfg(), pcfg)
        self.assertIn(
            "reviewers.code: account 'claude-b' is not in allowed_accounts",
            str(cm.exception),
        )


class TestReviewerProviderThroughTheLoader(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = HubFixture()
        self.addCleanup(self.fx.cleanup)

    def test_both_real_projects_still_load_and_warn_about_nothing(self) -> None:
        shutil.copy(REAL_HUB / "config.json", self.fx.hub / "config.json")
        for name in ("fabrikmsta", "rs-nightshift"):
            shutil.copy(
                REAL_HUB / "projects" / f"{name}.json",
                self.fx.hub / "projects" / f"{name}.json",
            )
            cfg = load_project_config(self.fx.hub, name)
            gcfg = json.loads((self.fx.hub / "config.json").read_text())
            self.assertEqual(cfg["roles"]["build"]["account"], "claude-a", name)
            self.assertEqual(_accounts.reviewer_warnings(gcfg, cfg), [], name)

    def test_a_reviewer_named_by_a_codex_profile_is_refused(self) -> None:
        self.fx.register_project("demo")
        path = self.fx.hub / "projects" / "demo.json"
        data = json.loads(path.read_text())
        data["reviewers"] = {"code": "builder"}  # profile `builder` is a codex account
        path.write_text(json.dumps(data))
        with self.assertRaises(FabrikmstaError) as cm:
            load_project_config(self.fx.hub, "demo")
        msg = str(cm.exception)
        self.assertIn("reviewers.code", msg)
        self.assertIn("'codex'", msg)


class TestMalformedAccountsThroughTheCommands(unittest.TestCase):
    """A non-object account (or `accounts`) is one clear line, never a traceback."""

    CASES = (
        ("number", {"claude-a": 5}),
        ("null", {"claude-a": None}),
        ("list", {"claude-a": ["provider"]}),
        ("string", {"claude-a": "claude"}),
        ("accounts-is-a-list", ["claude-a"]),
        ("accounts-is-null", None),
    )
    COMMANDS = (
        ("fabrikmsta", "status"),
        ("fabrikmsta", "run", "--project", "demo"),
        ("job", "queue", "--project", "demo"),
    )

    def setUp(self) -> None:
        self.fx = HubFixture()
        self.addCleanup(self.fx.cleanup)
        self.fx.register_project("demo")
        for name in ("fabrikmsta", "doctor", "run-agent"):
            dest = self.fx.hub / "bin" / name
            shutil.copy(REAL_HUB / "bin" / name, dest)
            os.chmod(dest, 0o755)
        self.cfg_path = self.fx.hub / "config.json"
        self.good = json.loads(self.cfg_path.read_text())

    def _write(self, accounts: object) -> None:
        self.cfg_path.write_text(json.dumps({**self.good, "accounts": accounts}))

    def test_each_command_fails_in_one_line_without_a_traceback(self) -> None:
        for label, accounts in self.CASES:
            self._write(accounts)
            for cmd in self.COMMANDS:
                with self.subTest(case=label, command=" ".join(cmd)):
                    res = self.fx.run_bin(*cmd)
                    err = res.stderr.strip()
                    self.assertNotEqual(res.returncode, 0, res.stdout + err)
                    self.assertNotIn("Traceback", err)
                    self.assertEqual(len(err.splitlines()), 1, err)
                    self.assertIn("config.json", err)
                    if label.startswith("accounts-"):
                        self.assertIn('"accounts"', err)
                    else:
                        self.assertIn('"claude-a"', err)
                    self.assertIn("JSON object", err)

    def test_doctor_still_reports_the_same_cases_cleanly(self) -> None:
        for label, accounts in self.CASES:
            self._write(accounts)
            with self.subTest(case=label):
                res = self.fx.run_bin("doctor")
                self.assertEqual(res.returncode, 2, res.stderr + res.stdout)
                self.assertNotIn("Traceback", res.stderr)
                self.assertIn("[fail]", res.stdout)
                self.assertIn("config.json", res.stdout)
                self.assertIn("JSON object", res.stdout)

    def test_doctor_and_the_runner_use_the_same_wording(self) -> None:
        self._write({"claude-a": 5})
        problem = _accounts.accounts_problem(json.loads(self.cfg_path.read_text()))
        self.assertIsNotNone(problem)
        self.assertIn(problem, self.fx.run_bin("doctor").stdout)
        self.assertIn(problem, self.fx.run_bin("fabrikmsta", "status").stderr)


if __name__ == "__main__":
    unittest.main()
