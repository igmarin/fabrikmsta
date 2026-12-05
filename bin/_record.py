#!/usr/bin/env python3
"""Job records: the per-project records git repo, stage commits, secret scan, wip branches."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

from _accounts import accounts_of
from _common import (
    FabrikmstaError,
    hub_root,
    jobs_dir,
    load_global_config,
    load_project_config,
    project_state_dir,
    run_cmd,
)

# Owner decision on #13: runtime-only files never enter the records repo.
RECORDS_IGNORE = (".lock", "running.json", "*.tmp")
# Owner decision on #13: shorter values (for example `local`) would refuse every commit.
MIN_SECRET_LEN = 8
PUSH_TIMEOUT = 120
HANDOFF_LOG_LINES = 40


def _git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return run_cmd(["git", *args], cwd=cwd, check=check)


def _push(cwd: Path, *args: str) -> tuple[bool, str | None]:
    """Push without prompting; return (pushed, error) instead of raising."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0"}
    try:
        res = run_cmd(
            ["git", "push", *args], cwd=cwd, check=False, env=env, timeout=PUSH_TIMEOUT
        )
    except subprocess.TimeoutExpired:
        return False, f"git push timed out after {PUSH_TIMEOUT}s"
    if res.returncode != 0:
        return False, (res.stderr or res.stdout).strip() or f"exit {res.returncode}"
    return True, None


def _records_dir(hub: Path, project: str) -> Path:
    path = project_state_dir(hub, project)
    # Checking .git directly: `git rev-parse` would find the hub's own repo above state/.
    if not (path / ".git").exists():
        raise FabrikmstaError(
            f"{path} is not a records repository; call ensure_records_repo first"
        )
    return path


def ensure_records_repo(hub: Path, project: str, remote: str) -> Path:
    """Make state/<project>/ a git repo with its .gitignore and origin; safe to repeat."""
    path = project_state_dir(hub, project)
    path.mkdir(parents=True, exist_ok=True)
    if not (path / ".git").exists():
        _git(path, "init", "-q", "-b", "main")
    ignore = path / ".gitignore"
    lines = ignore.read_text().splitlines() if ignore.exists() else []
    missing = [p for p in RECORDS_IGNORE if p not in lines]
    if missing:
        ignore.write_text("".join(f"{line}\n" for line in lines + missing))
    if remote:
        current = _git(path, "remote", "get-url", "origin", check=False)
        if current.returncode != 0:
            _git(path, "remote", "add", "origin", remote)
        elif current.stdout.strip() != remote:
            _git(path, "remote", "set-url", "origin", remote)
    return path


def secret_values(gcfg: dict[str, Any], pcfg: dict[str, Any]) -> dict[str, str]:
    """Map each secret variable named by the project's allowed accounts to its current value.

    Unset variables and values shorter than MIN_SECRET_LEN are skipped. Unknown
    account names are skipped too: rejecting them is _accounts.validate_project's job.
    """
    accounts = accounts_of(gcfg)
    found: dict[str, str] = {}
    for name in pcfg.get("allowed_accounts", []):
        for var in accounts.get(name, {}).get("secrets", []):
            value = os.environ.get(var)
            if value and len(value) >= MIN_SECRET_LEN:
                found[var] = value
    return found


def commit_stage(hub: Path, project: str, job_id: str, message: str) -> dict[str, Any]:
    """Commit state/<project>/ to its records repo and push if origin is set.

    Raises FabrikmstaError, naming files and variables but never values, if a
    staged file's content or path holds a secret value; nothing is left staged
    in that case. A failed push does not raise. Returns {"commit", "pushed",
    "push_error"}: commit is None when nothing changed; pushed is None when no
    remote is set.

    Known limits: the scan matches the literal value only. A value split across
    lines, or encoded (base64, URL-encoded, JSON-escaped), is not found.
    """
    repo = _records_dir(hub, project)
    if not (jobs_dir(hub, project) / job_id).is_dir():
        raise FabrikmstaError(f"no job folder for {job_id} in {repo}")
    secrets = secret_values(load_global_config(hub), load_project_config(hub, project))
    # Stage first, then scan the staged blobs: other jobs of the project may still be
    # writing, so the working files can differ from what the commit will hold.
    _git(repo, "add", "-A", ".")
    hits = []
    if secrets:
        # Everything staged against HEAD, including files an earlier failed call left staged.
        staged = _git(
            repo, "diff", "--cached", "--name-only", "--diff-filter=d", "-z"
        ).stdout
        for rel in sorted(filter(None, staged.split("\0"))):
            # The path goes into the error, so mask any value it holds by variable name.
            shown = rel
            for var, value in secrets.items():
                shown = shown.replace(value, f"<{var}>")
            in_path = sorted(v for v, value in secrets.items() if value in rel)
            if in_path:
                hits.append(f"path {shown} contains the value of {', '.join(in_path)}")
            blob = subprocess.run(
                ["git", "cat-file", "blob", f":{rel}"], cwd=repo, capture_output=True
            )
            if blob.returncode != 0:  # a gitlink (nested repo) has no blob to read
                continue
            names = [v for v, value in secrets.items() if value.encode() in blob.stdout]
            if names:
                hits.append(f"{shown} ({', '.join(sorted(names))})")
    if hits:
        # Index only: the working files are left as they are.
        if _git(repo, "rev-parse", "-q", "--verify", "HEAD", check=False).returncode:
            _git(repo, "rm", "-r", "-q", "--cached", "--ignore-unmatch", ".")
        else:
            _git(repo, "reset", "-q")
        raise FabrikmstaError(
            "refusing to commit records: secret values found in "
            + "; ".join(hits)
            + ". Remove them from the files and file names, then commit the stage again."
        )

    commit = None
    if _git(repo, "diff", "--cached", "--quiet", check=False).returncode != 0:
        _git(repo, "commit", "-q", "-m", message)
        commit = _git(repo, "rev-parse", "HEAD").stdout.strip()

    pushed, push_error = None, None
    if _git(repo, "remote", "get-url", "origin", check=False).returncode == 0:
        # Also run when nothing changed, so an earlier failed push catches up.
        pushed, push_error = _push(repo, "-q", "-u", "origin", "HEAD")
    return {"commit": commit, "pushed": pushed, "push_error": push_error}


