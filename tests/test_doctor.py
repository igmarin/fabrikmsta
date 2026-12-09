"""Tests for bin/doctor helpers."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

from tests.helpers import REAL_HUB, HubFixture

sys.path.insert(0, str(REAL_HUB / "bin"))
from _common import FabrikmstaError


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

    def test_used_providers_walks_roles_reviewers_and_fallbacks(self) -> None:
        accounts = {
            "claude-a": {"provider": "claude"},
            "codex-a": {"provider": "codex"},
            "mlx-local": {"provider": "rapid-mlx"},
            "gw": {"provider": "claude-compatible"},
        }
        pcfg = {
            "roles": {
                "verifier": {
                    "account": "claude-a",
                    "model": "fable",
                    "fallback": [{"account": "gw", "model": "opus"}],
                },
                "build": {"account": "codex-a", "model": "gpt-6.1-terra"},
            },
            "reviewers": {
                "code": {"account": "mlx-local", "model": "q"},
                "ux": {"account": "claude-a", "model": "sonnet"},
            },
        }
        self.assertEqual(
            self.mod.used_providers([pcfg], accounts),
            {"claude", "codex", "rapid-mlx", "claude-compatible"},
        )
        self.assertEqual(
            self.mod.used_providers(
                [{"roles": {"verifier": {"account": "claude-a", "model": "fable"}}}],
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


FAKE_OK = '#!/bin/sh\necho "fake 1.0"\n'


class DoctorHub:
    """A hub whose doctor run passes, so a test changes only the field it is about.

    gh, claude and codex are fake binaries that exit 0, no mlx server is needed
    (the roles use claude and codex only), and every account folder exists
    inside the fixture's own HOME.
    """

    def __init__(self) -> None:
        self.fx = HubFixture()
        fx = self.fx
        fx.register_project("demo")
        shutil.copy(REAL_HUB / "bin" / "doctor", fx.hub / "bin" / "doctor")
        os.chmod(fx.hub / "bin" / "doctor", 0o755)
        for name in ("gh", "claude", "codex"):
            fake = fx.fake_bin / name
            fake.write_text(FAKE_OK)
            os.chmod(fake, 0o755)
        for folder in (".claude-personal", ".claude-work", ".codex-a"):
            (fx.home / folder).mkdir()
        self.edit_config(
            lambda c: c["accounts"]["codex-a"].update(env={"CODEX_HOME": "~/.codex-a"})
        )
        # Only claude and codex: the machine running the tests may not have a
        # local mlx model server.
        self.edit_project(lambda p: p.update(reviewers={"code": "reviewer-cross"}))

    def edit_config(self, fn) -> None:
        path = self.fx.hub / "config.json"
        cfg = json.loads(path.read_text())
        fn(cfg)
        path.write_text(json.dumps(cfg))

    def edit_project(self, fn, name: str = "demo") -> None:
        path = self.fx.hub / "projects" / f"{name}.json"
        cfg = json.loads(path.read_text())
        fn(cfg)
        path.write_text(json.dumps(cfg))

    def run(self):
        return self.fx.run_bin("doctor")

    def lines(self, res, needle: str) -> list[str]:
        return [x for x in res.stdout.splitlines() if needle in x]

    def cleanup(self) -> None:
        self.fx.cleanup()


class DoctorHubCase(unittest.TestCase):
    def setUp(self) -> None:
        self.hub = DoctorHub()
        self.addCleanup(self.hub.cleanup)


class TestDoctorAccounts(DoctorHubCase):
    def test_baseline_hub_passes(self) -> None:
        res = self.hub.run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertTrue(self.hub.lines(res, "[ok]    acct:claude-a"))
        self.assertTrue(self.hub.lines(res, "[ok]    acct:codex-a"))

    def test_missing_config_folder_fails_with_account_and_path(self) -> None:  # AC-1
        shutil.rmtree(self.hub.fx.home / ".claude-personal")
        res = self.hub.run()
        self.assertEqual(res.returncode, 2)
        line = self.hub.lines(res, "acct:claude-a")[0]
        self.assertTrue(line.startswith("[fail]"))
        self.assertIn(str(self.hub.fx.home / ".claude-personal"), line)
        self.assertIn("CLAUDE_CONFIG_DIR", line)

    def test_missing_codex_home_of_the_account_fails(self) -> None:
        shutil.rmtree(self.hub.fx.home / ".codex-a")
        res = self.hub.run()
        self.assertEqual(res.returncode, 2)
        self.assertTrue(self.hub.lines(res, "[fail]  acct:codex-a"))

    def test_relative_folder_fails(self) -> None:
        self.hub.edit_config(
            lambda c: c["accounts"]["claude-a"].update(
                env={"CLAUDE_CONFIG_DIR": "relative/dir"}
            )
        )
        res = self.hub.run()
        self.assertEqual(res.returncode, 2)
        self.assertIn("not an absolute path", self.hub.lines(res, "acct:claude-a")[0])

    def test_unused_account_is_not_checked(self) -> None:
        shutil.rmtree(self.hub.fx.home / ".claude-work")  # claude-b: no role uses it
        res = self.hub.run()
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertFalse(self.hub.lines(res, "acct:claude-b"))

    def test_unset_secret_fails_naming_the_variable(self) -> None:  # AC-2
        self.hub.edit_config(
            lambda c: c["accounts"]["claude-a"].update(secrets=["TOKENGATE_KEY"])
        )
        self.hub.fx.env.pop("TOKENGATE_KEY", None)
        res = self.hub.run()
        self.assertEqual(res.returncode, 2)
        line = self.hub.lines(res, "acct:claude-a")[0]
        self.assertTrue(line.startswith("[fail]"))
        self.assertIn("TOKENGATE_KEY", line)

    def test_set_secret_passes_and_its_value_never_prints(self) -> None:  # AC-2
        self.hub.edit_config(
            lambda c: c["accounts"]["claude-a"].update(secrets=["TOKENGATE_KEY"])
        )
        self.hub.fx.env["TOKENGATE_KEY"] = "s3cr3t-xyz"
        res = self.hub.run()
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertNotIn("s3cr3t-xyz", res.stdout + res.stderr)
        self.hub.fx.env["TOKENGATE_KEY"] = ""  # empty counts as unset
        self.assertEqual(self.hub.run().returncode, 2)

    def test_a_value_pasted_as_a_secret_name_is_not_echoed(self) -> None:
        self.hub.edit_config(
            lambda c: c["accounts"]["claude-a"].update(secrets=["sk-live-s3cr3t-xyz"])
        )
        res = self.hub.run()
        self.assertEqual(res.returncode, 2)
        self.assertNotIn("s3cr3t-xyz", res.stdout + res.stderr)
        self.assertIn("not a variable name", self.hub.lines(res, "acct:claude-a")[0])

    def test_codex_account_without_codex_home_warns(self) -> None:  # AC-7
        self.hub.edit_config(lambda c: c["accounts"]["codex-a"].pop("env"))
        res = self.hub.run()
        self.assertEqual(res.returncode, 0, "a warning alone must not fail doctor")
        line = self.hub.lines(res, "acct:codex-a")[0]
        self.assertTrue(line.startswith("[warn]"))
        self.assertIn("~/.codex", line)

    def test_provider_wide_codex_home_replaces_the_warning(self) -> None:  # AC-7
        self.hub.edit_config(lambda c: c["accounts"]["codex-a"].pop("env"))
        shared = self.hub.fx.home / "shared-codex"
        shared.mkdir()
        self.hub.edit_config(
            lambda c: c["providers"]["codex"].update(codex_home=str(shared))
        )
        res = self.hub.run()
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertTrue(self.hub.lines(res, "[ok]    acct:codex-a"))
        shared.rmdir()
        res = self.hub.run()
        self.assertEqual(res.returncode, 2)
        self.assertIn("codex_home", self.hub.lines(res, "acct:codex-a")[0])


GATEWAY = {
    "provider": "claude-compatible",
    "base_url": "https://user:hunter2pw@gw.example.com/v1",
    "secrets": ["GW_KEY"],
}


class TestDoctorGateway(DoctorHubCase):
    def use_gateway(self, **account) -> None:
        def add_account(c) -> None:
            c["accounts"]["gw"] = {**GATEWAY, **account}

        def use_it(p) -> None:
            if "gw" not in p["allowed_accounts"]:
                p["allowed_accounts"].append("gw")
            p["roles"]["verifier"]["account"] = "gw"

        self.hub.edit_config(add_account)
        self.hub.edit_project(use_it)
        self.hub.fx.env["GW_KEY"] = "gw-key-value-1"

    def test_valid_gateway_passes_without_printing_url_or_key(self) -> None:
        self.use_gateway()
        res = self.hub.run()
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertTrue(self.hub.lines(res, "[ok]    acct:gw"))
        self.assertNotIn("hunter2pw", res.stdout + res.stderr)
        self.assertNotIn("gw-key-value-1", res.stdout + res.stderr)

    def test_gateway_reviewer_prints_a_warn_line_and_keeps_exit_zero(self) -> None:
        # AC-2: a reviewer on a claude-compatible account loads, doctor warns.
        self.use_gateway()
        self.hub.edit_project(lambda p: p["reviewers"].update(sec={"account": "gw"}))
        res = self.hub.run()
        self.assertEqual(res.returncode, 0, res.stdout)
        warns = [x for x in self.hub.lines(res, "[warn]") if "reviewers.sec" in x]
        self.assertEqual(len(warns), 1, res.stdout)
        self.assertIn("proj:demo", warns[0])
        self.assertIn("'gw'", warns[0])
        self.assertNotIn("hunter2pw", res.stdout + res.stderr)

    def test_same_provider_reviewer_fails_the_project_line(self) -> None:
        self.hub.edit_project(lambda p: p["reviewers"].update(code="builder"))
        res = self.hub.run()
        self.assertEqual(res.returncode, 2)
        self.assertTrue(self.hub.lines(res, "[fail]  proj:demo"), res.stdout)
        self.assertIn("reviewers.code", res.stdout)

    def test_cross_provider_false_loads_with_one_warn_line(self) -> None:
        # #79 AC-3: the same-provider reviewer above, opted out, is a warning.
        self.hub.edit_project(
            lambda p: p.update(cross_provider=False, reviewers={"code": "builder"})
        )
        res = self.hub.run()
        self.assertEqual(res.returncode, 0, res.stdout)
        warns = [x for x in self.hub.lines(res, "[warn]") if "cross_provider" in x]
        self.assertEqual(len(warns), 1, res.stdout)
        self.assertIn("proj:demo", warns[0])
        self.assertIn("builder's provider", warns[0])

    def test_no_cross_provider_warn_line_by_default(self) -> None:
        res = self.hub.run()
        self.assertFalse(self.hub.lines(res, "cross_provider"), res.stdout)

    def test_no_warn_line_for_claude_reviewers(self) -> None:
        res = self.hub.run()
        self.assertFalse([x for x in self.hub.lines(res, "[warn]") if "reviewers" in x])

    def test_missing_or_non_http_base_url_fails(self) -> None:  # AC-6
        for bad in ("", "ftp://gw.example.com", 7):
            with self.subTest(base_url=bad):
                self.use_gateway(base_url=bad)
                res = self.hub.run()
                self.assertEqual(res.returncode, 2)
                self.assertIn("base_url", self.hub.lines(res, "acct:gw")[0])
                self.assertNotIn("ftp://", res.stdout)
        self.use_gateway()
        self.hub.edit_config(lambda c: c["accounts"]["gw"].pop("base_url"))
        res = self.hub.run()
        self.assertEqual(res.returncode, 2)
        self.assertIn("base_url", self.hub.lines(res, "acct:gw")[0])

    def test_gateway_must_name_exactly_one_secret(self) -> None:  # AC-6
        self.hub.fx.env["OTHER_KEY"] = "other-key-1"
        for bad in ([], ["GW_KEY", "OTHER_KEY"], "GW_KEY"):
            with self.subTest(secrets=bad):
                self.use_gateway(secrets=bad)
                res = self.hub.run()
                self.assertEqual(res.returncode, 2)
                self.assertIn(
                    "exactly one variable", " ".join(self.hub.lines(res, "acct:gw"))
                )

    def test_gateway_rules_match_what_run_agent_enforces(self) -> None:  # AC-6
        loader = importlib.machinery.SourceFileLoader(
            "run_agent_mod", str(REAL_HUB / "bin" / "run-agent")
        )
        spec = importlib.util.spec_from_loader("run_agent_mod", loader)
        run_agent = importlib.util.module_from_spec(spec)
        loader.exec_module(run_agent)
        doctor = load_doctor_mod()

        def run_agent_accepts(account) -> bool:
            try:
                run_agent.build_invocation(
                    account,
                    model="m",
                    mode="read-only",
                    prompt_text="p",
                    worktree=Path("/w"),
                    job_dir=Path("/j"),
                    output_file=Path("/j/o"),
                    gcfg={},
                    last_msg_file=Path("/j/l"),
                    env={"GW_KEY": "k"},
                    name="gw",
                )
            except FabrikmstaError:
                return False
            return True

        cases = [
            GATEWAY,
            {**GATEWAY, "base_url": "http://localhost:1"},
            {**GATEWAY, "base_url": "ftp://x"},
            {**GATEWAY, "base_url": None},
            {**GATEWAY, "secrets": []},
            {**GATEWAY, "secrets": ["GW_KEY", "B"]},
        ]
        for account in cases:
            with self.subTest(account=account):
                self.assertEqual(
                    run_agent_accepts(account),
                    not doctor._gateway_problems(account, "gw"),
                )


class TestDoctorEffort(DoctorHubCase):
    def test_every_value_run_agent_accepts_passes(self) -> None:  # AC-5
        for effort in ("low", "medium", "high", "xhigh", "max"):
            with self.subTest(effort=effort):
                self.hub.edit_project(
                    lambda p, e=effort: p["roles"]["verifier"].update(effort=e)
                )
                self.assertEqual(self.hub.run().returncode, 0)

    def test_run_agent_parser_and_doctor_share_one_list(self) -> None:  # AC-5
        res = subprocess.run(
            [
                "python3",
                str(REAL_HUB / "bin" / "run-agent"),
                *("--project", "p", "--job", "j", "--stage", "s", "--account", "a"),
                *("--model", "m", "--mode", "read-only", "--prompt-file", "x"),
                *("--output-file", "o", "--worktree", "w", "--effort", "bogus"),
            ],
            capture_output=True,
            text=True,
        )
        self.assertEqual(res.returncode, 2)
        for effort in load_doctor_mod().EFFORTS:
            self.assertIn(effort, res.stderr)

    def test_typo_in_a_role_fails_with_its_path(self) -> None:  # AC-5
        self.hub.edit_project(lambda p: p["roles"]["verifier"].update(effort="hgih"))
        res = self.hub.run()
        self.assertEqual(res.returncode, 2)
        line = self.hub.lines(res, "roles.verifier")[0]
        self.assertTrue(line.startswith("[fail]"))
        self.assertIn("'hgih'", line)

    def test_typo_in_a_fallback_and_reviewer_entry_fails(self) -> None:  # AC-5
        def typos(p) -> None:
            p["roles"]["verifier"]["fallback"] = [
                {"profile": "reviewer-security", "effort": "hgih"}
            ]
            # A claude profile: a codex reviewer would not load next to the codex build (#31).
            p["reviewers"] = {"code": {"profile": "reviewer-cross", "effort": 3}}

        self.hub.edit_project(typos)
        res = self.hub.run()
        self.assertEqual(res.returncode, 2)
        self.assertTrue(self.hub.lines(res, "roles.verifier.fallback[0]"))
        self.assertTrue(self.hub.lines(res, "reviewers.code"))

    def test_typo_in_a_profile_fails(self) -> None:  # AC-5
        self.hub.edit_config(
            lambda c: c["profiles"]["reviewer-cross"].update(effort="hgih")
        )
        res = self.hub.run()
        self.assertEqual(res.returncode, 2)
        line = self.hub.lines(res, "profile:reviewer-cross")[0]
        self.assertTrue(line.startswith("[fail]"))
        self.assertIn("'hgih'", line)


class TestDoctorRecords(DoctorHubCase):
    def state_repo(self) -> Path:
        path = self.hub.fx.hub / "state" / "demo"
        path.mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(path)], check=True)
        return path

    def set_remote(self, remote) -> None:
        self.hub.edit_project(lambda p: p.update(records_remote=remote))

    def line(self, res) -> str:
        return next(
            x for x in res.stdout.splitlines() if "records_remote" in x or "origin" in x
        )

    def test_empty_remote_warns_and_does_not_change_exit_code(self) -> None:  # AC-3
        self.set_remote("")
        res = self.hub.run()
        self.assertEqual(res.returncode, 0, res.stdout)
        line = self.line(res)
        self.assertTrue(line.startswith("[warn]"))
        self.assertIn("proj:demo", line)

    def test_remote_set_but_repo_not_created_yet_is_fine(self) -> None:
        self.set_remote("git@example.com:o/r")
        res = self.hub.run()
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertIn("not created yet", res.stdout)

    def test_repo_without_origin_fails(self) -> None:
        self.set_remote("git@example.com:o/r")
        self.state_repo()
        res = self.hub.run()
        self.assertEqual(res.returncode, 2)
        self.assertTrue(self.line(res).startswith("[fail]"))
        self.assertIn("no origin remote", self.line(res))

    def test_matching_origin_passes_and_never_contacts_it(self) -> None:
        remote = "https://token-abc:x@nonexistent.invalid/o/r.git"
        self.set_remote(remote)
        repo = self.state_repo()
        subprocess.run(
            ["git", "-C", str(repo), "remote", "add", "origin", remote], check=True
        )
        res = self.hub.run()
        self.assertEqual(res.returncode, 0, res.stdout)
        self.assertTrue(self.line(res).startswith("[ok]"))
        self.assertNotIn("token-abc", res.stdout + res.stderr)

    def test_origin_that_differs_warns_without_printing_either_address(self) -> None:
        self.set_remote("git@example.com:o/r")
        repo = self.state_repo()
        subprocess.run(
            ["git", "-C", str(repo), "remote", "add", "origin", "git@example.com:o/x"],
            check=True,
        )
        res = self.hub.run()
        self.assertEqual(res.returncode, 0)
        self.assertTrue(self.line(res).startswith("[warn]"))
        self.assertNotIn("o/x", res.stdout)
        self.assertNotIn("o/r", res.stdout)

    def test_unusable_remote_values_fail(self) -> None:
        for bad in (" ", "-oops", 5, None):
            with self.subTest(records_remote=bad):
                self.set_remote(bad)
                res = self.hub.run()
                self.assertEqual(res.returncode, 2)
                self.assertNotIn("Traceback", res.stderr)


class TestDoctorMalformed(DoctorHubCase):
    def test_malformed_files_fail_without_a_traceback(self) -> None:
        def project(fn):
            return lambda hub: hub.edit_project(fn)

        def config(fn):
            return lambda hub: hub.edit_config(fn)

        def raw(name, text):
            return lambda hub: (hub.fx.hub / name).write_text(text)

        cases = {
            "config not json": raw("config.json", "{"),
            "config a list": raw("config.json", "[]"),
            "accounts null": config(lambda c: c.update(accounts=None)),
            "accounts list": config(lambda c: c.update(accounts=[])),
            "providers missing": config(lambda c: c.pop("providers")),
            "claude cmd missing": config(lambda c: c["providers"].update(claude={})),
            "ports a string": config(
                lambda c: c["providers"]["rapid-mlx"].update(candidate_ports="8000")
            ),
            "account a number": config(lambda c: c["accounts"].update({"claude-a": 1})),
            "env a list": config(lambda c: c["accounts"]["claude-a"].update(env=[])),
            "env value a number": config(
                lambda c: c["accounts"]["claude-a"].update(env={"CLAUDE_CONFIG_DIR": 1})
            ),
            "secrets a string": config(
                lambda c: c["accounts"]["claude-a"].update(secrets="KEY")
            ),
            "secrets with objects": config(
                lambda c: c["accounts"]["claude-a"].update(secrets=[{"a": 1}, None])
            ),
            "profiles a list": config(lambda c: c.update(profiles=[])),
            "profile effort a list": config(
                lambda c: c["profiles"]["builder"].update(effort=["high"])
            ),
            "project not json": raw("projects/demo.json", "{"),
            "project a list": raw("projects/demo.json", "[]"),
            "roles a list": project(lambda p: p.update(roles=[])),
            "role a number": project(lambda p: p["roles"].update(build=3)),
            "fallback a string": project(
                lambda p: p["roles"]["build"].update(fallback="x")
            ),
            "effort a dict": project(
                lambda p: p["roles"]["verifier"].update(effort={"a": 1})
            ),
            "records_remote a list": project(lambda p: p.update(records_remote=[])),
        }
        for name, mutate in cases.items():
            with self.subTest(name):
                hub = DoctorHub()
                self.addCleanup(hub.cleanup)
                mutate(hub)
                res = hub.run()
                self.assertNotIn("Traceback", res.stderr)
                self.assertEqual(res.returncode, 2, res.stdout)


class TestDoctorFreshCheckout(DoctorHubCase):  # #65 AC-6
    def warns(self, **fields) -> list[str]:
        self.hub.edit_project(lambda p: p.update(**fields))
        res = self.hub.run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        return [
            x
            for x in self.hub.lines(res, "[warn]")
            if "checks_fresh_checkout" in x and "proj:demo" in x
        ]

    def test_client_project_with_the_field_false_warns(self) -> None:
        self.assertEqual(len(self.warns(client=True, checks_fresh_checkout=False)), 1)

    def test_client_project_without_the_field_warns(self) -> None:
        self.hub.edit_project(lambda p: p.pop("checks_fresh_checkout"))
        self.assertEqual(len(self.warns(client=True)), 1)

    def test_client_project_with_the_field_does_not_warn(self) -> None:
        self.assertEqual(self.warns(client=True, checks_fresh_checkout=True), [])

    def test_non_client_project_does_not_warn(self) -> None:
        self.assertEqual(self.warns(client=False, checks_fresh_checkout=False), [])


if __name__ == "__main__":
    unittest.main()
