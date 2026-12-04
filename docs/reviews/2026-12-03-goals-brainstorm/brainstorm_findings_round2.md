# Brainstorm findings, round 2: manager of agent teams (draft 2)

Mode: BRAINSTORM. Seven reviewers ran in parallel, each in a fresh context. All were read-only. Nothing was run by anyone, so no claim below has the evidence level "run". Evidence levels: R = read in code, D = read in a doc only, I = inferred.

## Reviewer status

| Reviewer | Status | What it read of the engines |
| --- | --- | --- |
| egm-design | completed | fabrikmsta code; machinist and rs-nightshift docs |
| egm-codebase-details | completed | Code of all three |
| egm-zoom-out | completed | Search hits only in all three |
| egm-comprehension | completed | fabrikmsta code and README; machinist README and docs |
| egm-implementation-readiness | completed | fabrikmsta code and logs; machinist code and docs; rs-nightshift README |
| egm-structural | completed | fabrikmsta code; the other two from ADR-001 only |
| egm-inventive-catalyst | completed | fabrikmsta code; the other two from docs |

No retries were needed. A machinist checkout exists at `/Users/igmarin/Developer/Personal/machinist` and was read. It has no local data directory, so it was never run on this machine.

## Overall result

- All seven accept that the author's reply cancels "no engine first". A runner outside the session is justified, for one reason: only it can guarantee the job record is written before quota runs out.
- All seven say the rejection log (round 1, 1.2) has still not started and stays stage 0.
- Six lenses name fabrikmsta, cut down, as the least work to a first measured result. Structural names no engine and asks for a pass or fail spike.
- Totals after deduplication: 10 Blockers, 14 Majors, 3 Nits.

## Round 1 findings: what holds

**Still hold, unchanged:** 1.2 no rejection baseline; 1.3 goal not checkable; 2.1 proof format; 2.2 criteria rewritten by the spec stage; 2.3 single-line verdict; 3.1 no budget ceiling; 3.2 stop rule; 4.2 parallel app boots; 5.1 proof stays on his Mac; 5.2 convergence table; 6.2 selection rule. Round 1's line references into `bin/job`, `bin/route` and `bin/fabrikmsta` still match the code (R, codebase-details).

**Answered by the reply:** "no engine first"; the non-goals "no board" and "no risk routing"; 6.4 in part (a board and routing now serve goals A and B).

**Worse in draft 2:**
- 6.1 bundling: seven decisions became fourteen goals, still with one outcome measure.
- 6.3 dropped ADR musts: which engine wins depends on which list is scored.
- 5.3 telemetry gaps: no longer "only if fabrikmsta is kept". Goals A and F depend on that record.

**Corrected:**
- 4.1 "no non-builder role can execute" is true for fabrikmsta only (R). machinist runs every agent, reviewers included, with full permissions (`machinist/internal/harness/claude.go:17`, `codex.go:18`). rs-nightshift runs the repo's test command for a role that declares `run-tests`, with no edit tools (`rs-nightshift/src/application/executor.rs:196-197`).
- 5.3 in part: telemetry now has an `error` field and the board shows the last error, the waiting reason and the stage start time (`bin/run-agent:185-212,271`, `bin/_board.py:87-118`).

**Not answered:** the ceiling in 1.1. If he finds requirements on seeing the result, more reviewers do not change it.

## New findings by theme

### Theme 1: scope and structure

**1.1 Draft 2 is three features under one name. Blocker.** Lenses: structural, zoom-out, design, inventive-catalyst, comprehension.
- X, durable jobs: goals A, F, B.
- Y, definition of done: round 1 goals 1, 2, 3, 5, 6, 7.
- Z, automated cross-review: goals G, C and round 1 goal 4.
- D and E are configuration, not features.
- The rejection rate cannot move for A, B, E or F, so each needs its own measure (see the goals table below).

