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
    pcfg["cross_provider"] = true | false                # optional, default true
    pcfg["roles"][<role>] = {"account": "<name>", ..., "fallback": [{"account": ...}]}
    pcfg["reviewers"][<reviewer>] = {"account": "<name>", ...}
    gcfg["profiles"] = {
        "<profile name>": {"account": "<name>", "model": "<model>", "effort": "<optional>"},
    }
    # Anywhere an entry above is allowed (including a fallback item) a project may
    # write "<profile name>", or {"profile": "<profile name>", <overrides>}.
    # expand_profiles turns both into a plain entry before validate_project runs.
"""

from __future__ import annotations

import copy
import os
import re
from typing import Any

from _common import FabrikmstaError

# The only shell variables every role gets; everything else must be named.
BASE_ENV = ("PATH", "HOME", "LANG", "TERM", "TMPDIR", "USER")

# Checked in this order: the classes that stop the job are preferred over
# `model-unavailable`, which triggers a fallback to another account.
ERROR_CLASSES = ("quota", "auth", "model-unavailable")

# Shared with bin/run-agent (which enforces them) and bin/doctor (which checks
# them ahead of a run), so the two cannot drift.
EFFORTS = ("low", "medium", "high", "xhigh", "max")
# Variables that select an account's login folder. A relative one would be
# resolved inside the job's worktree: a new, logged-out folder, not an error.
SELECTING_VARS = ("CLAUDE_CONFIG_DIR", "CODEX_HOME")
GATEWAY_URL_PREFIXES = ("https://", "http://")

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


def _short(value: Any) -> str:
    text = repr(value)
    return text if len(text) <= 30 else text[:27] + "..."


def accounts_problem(gcfg: Any) -> str | None:
    """Why `gcfg["accounts"]` is not a JSON object of JSON objects, or None.

    Shared with bin/doctor so the runner and doctor word it the same way.
    """
    if not isinstance(gcfg, dict):
        return f"must be a JSON object, got {_short(gcfg)}"
    accounts = gcfg.get("accounts", {})
    if not isinstance(accounts, dict):
        return (
            '"accounts" must be a JSON object of accounts, like '
            f'{{"claude-a": {{"provider": "claude"}}}}, got {_short(accounts)}'
        )
    for name, account in accounts.items():
        if not isinstance(account, dict):
            return (
                f'account "{name}" must be a JSON object, like '
                f'{{"provider": "claude"}}, got {_short(account)}'
            )
    return None


def accounts_of(gcfg: dict[str, Any]) -> dict[str, Any]:
    """Return `gcfg["accounts"]`, or raise FabrikmstaError if it is malformed.

    Every reader of the accounts goes through this, so a hand-edited
    config.json is one line to fix, not a traceback.
    """
    problem = accounts_problem(gcfg)
    if problem:
        raise FabrikmstaError(f"config.json: {problem}; fix config.json and run again")
    return gcfg.get("accounts", {})


def resolve(gcfg: dict[str, Any], pcfg: dict[str, Any], name: str) -> dict[str, Any]:
    """Return `gcfg["accounts"][name]` if project `pcfg` may use it.

    Raises FabrikmstaError naming the account and the project when the account
    is not defined, is not in `pcfg["allowed_accounts"]`, or has an
    `only_projects` list that does not include `pcfg["name"]`.
    """
    project = pcfg.get("name", "?")
    accounts = accounts_of(gcfg)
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


def _slots(
    pcfg: dict[str, Any],
) -> tuple[list[tuple[str, Any, Any]], list[str]]:
    """Return ((path, holder, key) for every role and reviewer entry, where
    `holder[key]` is the entry; problems).

    The one walk over the sections, shared by profile expansion and validation.
    A section of the wrong JSON type goes into problems with its path instead
    of crashing the walk.
    """
    slots: list[tuple[str, Any, Any]] = []
    problems = []
    for section in ("roles", "reviewers"):
        entries = pcfg.get(section, {})
        if not isinstance(entries, dict):
            problems.append(f"{section}: must be a JSON object, got {entries!r}")
            continue
        slots += [(f"{section}.{key}", entries, key) for key in entries]
    return slots, problems


def _account_entries(
    pcfg: dict[str, Any],
) -> tuple[list[tuple[str, dict[str, Any]]], list[str]]:
    """Return ((path, entry) for every role and reviewer, and each of their
    fallbacks; problems).

    Malformed parts (a section, entry or fallback of the wrong JSON type) go
    into problems with their path instead of crashing the walk.
    """
    out: list[tuple[str, dict[str, Any]]] = []
    slots, problems = _slots(pcfg)
    for path, holder, key in slots:
        entry = holder[key]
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


# A profile is only these three fields. A "fallback" or "profile" inside a
# profile would be a second, unwalked place for accounts and names to hide.
PROFILE_KEYS = ("account", "model", "effort")


def profile_problem(profile: Any) -> str | None:
    """Return why `profile` is not a valid profile, or None.

    Valid: an object with string `account` and `model`, an optional string
    `effort`, and no other key.
    """
    if not isinstance(profile, dict):
        return f"must be a JSON object, got {profile!r}"
    extra = sorted(set(profile) - set(PROFILE_KEYS))
    if extra:
        return (
            f"has keys {', '.join(extra)}; only {', '.join(PROFILE_KEYS)} are allowed"
        )
    for key in ("account", "model"):
        if not isinstance(profile.get(key), str) or not profile[key]:
            return f'"{key}" must be a non-empty string, got {profile.get(key)!r}'
    if "effort" in profile and not isinstance(profile["effort"], str):
        return f'"effort" must be a string, got {profile["effort"]!r}'
    return None


def _profile(profiles: dict[str, Any], name: Any, where: str) -> dict[str, Any]:
    """Return a copy of profile `name`, or raise FabrikmstaError naming `where`."""
    if not isinstance(name, str) or name not in profiles:
        known = ", ".join(sorted(profiles)) or "none"
        raise FabrikmstaError(
            f"{where}: unknown profile {name!r} (defined profiles: {known}); "
            f"use a defined one, or spell the entry out as an object with "
            f'"account" and "model"'
        )
    problem = profile_problem(profiles[name])
    if problem:
        raise FabrikmstaError(
            f"{where}: profile '{name}' is not usable: {problem}; fix it in "
            f'config.json "profiles"'
        )
    return dict(profiles[name])


def expand_profiles(gcfg: dict[str, Any], pcfg: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of `pcfg` with every profile reference replaced by its entry.

    Wherever a role or reviewer entry, or a `fallback` item, is allowed, a JSON string is the name of a profile in
    `gcfg["profiles"]` and becomes a copy of that profile. A JSON object
    without a `"profile"` key is kept as written. An object with
    `"profile": "<name>"` starts from that profile and its other keys override
    the profile's. Other JSON types are left for `validate_project` to report.
    The result holds plain entries, exactly what a spelled-out file would give
    (so job.json copies are the same either way); the names that were used are
    kept apart in `result["profiles_used"]` as `{path: name}`, for the board.
    `pcfg` is not changed.

    This only resolves names; it never checks accounts. Call it before
    `validate_project`, which then checks the expanded entries (so an
    override, or a profile's own account, gets the same checks as a spelled-out
    one). Raises one FabrikmstaError listing every entry that names an unknown
    or unusable profile, as `- <path>: ...`.
    """
    profiles = gcfg.get("profiles", {})
    if not isinstance(profiles, dict):
        raise FabrikmstaError(
            f'config.json "profiles" must be a JSON object, got {profiles!r}; '
            f"fix config.json"
        )
    out = copy.deepcopy(pcfg)
    problems: list[str] = []
    used: dict[str, str] = {}

    def expand(path: str, value: Any) -> Any:
        try:
            if isinstance(value, str):
                used[path] = value
                return _profile(profiles, value, path)
            if isinstance(value, dict) and "profile" in value:
                used[path] = value["profile"]
                own = {k: v for k, v in value.items() if k != "profile"}
                return {**_profile(profiles, value["profile"], path), **own}
        except FabrikmstaError as exc:
            problems.append(str(exc))
        return value

    slots, _ = _slots(out)
    for path, holder, key in slots:
        holder[key] = entry = expand(path, holder[key])
        fallback = entry.get("fallback") if isinstance(entry, dict) else None
        if isinstance(fallback, list):
            for i, item in enumerate(fallback):
                fallback[i] = expand(f"{path}.fallback[{i}]", item)
    if problems:
        raise FabrikmstaError(
            f"project '{pcfg.get('name', '?')}' uses profiles that cannot be "
            "expanded:\n" + "\n".join(f"- {p}" for p in problems)
        )
    # Ours alone: a project file cannot make the board show a profile it does not use.
    out.pop("profiles_used", None)
    if used:
        out["profiles_used"] = used
    return out


