# Brainstorm findings: verification before the PR reaches him

Mode: BRAINSTORM. Seven reviewers ran in parallel, each in a fresh context. All were read-only and none ran any code. No reviewer inspected rs-nightshift or machinist; everything about them comes from `docs/decisions.md`, which itself says "nothing was run".

## Reviewer status

| Reviewer | Status |
| --- | --- |
| egm-design | completed |
| egm-codebase-details | completed |
| egm-zoom-out | completed |
| egm-comprehension | completed |
| egm-implementation-readiness | completed |
| egm-structural | completed |
| egm-inventive-catalyst | completed |

No retries were needed.

## Overall result

All seven reviewers reached the same conclusion independently: do option (e), no new engine, first, on the worst project, after starting a rejection log. None recommended choosing an engine now. Severity totals after deduplication: 8 Blockers, 12 Majors, 6 Nits.

## Findings by theme

Where reviewers gave different severities, the highest is shown.

### Theme 1: the mechanism and the goal

**1.1 The mechanism covers one of the three named rejection causes. Blocker.** Lenses: all seven.
- A requirement missing from the ticket cannot be caught by running the ticket's steps.
- A button that stopped working is a regression outside the ticket's steps.
- "Code-documentation output" proves docs exist, not that they match the code.
- Recommendation: add a per-project smoke suite of critical flows that runs every round, and a docs check that executes documented commands. Decide the split by the rejection log (1.2).

**1.2 The success measure has no baseline and cannot be counted. Blocker.** Lenses: structural, comprehension, zoom-out, implementation-readiness, codebase-details, inventive-catalyst, design.
- No current rate, no denominator, no definition of "reject", no named "worst projects".
- fabrikmsta does not record it: `feedback` does not store which stage it came from (`bin/job:586-595`).
- Recommendation: one line per PR he reviews: project, ticket, agents approved or not, verdict, round count, and a cause (ticket incomplete, criterion not met, regression outside the ticket, docs mismatch, security, taste). Add "would running the ticket's steps have caught it?". Classify the last 15 to 20 rejections, then log for two weeks before changing anything.
- Pair the rate with review minutes per merged PR and rounds per ticket, because smaller tickets or a lenient reviewer also lower the rate (zoom-out, implementation-readiness).

