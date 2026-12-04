# Decision log

Architecture and product decisions, recorded so future-you (and future agents)
know why things are the way they are.

## ADR-002: grow fabrikmsta into durable agent jobs

**Date:** 2026-12-03

**Status:** Proposed. Becomes Accepted when phase 1 of the design passes (one
real job survives a kill and resumes on another account).

**Context:** ADR-001 chose machinist before the goals were written down. A
review of it ([reports](reviews/2026-12-02-adr-001/)) and a brainstorm with two
rounds of seven reviewers ([RFC](designs/durable_agent_jobs.md)) set the goals:
job state outside the chat session, one view across projects and accounts,
per-project stops, executed proof for each acceptance criterion, and a review
by a provider other than the builder's.

**Decision:** Change the fabrikmsta runner in this repo, as described in
[the design](designs/durable_agent_jobs_design.md). machinist is the fallback
if a first job cannot finish after about 2 days of work on phase 1.
rs-nightshift may be called as a local reviewer; it gets no factory features.

**Consequences:** intake, spec, risk routing and the approver are removed.
A plan stage, a verify stage, records repositories, accounts and stops are
added. Design and ticket planning stay a live session with Ismael.

## ADR-001: machinist is the engine, this repo is the factory

**Date:** 2026-12-02

**Status:** Superseded by ADR-002 on 2026-12-03. Accepted on 2026-12-02 and
reopened the next day after review, because it was decided before the goals
were defined. Kept as written below for the record; its Decision, coverage
table, Gaps and First steps describe the machinist plan, which is not being
followed.

**Context:** Factory work was split across three projects:

| Project | Owner | Size on 2026-12-02 | What it is |
| :--- | :--- | :--- | :--- |
| rs-nightshift | Ismael | 24k lines Rust, 156 commits, last on 2026-11-19 | Runs a role graph on local models. Today it never commits or pushes (its `README.md`). That is how the tool is built now, not a requirement |
| fabrikmsta | Ismael | 2.3k lines Python, 16 commits, all on 2026-12-02 | Fixed issue-to-PR pipeline with a board. Built in one day as a proof of concept to plan from. Private repo |
| machinist | Owain Lewis (`igmarin/machinist` is a fork with no commits of its own) | 86k lines Go, 1,112 commits since 2026-07-18, about 8 a day | Job runner for coding agents with a web app |

The goal is one factory Ismael uses for his own projects and for client work.
It is not a product to publish. It must have:

1. Stages that are easy to define and differ per flow: open source (ideation to
   merge and deploy), client (board to PR, then stop), and personal.