**1.2 The brief contradicts itself. Blocker.** Lenses: structural, comprehension, design, implementation-readiness, zoom-out; inventive-catalyst rated it Nit. Read in `concepts_brief.md`.
- Lines 248-249 keep "cross-model review as a gate" as a non-goal; goal G (217-219) and lines 96-98 make reviewer findings block.
- Line 264 shows "more reviewers or lenses" as rejected by the author; goals C and G add them.
- The first-week plan has no engine; the reply says a runner is required.
- Decision 6, "no constraint on providers", conflicts with open question 6 on client providers.
- The non-goal on intake and spec stages conflicts with fabrikmsta's `intake -> spec -> build` (`bin/job:37-41`).

**1.3 "Stage" has no list, so "close" cannot be configured. Blocker.** Lens: comprehension.
- fabrikmsta has six stages, two of which the brief excludes. Six stops per job on three projects is worse than today.
- Proposed: a stage ends with one artefact he can approve: plan, build with checks green, review answers, PR.
- Other terms that block a decision: job (one ticket, one branch, one PR), state, difficulty (a model rates it today: `intake.risk: low` sends the review to a local model), kind of project, "deterministic as possible", "widest coverage". "Manager" and "team" decide nothing and can be cut.

**1.4 Goal D is a preset of C, E and G; the personal "copilot" is another product. Major.** Lenses: structural, zoom-out, inventive-catalyst, design, comprehension.
- One spine (state, view, stops, account pool) and three profiles (question list, provider allow-list, stop set, routing table).
- "A copilot that shows what he is missing" is live and advisory, not ticket-to-PR. Define it as the notes list plus a digest, or make it a non-goal.

**1.5 The engine choice has no ordered criteria. Major.** Lens: structural.
- ADR-001's list picks machinist again. Draft 2's new needs (a loop, an executing non-builder role, proof on the PR, resume on another account) point the other way.
- Proposed order. Pass or fail, by a spike on one real ticket: state resumable per stage; a stage re-run on another account; a loop with a stop rule; a role that executes but cannot edit. Ranking: configurable pause points; one view; what he must understand when a job fails; days to a first measured result.

### Theme 2: durable jobs (goals A and F)

**2.1 A and F are one design. Blocker.** Lenses: design, zoom-out, structural, inventive-catalyst.
- If every stage starts cold from a job record plus the branch, "continue on another account" is the normal path. No engine stores an agent session id; every stage is already a fresh process in all three (R, codebase-details).
- The record must be plain files plus git, defined before the engine, so the view, the reviewers and any engine read the same thing.
- Zero-engine version (labels, PR comments, a saved `gh` search) fails on four points: nothing forces an agent to write the record before quota ends; one `gh` login does not span client organisations; client repos may not accept agent state in comments; a label cannot tell "running" from "died" (I, zoom-out).

**2.2 No engine has the notion of an account. Blocker.** Lenses: codebase-details, implementation-readiness, design, comprehension, structural, inventive-catalyst.
- fabrikmsta: a role has provider, model, effort, skills and fallback only. The account is whichever `CLAUDE_CONFIG_DIR` the launching shell had (R, `bin/run-agent:27,82`; `config.json:9-16`).
- machinist: harness, model and `runs_on` are stored once per job; a rerun accepts only `from_step` (R, `internal/tickets/store.go:79-80`, `internal/controlplane/tickets_http.go:514-517`).
- rs-nightshift: Ollama and OpenAI-compatible HTTP only; it rejects an `anthropic` backend, so the subscriptions cannot be used (R, `src/adapters/providers/factory.rs:47-76,421-433`).

**2.3 Quota exhaustion is not a state in any engine. Blocker.** Lenses: codebase-details, implementation-readiness, design, inventive-catalyst.
- fabrikmsta: any failure triggers the next fallback, whatever the cause; the build role has no fallback, so the job raises and stays at `build` (R, `bin/fabrikmsta:123-158`).
- The one logged Claude failure was `429`, `rate_limit_error`, `credits_required`, with no reset time (R, `logs/intake-r0.stderr.log:1`).
- machinist parses Claude's `rate_limit_event` with `resetsAt`, but only prints a notice; the step then fails like any other (R, `internal/harness/claude.go:128-150`). fabrikmsta uses `--output-format json` and cannot see that event (I).
- Codex and pi quota signals are unverified.
- Needed: an error class (quota, auth, tool, timeout, other) and a paused state with a resume time that holds no concurrency slot.