**1.3 "Would pass his own review and QA" is not checkable. Blocker.** Lenses: structural, comprehension, zoom-out, inventive-catalyst.
- The oracle is in his head, and he says there is always more to find. The goal and the Done definition disagree.
- Recommendation: make Done the goal (every criterion has executed proof and the project's regression checks pass). Keep his rejection rate as the outcome measure. Write his QA routine down as a per-project checklist, and turn every rejection into a new check, criterion or ticket-template change.

**1.4 "Planning unchanged" is a false compromise. Major.** Lenses: zoom-out, inventive-catalyst, implementation-readiness, comprehension.
- Missing requirements are a planning-side defect, and prose steps need an agent to interpret them.
- Recommendation: keep the live conversation and the "ready" label. Add one rule: each criterion names its check (test name, command, or "manual: visual") with an expected result before "ready". A criterion that cannot be made executable, or a touched surface with no criterion, is raised during planning.

### Theme 2: what counts as proof

**2.1 "Proof" is undefined, and a screenshot does not prove behaviour. Blocker.** Lenses: comprehension, implementation-readiness, design, zoom-out, inventive-catalyst, codebase-details.
- An independent agent attaching a screenshot is still an agent's word. Unit test output from tests the builder wrote is still the builder's word.
- Recommendation: one evidence row per criterion: criterion ID, command or scripted interaction, expected, observed, exit status, commit SHA, artifact link. UI rows need an assertion (element state, URL, text); the screenshot or recording is a by-product.
- Add a third status, NOT-RUN, which blocks approval and does not use a build round, so a broken verifier environment is not blamed on the builder (implementation-readiness).
- Require each new check to fail on the base branch before it counts (inventive-catalyst). This does not work for "still works" criteria.

**2.2 Steps to verify are not a contract anywhere. Blocker.** Lenses: implementation-readiness, codebase-details, design, comprehension, zoom-out, inventive-catalyst, structural.
- Verified: no script or prompt in fabrikmsta mentions steps to verify. The issue body is passed as one blob (`bin/job:161-192`).
- Verified: the spec stage rewrites his criteria. In the one real job the ticket has 3 criteria and `spec.md` has 8; criterion 8 requires coverage of 85% or more, which the checks script excludes on purpose (`projects/rs-nightshift.checks.sh:3-4`).
- Recommendation: the human-approved ticket is the only source of criteria. Give each a stable ID. A spec step may add implementation detail but may not add, drop or reword criteria. The verifier reads the ticket, not the spec.

**2.3 "Opinion-based" has no boundary. Major.** Lenses: comprehension, codebase-details, design.
- Verified: a reviewer's output reduces to one line, `VERDICT: PASS` or `CHANGES`, and any `CHANGES` costs a build round (`bin/job:266-270`, `bin/fabrikmsta:245-250`).
- Recommendation: findings carry a class. Criterion failure, behaviour regression and security block. Everything else is listed on the PR as notes.

**2.4 "No security issue was found" cannot be proved, and no set is named. Major.** Lenses: all seven (zoom-out rated it Nit).
- Verified: security review is one model prompt over the diff, and it runs only when the intake model flags a security surface (`bin/route:41-44`). No scanner is called. `cargo deny` and `cargo audit` are left to CI.
- Recommendation: name tools per stack (dependency audit, secret scan, static analyser), run them on every job, block only on findings the change introduces above a stated severity, and reword Done to "the named checks passed".

### Theme 3: cost and convergence

**3.1 Full agent re-verification every round with no cap has no budget ceiling. Blocker.** Lenses: design, structural, comprehension, zoom-out, implementation-readiness, inventive-catalyst, codebase-details.
- Verified data points: on a three-criterion CLI ticket, intake read 191,682 cached tokens and spec 165,005 before any build; intake plus spec cost 0.507 USD. Codex and local-model cost is recorded as 0, so the board under-reports.
- Inferred: a browser-driving verifier may use 100k to 300k tokens per ticket per round. The failure mode on subscription accounts is a stalled batch, not a bill.
- Recommendation (five lenses agree): in round 1 a non-builder agent compiles each step into a committed, replayable check (Playwright or system test, request script, shell assertion). Later rounds replay it with no model. The agent is called again only to triage a failure or repair a check. The checks stay as the project's regression suite.
- Variant (zoom-out, codebase-details): deterministic checks on every push; the agent verifier only once they are green; failed criteria first, the full set once before approval.

**3.2 "Rounds not capped" keeps the loop it claims to remove. Blocker.** Lenses: inventive-catalyst, structural, design, comprehension, zoom-out, implementation-readiness, codebase-details.
- Verified: fabrikmsta caps at 3 rounds, then `needs-human`. The builder in round N reads only round N-1, so a finding fixed in round 2 and re-broken in round 4 is invisible to it.
- Recommendation: stop on no progress. Escalate when the same criterion fails twice, or when one that passed now fails. Give the builder the cumulative findings. Add a per-job budget, and treat quota exhaustion as a paused state with a resume time.
- Disagreement: zoom-out prefers a fixed cap of N failed verifications. Six lenses prefer the no-progress rule.
- Extra idea (inventive-catalyst): on stop, classify the cause. A ticket defect goes back to planning; a builder defect triggers a fresh build from the base branch with the failing checks as input.

**3.3 Author assumption (1) is half wrong. Major.** Lenses: structural, design, codebase-details, inventive-catalyst, comprehension.
- Verified for fabrikmsta: the gate and every reviewer already re-run in full each round, and the gate refuses a result for a stale commit (`bin/job:392-393`). What is missing is that nothing other than the builder executes behaviour.
- Recommendation: restate the gap as "no independent execution per criterion, bound to a commit". Whether his manual workflow has the same gap is unverified.

**3.4 Author assumption (2) is supported, with one confound. Major.** Lenses: zoom-out, implementation-readiness, codebase-details, design, structural.
- Verified: `init` generates one test command per stack for Rails, Node and Python with no lint, docs, browser or security check (`bin/fabrikmsta:335-344`). Only the Rust project's script was strengthened by hand.
- Confound (zoom-out): models may simply be better at Rails and Rust, and he has skills for them.
- Recommendation: bring one weak project's checks to the Rust project's level and compare against the baseline.

### Theme 4: what a verifier needs to exist

**4.1 No non-builder role can execute anything, and the verifier's environment is undefined. Blocker.** Lenses: codebase-details, implementation-readiness, structural, design, comprehension.
- Verified: reviewers and approver run read-only (`bin/run-agent:87-91,122`). A verifier needs a third mode: run commands, write only to the job folder, never edit source. Tool allow-lists cannot enforce that because a shell can write.
- Verified: every role inherits the operator's full environment (`env = os.environ.copy()`), so any secret in his shell reaches every provider.
- Verified: Claude workers skip personal plugins and MCP servers, so there is no browser tool.
- Recommendation: per project, a boot and teardown script (install, seed, job-specific port, health check), a named env file with test-only credentials, and a post-run check that the tree is clean and HEAD has not moved. This is per-project work no engine removes.

**4.2 Running apps in parallel is the real bottleneck. Major.** Lenses: design, codebase-details, comprehension, implementation-readiness, inventive-catalyst.
- Verified: `config.json:8` defines ports that no script reads. Each job worktree carries its own Rust `target/` directory.
- Inferred: three app stacks, browsers and a local model on one Mac will produce flaky failures that look real.
- Recommendation: verification concurrency separate from build concurrency, starting at 1. Retry a flaky result once and label it; never feed it to the builder as a finding.

**4.3 "An agent that did not build the change" is not pinned down. Major.** Lenses: comprehension, structural, implementation-readiness, inventive-catalyst.
- Recommendation: define independence as a fresh context that gets the ticket and the PR head only, never the builder's report. The only thing the builder hands over is a run manifest (start command, seed, URLs). Model or provider independence is a separate, optional question.

**4.4 Where checks live is undecided. Major.** Lenses: structural, inventive-catalyst, zoom-out, design.
- fabrikmsta keeps checks in the hub so a branch cannot weaken them. Option (e) implies checks in the project, identical to CI.
- Disagreement: design wants compiled checks stored outside the branch; structural wants them in the target repo with the diff forbidden from touching them.
- Resolution offered (inventive-catalyst, zoom-out): keep them in the repo, run the base branch's copy, and protect the path.

### Theme 5: seeing what a job did

**5.1 Proof stays on his Mac. Major.** Lenses: structural, comprehension, implementation-readiness, codebase-details, design.
- Verified: only `decision.md` is posted to the PR (`bin/job:438-447`). Everything else is in gitignored `state/`. Client reviewers after him see none of it.
- Recommendation: one PR comment keyed by head commit SHA with the evidence table, failures first, and the reason the job stopped. Proof for an older SHA is void. Decide where recordings are hosted and whether screenshots may be posted on client repos.

**5.2 He cannot see convergence. Major.** Lenses: design, inventive-catalyst, codebase-details, structural.
- Recommendation: one table per job with criteria as rows and rounds as columns, marking pass, fail and regressed. No board is needed for this.

**5.3 fabrikmsta telemetry gaps. Major.** Lens: codebase-details.
- A fallback overwrites the failed attempt's telemetry (verified: a 429 on the first intake attempt left no record in `logs/intake-r0.json`).
- An agent timeout raises an uncaught exception and writes no record (`bin/run-agent:252,316`).
- `events.jsonl` holds only `stage_start` and `error`.
- Review files and `decision.md` carry no commit SHA; a resumed review round skips reviewers without checking that the branch moved.
- These matter only if fabrikmsta is kept.

### Theme 6: structure and engine choice

**6.1 Seven decisions are presented as one feature. Blocker.** Lens: structural (supported by inventive-catalyst and zoom-out).
- The parts: verification contract, executing verifier, proof storage, per-round re-verification, security set, cross-model review, engine choice, plus measurement. Shipped together, a change in the rejection rate cannot be attributed.
- Order: measurement baseline, then the contract, then the verifier on one project with no engine, then proof storage and re-verification, then the security set, then the engine. Cross-model review stays optional.

**6.2 "Least new code" is the wrong selection rule on its own. Major.** Lenses: comprehension, zoom-out.
- It does not say whether YAML, prompts and per-project scripts count, and it ignores upkeep. machinist unmodified is near zero new code and an 86k-line dependency moving about 8 commits a day.
- Recommendation: compare by what he must understand when a job fails, and by days until the first measured result.

**6.3 The hypothesis silently drops most of the decision record's must-have list. Major.** Lens: structural.
- ADR-001 lists seven musts. The hypothesis keeps the human gate and demotes cross-examination. An engine scored against the old list would pick machinist again.
- Recommendation: add explicit non-goals and score engines against the contract's needs: a loop, an executing role, proof on the PR.

**6.4 Every engine option adds work off the success-measure path. Major.** Lenses: zoom-out, comprehension, inventive-catalyst.
- fabrikmsta's intake and spec stages duplicate the planning he says is unchanged. The board, risk routing and parallel reviewers do not touch the rejection rate.

### Nits

- His "ready" means ready to build; fabrikmsta's `a-chambear:ready` means ready to merge (implementation-readiness).
- The 30% planning and review time is stated but is not a goal; the mechanism may move time from review to writing steps (comprehension).
- "Today" is not described: fabrikmsta is one day old, so the 3 to 6 round history comes from another workflow (comprehension, rated Major there).
- Client work: decide per project which providers may see code and screenshots; cross-provider review off by default for client repos. No reviewer saw any client terms (design, zoom-out).
- Checks agents can weaken: flaky or strict checks invite the builder to skip tests; protect test configuration (zoom-out).
- The one recorded build failed in 5 seconds on a Linear MCP server demanding OAuth; the Codex call does not isolate personal tool config (codebase-details, cause inferred).

## Facts about fabrikmsta that several reviewers verified

- No job has ever completed. The single recorded job stopped at build round 1.
- 2.3k lines, one day old, GitHub Issues only.
- Useful parts that already exist: a deterministic gate stored outside the branch and bound to a commit SHA, a build-gate-review loop with per-round folders, `protected_paths`, feedback and rejection files, cost telemetry.

## Strongest counter-argument

The hard no is mostly not a verification problem. His three examples are a specification gap, a regression outside the ticket and a docs mismatch. A verifier that faithfully runs the ticket's steps passes all three and attaches convincing proof to a PR he still rejects, which makes a wrong PR look more trustworthy than today. His own evidence says the same: the same person, agents and process produce good results where the project has strong executable checks and mixed results where it does not. What converges is a fixed, executable definition of done per project, not another judge. CI is already "something that did not build the change, re-running everything after every fix, with proof attached", at no token cost. There is also a ceiling: if he discovers requirements on seeing the result, no gate before him can pass his review.

## Alternatives weighed

| Option | Position | Technical reason |
| --- | --- | --- |
| (e) No new engine | First, unanimous | Tests assumption (2) directly, costs no engine code, works with client repos today, and produces artifacts every other option needs (check scripts, boot scripts, smoke suite, evidence format). Against: nothing enforces it, no orchestration of the fix loop, and it needs up-front test work on each weak project |
| (a) fabrikmsta | Second, only if (e) shows a need | Smallest engine change: it already has the commit-bound gate, the round loop and per-round artifacts. It needs a third permission mode, a verify stage in the transition table and the ticket passed through verbatim. Against: no completed job, GitHub Issues only, he maintains it alone, intake and spec stages overlap his planning |
| (c) machinist | Not for this goal now | The decision record says pipelines have no loops; the verify-fix-reverify loop is the core of the concept and would live in one opaque script step, hiding rounds from its web app. Nothing was run, four spikes are open |
| (b) rs-nightshift | Not as the verifier | Per the decision record its models return text only and it never commits. A verifier must execute and drive a browser. Possible use: cheap local triage or second opinion. Not inspected by any reviewer |
| (d) Another existing tool | Use as the building blocks of (e) | Project CI with required checks, a browser test runner with traces and stack security scanners already re-run on every push and post results where client reviewers look. Against (inferred): client repos may not allow new workflows; CI cannot reach local models |
| (f) Mix | Likely end state | Project-owned checks and verify script, CI or a local gate as the re-run mechanism, and a thin runner only for the agent verifier step. Against: easy to grow back into a factory |

## Suggested goals and non-goals

**Goals, in order**
1. A rejection log with cause categories and a baseline, started before anything is built.
2. A ticket contract: every acceptance criterion has an ID, an executable step and an expected result before "ready".
3. Per-project deterministic checks at the Rust project's level, a regression smoke suite and named security tools, run every round at no token cost.
4. A fresh-context verifier that can execute but not edit source, and that turns steps into committed, replayable checks.
5. A per-criterion, per-round evidence table bound to the commit SHA and posted on the PR.
6. A no-progress stop rule and a per-job budget in place of uncapped rounds.
7. Every rejection becomes a new check, criterion or template change.

**Non-goals for now**
- Choosing or building an engine, and any migration to machinist, before the baseline exists.
- A board or web app, intake and spec stages, risk routing, Jira or Linear sources.
- Uncapped rounds and agent re-verification on every round.
- Screenshots as proof of behaviour.
- Cross-model review as a gate (keep it advisory and measure it separately).
- Catching style or taste findings, and proving the absence of security issues.
- Replacing his final gate or the client reviewers; auto-merge.

## First step this week (implementation-readiness)

1. Start the rejection log on the worst project and classify the last 10 to 20 rejected PRs.
2. Bring that project's checks to parity: lint, type check, tests and one browser smoke script over about five critical flows.
3. Change the ticket template so steps to verify are executable.
4. For the next five PRs, a fresh agent session with only the ticket and the PR branch runs the steps and posts the evidence table as a PR comment. Compare with the baseline.

## Limits of this review

- Nothing was run by any reviewer.
- All token estimates beyond the two logged data points are inferred.
- The cause of the good Rails and Rust results, the make-up of his rejections and his real daily workflow are inferred; the rejection log is what tests them.
- Claims that `gh` cannot attach images to PR comments and that fresh worktrees lack `.env` and dependencies are inferred.
