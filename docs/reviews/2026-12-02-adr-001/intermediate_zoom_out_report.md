# Stage 8: Intermediate Zoom Out Review

- **Target:** `docs/decisions.md` (ADR-001, lines 1-127)
- **Date:** 2026-12-02
- **Reviewer:** `egm-zoom-out` (standard: `zoom-out-standard`), fresh context
- **Context given:** `zoom_out_report.md` (Stage 5). No other baseline context.
- **Failed reviewers:** none

## Verdict

No blockers. The direction still holds on a fresh read: adopting an existing
engine is simpler than growing a third one, and the approaches table argues it
fairly. Context sufficiency passes.

All five earlier Major findings still stand, and one of them (Z5) is now
confirmed rather than a question. Two new Major findings and two Nits were
raised that the first pass missed.

The reviewer read the persona, the standard, all 127 lines of the target and
the earlier report. It did not read `comprehension_report.md` or
`critic_report.md`, because they were not supplied as context. It did not open
`docs/plan.md`.

## Totals

| | Blocker | Major | Nit |
| :--- | :--- | :--- | :--- |
| Earlier Majors still standing | 0 | 5 | 0 |
| New findings | 0 | 2 | 2 |

The earlier Nits (Z6 to Z9) were not re-examined in detail; since the text is
unchanged, they also still apply.

## Audit of additions since the first pass

Nothing was added. The reviewer could not diff the file, but every line number
and quoted phrase in the earlier report matches the current text, which is
consistent with no edits. So there is no new complexity or scope growth to
report, and none of the earlier findings has been addressed.

## Checks the reviewer ran in the repository

- **`bin/_skills.py`** (77 lines): it reads `SKILL.md` files and appends their
  text to the role prompt. It works the same for every engine.
- **Skill files:** none live in this repo. `projects/rs-nightshift.json`
  references them by path (the README example is
  `~/.agents/skills/rust-best-practices`).
- **`bin/run-agent` line 106:** passes `--setting-sources` with the comment
  "skip the operator's ~/.claude (CLAUDE.md, hooks, plugins)".
- **`README.md` line 277:** "Claude workers start clean", skipping the personal
  setup, hooks, plugins and MCP servers.
- **`README.md` lines 283-289:** a five-point safety model (label gate,
  prompt-injection barrier, checks run from the hub, one writer for job state,
  isolated worktrees).
- **`revise.sh`, ocr, graphify, codegraph, xerj, Jira:** no matches outside the
  ADR and the review reports. None of the proposed scripts has an existing
  equivalent to reuse.

## Status of the earlier Major findings

### Z1. Accepted on unverified evidence, with no exit criterion: still stands

- **Severity:** Major
- **Affected scope:** Status (line 10), lines 50-51, 68, 96-105, 119-127
- **Simplicity rationale:**
  - Unchanged: the status is Accepted, the coverage table was never run, no
    spike has a failure consequence, and First step 1 still meets the removal
    trigger in Decision 3.
  - New point: the spikes are not equal. Spike 1 carries needs 2 and 5 and is
    the only one that could reverse the decision, but it is run after
    `machinist init` has already restructured the repo on a branch. Run it
    first and state that its failure reopens the ADR.

### Z2. Loops and fan-out inside script steps: still stands

- **Severity:** Major
- **Affected scope:** Gaps item 2 (lines 87-88), Consequences (lines 116-117),
  approaches row 2 (line 64)
- **Simplicity rationale:**
  - Unchanged, and `revise.sh` still does not exist in this repo.
  - New point: the trade is lopsided for need 2. By the document's own
    account, the current spine "already has loops, parallel reviewers and risk
    routing", and the repo has the security, UX, UI and code reviewer prompts
    plus an approver.
  - The coverage table has a single row for need 2, "Second-model review",
    pointing at an example file. Security, design and ticket-check review have
    no row.
  - So the decision gives up the one need that works today, in exchange for
    needs known only from documentation, and never says so.

### Z3. Scope is everything at once: still stands

- **Severity:** Major
- **Affected scope:** Needs (lines 23-33), Gap 1 (line 86), First steps 3-4
  (lines 124-126)
- **Simplicity rationale:**
  - Unchanged: step 3 still designs all three pipelines in one pass, with
    nothing ranked or deferred.
  - Jira still has a bridge but no stated need. "Gemini soon" still has a
    table row.

### Z4. The dependency mitigation is the rejected option: still stands

- **Severity:** Major
- **Affected scope:** Decision 1 (lines 37-44), line 82, Consequences
  (lines 109, 111-113)
- **Simplicity rationale:**
  - Unchanged: no version is pinned, upgrades are in place, and the fallback
    is the fork build that the document rejected.
  - The point about the skills row is now stronger; see N1.

### Z5. Reverses the stated philosophy, and "skills move" is not a move: still stands, now confirmed