def _foreign_secrets(gcfg: dict[str, Any], pcfg: dict[str, Any]) -> list[str]:
    """Return a problem for each `env_allow` name that is a secret of an account
    this project may not use; passing it would leak that account's key."""
    project = pcfg.get("name", "?")
    try:
        env_allow = set(_names(pcfg.get("env_allow", []), "env_allow"))
    except FabrikmstaError as exc:
        return [f"env_allow: {exc}"]
    problems = []
    for name, account in sorted(accounts_of(gcfg).items()):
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


def _provider(gcfg: dict[str, Any], entry: dict[str, Any]) -> str | None:
    """The provider of `entry`'s account, or None if it names none that exists
    (validate_project reports that on its own)."""
    name = entry.get("account")
    account = accounts_of(gcfg).get(name) if isinstance(name, str) else None
    provider = account.get("provider") if isinstance(account, dict) else None
    return provider if isinstance(provider, str) else None


def _reviewer_entries(
    gcfg: dict[str, Any], pcfg: dict[str, Any]
) -> list[tuple[str, dict[str, Any], str]]:
    """(path, entry, provider) for every reviewer and reviewer fallback."""
    entries, _ = _account_entries(pcfg)
    out = []
    for path, entry in entries:
        provider = _provider(gcfg, entry)
        if path.startswith("reviewers.") and provider:
            out.append((path, entry, provider))
    return out


