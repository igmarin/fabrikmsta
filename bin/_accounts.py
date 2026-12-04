#!/usr/bin/env python3
"""Named accounts: resolve them for a project, build a role's environment, classify errors.

Shapes this module reads (all plain dicts from JSON):

    gcfg["accounts"] = {
        "<account name>": {
            "provider": "claude" | "codex" | "rapid-mlx" | "claude-compatible",
            "env": {"CLAUDE_CONFIG_DIR": "~/.claude-work"},   # optional; `~` expanded
            "secrets": ["TOKENGATE_KEY"],   # optional; variable NAMES, never values
            "base_url": "https://...",      # optional; claude-compatible gateways
            "only_projects": ["client-x"],  # optional; if present, only these projects
        },
    }
    gcfg["error_patterns"] = {
        "<provider>": {"quota": [regex, ...], "auth": [...], "model-unavailable": [...]},
    }
    pcfg["name"] = "<project name>"
    pcfg["allowed_accounts"] = ["<account name>", ...]   # missing means none allowed
    pcfg["env_allow"] = ["VAR_NAME", ...]                # optional
    pcfg["roles"][<role>] = {"account": "<name>", ..., "fallback": [{"account": ...}]}
    pcfg["reviewers"][<reviewer>] = {"account": "<name>", ...}   # optional map
"""

from __future__ import annotations

import os
import re
from typing import Any

from _common import FabrikmstaError

# The only shell variables every role gets; everything else must be named.
BASE_ENV = ("PATH", "HOME", "LANG", "TERM", "TMPDIR", "USER")

# Checked in this order: the classes that stop the job are preferred over
# `model-unavailable`, which triggers a fallback to another account.
ERROR_CLASSES = ("quota", "auth", "model-unavailable")


def _names(value: Any, where: str) -> list[str]:
    """Return `value` if it is a list of strings, else raise.

    A JSON string here would make `in` a substring test and let through names
    that were never listed.
    """
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise FabrikmstaError(f"{where} must be a JSON list of strings, got {value!r}")
    return value


def resolve(gcfg: dict[str, Any], pcfg: dict[str, Any], name: str) -> dict[str, Any]:
    """Return `gcfg["accounts"][name]` if project `pcfg` may use it.

    Raises FabrikmstaError naming the account and the project when the account
    is not defined, is not in `pcfg["allowed_accounts"]`, or has an
    `only_projects` list that does not include `pcfg["name"]`.
    """
    project = pcfg.get("name", "?")
    accounts = gcfg.get("accounts", {})
    if not isinstance(name, str) or name not in accounts:
        known = ", ".join(sorted(accounts)) or "none"
        raise FabrikmstaError(
            f"account '{name}' used by project '{project}' is not defined in "
            f'config.json "accounts" (defined: {known}); add it there or pick a defined one'
        )
    allowed = _names(
        pcfg.get("allowed_accounts", []), f"allowed_accounts of project '{project}'"
    )
    if name not in allowed:
        raise FabrikmstaError(
            f"account '{name}' is not in allowed_accounts of project '{project}' "
            f"(allowed: {', '.join(allowed) or 'none'}); use an allowed account, or "
            f"add it to the project file only if this project may use it"
        )
    account = accounts[name]
    only = account.get("only_projects")
    if only is not None and project not in _names(
        only, f"only_projects of account '{name}'"
    ):
        raise FabrikmstaError(
            f"account '{name}' is restricted by only_projects to "
            f"{', '.join(only) or 'no project'}, so project "
            f"'{project}' may not use it; pick another account for '{project}'"
        )
    return account


def role_env(account: dict[str, Any], pcfg: dict[str, Any]) -> dict[str, str]:
    """Return a new environment for a role run on `account` for project `pcfg`.

    Contains only: the BASE_ENV names set in os.environ; every name in
    `pcfg["env_allow"]` set in os.environ; the account's `secrets` names set in
    os.environ; and the account's `env` (selecting variables such as
    CLAUDE_CONFIG_DIR or CODEX_HOME) with `~` expanded. Later sources win, so
    the account's own variables cannot be overridden by `env_allow`. Unset
    names are skipped; `bin/doctor` reports missing secrets.
    """
    names = [
        *BASE_ENV,
        *_names(pcfg.get("env_allow", []), "env_allow of the project"),
        *_names(account.get("secrets", []), "secrets of the account"),
    ]
    env = {n: os.environ[n] for n in names if n in os.environ}
    for key, value in account.get("env", {}).items():
        env[key] = os.path.expanduser(value)
    return env


def classify(provider: str, error_text: str, gcfg: dict[str, Any]) -> str:
    """Return the error class of `error_text` from `provider`.

    One of `quota`, `auth`, `model-unavailable` (the first class, in that
    order, with a regex in `gcfg["error_patterns"][provider][<class>]` that
    matches anywhere in the text, case-insensitive) or `other` when nothing
    matches or the provider has no patterns.
    """
    patterns = gcfg.get("error_patterns", {}).get(provider, {})
    for cls in ERROR_CLASSES:
        for pattern in patterns.get(cls, []):
            try:
                if re.search(pattern, error_text, re.IGNORECASE):
                    return cls
            except re.error as exc:
                raise FabrikmstaError(
                    f"invalid regex {pattern!r} in config.json "
                    f"error_patterns.{provider}.{cls}: {exc}; fix or remove it"
                ) from exc
    return "other"


def _account_entries(pcfg: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    """Return (path, entry) for every role, reviewer and fallback entry."""
    out = []
    for section in ("roles", "reviewers"):
        for key, entry in pcfg.get(section, {}).items():
            out.append((f"{section}.{key}", entry))
            for i, fb in enumerate(entry.get("fallback", [])):
                out.append((f"{section}.{key}.fallback[{i}]", fb))
    return out


def validate_project(gcfg: dict[str, Any], pcfg: dict[str, Any]) -> None:
    """Check every account named under `pcfg["roles"]` and `pcfg["reviewers"]`.

    Includes each `fallback` entry. An entry without an `account` key is bad
    too, so an old `provider`-only file cannot run on a default. Returns None
    if all are allowed; otherwise raises one FabrikmstaError listing every bad
    entry as `<path>: <reason>`, e.g. `roles.build.fallback[0]: account ...`.
    """
    problems = []
    for path, entry in _account_entries(pcfg):
        if "account" not in entry:
            problems.append(f'{path}: no "account" set; name one from allowed_accounts')
            continue
        try:
            resolve(gcfg, pcfg, entry["account"])
        except FabrikmstaError as exc:
            problems.append(f"{path}: {exc}")
    if problems:
        raise FabrikmstaError(
            f"project '{pcfg.get('name', '?')}' names accounts it may not use:\n"
            + "\n".join(f"- {p}" for p in problems)
        )