**2.4 A model change inside a stage is undefined. Blocker.** Lenses: design, implementation-readiness, codebase-details, inventive-catalyst.
- fabrikmsta's fallback deletes only the output file. The worktree is not reset or committed, and the builder prompt reads only the previous round's files (R, `bin/fabrikmsta:158`, `prompts/builder.md:5-8`).
- A different model may not follow the `STATUS:` / `VERDICT:` first-line contract, which raises (R, `bin/fabrikmsta:211`, `bin/job:267-270`).
- Skills and MCP config differ per CLI: Claude skips user settings, Codex does not.
- Two mitigations offered, to choose between: reset to the last commit, with the builder committing per criterion (inventive-catalyst, design); or the orchestrator commits a work-in-progress commit and writes the handoff note from git status and diff (implementation-readiness, codebase-details). Both: never resume a provider session.

**2.5 "Continue on another account" conflicts with "reviewer from another provider". Blocker.** Lenses: comprehension, design, implementation-readiness.
- If Codex builds, runs out and Claude continues, Claude reviewers are no longer independent.
- Needed: record every provider that committed; fall over to the same provider's other account first; re-route reviewers if the provider changes.

**2.6 Two Claude accounts on one machine is unproven. Major.** Lenses: implementation-readiness, codebase-details, inventive-catalyst.
- Inferred: a config directory per account works. machinist's own spike found a private `HOME` is not logged in (D, `machinist/docs/credentials.md:73-75`). macOS Keychain sharing is unverified.
- Test: two concurrent calls with different config dirs; each reports its own account and a token refresh in one does not log out the other.

**2.7 Telemetry is per stage, not per attempt or account. Major** (Blocker for F per implementation-readiness). Lenses: codebase-details, implementation-readiness, design.
- A fallback overwrites the failed attempt's record; a timeout writes none (R, `bin/run-agent:273,252,316`). Proposed: an append-only attempts file with provider, account, model, start and end commit, error class, reset time and tokens.

### Theme 3: throughput and cost

**3.1 Nothing limits the work waiting for him, or the shared accounts. Blocker.** Lenses: zoom-out, design, inventive-catalyst, comprehension, implementation-readiness, structural. Facilitator risk 1 is confirmed.
- fabrikmsta's concurrency is per project and counts running jobs only; `ready` and `needs-human` are excluded, so finished PRs pile up without limit (R, `bin/job:50-51,123-131`).
- Three projects can start nine agents on two Claude accounts and one ChatGPT account with no shared lease.
- Needed: a global cap on PRs waiting for him (start at 2 or 3); no new job starts above it. A limit per account.
- Close oversight on three projects multiplies interruptions; design proposes non-blocking checkpoints beside blocking gates.

**3.2 Cross-provider review on every PR will stall on quota. Major.** Lenses: zoom-out, implementation-readiness, inventive-catalyst, design. All figures inferred from two logged calls.
- Data: intake 191,682 and spec 165,005 cache-read tokens on a three-criterion ticket. There is no build or review data.
- Estimate: about 1 to 1.2 million cache-read tokens per PR for two or three reviewers over two or three rounds. Nine PRs a day is about 10 million. Whether that fits subscription windows is unknown.
- Codex and cline-pass are single accounts, and they are also the fallback for goal F, so G and F compete for the same quota.
- machinist's notes read OpenAI's terms as one job stream per ChatGPT login (D, `machinist/docs/credentials.md:49,57-59`; not checked against the vendor).
- Proposed: run cross-review once per PR, on the final green commit, on the diff plus the ticket. Skip it when checks are red, on docs-only or small diffs, on fix rounds (replay checks, re-ask only the failed finding), and when the client has not approved the provider. A local model answers the list on every PR; a paid reviewer runs only for high difficulty or a security surface. Local review quality is unmeasured.

### Theme 4: cross-review (goals G and C)

