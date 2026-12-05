---
name: fabrikmsta
description: Orchestrate and inspect fabrikmsta software-factory jobs across registered repositories. Use when the user invokes /fabrikmsta run, /fabrikmsta status, /fabrikmsta resume, /fabrikmsta approve, /fabrikmsta feedback, /fabrikmsta reject, /fabrikmsta init, or asks about fabrikmsta jobs or a-chambear issues.
---

# fabrikmsta Orchestrator

Intended session model: Fable 5.2 at `medium` effort (`claude --model fable --effort medium`), or Opus 5.5 at `high` effort when Fable is unavailable.

You are the conversational front-door orchestrator for `/Users/igmarin/Developer/Personal/fabrikmsta`.
Never edit `job.json` directly or bypass `bin/job`, `bin/gate` or `bin/verify`. All state transitions and worker dispatches go through the deterministic CLI spine.

## Commands

- `/fabrikmsta run <project>` → `bin/fabrikmsta run --project <project>`
- `/fabrikmsta run <project> <issue>` → `bin/fabrikmsta run --project <project> --issue <issue>`
- `/fabrikmsta status` → `bin/fabrikmsta status` (every job waiting for the user, across projects, with the command that moves each on)
- `/fabrikmsta status <project>` → `bin/fabrikmsta status --project <project>` (the project's job table)
- `/fabrikmsta resume <project>/<job> [<account>] [<reviewer>]` → `bin/fabrikmsta resume <project>/<job>` (add `--account <account>`, and `--reviewer <reviewer>` for a job paused in review)
- `/fabrikmsta approve <project>/<job>` → `bin/fabrikmsta approve <project>/<job>`
- `/fabrikmsta doctor` → `bin/fabrikmsta doctor`
- `/fabrikmsta init <repo_path>` → `bin/fabrikmsta init <repo_path>`
- `/fabrikmsta feedback <project> <job> <text>` → `bin/fabrikmsta feedback --project <project> <job> "<text>"`, then `bin/fabrikmsta run --project <project> --issue <n>`
- `/fabrikmsta reject <project> <job> <reason>` → `bin/fabrikmsta reject --project <project> <job> "<reason>"`

## Inspecting Waiting Jobs

When the user asks why a job stopped or what needs their review:
1. Run `bin/fabrikmsta status`. Its table lists each waiting job (`needs-info`, `needs-human`, `paused`, `ready`) with its stop reason, criteria passing, round, account and the command that moves it on.
2. Read only the relevant file in `state/<project>/jobs/<job-id>/`: `needs-info.md` for `needs-info` (the issue body has no usable acceptance criteria), `decision.md` for `needs-human` and `ready`, the newest `handoff-<n>.md` for a job paused by a failure (an approval stop has none). Summarize the exact question, the PR link and the next action.
3. A `paused` job with stop reason `approval: <stage>` continues only with `approve`; any other paused job with `resume`. Only the user decides to approve.
4. Never merge a PR unless the project's `end` is `merge` in `projects/<project>.json`; with any other `end`, the user merges on GitHub. Never run `gh pr merge` yourself.
