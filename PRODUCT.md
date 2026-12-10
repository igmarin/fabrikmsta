# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

- **The operator (primary).** One person running agent teams across personal, open source and client repositories, on several accounts at once. They use the board in two ways:
  - glancing at it in a tab or on a second screen, between other work, to see what is running, what waits on them, what is ready to merge and what failed;
  - working in it: opening a job to read its criteria, plan, build notes, checks and reviews, then deciding the next step in the CLI.
- **Others who look at it.** Collaborators or clients may also see the board. It must make sense to someone who does not run fabrikmsta and does not know its stage names.

## Product Purpose

fabrikmsta turns a GitHub issue labeled `a-chambear` into a tested, reviewed pull request for any registered local repository. Planning stays with the operator; fabrikmsta builds, checks, verifies and reviews.

The board (`dashboard.html`, served by `fabrikmsta serve`) exists so the operator can tell by looking whether work is happening and where each job stands. Success: one-glance answers to "what is running, what is waiting for me, what is ready to merge, what failed", with every number traceable to a file in `state/`.

## Positioning

A personal factory, not a team service: one operator, many repositories and accounts, every job's state in files and a git records repository, so a job survives a crash or an empty quota and resumes. Nothing merges without the operator.

## Operating Context

- Jobs move through a fixed pipeline: plan → build → gate → verify → review → end, with waiting stages (needs-info, needs-human, paused) and end stages (ready, merged, rejected).
- Actions happen in the `fabrikmsta` CLI and the `/fabrikmsta` Claude Code skill (run, resume, approve, feedback, reject), not on the board.
- The board polls `/api/state` every 3 seconds. The server binds to `127.0.0.1` only.
- Roles (plan, build, verify, reviewers) run on named accounts and engines per project, set in `projects/<name>.json`.

## Capabilities and Constraints

- **Read-only board, durably.** The board shows state and job artifacts; it never starts, stops, merges or edits anything. Confirmed by the operator.
- **No dependencies, no build step.** Python 3.10+ standard library on the server; the board is one static HTML file with no framework or bundler.
- **"Running" must be true.** The board says a job is running only while its worker process is alive.
- **Untrusted text.** Issue titles, errors and artifact contents come from GitHub and models; they are always escaped, never rendered as HTML.
- `bin/job` is the only writer of job state.

## Brand Commitments

- Name: **fabrikmsta**, lowercase.
- The operator chose the "calm dark" board style from three mockups (see `docs/designs/kanban_dashboard_and_roles.md`), and one colour per stage, used the same way everywhere.

## Evidence on Hand

- Live state from registered projects (fabrikmsta, music-to-learn, rails-ai-bridge, rs-nightshift) via `fabrikmsta serve`.
- Design history: `docs/designs/kanban_dashboard_and_roles.md`; audit: `.impeccable/audit/`.
- No users beyond the operator to quote; no metrics or testimonials. Do not invent any.

## Product Principles

1. **Truth over reassurance.** Show what the files say, including failures and missing values; never imply progress that is not happening.
2. **Glanceable first, detailed on demand.** The board answers the four questions at a glance; depth lives one click away in the job details.
3. **Readable by a newcomer.** Someone who doesn't run fabrikmsta should understand a card without knowing internal stage names.
4. **The board observes; the CLI acts.**

## Accessibility & Inclusion

WCAG 2.2 AA. No further operator-specific need.
