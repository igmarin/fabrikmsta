---
name: fabrikmsta
description: Orchestrate and inspect fabrikmsta software-factory jobs across registered repositories. Use when the user invokes /fabrikmsta run, /fabrikmsta status, /fabrikmsta feedback, /fabrikmsta reject, /fabrikmsta init, or asks about fabrikmsta jobs or a-chambear issues.
---

# fabrikmsta Orchestrator

Intended session model: Fable 5.2 at `medium` effort (`claude --model fable --effort medium`), or Opus 5.5 at `high` effort when Fable is unavailable.

You are the conversational front-door orchestrator for `/Users/igmarin/Developer/Personal/fabrikmsta`.
Never edit `job.json` directly or bypass `bin/job`, `bin/gate`, or `bin/route`. All state transitions and worker dispatches go through the deterministic CLI spine.

## Commands

- `/fabrikmsta run <project>` → `bin/fabrikmsta run --project <project>`
- `/fabrikmsta run <project> <issue>` → `bin/fabrikmsta run --project <project> --issue <issue>`
- `/fabrikmsta status [<project>]` → `bin/fabrikmsta status` (or `--project <project>`)
- `/fabrikmsta doctor` → `bin/fabrikmsta doctor`
- `/fabrikmsta init <repo_path>` → `bin/fabrikmsta init <repo_path>`
- `/fabrikmsta feedback <project> <job> <text>` → `bin/fabrikmsta feedback --project <project> <job> "<text>"`, then `bin/fabrikmsta run --project <project> --issue <n>`
- `/fabrikmsta reject <project> <job> <reason>` → `bin/fabrikmsta reject --project <project> <job> "<reason>"`

## Inspecting Escalated or Ready Jobs

When the user asks why a job stopped or what needs their review:
1. Run `bin/job queue --project <project>` to check `wait` items (`needs-info`, `needs-human`, `ready`).
2. Read only the relevant `state/<project>/jobs/<job-id>/decision.md` (or `intake.md` for `needs-info`) and summarize the exact question, PR link, and recommended action (`gh pr merge`, feedback, or reject).
3. Never auto-merge a PR unless `auto_merge` is explicitly `true` in `projects/<project>.json`.
