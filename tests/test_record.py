"""Tests for bin/_record.py: records repo, stage commits, secret scan, wip branches."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from tests.helpers import REAL_HUB, HubFixture

sys.path.insert(0, str(REAL_HUB / "bin"))
import _record
from _common import FabrikmstaError

SECRET = "s3cr3t-value-123"
GIT_ID = {
    "GIT_AUTHOR_NAME": "Test User",
    "GIT_AUTHOR_EMAIL": "test@example.com",
    "GIT_COMMITTER_NAME": "Test User",
    "GIT_COMMITTER_EMAIL": "test@example.com",
}


def git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


class RecordCase(unittest.TestCase):
    def setUp(self) -> None:
        self.fx = HubFixture()
        self.fx.register_project("demo")
        self.hub = self.fx.hub
        env = mock.patch.dict(os.environ, {**GIT_ID, "FABRIKMSTA_HOME": str(self.hub)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("FAKE_SECRET", None)
        self.records = self.hub / "state" / "demo"
        self.job_dir = self.records / "jobs" / "001-x"
        self.job_dir.mkdir(parents=True)
        (self.job_dir / "job.json").write_text('{"id": "001-x"}\n')
        # Records get their own bare remote: origin.git already holds the target repo's main.
        self.records_remote = self.fx.tmp / "records.git"
        git(self.fx.tmp, "init", "-q", "--bare", str(self.records_remote))

    def tearDown(self) -> None:
        self.fx.cleanup()

    def add_secret_account(self) -> None:
        cfg_path = self.hub / "config.json"
        cfg = json.loads(cfg_path.read_text())
        cfg["accounts"]["gate"] = {
            "provider": "claude-compatible",
            "secrets": ["FAKE_SECRET"],
        }
        cfg_path.write_text(json.dumps(cfg))
        proj_path = self.hub / "projects" / "demo.json"
        proj = json.loads(proj_path.read_text())
        proj["allowed_accounts"].append("gate")
        proj_path.write_text(json.dumps(proj))


class TestEnsureRecordsRepo(RecordCase):
    def test_creates_repo_ignore_and_origin_and_is_idempotent(self) -> None:
        _record.ensure_records_repo(self.hub, "demo", str(self.records_remote))
        self.assertTrue((self.records / ".git").is_dir())
        ignore = (self.records / ".gitignore").read_text()
        self.assertEqual(ignore.splitlines(), [".lock", "running.json", "*.tmp"])
        self.assertEqual(
            git(self.records, "remote", "get-url", "origin"), str(self.records_remote)
        )

        _record.ensure_records_repo(self.hub, "demo", str(self.records_remote))
        self.assertEqual((self.records / ".gitignore").read_text(), ignore)
        _record.ensure_records_repo(self.hub, "demo", "/elsewhere.git")
        self.assertEqual(
            git(self.records, "remote", "get-url", "origin"), "/elsewhere.git"
        )
        _record.ensure_records_repo(self.hub, "demo", "")
        self.assertEqual(
            git(self.records, "remote", "get-url", "origin"), "/elsewhere.git"
        )

    def test_empty_remote_sets_no_origin(self) -> None:
        _record.ensure_records_repo(self.hub, "demo", "")
        self.assertEqual(git(self.records, "remote"), "")


class TestSecretValues(unittest.TestCase):
    def test_reads_allowed_accounts_skipping_unset_short_and_other_accounts(
        self,
    ) -> None:
        gcfg = {
            "accounts": {
                "a": {"secrets": ["SV_LONG", "SV_SHORT", "SV_UNSET"]},
                "b": {"secrets": ["SV_OTHER"]},
            }
        }
        pcfg = {"allowed_accounts": ["a", "missing"]}
        env = {
            "SV_LONG": "long-enough-1",
            "SV_SHORT": "local",
            "SV_OTHER": "other-value-1",
        }
        with mock.patch.dict(os.environ, env):
            os.environ.pop("SV_UNSET", None)
            self.assertEqual(
                _record.secret_values(gcfg, pcfg), {"SV_LONG": "long-enough-1"}
            )
        self.assertEqual(_record.secret_values({}, {}), {})


class TestCommitStage(RecordCase):
    def test_commit_message_and_push(self) -> None:
        _record.ensure_records_repo(self.hub, "demo", str(self.records_remote))
        (self.job_dir / ".lock").write_text("123\n")
        (self.job_dir / "running.json").write_text("{}\n")
        (self.records / "events.jsonl").write_text("{}\n")
        res = _record.commit_stage(self.hub, "demo", "001-x", "001-x build r1 -> gate")
        self.assertEqual(
            git(self.records, "log", "-1", "--format=%s"), "001-x build r1 -> gate"
        )
        self.assertEqual(res["commit"], git(self.records, "rev-parse", "HEAD"))
        self.assertTrue(res["pushed"])
        self.assertEqual(git(self.records_remote, "rev-parse", "main"), res["commit"])
        files = git(self.records, "ls-files").splitlines()
        self.assertIn("jobs/001-x/job.json", files)
        self.assertIn("events.jsonl", files)
        self.assertNotIn("jobs/001-x/.lock", files)
        self.assertNotIn("jobs/001-x/running.json", files)

        again = _record.commit_stage(self.hub, "demo", "001-x", "nothing new")
        self.assertIsNone(again["commit"])
        self.assertEqual(
            git(self.records, "log", "-1", "--format=%s"), "001-x build r1 -> gate"
        )

    def test_secret_value_refuses_commit_without_printing_it(self) -> None:
        self.add_secret_account()
        _record.ensure_records_repo(self.hub, "demo", "")
        _record.commit_stage(self.hub, "demo", "001-x", "first")
        head = git(self.records, "rev-parse", "HEAD")
        (self.job_dir / "notes.md").write_text(f"key is {SECRET}\n")
        secret_env = mock.patch.dict(os.environ, {"FAKE_SECRET": SECRET})
        with secret_env, self.assertRaises(FabrikmstaError) as ctx:
            _record.commit_stage(self.hub, "demo", "001-x", "001-x build r1 -> gate")
        text = str(ctx.exception)
        self.assertNotIn(SECRET, text)
        self.assertIn("jobs/001-x/notes.md", text)
        self.assertIn("FAKE_SECRET", text)
        self.assertEqual(git(self.records, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.records, "diff", "--cached", "--name-only"), "")

        # A file already staged (an earlier commit that failed) is scanned too.
        git(self.records, "add", "jobs/001-x/notes.md")
        with secret_env, self.assertRaises(FabrikmstaError):
            _record.commit_stage(self.hub, "demo", "001-x", "001-x build r1 -> gate")
        self.assertEqual(git(self.records, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.records, "diff", "--cached", "--name-only"), "")

    def test_scan_reads_staged_blobs_not_working_files(self) -> None:
        """AC-7: another writer changes a file around `git add`; the staged blob decides."""
        self.add_secret_account()
        _record.ensure_records_repo(self.hub, "demo", "")
        _record.commit_stage(self.hub, "demo", "001-x", "first")
        head = git(self.records, "rev-parse", "HEAD")
        notes = self.job_dir / "notes.md"
        notes.write_text("clean\n")
        real_git = _record._git

        def racing_git(cwd: Path, *args: str, check: bool = True):
            if args[:1] != ("add",):
                return real_git(cwd, *args, check=check)
            # Secret lands just before the add and is gone again right after it:
            # a scan of the working files, before or after the add, sees only "clean".
            notes.write_text(f"key is {SECRET}\n")
            res = real_git(cwd, *args, check=check)
            notes.write_text("clean\n")
            return res

        secret_env = mock.patch.dict(os.environ, {"FAKE_SECRET": SECRET})
        with (
            secret_env,
            mock.patch.object(_record, "_git", racing_git),
            self.assertRaises(FabrikmstaError) as ctx,
        ):
            _record.commit_stage(self.hub, "demo", "001-x", "001-x build r1 -> gate")
        self.assertIn("jobs/001-x/notes.md (FAKE_SECRET)", str(ctx.exception))
        self.assertNotIn(SECRET, str(ctx.exception))
        self.assertEqual(git(self.records, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.records, "diff", "--cached", "--name-only"), "")
        self.assertEqual(notes.read_text(), "clean\n")

    def test_secret_in_file_name_refuses_with_masked_path(self) -> None:
        """AC-8: the staged path is scanned too, and the error masks the value."""
        self.add_secret_account()
        _record.ensure_records_repo(self.hub, "demo", "")
        _record.commit_stage(self.hub, "demo", "001-x", "first")
        head = git(self.records, "rev-parse", "HEAD")
        (self.job_dir / f"n-{SECRET}.md").write_text("harmless\n")
        with (
            mock.patch.dict(os.environ, {"FAKE_SECRET": SECRET}),
            self.assertRaises(FabrikmstaError) as ctx,
        ):
            _record.commit_stage(self.hub, "demo", "001-x", "001-x build r1 -> gate")
        text = str(ctx.exception)
        self.assertNotIn(SECRET, text)
        self.assertIn(
            "path jobs/001-x/n-<FAKE_SECRET>.md contains the value of FAKE_SECRET", text
        )
        self.assertEqual(git(self.records, "rev-parse", "HEAD"), head)
        self.assertEqual(git(self.records, "diff", "--cached", "--name-only"), "")

    def test_refusal_before_first_commit_leaves_index_empty(self) -> None:
        self.add_secret_account()
        _record.ensure_records_repo(self.hub, "demo", "")
        (self.job_dir / "notes.md").write_text(f"key is {SECRET}\n")
        with (
            mock.patch.dict(os.environ, {"FAKE_SECRET": SECRET}),
            self.assertRaises(FabrikmstaError),
        ):
            _record.commit_stage(self.hub, "demo", "001-x", "first")
        self.assertEqual(git(self.records, "ls-files"), "")
        self.assertEqual(git(self.records, "rev-list", "--all"), "")

    def test_push_failure_does_not_raise_and_keeps_commit(self) -> None:
        _record.ensure_records_repo(
            self.hub, "demo", str(self.fx.tmp / "no-such-remote")
        )
        res = _record.commit_stage(self.hub, "demo", "001-x", "001-x build r1 -> gate")
        self.assertFalse(res["pushed"])
        self.assertTrue(res["push_error"])
        self.assertEqual(
            git(self.records, "log", "-1", "--format=%s"), "001-x build r1 -> gate"
        )

    def test_refuses_without_records_repo_even_inside_another_repo(self) -> None:
        git(self.hub, "init", "-q")
        with self.assertRaises(FabrikmstaError):
            _record.commit_stage(self.hub, "demo", "001-x", "msg")
        self.assertEqual(
            git(self.hub, "status", "--porcelain", "--untracked-files=no"), ""
        )
        res = subprocess.run(
            ["git", "-C", str(self.hub), "rev-parse", "HEAD"], capture_output=True
        )
        self.assertNotEqual(res.returncode, 0)


class TestSaveWip(RecordCase):
    def setUp(self) -> None:
        super().setUp()
        self.wt = self.fx.tmp / "wt"
        self.branch = "fabrikmsta/001-x"
        git(
            self.fx.repo,
            "worktree",
            "add",
            "-q",
            "-b",
            self.branch,
            str(self.wt),
            "main",
        )
        self.stage_commit = git(self.wt, "rev-parse", "HEAD")
        self.job = {
            "id": "001-x",
            "project": "demo",
            "branch": self.branch,
            "worktree": str(self.wt),
            "stage_commit": self.stage_commit,
        }
        logs = self.job_dir / "logs"
        logs.mkdir()
        lines = "".join(f"line-{i:02d}\n" for i in range(1, 51))
        (logs / "build-r1.stderr.log").write_text(lines)

    def test_saves_modified_and_untracked_then_resets(self) -> None:
        (self.wt / "README.md").write_text("# Changed\n")
        (self.wt / "new.txt").write_text("new\n")
        res = _record.save_wip(self.job, 1)

        self.assertEqual(git(self.wt, "status", "--porcelain"), "")
        self.assertEqual(res["left_untracked"], [])
        self.assertEqual(git(self.wt, "rev-parse", "HEAD"), self.stage_commit)
        self.assertEqual(git(self.wt, "symbolic-ref", "--short", "HEAD"), self.branch)
        wip = f"{self.branch}-wip-1"
        self.assertEqual(res["branch"], wip)
        self.assertEqual(git(self.wt, "show", f"{wip}:README.md"), "# Changed")
        self.assertEqual(git(self.wt, "show", f"{wip}:new.txt"), "new")
        self.assertTrue(res["pushed"])
        self.assertEqual(git(self.fx.origin, "rev-parse", wip), res["commit"])

        handoff = (self.job_dir / "handoff-1.md").read_text()
        self.assertIn("README.md", handoff)
        self.assertIn("new.txt", handoff)
        self.assertIn("line-50", handoff)
        self.assertIn("line-11", handoff)
        self.assertNotIn("line-10", handoff)

    def test_keeps_agent_commits_and_ignored_files(self) -> None:
        (self.wt / ".gitignore").write_text("build/\n")
        (self.wt / "done.txt").write_text("done\n")
        git(self.wt, "add", ".")
        git(self.wt, "commit", "-q", "-m", "agent work")
        (self.wt / "build").mkdir()
        (self.wt / "build" / "out.bin").write_text("cache\n")
        res = _record.save_wip(self.job, 2)

        self.assertEqual(git(self.wt, "rev-parse", "HEAD"), self.stage_commit)
        self.assertFalse((self.wt / "done.txt").exists())
        self.assertEqual(git(self.wt, "show", f"{res['branch']}:done.txt"), "done")
        # Ignored when saved, so not in the wip commit: it must survive the reset.
        self.assertTrue((self.wt / "build" / "out.bin").exists())
        self.assertEqual(res["left_untracked"], ["build/out.bin"])

    def test_refuses_before_touching_worktree(self) -> None:
        (self.wt / "new.txt").write_text("new\n")
        git(self.wt, "branch", f"{self.branch}-wip-1")
        with self.assertRaises(FabrikmstaError):
            _record.save_wip(self.job, 1)
        with self.assertRaises(FabrikmstaError):
            _record.save_wip({**self.job, "stage_commit": None}, 3)
        with self.assertRaises(FabrikmstaError):
            _record.save_wip({**self.job, "branch": "other"}, 4)
        self.assertEqual((self.wt / "new.txt").read_text(), "new\n")
        self.assertFalse((self.job_dir / "handoff-1.md").exists())


if __name__ == "__main__":
    unittest.main()
