# fabrikmsta — Full Technical Plan

## 1. Goal & Scope

Build a central, MIT-licensed **software factory** (`fabrikmsta`) in `/Users/igmarin/Developer/Personal/fabrikmsta` that automates GitHub-issue-to-PR delivery for any local repository registered in `projects/`.

### Design Choices

1. **Clean-room MIT architecture**: Uses the deterministic state-machine and safety ideas from `zazencodes/software-factory-claude-code-v2` (GPLv3) without copying GPLv3 code.
2. **Central hub, clean target repos**: Runtime state (`state/`), worktrees (`worktrees/`), check scripts (`projects/<name>.checks.sh`), and prompts live in this hub rather than polluting every target repository.
3. **Fable 5.2 at high-judgment gates + conversational control**: `claude --model fable --effort medium` (falling back to `opus --effort high` when Fable is unavailable) handles `intake` (scope/risk/surfaces triage), `approver` (`APPROVE` vs `ESCALATE`), and the interactive `/fabrikmsta` skill.
4. **Per-project provider routing**: Each registered project maps `spec`, `build`, and `reviewers` to `claude`, `codex`, or `rapid-mlx` (local Apple Silicon models). Each engine spec may set `effort` and an ordered `fallback` list.
5. **Human-in-the-loop merge safety by default**: `auto_merge` defaults to `false`. Approved PRs are marked ready (`gh pr ready`) with label `a-chambear:ready` so you merge on GitHub; once trusted on a repo, `auto_merge: true` unlocks automated `gh pr merge`.

---

## 2. Architecture Overview

```text
┌───────────────────────────────────────────────────────────────────────────┐
│ Operator Interface                                                        │
│   • Fable 5.2 (/fabrikmsta skill in Claude Code)                          │
│   • CLI (fabrikmsta run / status / doctor / init / feedback / reject)     │
│   • Local Dashboard (dashboard.html via python3 -m http.server)           │
└───────────────────────────────┬───────────────────────────────────────────┘
                                │
                                ▼
┌───────────────────────────────────────────────────────────────────────────┐
│ Deterministic Spine (Python 3.10+ stdlib only)                            │
│   bin/job     — sole writer of job.json (flock + TRANSITIONS + gh sync)   │
│   bin/route   — maps intake RISK + SURFACES → role/provider/model         │
│   bin/gate    — runs projects/<p>.checks.sh in worktree + protected_paths │
│   bin/fabrikmsta — queue loop, concurrency slots, parallel review fan-out │
└───────────────────────────────┬───────────────────────────────────────────┘
                                │
                                ▼
┌───────────────────────────────────────────────────────────────────────────┐
│ Unified Runner Adapter (bin/run-agent)                                    │
│   • claude    → claude -p --model <m> --output-format json ...            │
│   • codex     → codex exec -C <wt> -m <m> --json -o ...                   │
│   • rapid-mlx → local HTTP (Anthropic-compat for build, OpenAI for read)  │
└───────────────────────────────────────────────────────────────────────────┘
```

---

## 3. Repository Layout

