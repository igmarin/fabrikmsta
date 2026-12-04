# Stage 5: Initial Zoom Out Review

- **Target:** `docs/decisions.md` (ADR-001, lines 1-127)
- **Date:** 2026-12-02
- **Reviewers:** `egm-zoom-out` (standard: `zoom-out-standard`), `egm-inventive-catalyst` (Mode: REVIEW)
- **Baseline context:** none supplied. The EGM GitHub URL in the document was left out.
- **Failed reviewers:** none

## Totals

| Reviewer | Blocker | Major | Nit |
| :--- | :--- | :--- | :--- |
| Zoom out | 0 | 5 | 4 |
| Inventive catalyst | 0 | 2 | 2 |

Three themes were raised by both reviewers:

1. The removal trigger in Decision 3 is met by First step 1, before any spike
   or port (Z1, C1).
2. Loops, parallel reviewers and risk routing are "lost until rebuilt as
   scripts" with no decision on whether they are needed (Z2, C1).
3. No pinned version, and the fallback is the fork option the document
   rejected (Z4, C4).

---

## Part A: Zoom out review

### Verdict

No blockers; five Major findings and four Nits.

- **Direction:** adopting an existing engine instead of growing a third one is
  the simplest of the four options considered, and the approaches table argues
  it honestly.
- **Context sufficiency (prerequisite):** passes. The goal, the seven needs and
  the "not a product" constraint are stated.
- **Main weakness:** the decision is marked Accepted on evidence the document
  itself says was never run, and it leaves three places where the rejected
  "build our own engine" work can come back as shell scripts.

### Checks the reviewer ran in the repository

- `bin/run-agent` does set `ANTHROPIC_BASE_URL` (line 97) and deliberately
  keeps `CLAUDE_CONFIG_DIR` (line 27). The "same trick" claim on line 101 of
  the ADR is accurate.
- `prompts/` (9 role prompts) and `projects/*.checks.sh` exist as plain files,
  so "move into that layout" (lines 47-49) is true for prompts and check
  scripts.
- There is no skills directory. Skills appear to be handled by
  `bin/_skills.py`, which the reviewer did not open; see finding Z5.
- `revise.sh` (line 88) does not exist in this repo; the only match is the ADR
  itself.
- `README.md` and `docs/plan.md` contain no mention of machinist.

### Z1. Accepted on unverified evidence, with no exit criterion

- **Severity:** Major
- **Affected scope:** Status (line 10), "What machinist covers" (line 68),
  "Inferred" (lines 96-105), Decision 3 (lines 50-51), First steps
  (lines 119-127)
- **Simplicity rationale:**
  - The coverage table was "read from its docs and code (nothing was run)".
    Needs 5 and 6 (skills/EGM, two Claude accounts, rapid-mlx, Cline) rest
    entirely on four inferences.
  - The document does not say what happens if a spike fails. If EGM subagents
    cannot start inside `claude --print`, is the decision reversed, or does a
    workaround script get written? Without that, a failed spike leads to
    workarounds by default.
  - The removal trigger contradicts the step order. Decision 3 allows removing
    the Python spine once "the first machinist pipeline has passed on a real
    issue". Step 1 (default pipeline on rs-nightshift #161) satisfies that
    literally, before any spike or port. First steps puts removal last.
  - Suggested fix: mark the status as accepted pending spikes, give each spike
    a pass/fail consequence, and tie removal to the ported pipeline passing.

### Z2. Loops and fan-out hidden inside script steps rebuild the engine in shell