def _same_provider_problems(gcfg: dict[str, Any], pcfg: dict[str, Any]) -> list[str]:
    """One problem per reviewer entry on the provider of `roles.build` or of one
    of its fallbacks (G6: a reviewer must not be the builder's own provider).
    A `claude-compatible` reviewer is only warned about (see reviewer_warnings)."""
    entries, _ = _account_entries(pcfg)
    builds = [
        (path, _provider(gcfg, entry))
        for path, entry in entries
        if path == "roles.build" or path.startswith("roles.build.fallback[")
    ]
    problems = []
    for path, entry, provider in _reviewer_entries(gcfg, pcfg):
        if provider == "claude-compatible":
            continue
        for build_path, build_provider in builds:
            if build_provider == provider:
                problems.append(
                    f"{path}: account '{entry['account']}' runs on provider "
                    f"'{provider}', the same as {build_path}; a reviewer must run "
                    f"on another provider than the build role, so change the "
                    f"reviewer's account or the build's"
                )
                break
    return problems


def reviewer_warnings(gcfg: dict[str, Any], pcfg: dict[str, Any]) -> list[str]:
    """A warning for each reviewer entry on a `claude-compatible` (gateway)
    account: its real model is unknown (design Q4), so it may be the builder's.
    Not an error; `bin/doctor` prints each as `[warn]`."""
    return [
        f"{path}: account '{entry['account']}' is a claude-compatible gateway, "
        "so the reviewer's real model is unknown and may match the build's; "
        "use a claude or codex account for a guaranteed cross-provider review"
        for path, entry, provider in _reviewer_entries(gcfg, pcfg)
        if provider == "claude-compatible"
    ]


def _verifier_build_clash(gcfg: dict[str, Any], pcfg: dict[str, Any]) -> list[str]:
    """Return a problem per provider that `roles.verifier` shares with `roles.build`.

    The design (G5) needs proof from a provider that did not build the change.
    Fallbacks count on both sides: a fallback runs the role on its provider.
    """
    entries, _ = _account_entries(pcfg)

    def providers(role: str) -> dict[str, str]:
        found: dict[str, str] = {}
        for path, entry in entries:
            provider = _provider(gcfg, entry)
            if provider and (path == role or path.startswith(f"{role}.fallback[")):
                found.setdefault(provider, entry["account"])
        return found

    build, verifier = providers("roles.build"), providers("roles.verifier")
    return [
        f"roles.verifier: account '{verifier[p]}' and roles.build account "
        f"'{build[p]}' are both on provider {p}; the verifier must run on a "
        "provider other than the builder's (fallbacks included), so move one of "
        "the two roles to another provider"
        for p in sorted(build.keys() & verifier.keys())
    ]


def validate_project(gcfg: dict[str, Any], pcfg: dict[str, Any]) -> None:
    """Check the accounts and variables project `pcfg` asks for.

    Walks every entry under `pcfg["roles"]` and `pcfg["reviewers"]`,
    including each `fallback` entry, and calls `resolve` on its `account`. An entry
    without an `account` key is bad too, so an old `provider`-only file cannot
    run on a default; so is an entry of the wrong JSON type, and an account
    `env` value that is not a string. Also refuses an `env_allow` name that is
    listed under `secrets` of any account the project may not use, and any
    `env_allow` name starting with one of PROVIDER_PREFIXES, a reviewer (or
    reviewer fallback) on the provider of `roles.build` or of a build fallback,
    and a `verifier` role that shares a provider with `build` (fallbacks included).
    `pcfg["cross_provider"]` (bool, default true) set to false skips those last
    two provider rules; any other non-bool value is itself a problem.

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
    cross = pcfg.get("cross_provider", True)
    if not isinstance(cross, bool):
        problems.append(
            f"cross_provider: must be true or false (JSON bool), got {_short(cross)}; "
            "write true, or false to let reviews and verification run on the "
            "builder's provider"
        )
    # Only an explicit false turns G5/G6 off; a bad value keeps them on.
    if cross is not False:
        problems += _same_provider_problems(gcfg, pcfg)
        problems += _verifier_build_clash(gcfg, pcfg)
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