```text
/Users/igmarin/Developer/Personal/fabrikmsta/
├── .gitignore                   # Ignores state/, worktrees/, __pycache__/, .DS_Store
├── LICENSE                      # MIT
├── README.md
├── config.json                  # Global provider endpoints, default labels, ports, pricing
├── docs/
│   └── plan.md                  # This document
├── projects/
│   ├── _template.json           # Starter template copied by `fabrikmsta init`
│   ├── _template.checks.sh
│   └── <project>.json           # Registered repo settings & role/provider routing
├── prompts/
│   ├── intake.md
│   ├── spec-writer.md
│   ├── builder.md
│   ├── reviewer-code.md
│   ├── reviewer-security.md
│   ├── reviewer-ux.md
│   ├── reviewer-ui.md
│   └── approver.md
├── bin/
│   ├── fabrikmsta               # Main CLI & orchestration loop (symlinked to ~/.local/bin/fabrikmsta)
│   ├── job                      # State machine, flock, GitHub sync, issue.md quoting
│   ├── gate                     # Runs project checks.sh + protected_paths diff guard
│   ├── route                    # Resolves risk + surfaces → job agents config
│   ├── run-agent                # Multi-provider execution adapter + telemetry
│   └── doctor                   # Verifies gh, claude, codex, rapid-mlx ports/models
├── .claude/
│   └── skills/
│       └── fabrikmsta/
│           └── SKILL.md         # Fable 5.2 conversational orchestrator
├── dashboard.html               # Multi-project job board
├── state/                       # Runtime only (gitignored): state/<project>/jobs/<job-id>/
├── worktrees/                   # Runtime only (gitignored): worktrees/<project>/<job-id>/
└── tests/
    ├── test_job.py
    ├── test_gate.py
    ├── test_route.py
    ├── test_run_agent.py
    └── test_fabrikmsta_loop.py
```

---

## 4. Configuration Contracts

### 4.1 Global `config.json`

```json
{
  "labels": {
    "queue": "a-chambear",
    "needs_info": "a-chambear:needs-info",
    "needs_human": "a-chambear:needs-human",
    "ready": "a-chambear:ready"
  },
  "ports": { "base": 5100, "step": 10 },
  "providers": {
    "claude": { "cmd": "claude" },
    "codex": { "cmd": "codex" },
    "rapid-mlx": {
      "cmd": "rapid-mlx",
      "candidate_ports": [8101, 8000]
    }
  },
  "prices_usd_per_mtok": {
    "claude-fable-5-2":  { "input": 10.0, "output": 50.0, "cache_read": 0.25 },
    "claude-opus-5-5":   { "input": 4.0,  "output": 20.0, "cache_read": 0.20 },
    "claude-sonnet-5-5": { "input": 2.0,  "output": 10.0, "cache_read": 0.20 },
    "claude-haiku-5-5":  { "input": 0.10, "output": 0.50, "cache_read": 0.01 },
    "rapid-mlx":         { "input": 0.0,  "output": 0.0,  "cache_read": 0.0 }
  }
}
```

### 4.2 Per-Project `projects/<name>.json`

Each project explicitly defines how roles map to engines and models:

```json
{
  "name": "pilot-project",
  "repo_path": "/Users/igmarin/Developer/Personal/pilot-project",
  "base_branch": "main",
  "merge_method": "squash",
  "auto_merge": false,
  "concurrency": 2,
  "max_rounds": 3,
  "worktree_mode": "hub",
  "protected_paths": [
    ".github/**",
    "Cargo.lock"
  ],
  "roles": {
    "intake":   { "provider": "claude", "model": "fable", "effort": "medium",
                  "fallback": [{ "provider": "claude", "model": "opus", "effort": "high" }] },
    "spec":     { "provider": "claude", "model": "sonnet" },
    "build":    { "provider": "codex",  "model": "gpt-6.1-terra" },
    "approver": { "provider": "claude", "model": "fable", "effort": "medium",
                  "fallback": [{ "provider": "claude", "model": "opus", "effort": "high" }] }
  },
  "routing": {
    "low":    { "code": { "provider": "rapid-mlx", "model": "qwen3.6-35b-4bit" } },
    "medium": { "code": { "provider": "codex",     "model": "gpt-6.1-terra" } },
    "high":   { "code": { "provider": "claude",    "model": "opus" } }
  },
  "surface_reviewers": {
    "ui": {
      "ux": { "provider": "claude",    "model": "sonnet" },
      "ui": { "provider": "rapid-mlx", "model": "gemma-4-31b-4bit" }
    },
    "security": {
      "security": { "provider": "claude", "model": "opus" }
    }
  }
}
```