**4.1 "A provider other than the builder's" is enforced nowhere, and routing happens too early. Major.** Lenses: design, codebase-details, inventive-catalyst, comprehension.
- fabrikmsta: the medium-risk reviewer is the same Codex model as the builder; the low-risk reviewer is one local model (R, `projects/rs-nightshift.json:30-33,52-64`).
- Reviewers are fixed at intake from a model's risk guess, before any diff exists (R, `bin/route:34-44`, `bin/fabrikmsta:183-189`).
- machinist: the reviewer's provider is fixed per pipeline, no routing by risk (R, `examples/pipelines/cross-model-review.yaml:12-17`).
- Proposed: he sets difficulty with the "ready" label; surfaces come from changed paths after the gate; a hard rule that reviewer provider differs from every builder provider. This also removes the intake stage.

**4.2 The blocking class is self-declared. Major.** Lenses: design, inventive-catalyst, comprehension.
- A reviewer can call any opinion a regression. Rule: a finding blocks only with a criterion ID or a reproducer (command and observed result). Tag each question "check" or "read"; only "check" can block.
- Reviewers stay read-only and may request an execution, which the verifier role runs. This avoids a shell for every provider.

**4.3 No question list exists, and no engine can hold one. Major.** Lenses: comprehension, inventive-catalyst, zoom-out, design, codebase-details. Facilitator risk 2 is confirmed (I: `prompts/` was not fully read).
- Every engine reduces a review to one verdict.
- Form: one file per kind of project; each question has an ID, a trigger surface and the evidence type required. Answer: ID, yes / no / not applicable, a pointer, a class.
- Source: log the questions he actually types into Cline and ChatGPT for two weeks; an "ask" action adds a question to the list. A question that blocks twice becomes an executed check; one with no hit in N PRs retires.
- His two example questions ("is this UI intuitive?") have no evidence form. The automated step will produce mainly notes he must still read.

**4.4 G became a gate with no measurement. Major.** Lenses: design, zoom-out, implementation-readiness, structural.
- Run G as advisory for 10 PRs beside his manual review. Count his blocking findings it finds and the false blockers it raises. Only then let it block.

### Theme 5: seeing what a job did and why it stopped

**5.1 The observer line lacks the fields he needs. Major.** Lenses: comprehension, design, inventive-catalyst.
- Proposed line: project, kind, ticket, stage, stop reason, time waiting, criteria proven n of m, round, account, what it asks of him. It is the header of the handoff record, so one artefact serves him and the next model.
- fabrikmsta: `job.json` has stage, round and cost; no stop reason, account or criteria status. `needs-human` merges three causes. The board spans all registered projects but its state is local to one Mac and gitignored (R, `bin/_board.py:191-212`, `README.md:149`).
- View B should be a "waiting on me" queue ordered by age, not an activity board.

**5.2 A fixed stop vocabulary is missing. Major.** Lens: comprehension (supported by codebase-details, implementation-readiness).
- `stage-approval` (approve or deny); `pr-ready` (review); `ticket-defect` (answer in planning); `no-progress` (fix the ticket, start fresh, or take over); `quota-paused` (nothing; shows the resume time or next account); `environment-broken` (fix the tool; no round charged); `budget-exceeded` (raise or cancel).

**5.3 Nothing supports approval in under a minute, or a return after two days. Major.** Lens: comprehension.
- Close level needs one screen: what changed since his last approval, the criteria table, blocking findings first, what the next stage will do, one question.
- Returning needs a "since you last looked" list, oldest wait first. No engine stores a last-seen marker (I).

**5.4 Oversight per project exists only in machinist. Major.** Lenses: codebase-details, design, implementation-readiness, inventive-catalyst, zoom-out.
- machinist: `gate:` steps per pipeline; the job waits without holding a runner and resumes at the next step (D `docs/factory.md:237-305`; R `store.go:1535`). Fixed per pipeline, not per project.
- fabrikmsta: stops are fixed at needs-info, needs-human and ready; the only knob is `auto_merge` (R, `bin/job:37-51`).
- Disagreement: zoom-out wants E as one boolean; four lenses want a per-project list of stop stages.

### Theme 6: client confidentiality