- **Severity:** Major
- **Affected scope:** Gaps item 2 (lines 87-88), Consequences (lines 116-117)
- **Simplicity rationale:**
  - "A script step can loop or fan out inside itself" is a local workaround,
    not a structural fix (standard section 3). The engine's board, cost view
    and gates would see one opaque step.
  - Risk routing, parallel reviewers and up to 3 build rounds are the core of
    the current spine. "Lost until rebuilt as scripts" leaves it undecided
    whether they are needed.
  - If they are needed, this is the largest gap and belongs upstream as an
    issue or PR, which Decision 1 already allows. If they are not, say they
    are dropped. The current wording allows the rejected option 2 ("months of
    engine work") to return as untested bash.
  - `revise.sh` is cited as if known, but is not in this repo. A fresh reader
    cannot tell whether it is a machinist example or something to be written.

### Z3. Scope is everything at once

- **Severity:** Major
- **Affected scope:** Needs list (lines 23-33), Gaps item 1 (line 86), First
  steps 3-4 (lines 124-126)
- **Simplicity rationale:**
  - Three flows, six engines, three context tools, ocr, docs and CHANGELOG
    steps are all planned for the first design pass. Nothing is ranked or
    deferred.
  - "Gemini soon" and the deploy stage are speculative by the document's own
    wording.
  - Jira appears only as a gap with a bridge script. It is not in the needs
    list, so the bridge has no stated requirement behind it.
  - Suggested fix: name the one flow that proves the engine choice, and list
    the rest as deferred.

### Z4. The dependency mitigation is the option the document rejected

- **Severity:** Major
- **Affected scope:** Decision 1 (lines 37-44), Skills row (line 82),
  Consequences (lines 109, 111-113)
- **Simplicity rationale:**
  - Upstream is one maintainer, early access, about 8 commits a day, and the
    plan upgrades in place with `machinist update`. No version is pinned, so a
    pipeline format change can break the factory on any update.
  - The stated fallback ("the engine is MIT and the fork is a full copy") is
    option 4, rejected for "permanent merge cost". The fallback needs to be
    named as a cost, not a comfort.
  - Skills and EGM loading depends on the absence of a flag in how the harness
    calls `claude --print`. That is incidental upstream behaviour carrying a
    core need, and upstream could change it in one commit.

### Z5. The ADR reverses the project's stated philosophy without saying so, and "skills move" may not be a move

- **Severity:** Major
- **Affected scope:** Decision 2 and 3 (lines 45-51)
- **Simplicity rationale:**
  - The README defines the project as a fixed pipeline, "No dependencies:
    Python 3.10+ standard library only", with all state in this hub. The ADR
    replaces all three. Standard section 1 requires alignment with root
    documentation, so the ADR should state that it supersedes `docs/plan.md`
    and that the README is rewritten as part of the work. Neither appears in
    First steps.
  - Prompts and check scripts are files and can move. Skills seem to be
    implemented in `bin/_skills.py`, part of the spine being deleted. If so,
    "per-role skills already here move into that layout" is a rewrite onto
    machinist's plugin loading, which is inference 1. The reviewer did not
    read that file, so treat this as a question to confirm.

### Z6. Operational detail in a decision record

- **Severity:** Nit
- **Affected scope:** Lines 38-41, 79, 92-94, 100-105
- **Simplicity rationale:** the install command, `pi` not being on `PATH`,
  `agy` being installed on this Mac, and environment variable names are setup
  notes that will go stale. They belong in a spike note or README.

### Z7. rs-nightshift's remaining role is speculative

- **Severity:** Nit
- **Affected scope:** Decision 4 (lines 52-54), approaches row 3 (line 65),
  inference 2 (lines 100-101)
- **Simplicity rationale:** it "stays a local-model worker that a pipeline
  step can call", but local models are already reached through rapid-mlx as a
  runner, and the document says nightshift's models return text only. No step
  is named that needs it. Say "no role in the factory until a step needs it".

### Z8. "Checks the release checksum" overstates the install safety

- **Severity:** Nit
- **Affected scope:** Lines 38-39
- **Simplicity rationale:** a checksum served by the same origin as the script
  protects against corruption, not a compromised source. It matters slightly
  more because client work will run through this binary.

### Z9. The root problem is implied, not stated

- **Severity:** Nit
- **Affected scope:** Context (lines 12-20)
- **Simplicity rationale:** the context says work "was split across three
  projects" but not what that costs. fabrikmsta's 16 commits are all dated the
  same day as this ADR, so a reader will ask why it was built and replaced on
  one day. One sentence on what was learned would close that.

---

## Part B: Inventive catalyst review

The core decision is balanced: the four approaches are compared honestly, and
the rejection of fork development is argued. The false compromises are in the
Gaps and Consequences sections, where four limits are accepted as settled.

Everything said about machinist comes from the document's own coverage table
(lines 68-82), which the document says was read and not run. The reviewer did
not inspect machinist, so every resolution below needs a spike.

### C1. "Unmodified engine" treated as forcing the loss of review features

1. **Severity:** Major
2. **Affected scope:** Gaps item 2 (lines 87-88), Consequences last bullet
   (lines 116-117), Decision item 3 (lines 50-51).
3. **False compromise:**
   - Review becomes "one pass", and loops, parallel reviewers and risk routing
     are "lost until rebuilt as scripts".
   - The working Python that does all three is deleted, then rewritten in
     shell.
   - This weakens requirement 2 (review as more than a code review) without
     saying so.
   - The removal trigger in Decision item 3 is met by First step 1, before any
     of the lost features exist again.
4. **Proposed resolution** (two options, not exclusive):
   - **Extraction:** keep the review loop, fan-out and risk routing from the
     existing spine as one command that a machinist step calls. Delete only
     the parts machinist replaces (issue intake, PR handling, board). Change
     the removal trigger to "after the review features run under machinist".
   - **Segmentation:** fan out as machinist child jobs. The document already
     plans a script that calls the run API (Gap 1), and the table lists
     `on_merge` child jobs. A step that enqueues one job per reviewer would
     keep each reviewer visible on the job board and spending dashboard.
5. **Secondary liabilities:**
   - Extraction keeps Python and its tests alive, so "plain Markdown, YAML and
     shell" is no longer true.
   - Work inside a single step is hidden from machinist: no per-reviewer step
     view, cost or retry.
   - The spine's own state files would live beside machinist's state.
   - Child jobs add coordination: a step must wait for and collect results,
     and partial failure needs a rule.
   - Whether the run API can be called from inside a step is unverified.

### C2. Nothing answers a human reviewer's comments, and no bridge is proposed

1. **Severity:** Major
2. **Affected scope:** Gaps item 3 (lines 89-90).
3. **False compromise:**
   - Gap 1 (Jira) gets a bridge; this gap gets none.
   - The client flow is "board to PR, then stop", so reviewer comments are its
     main feedback. The gap falls on the flow that earns money.
4. **Proposed resolution** (two options):
   - **Blessing in disguise:** turn "changes requested" into a signal the
     engine already handles. A small check that fails while a review requests
     changes would make PR Steward requeue a fix run, with the comments as
     input.
   - **Intermediary:** a script that polls or receives review events and calls
     the run API, the same shape as the Jira bridge.
5. **Secondary liabilities:**
   - A status check needs write permission on client repos, which a client
     may not grant.
   - PR Steward's default of 2 requeues would be shared between CI failures
     and review rounds.
   - A poller is one more process to keep alive, and a webhook needs a
     reachable endpoint.
   - Review comments are often questions or discussion; an agent acting on
     every one will make unwanted changes. It needs a filter or an explicit
     trigger phrase.

### C3. "Machinist steps never pause", so planning leaves the pipeline

1. **Severity:** Nit
2. **Affected scope:** Consequences fourth bullet (lines 114-115), against
   requirement 1 (lines 23-24) and the Human gate row (line 73).
3. **False compromise:**
   - Requirement 1 asks for the open source flow to run "ideation to merge and
     deploy" as stages.
   - The same document says a `gate:` step pauses for a human through the web
     app, API or MCP.
   - The consequence drops ideation from the board without noting that it
     narrows requirement 1.
4. **Proposed resolution:** **Segmentation.** Split an interactive skill into
   a step that writes its questions to a file, a gate where the human answers,
   and a step that continues from the answers.
5. **Secondary liabilities:**
   - It only works if a gate can carry text or if answers can be committed to
     a file before approval; this is unverified.
   - Multi-round question and answer becomes several gates, slower than a live
     session.
   - The EGM skills would need a non-interactive mode, which is work outside
     this repo.
   - A live session may simply be the better tool here; if so, say that
     requirement 1 starts at the approved spec.

### C4. Fast-moving upstream accepted with only a passive fallback

1. **Severity:** Nit
2. **Affected scope:** Decision item 1 (lines 37-44), the "Inferred" list
   (lines 96-105), Consequences third bullet (lines 111-113).
3. **False compromise:**
   - `machinist update` upgrades in place on a project with about 8 commits a
     day, and no version is pinned.
   - The stated fallback is "the fork is a full copy", but the document also
     says a fork build needs Go and Node and has never been built.
   - The ADR is Accepted while four load-bearing assumptions are unproven. No
     spike has a stated fallback, and none is named as one that would reverse
     the decision. Spike 1 (EGM subagents in a headless step) carries
     requirements 2 and 5.
4. **Proposed resolution:** **Beforehand cushioning.**
   - Record the installed version in this repo and upgrade on purpose, not by
     habit.
   - Reuse the small-issue run from First step 1 as a smoke test after each
     upgrade.
   - Build the fork once to prove the fallback works.
   - Add one line per spike: what happens if it fails, and whether that
     reopens the ADR.
5. **Secondary liabilities:**
   - A pinned version lags upstream fixes, and upgrades become a chore.
   - Whether the install script accepts a version is unverified.
   - A smoke test costs model spend on every upgrade.
   - Proving the fork build means installing Go and Node, which the decision
     wanted to avoid.

### Scope note from the reviewer

Line 57 says this ADR decides where the work happens, not the pipeline steps.
Findings C1 to C3 could be settled in the pipeline spec under `docs/designs/`
instead. They are raised here because the ADR states them as consequences of
the decision, and C1 affects the removal order this ADR sets.