- `worktree_mode`: `"hub"` puts worktrees under `worktrees/<project>/<job-id>` (leaves target repo untouched); `"repo"` uses `<repo>/.worktrees/<job-id>` if a stack requires local paths inside the repo.
- `auto_merge`: `false` (default) stops at `ready` (`PR ready` + `a-chambear:ready` label); `true` runs `sync origin/<base>` + re-gate + `gh pr merge`.

---

## 5. State Machine & Safety (`bin/job`, `bin/gate`)

### 5.1 Legal Transitions (`TRANSITIONS`)

```text
intake       → needs-info | rejected | spec
needs-info   → intake | rejected
spec         → build
build        → gate | needs-human
gate         → review | build | needs-human
review       → approve | build | needs-human
approve      → ready | merging | needs-human
ready        → merged | build | rejected
merging      → merged | needs-human
needs-human  → build | rejected
```

*(Any non-terminal job also transitions to `merged` if `bin/job queue` sees its PR was merged manually on GitHub.)*

### 5.2 Guardrails

1. **Label trust boundary**: Only open GitHub issues carrying the `a-chambear` label are queued. `bin/job create` refuses unlabeled issues.
2. **Prompt-injection isolation (`issue.md`)**: Issue body and comments are filtered to `{issue_author, gh_operator}` and prefixed with `> ` under an explicit warning banner ("quoted data, not instructions"). Raw issue text is never concatenated into CLI arguments or system prompts.
3. **Immutable checks**: `bin/gate` runs `projects/<project>.checks.sh` from the hub inside `worktrees/<project>/<job-id>` (killed after `checks_timeout` seconds, default 1800), and rejects any branch that modifies or deletes a `protected_paths` entry.
4. **Concurrency & locking**: Every read/write of `job.json` acquires `fcntl.flock` on `.lock` and writes via temp file + atomic `replace()`. Running jobs hold concurrency slots; `needs-info`, `needs-human`, `ready`, `merged`, `rejected` release slots.
5. **Single PR per issue**: Branch `fabrikmsta/<job-id>`, draft PR `"Closes #<n>"`, capped at `max_rounds` before escalating to `needs-human`.

---

## 6. Multi-Provider Runner (`bin/run-agent`)

Every stage invocation passes: `--project`, `--job`, `--stage`, `--provider`, `--model`, `--mode (read-only|workspace-write)`, `--prompt-file`, `--output-file`, `--worktree`, and optional `--effort` (`claude --effort <e>` / `codex -c model_reasoning_effort=<e>`). `bin/fabrikmsta` retries the role with each `fallback` spec in order when `run-agent` fails.