**6.1 Nothing limits which provider sees client code. Blocker.** Lenses: implementation-readiness, inventive-catalyst, design, structural, comprehension. Round 1 rated this a Nit; goals F and G raise it.
- fabrikmsta: every role gets the full shell environment; no provider allow-list; a fallback entry can name any provider; Codex loads personal MCP servers (R, `bin/run-agent:82`).
- machinist: environment built from an allow-list with a private `HOME`, but `login: true` restores the real `HOME`, and all steps on a runner share its credentials (R `internal/agentrunner/local.go:14,54-62`; D `docs/runners.md:45-52`, `docs/credentials.md:14-15`).
- rs-nightshift: local models by default; its environment handling was not read.
- Needed: a provider allow-list per project that fallbacks also obey; an environment allow-list; client projects pause on quota and never fall over to another provider; local models as the second opinion where no second provider is approved.
- Unverified, and his decision: whether his subscription plans and client contracts allow automated client work. machinist's notes say subscription logins are for "own machine, own work" (D, `docs/credentials.md:47,54-60`).

### Nits

- Routing by difficulty (C) is premature: start with one fixed reviewer and one list per project (zoom-out).
- Label names: his "ready" means ready to build; fabrikmsta's `a-chambear:ready` means ready to merge (implementation-readiness; carried from round 1).
- Whether job state on one Mac is acceptable is undecided; `state/` is not shared (implementation-readiness, comprehension).

### Disagreements between reviewers

- Cause of the one failed build: implementation-readiness read the stderr log as a personal Linear MCP server; codebase-details lists the cause as not verified.
- Mid-stage switch: reset to last commit versus an orchestrator work-in-progress commit (2.4).
- E as a boolean versus a stop list (5.4).
- Engine: six lenses name fabrikmsta; structural asks for a spike before naming any.

## Strongest counter-argument to draft 2

Draft 2 joins two products and lets the wrong one lead. Goals A, B, E and F are plumbing that most agent tools are shipping, and most of it already sits unexercised in a tool that has never finished a job. Goals C and G are review quality, which is still unmeasured. His own time is the fixed resource: three teams raise the rate at which PRs arrive and do nothing to the rate at which he reviews, and round 1's blocker (no baseline, 3 to 6 rounds per PR) still sits downstream. A durable, visible queue of PRs he still rejects is a longer queue, and "manager" becomes full-time reviewer of machine output in three contexts. The two real pains have small answers: lost context is solved by a record written at each stage boundary by something outside the session, and manual cross-review by a written list he can run with one command. Once stages are fresh sessions over commits, "continue on another account" is a retry with other credentials, so "rich state" is over-specified. Neither answer needs teams, routing or three flows.

## Engine comparison

Y = present, P = partial, N = absent. Nothing was run.

| Goal | fabrikmsta | rs-nightshift | machinist |
| --- | --- | --- | --- |
| A. State outside the session | P (R): `job.json` and round folders; weak re-entry, no branch-moved check | Y (R): `state.json` rewritten before each role, config hash and tree fingerprint checked on resume (`state.rs:99-143`, `orchestrator.rs:154-196`) | Y (R): SQL store and checkpoints (`store.go:77-133`, `checkpoint.go:52-104`); a lost runner restarts from step one and loses unpushed work (D) |
| B. One view | P (R): board across projects; no account, no stop reason; local to one Mac | N (R): reports per run | Y (D; schema R): web board across repos with "Needs you" and a gate panel |
| C. Reviewer routing | Y (R): by risk and surface, from a model's guess before the diff | N (R): static graph | N (R): static per pipeline |
| D. Flow per kind | N (R): fixed transition table | P (R): one graph per config | Y (D): pipelines with `extends` |
| E. Oversight level | N (R): only `auto_merge` | N (R): a halt re-runs the role | Y (D, R): `gate:` steps per pipeline |
| F. Other account or model | P (R): provider fallback on any error; no account | N (R): no subscription providers | N (R): harness and model fixed per job; two Claude accounts is an open spike |
| G. Cross-provider question list | P (R): parallel reviewers and a loop; provider rule not enforced; verdict only | N (R): text only, never commits | P (R): one fixed second-provider step; no loop |
| Loop with a stop rule | Y (R): round cap; no no-progress rule | Y (R): `max_loop`, `max_steps` | N (R): `revise.sh` is one fixed pass |
| Non-builder executes without editing | N (R) | P (R): one fixed test command | N (R): all agents have full permissions |
| Secrets | N (R): full environment | Not read | P (R, D): allow-list, undone by `login: true` |
| Ticket source | GitHub Issues; spec rewrites criteria (R) | `--goal` text (R) | GitHub Issues, Linear, run API; body verbatim (R `sources/intake.go:71-73`; Linear D) |
| Maturity | About 2.3k lines, one day old, no completed job (R) | 54 source files, unit and end-to-end tests (R) | v0.5.0, broad tests, never run here (R) |

