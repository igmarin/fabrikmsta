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
    pcfg["routing"][<risk>][<reviewer>], pcfg["surface_reviewers"][<surface>][<reviewer>]
        = {"account": "<name>", ...}   # old maps, validated the same way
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

# Variables with these prefixes select or authenticate a provider; passed
# through env_allow they would override the named account.
PROVIDER_PREFIXES = ("ANTHROPIC_", "CLAUDE_", "CODEX_", "OPENAI_")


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
    for key, value in _account_env(account, "the account").items():
        env[key] = os.path.expanduser(value)
    return env


def _account_env(account: dict[str, Any], where: str) -> dict[str, str]:
    """Return `account["env"]` if it maps variable names to strings, else raise."""
    if not isinstance(account, dict):
        raise FabrikmstaError(f"{where} must be a JSON object, got {account!r}")
    env = account.get("env", {})
    if not isinstance(env, dict):
        raise FabrikmstaError(f"env of {where} must be a JSON object, got {env!r}")
    for key, value in env.items():
        if not isinstance(value, str):
            raise FabrikmstaError(
                f"env.{key} of {where} must be a string, got {value!r}; quote it"
            )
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


def _account_entries(
    pcfg: dict[str, Any],
) -> tuple[list[tuple[str, dict[str, Any]]], list[str]]:
    """Return ((path, entry) for every role, reviewer, routing and surface
    reviewer, and each of their fallbacks; problems).

    Malformed parts (a section, entry or fallback of the wrong JSON type) go
    into problems with their path instead of crashing the walk.
    """
    out: list[tuple[str, dict[str, Any]]] = []
    problems = []
    slots: list[tuple[str, Any]] = []
    for section in ("roles", "reviewers", "routing", "surface_reviewers"):
        entries = pcfg.get(section, {})
        if not isinstance(entries, dict):
            problems.append(f"{section}: must be a JSON object, got {entries!r}")
            continue
        if section in ("roles", "reviewers"):
            slots += [(f"{section}.{key}", entry) for key, entry in entries.items()]
            continue
        # routing.<risk>.<reviewer> and surface_reviewers.<surface>.<reviewer>:
        # bin/route copies these into job.json, so they name accounts too.
        for group, members in entries.items():
            if not isinstance(members, dict):
                problems.append(
                    f"{section}.{group}: must be a JSON object, got {members!r}"
                )
                continue
            slots += [(f"{section}.{group}.{k}", e) for k, e in members.items()]
    for path, entry in slots:
        if not isinstance(entry, dict):
            problems.append(f"{path}: must be a JSON object, got {entry!r}")
            continue
        out.append((path, entry))
        fallback = entry.get("fallback", [])
        if not isinstance(fallback, list):
            problems.append(
                f"{path}.fallback: must be a JSON list of objects, got {fallback!r}"
            )
            continue
        for i, fb in enumerate(fallback):
            if isinstance(fb, dict):
                out.append((f"{path}.fallback[{i}]", fb))
            else:
                problems.append(
                    f"{path}.fallback[{i}]: must be a JSON object, got {fb!r}"
                )
    return out, problems


def _foreign_secrets(gcfg: dict[str, Any], pcfg: dict[str, Any]) -> list[str]:
    """Return a problem for each `env_allow` name that is a secret of an account
    this project may not use; passing it would leak that account's key."""
    project = pcfg.get("name", "?")
    try:
        env_allow = set(_names(pcfg.get("env_allow", []), "env_allow"))
    except FabrikmstaError as exc:
        return [f"env_allow: {exc}"]
    problems = []
    for name, account in sorted(gcfg.get("accounts", {}).items()):
        try:
            resolve(gcfg, pcfg, name)
            continue
        except FabrikmstaError:
            pass
        secrets = account.get("secrets", []) if isinstance(account, dict) else []
        try:
            leaked = env_allow & set(_names(secrets, f"secrets of account '{name}'"))
        except FabrikmstaError as exc:
            problems.append(f"accounts.{name}.secrets: {exc}")
            continue
        for var in sorted(leaked):
            problems.append(
                f"env_allow: {var} is a secret of account '{name}', which project "
                f"'{project}' may not use; remove {var} from env_allow"
            )
    return problems


def validate_project(gcfg: dict[str, Any], pcfg: dict[str, Any]) -> None:
    """Check the accounts and variables project `pcfg` asks for.

    Walks every entry under `pcfg["roles"]` and `pcfg["reviewers"]`, and every
    `pcfg["routing"][<risk>][<reviewer>]` and
    `pcfg["surface_reviewers"][<surface>][<reviewer>]` (until #25 removes
    them), including each `fallback` entry, and calls `resolve` on its `account`. An entry
    without an `account` key is bad too, so an old `provider`-only file cannot
    run on a default; so is an entry of the wrong JSON type, and an account
    `env` value that is not a string. Also refuses an `env_allow` name that is
    listed under `secrets` of any account the project may not use, and any
    `env_allow` name starting with one of PROVIDER_PREFIXES.

    Returns None if all is well; otherwise raises one FabrikmstaError listing
    every problem as `- <path>: <reason>`, e.g. `roles.build.fallback[0]: ...`.
    """
    entries, problems = _account_entries(pcfg)
    for path, entry in entries:
        if "account" not in entry:
            problems.append(f'{path}: no "account" set; name one from allowed_accounts')
            continue
        try:
            account = resolve(gcfg, pcfg, entry["account"])
            _account_env(account, f"account '{entry['account']}'")
        except FabrikmstaError as exc:
            problems.append(f"{path}: {exc}")
    problems += _foreign_secrets(gcfg, pcfg)
    env_allow = pcfg.get("env_allow", [])
    for var in env_allow if isinstance(env_allow, list) else []:
        if isinstance(var, str) and var.startswith(PROVIDER_PREFIXES):
            problems.append(
                f"env_allow: {var} selects or authenticates a provider; put it in "
                f"an account's env or secrets in config.json, not in env_allow"
            )
    if problems:
        raise FabrikmstaError(
            f"project '{pcfg.get('name', '?')}' has account or environment problems:\n"
            + "\n".join(f"- {p}" for p in problems)
        )
