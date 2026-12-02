# fabrikmsta

A central, multi-provider software factory for macOS that turns GitHub issues labeled `factory` into reviewed, check-gated pull requests across any local repository.

Modeled clean-room on the state-machine and safety patterns of [zazencodes/software-factory-claude-code-v2](https://github.com/zazencodes/zazencodes-season-3/tree/main/src/software-factory-claude-code-v2), adapted to run from one central hub across **Claude (Fable 5.2 / Opus / Sonnet / Haiku)**, **OpenAI Codex**, **Gemini (via `agy`)**, and **local Apple Silicon models (`rapid-mlx`)**.

> **Architecture & design spec:** [`docs/plan.md`](docs/plan.md)

## Quick Start

```bash
factory doctor
factory init ~/Developer/Personal/<your-repo>
# Edit projects/<your-repo>.checks.sh if needed, then verify on main:
bash projects/<your-repo>.checks.sh

# Run queued `factory` issues or open the board:
factory run --project <your-repo>
factory serve --port 8080
```

You can also run `claude --model fable` inside this folder and use `/factory run <project>`, `/factory status`, `/factory feedback`, or `/factory reject`.

## Pipeline

```text
GitHub issue (label: factory)
  │
  ▼
intake (Fable 5.2 via claude) ── NEEDS-INFO → comments on issue, waits for reply
  │                              REJECT     → comments reason, removes label
  ▼ ACCEPT (rescopes if oversized; rates risk + surfaces)
route (script)                   picks reviewers & provider/model per project
  │
  ▼
worktree                         factory/<job-id> from origin/<base>
  │
  ▼
spec-writer (configured engine) → spec.md
  │
  ▼
builder (configured engine)     → code, commits, pushes, opens Draft PR
  │            ▲
  ▼            │ FAIL
gate (script) ─┘                 project checks.sh + protected_paths
  │ PASS
  ▼
reviewers (parallel, routed)    ── CHANGES → back to builder (up to max_rounds)
  │ all PASS
  ▼
approver (Fable 5.2 via claude) ─┬─ ESCALATE → marks PR ready + label factory:needs-human
                                 └─ APPROVE  → marks PR ready for manual merge (or auto-merges if enabled)
```

## Available Engines on This Machine

| Engine | CLI / Endpoint | Typical Roles |
| :--- | :--- | :--- |
| **Claude Code** | `claude -p` (`fable`, `opus`, `sonnet`, `haiku`) | Orchestrator (`/factory`), `intake`, `approver`, high-risk `security` review |
| **OpenAI Codex** | `codex exec` | `builder`, `reviewer-code` |
| **Gemini** | `agy -p` (Antigravity CLI, no API key needed) | `spec-writer`, `reviewer-ux` |
| **Local AI** | `rapid-mlx` (`127.0.0.1:8101` / `8000`, OpenAI + Anthropic compatible) | Low-risk `reviewer-code`, `reviewer-ui`, offline/overnight `builder` |

## Layout

```text
fabrikmsta/
├── README.md
├── docs/plan.md                 # Architecture, contracts, and verification checklist
├── config.json                  # Global defaults, labels, pricing, port offsets
├── projects/                    # Per-repo configs (<name>.json) and check scripts (<name>.checks.sh)
├── prompts/                     # Role templates (intake, spec, build, reviewers, approver)
├── bin/                         # Python spine & runners (factory, job, gate, route, run-agent, doctor)
├── .claude/skills/factory/      # Conversational Fable 5.2 orchestrator skill (/factory)
├── state/                       # Gitignored per-project job state, artifacts, logs
├── worktrees/                   # Gitignored isolated git worktrees
├── dashboard.html               # Local multi-project board
└── tests/                       # Unit & integration test suite (mocked git/gh/runners)
```

## Verification

```bash
python3 -m unittest discover -s tests -v
factory doctor
```

## License

MIT