def _newest_log(logs: Path) -> Path | None:
    files = [p for p in logs.glob("*.log") if p.is_file()] if logs.is_dir() else []
    return max(files, key=lambda p: p.stat().st_mtime) if files else None


def save_wip(job: dict[str, Any], n: int) -> dict[str, Any]:
    """Save the worktree to <branch>-wip-<n>, write handoff-<n>.md, reset to stage_commit.

    Every check runs before the reset, and the reset only happens once the wip
    commit is verified to hold the whole worktree. Raises FabrikmstaError, with
    the worktree untouched apart from the index, if the job has no stage_commit,
    the worktree is not on the job branch, or the wip branch already exists.
    A failed push does not raise: the wip branch stays in the local repository.
    Returns {"branch", "commit", "handoff", "pushed", "push_error", "left_untracked"};
    left_untracked lists files kept because they were ignored, so never saved.
    """
    stage_commit = job.get("stage_commit")
    if not stage_commit:
        raise FabrikmstaError(
            f"job {job.get('id')} has no stage_commit; record one before saving wip"
        )
    wt = Path(job["worktree"]).resolve()
    branch = job["branch"]
    wip = f"{branch}-wip-{n}"

    top = _git(wt, "rev-parse", "--show-toplevel", check=False)
    if top.returncode != 0 or Path(top.stdout.strip()).resolve() != wt:
        raise FabrikmstaError(f"{wt} is not the root of a git worktree")
    head_ref = _git(wt, "symbolic-ref", "-q", "--short", "HEAD", check=False)
    if head_ref.stdout.strip() != branch:
        raise FabrikmstaError(
            f"{wt} is on {head_ref.stdout.strip() or 'a detached HEAD'}, not {branch}; "
            "check out the job branch before saving wip"
        )
    base = _git(
        wt, "rev-parse", "--verify", "-q", f"{stage_commit}^{{commit}}", check=False
    )
    base_sha = base.stdout.strip()
    if not base_sha:
        raise FabrikmstaError(f"stage_commit {stage_commit} is not a commit in {wt}")
    if _git(wt, "rev-parse", "--verify", "-q", f"refs/heads/{wip}", check=False).stdout:
        raise FabrikmstaError(f"branch {wip} already exists; use another wip number")

    # Build the wip commit from the index without moving the job branch.
    _git(wt, "add", "-A", ".")
    tree = _git(wt, "write-tree").stdout.strip()
    msg = f"wip: {job.get('id', branch)} interrupted (save {n})"
    commit = _git(wt, "commit-tree", tree, "-p", "HEAD", "-m", msg).stdout.strip()
    _git(wt, "branch", wip, commit)

    # Proof before discarding anything: no file differs from the wip commit.
    unsaved = _git(wt, "ls-files", "--others", "--exclude-standard").stdout.strip()
    differs = _git(wt, "diff", "--quiet", commit, check=False).returncode != 0
    if unsaved or differs:
        raise FabrikmstaError(
            f"wip commit {commit} does not match {wt}; nothing was reset, inspect it by hand"
        )

    job_dir = jobs_dir(hub_root(), job["project"]) / job["id"]
    log = _newest_log(job_dir / "logs")
    tail = (
        log.read_text(errors="replace").splitlines()[-HANDOFF_LOG_LINES:] if log else []
    )
    stat = _git(wt, "diff", "--stat", base_sha, commit).stdout.rstrip()
    handoff = job_dir / f"handoff-{n}.md"
    handoff.parent.mkdir(parents=True, exist_ok=True)
    handoff.write_text(
        f"# Handoff {n}: {job.get('id', branch)}\n\n"
        f"The interrupted work is saved on branch `{wip}` (commit {commit}).\n"
        f"The worktree was reset to `stage_commit` {base_sha}.\n\n"
        f"## Changes since stage_commit\n\n```\n{stat or '(none)'}\n```\n\n"
        f"## Last {HANDOFF_LOG_LINES} lines of {log.name if log else 'the agent log'}\n\n"
        + ("```\n" + "\n".join(tail) + "\n```\n" if log else "(no agent log found)\n")
    )

    pushed, push_error = _push(wt, "-q", "origin", f"refs/heads/{wip}:refs/heads/{wip}")

    # Safe: the wip branch holds HEAD's history and every non-ignored file (checked above).
    # add -A put every untracked file in the index, so this reset also removes them:
    # it is the "clean" step, without deleting anything the wip commit lacks.
    _git(wt, "reset", "-q", "--hard", base_sha)
    # Left over: files ignored when saved by a rule stage_commit lacks (an agent-added
    # .gitignore line). They are not in the wip commit, so they are kept, not cleaned.
    left = _git(wt, "ls-files", "--others", "--exclude-standard").stdout.splitlines()
    return {
        "branch": wip,
        "commit": commit,
        "handoff": handoff,
        "pushed": pushed,
        "push_error": push_error,
        "left_untracked": left,
    }