2. Cross-examination in review: a model or provider other than the one that
   wrote the code reviews it. ocr (a code review tool already set up in
   rs-nightshift and Ismael's open source projects, not yet in this repo) and
   CodeRabbit (free account, open source repos only) are two ways to do it.
   Also security, design, and a check against what the ticket asked.
3. A human gate, a PR, CI that gets fixed when it fails.
4. Tooling that helps agents understand a project: graphify, codegraph,
   serena, xerj or a project-specific MCP server, depending on the project.
   Plus documentation for people and agents and a CHANGELOG, as steps of the
   flow.
5. Skills per role, for example code reviewer, QA, and UX/UI validation
   (ponytail is one such skill), and
   [EGM](https://github.com/google/elephant-goldfish-model) to validate an
   idea and plan before building.
6. Use of the resources available: 1 ChatGPT account (Codex), 2 Claude
   accounts, 1 cline-pass, a Gemini account later, and local models through
   rapid-mlx on a Mac Studio M2 Ultra with 128 GB of RAM for smaller tasks.
   Which model and effort a role uses is set per project.
7. A visual board.

There are no fixed constraints. Local models may commit and push, and no
model, provider or effort level is ruled out.

**Decision:**

1. **machinist is the engine, used unmodified.** Install the upstream stable
   release with its install script (`curl -fsSL https://machinist.sh/install.sh | sh`),
   not a build of the fork: the script checks the release checksum,
   `machinist update` upgrades in place, and a fork build needs Go and Node and
   would be replaced by upstream on the first update anyway. No commits to the
   fork's Go code. The fork is kept to read the source and to send PRs
   upstream. A missing engine feature becomes a script in this repo or an issue
   or PR upstream.
2. **This repo (fabrikmsta) becomes the factory:** the directory machinist runs
   from, holding `config.yaml`, `runner.yaml`, `factory/pipelines/`,
   `factory/agents/`, `factory/prompts/` and `factory/scripts/`. The role
   prompts and per-project check scripts already here move into that layout.
   The per-role skills do not: this repo holds only a list of skill paths per
   role (`projects/*.json`, pointing at `~/.agents/skills/`) and
   `bin/_skills.py`, which adds each skill's text to the role prompt. That
   mechanism would have to be kept or replaced.
3. **The Python spine, the board and their tests are removed** after the first
   machinist pipeline has passed on a real issue, not before.
4. **rs-nightshift stops getting factory features.** It stays a local-model
   worker that a pipeline step can call. Its own roadmap (v0.1.0, #17) is a
   separate decision.
5. **The pipelines are designed with EGM** (`egm-brainstorm`, `egm-draft`,
   `egm-review`) and the approved spec is saved under `docs/designs/`. This ADR
   decides where the work happens, not the pipeline steps.

**Approaches considered:**

| Approach | Trade-off | Verdict |
| :--- | :--- | :--- |
| machinist engine + this repo as the factory | Most of the list exists today. Depends on one upstream maintainer and an early-access project | Chosen |
| Grow fabrikmsta's own spine | Full control, already has loops, parallel reviewers and risk routing. Would rebuild pipelines, gates, CI follow-up, trackers, runners and the web app that machinist has | Rejected: months of engine work for a factory that is only for use |
| Grow rs-nightshift into the factory | Most stable code. Today it does not commit or push and its models return text only, so no agent CLI, no subagents, no EGM. Both are how it is built now and can be changed | Rejected on 2026-12-02 for a reason that is not a requirement. To be compared again |
| Develop features inside the machinist fork | Any feature is possible. Every Go change must be merged against about 8 upstream commits a day | Rejected: permanent merge cost |

Not yet compared: an engine other than these three, a mix of the three
projects, and a new start.

**What machinist covers, read from its docs and code on 2026-12-02 (nothing was run):**

| Need | machinist |
| :--- | :--- |
| Stages per flow | YAML pipelines, `extends`, steps inserted with `before:` / `after:` |
| Human gate | `gate:` step, approved from the web app, API or MCP |
| Stop at the PR | `examples/pipelines/pr-only-observe.yaml` |
| Second-model review | `examples/pipelines/cross-model-review.yaml` |
| CI failure or merge conflict | PR Steward requeues a fix run, 2 times by default |
| Merge and deploy | `merge-gate`, `merge`, `on_merge` child jobs |
| Boards | GitHub Issues and Linear |
| Gemini | `agy` harness (`agy` is already installed on this Mac) |
| Visual | Web app: job board, step view, spending dashboard |
| ocr, graphify, codegraph, xerj, docs, CHANGELOG | Not built in. A step is a shell command, so each is a script in `factory/scripts/` |
| Skills and EGM | The Claude harness runs `claude --print` with no flag that disables user settings, so with `login: true` a step loads the account's plugins and skills |

**Gaps:**

1. No Jira source. Bridge: a script that reads Jira and calls the run API.
2. No loops or parallel steps in a pipeline. Review, revise and re-review is
   one pass (`revise.sh`). A script step can loop or fan out inside itself.
3. PR Steward reacts to failed checks and conflicts. Nothing was found that
   answers a human reviewer's comments.

Cline is expected not to be a gap (item 4 below). Ismael has a cline-pass and
uses its API key through pi (omp) or the Cline desktop app; the Cline CLI is
not installed. machinist has a `pi` harness. `pi` was not on `PATH` on
2026-12-02, so install it or set `command:` in the agent file.

**Inferred, to be proved by a spike before any pipeline depends on it:**

1. EGM review skills run inside a headless `claude --print` step and can
   create their fresh subagents there.
2. rapid-mlx works as a runner whose environment sets `ANTHROPIC_BASE_URL`
   (the same trick `bin/run-agent` uses today).
3. Two Claude accounts work as two local runners, each started with its own
   `CLAUDE_CONFIG_DIR` and a label, selected with `runs_on:`.
4. Cline's models work through the `pi` harness, with the cline-pass API key
   passed by the runner's `env:` list.

**Consequences:**

- One place to work: this repo. machinist upgrades with `machinist update`.
- Client configuration stays private, because this repo is private.
- The factory's content (prompts, scripts, skills, pipelines) is plain
  Markdown, YAML and shell. If upstream stalls or changes direction, the engine
  is MIT and the fork is a full copy of the source.
- `brainstorm`, `draft` and `resolve` pause for answers and machinist steps
  never do. Planning stays a live session; the approved spec is a job's input.
- Lost from fabrikmsta's spine until rebuilt as scripts: risk-based reviewer
  routing, parallel reviewers, and up to 3 build rounds.

**First steps, in order:**

1. Install machinist, run `machinist init` here on a branch, and run the
   default pipeline on one small issue (rs-nightshift #161 is already labeled).
2. Run the four spikes above.
3. Design the three pipelines with EGM and save the spec in `docs/designs/`.
4. Port the prompts, check scripts and skills; add the context, ocr, and
   docs and CHANGELOG steps.
5. Remove the Python spine, board and tests.