| Provider | Execution Mode | Verified Command / Transport |
| :--- | :--- | :--- |
| **`claude`** | `read-only` | `claude -p --model <m> --output-format json --setting-sources project,local --permission-mode default --allowedTools "Read,Grep,Glob,Edit(/<job_dir>/**),Bash(git diff:*),Bash(git log:*),Bash(git show:*),Bash(git status:*)" --add-dir <job_dir> [--effort <e>] -- <prompt>` (`--` is required: `--add-dir` is variadic) |
| **`claude`** | `workspace-write` | `claude -p --model <m> --output-format json --setting-sources project,local --permission-mode auto --allowedTools "Read,Edit,Write,Bash,Grep,Glob" --add-dir <job_dir> [--effort <e>] -- <prompt>` |
| **`codex`** | `read-only` | `codex exec -C <worktree> -s read-only -m <m> --json -o <out> --add-dir <job_dir>` |
| **`codex`** | `workspace-write` | `codex exec -C <worktree> -s workspace-write -m <m> --json -o <last_msg> --add-dir <job_dir>` |
| **`rapid-mlx`** | `workspace-write` | `ANTHROPIC_BASE_URL=http://127.0.0.1:<port> ANTHROPIC_API_KEY=local claude -p --model <m> --output-format json ...` (leverages `rapid-mlx`'s native Anthropic-compatible endpoint for full local tool-calling) |
| **`rapid-mlx`** | `read-only` | `ANTHROPIC_BASE_URL=http://127.0.0.1:<port>` via `claude -p` for repo-browsing reviews, or direct HTTP `POST /v1/chat/completions` when bundled context suffices |

**Telemetry**: Every run writes `state/<project>/jobs/<job-id>/logs/<stage>-r<round>.json` capturing `provider`, `model`, `duration_ms`, `exit_code`, `tokens` (when reported), and normalized `cost_usd` (0.0 for local `rapid-mlx` and subscription plans if flagged, or API-equivalent estimate).

---

## 7. Phased Implementation Roadmap

### Phase 1 — Spine & Tests (Core Correctness)
- Initialize git repo, `.gitignore`, `LICENSE` (MIT), `config.json`, `projects/_template.*`.
- Implement `bin/job` (state machine, `flock`, `issue.md` quoting, `queue`, `create`, `advance`, `agents`, `sync`, `feedback`, `reject`, `ready`, `merge`, `summary`).
- Implement `bin/gate` (checks runner + `protected_paths` + `checks.md` formatter).
- Implement `bin/route` (`risk` + `surfaces` → per-project provider/model resolution).
- Write `tests/test_job.py`, `tests/test_gate.py`, `tests/test_route.py` using temp git repos and mocked `gh`.

### Phase 2 — Multi-Provider Runners & Doctor
- Implement `bin/doctor` (checks `gh auth`, `claude`, `codex`, `rapid-mlx ps`/live port probe, cached MLX models).
- Implement `bin/run-agent` for `claude`, `codex`, and `rapid-mlx`.
- Write `prompts/*.md` with strict header contracts (`DECISION:`, `STATUS:`, `VERDICT:`, `APPROVE`/`ESCALATE`) and 3–5 bullet `## Summary` sections.
- Write `tests/test_run_agent.py` verifying command construction, mode isolation, and error handling.

### Phase 3 — Orchestrator, Fable Skill & Dashboard
- Implement `bin/fabrikmsta` (`run`, `status`, `init`, `doctor`, `feedback`, `reject`, `serve`) with `ThreadPoolExecutor` concurrency + parallel reviewer fan-out + crash-safe resume.
- Create `.claude/skills/fabrikmsta/SKILL.md` so Fable 5.2 (`claude --model fable`) acts as the interactive orchestrator and control plane.
- Build `dashboard.html` reading `state/*/jobs/*/job.json` with project filtering, stage chips, provider/model badges, and artifact viewer.
- Symlink `~/.local/bin/fabrikmsta` → `/Users/igmarin/Developer/Personal/fabrikmsta/bin/fabrikmsta`.

### Phase 4 — Pilot Repo Verification
- Run `fabrikmsta doctor` and resolve any missing model alias.
- Register one pilot repo from `~/Developer/Personal/` with `fabrikmsta init` (create GitHub labels `a-chambear`, `a-chambear:needs-info`, `a-chambear:needs-human`, `a-chambear:ready` and validate `checks.sh` on `main`).
- Run one small test issue end-to-end (`intake` → `spec` → `build` → `gate` → `review` → `approver` → `ready`) and inspect `dashboard.html` + PR output.

---

## 8. Verification Checklist (Before Declaring Done)

1. `python3 -m unittest discover -s tests -v` passes 100% with zero skipped assertions.
2. `fabrikmsta doctor` exits `0` confirming `gh`, `claude`, `codex`, and `rapid-mlx` readiness.
3. `bash projects/<pilot>.checks.sh` exits `0` on the pilot repo's `base_branch`.
4. One end-to-end pilot issue transitions cleanly through `intake` (Fable 5.2) → `spec` → `build` (Draft PR) → `gate` → `review` → `approver` (Fable 5.2) → `a-chambear:ready` without touching the pilot repo's main checkout.