- **Severity:** Major
- **Affected scope:** Decision 2 (lines 47-49), Decision 3 (lines 50-51),
  First step 4 (line 125)
- **Simplicity rationale:**
  - The earlier pass left the skills part as a question. It is now a fact:
    "per-role skills already here" is wrong. No skill files are here. What is
    here is a per-role list of paths in the project config, and a small module
    that appends each skill's text to the prompt.
  - That module sits in the spine that Decision 3 deletes. So "port the
    skills" in step 4 has nothing to move. It is a new mechanism, described in
    N1.
  - The README and `docs/plan.md` point is unchanged: the ADR replaces "fixed
    pipeline, no dependencies, all state in this hub" without saying it
    supersedes them.

## New findings

### N1. Skills and EGM loading replaces an explicit, engine-neutral mechanism with an implicit, Claude-only one, and reverses worker isolation

- **Severity:** Major
- **Affected scope:** Skills row (line 82), need 5 (lines 30-31), need 6
  (line 32), inference 1 (lines 98-99)
- **Simplicity rationale:**
  - **It reverses a deliberate design without naming it.** Today the workers
    are started clean on purpose. The ADR's plan depends on the opposite: a
    step loads the whole account's plugins and skills because the harness
    passes "no flag that disables user settings". Hooks, MCP servers and the
    global `CLAUDE.md` come along with them. This is not listed under
    Consequences.
  - **Need 5 says "skills per role", and the plan does not deliver that.**
    Account-level loading makes every installed skill available to every
    Claude step. Which skill applies to which role is left to the model or to
    prompt wording. Today it is one explicit list per role.
  - **It only works on the Claude harness.** Need 6 lists Codex, rapid-mlx,
    Cline through `pi`, and Gemini through `agy`. The current mechanism works
    for all of them because it is plain prompt text. The README example gives
    a skill to a Codex builder, and that case has no path under the ADR's
    plan.
  - **Client code is exposed to the full personal setup.** The same factory
    serves client work, so client repos would be processed by headless agents
    carrying every personal plugin, hook and MCP server.
  - **The simpler route already exists.** Putting skill text into the step's
    prompt is a few lines of shell or the existing 77-line module. It needs no
    upstream behaviour and no spike. That would leave inference 1 covering EGM
    subagents only, a much smaller bet.

### N2. The existing safety model is neither carried over nor listed as lost

- **Severity:** Major
- **Affected scope:** Needs (lines 23-33), coverage table (lines 70-82),
  Consequences (lines 116-117)
- **Simplicity rationale:**
  - "Lost from fabrikmsta's spine" names three things, all review features.
    The spine also provides these, and the ADR mentions none of them:
    - only labeled issues become jobs;
    - issue comments are filtered to the author and the owner, and quoted as
      data;
    - checks run from the hub, so a job branch cannot weaken them;
    - protected paths (`.github/**` by default) fail the gate;
    - read-only roles get a restricted tool list;
    - engine fallback when a model is unavailable;
    - the intake outcomes needs-info and reject.
  - The document does not say whether machinist covers any of these. It may
    cover some; nothing in the ADR lets a reader tell.
  - This matters because of who the factory is for. Client work with a human
    gate needs the prompt-injection and check-integrity properties more than a
    personal project does.
  - The fix is not more scripts. Add one row per property to the coverage
    table (covered, not covered, or dropped on purpose), and make the lost
    list complete. Otherwise these come back later as unplanned scripts, the
    same failure as Z2.

### N3. The ADR bundles five decisions, and two of them are not about where the work happens

- **Severity:** Nit
- **Affected scope:** Decision 4 and 5 (lines 52-57)
- **Simplicity rationale:**
  - Line 57 says the ADR "decides where the work happens". Decision 5 is a
    process choice (use EGM skills to design pipelines), and Decision 4 is a
    freeze on another repo.
  - Bundling them means that reopening the engine choice after a failed spike
    also reopens unrelated decisions. Split them out or mark them as notes.

### N4. No hybrid option in the approaches table

- **Severity:** Nit
- **Affected scope:** Approaches considered (lines 61-66)
- **Simplicity rationale:**
  - The four options are all-or-nothing per project. The cheapest path to
    needs 2 and 5 may be machinist for intake, gates, PR and CI follow-up,
    with the existing review and skills code kept as one step.
  - This need not be chosen, but a reader should see why it was rejected,
    since Decision 3 deletes the code it would reuse.

## Order of fixes suggested by the reviewer

1. Change the status to accepted pending spike 1, and say that its failure
   reopens the ADR (Z1).
2. Correct the skills claim and choose the prompt-text mechanism, or state the
   isolation reversal as a consequence (Z5, N1).
3. Complete the coverage table and the lost list, including the safety
   properties and the rest of need 2 (N2, Z2).
4. Name the one flow that proves the engine, and defer the rest (Z3).
5. Tie removal of the spine to the ported pipeline passing, and pin the engine
   version (Z1, Z4).