**Least work to a first measured result: fabrikmsta, cut down** (I; six lenses). Day estimates are inferred, from implementation-readiness.
1. 0.5 day: isolate Codex config and finish job 001. Test: the job reaches `ready` with a PR.
2. 1.5 days: `account` per role mapped to per-attempt environment; an attempts file; error classes; a paused state; a handoff on re-entry. Test: a forced 429 falls over to the second account or pauses, with both attempts logged; a killed build continues.
3. 1 day: limits per account and a status view with account and stop reason. Test: three projects in one view.
4. 1 day: a per-project stop list. Test: a close project stops after every stage, an observer project only at the PR.
5. 2 days: cross-provider review with a question list and finding classes, advisory. Test: on five PRs, findings by class and tokens per reviewer against his verdict.
6. 1 to 2 days: client profile with provider and environment allow-lists. Test: a disallowed provider refuses to start.

Also: pass the ticket verbatim and skip intake and spec. Borrow rs-nightshift's resume checks and machinist's environment allow-list.

**Stop rule:** if step 1 does not pass in 2 days, run machinist's default pipeline once. It would give A, B, D and E on install, but has no loop, no routing, no account switch and four open spikes. **Deciding test for either engine:** kill the builder mid-stage, switch account, resume; measure minutes and work lost. rs-nightshift fits only as a local reviewer worker.

## Suggested goals and non-goals

| Goal | Countable measure |
| --- | --- |
| 0. Rejection log and baseline | A rate and causes exist |
| A. Job record written by the runner at each stage boundary | Jobs resumed after a killed session with no context retyped, out of jobs interrupted |
| F. Account per attempt, error classes, a paused state | Jobs continued on a second account with no stage redone by hand |
| B. A "waiting on me" queue across projects, with a global cap | Queue length and age; time to answer "what is waiting for me" |
| E. A stop list per project | Stops per job against the setting |
| Round 1 goals 2, 3, 5, 6 | Share of criteria with an executed evidence row; first-pass acceptance |
| G. One written list for one kind of project, advisory | Share of his blocking findings it finds; false blockers; findings he agrees with per 100k tokens |
| Client profile | A disallowed provider cannot start |

**Non-goals for now:** routing by difficulty (C); D as separate flows; G as a gate before it is measured; the personal copilot; a spectrum for E beyond a stop list; Gemini; a web app; parallel work above the cap; intake and spec stages; a client list with no end; mid-stage session resume; ADR musts 4 and 5.

## Staged order

Each stage has one measure and can be stopped after.

0. Rejection log on the worst project. Start now; it needs no engine.
1. One job reaches a PR with no chat session, on one project. Kill it mid-stage and resume.
2. Force a quota failure; the job pauses or continues on the second account without him.
3. A second project, the waiting queue and the global cap. He states every job's status from the view alone.
4. The stop list per project.
5. Ticket contract, replayable checks and the evidence table.
6. Question-list review, advisory, one kind of project; compare with his manual Cline and ChatGPT pass. Let it block only after that.
7. Client profile, then routing and presets, then parallel work under the cap.

## Decisions that block starting

1. Which accounts may run automated work and client work.
2. Whether cross-review blocks or stays advisory.
3. On quota, per kind of project: pause or fall over.
4. Whether state on one Mac is acceptable.
5. Who writes the question lists, and by when.
6. The list of stages.

## Limits of this review

- Nothing was run. Every token figure beyond two logged calls is inferred.
- machinist's web app and Linear source were read in docs only. Whether it can pick a pipeline per repository is unknown.
- Codex and pi quota signals, two Claude accounts on one machine, and local review quality are unverified.
- Zoom-out's engine claims rest on search hits; structural's claims about machinist and rs-nightshift rest on ADR-001.
