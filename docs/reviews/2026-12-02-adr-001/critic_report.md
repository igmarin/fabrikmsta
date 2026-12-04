# Stage 7: Critic Review (round 1)

- **Target:** `docs/decisions.md` (ADR-001), FeatureRange lines 1-127
- **Date:** 2026-12-02
- **Reviewers:** `egm-design` and `egm-structural` (standard:
  `feature-spec-standard`), `egm-style` (no standard)
- **Baseline context:** none supplied
- **Failed reviewers:** none (all three completed)

## Totals

| Reviewer | 🔴 Blocker | 🟡 Major | 🟢 Nit |
| :--- | :--- | :--- | :--- |
| design | 2 | 7 | 4 |
| structural | 0 | 3 | 7 |
| style | 0 | 9 | 12 |

**Fit caveat (raised by design and structural):** the target is an ADR, and the
standard is for feature specs. Line 57 defers pipeline design to
`docs/designs/`. Both reviewers left out step-level architecture; structural
graded missing sections as Major, not Blocker. Design graded the missing
security analysis and the unproven "Accepted" status as Blockers.

**Not checked:** no reviewer verified claims about machinist, rs-nightshift or
the fabrikmsta code against source.

## Issues raised by more than one reviewer

| Issue | Finding ids |
| :--- | :--- |
| No security or risks section | design-1-1, structural-1-2 |
| "Accepted" while skills, EGM, accounts, rapid-mlx and Cline are unproven; line 82 states as fact what line 98 lists as inferred | design-1-2, style-1-1 |
| Removal trigger (line 50) is met by First step 1 | design-1-3, style-1-7 |
| "Cline is not a gap" against inferred item 4 | design-1-12, structural-1-7, style-1-2 |
| "Steps never pause" against `gate:`; `resolve` undefined | style-1-6 |
| Undefined names: ocr, graphify, codegraph, xerj, ponytail, pi, agy, spine | design-1-11, style-1-9 |
| Coverage table misses Codex, security review, design review, ticket check, personal flow | design-1-9, style-1-4 |
| Gap 3 has no bridge | design-1-5, structural-1-2 |
| No pinned version; fallback is the rejected fork option | design-1-1, design-1-6 |
| Unsupported "months of engine work", "most stable code" | design-1-4, design-1-7, style-1-4 |
| Problem and goals implied, non-goals scattered | design-1-10, structural-1-3, structural-1-4 |

---

## Design critic findings

### design-1-1. 🔴 Blocker: no security analysis, although the factory will handle client work

- **Scope:** lines 20, 37-41, 73, 82, 104-105, 110; no Risks section anywhere.
- **Finding:** the standard requires security implications and their
  mitigations. The document has none, and it introduces these exposures:
  - **Install and update (37-41):** the engine is installed with `curl | sh`
    and upgraded in place with `machinist update`. It comes from a
    single-maintainer, early-access project landing about 8 commits a day. A
    checksum served from the same origin as the script protects against
    corruption, not against a compromised release. No version is pinned.
  - **Credentials (82, 102-105):** the engine runs on the machine that holds
    two Claude accounts, the Codex, Cline and Gemini keys, and client source
    code.
  - **Headless permissions (82):** `login: true` loads the account's whole user
    configuration (plugins, skills, hooks, MCP servers) into unattended runs.
    The permission mode of those runs is not stated, nor what an agent may do
    when processing an untrusted issue or PR body.
  - **Client isolation (110):** "private because the repo is private" is the
    only confidentiality control. One repo holds every client's configuration,
    so an agent on client A's job can read client B's prompts and config.
    Nothing says which model providers client code may be sent to.
  - **Secrets (104-105):** API keys pass through the runner's `env:` list. The
    document does not say whether `runner.yaml` or `config.yaml` are committed
    with secrets or where secrets live.
  - **Gate surface (73):** gates are approved from a web app, API or MCP. Bind
    address and authentication are not stated.
- **Recommendation:** add a Risks and Mitigations section covering a pinned
  engine version and update policy, secret storage, the headless permission
  mode, per-client isolation and allowed providers, and web app and API
  exposure.

### design-1-2. 🔴 Blocker: "Accepted" while the distinguishing requirements rest on unproved inference, with no fallback

- **Scope:** lines 10, 68, 82, 96-105, 119-123.
- **Finding:** line 68 says the capability table comes from reading docs and
  code and that nothing was run. Requirements 5 and 6 (skills, EGM, two Claude
  accounts, rapid-mlx, Cline) depend entirely on the four inferred items.
  - The document does not say what happens if a spike fails: which failures
    reverse the decision, and which have a workaround.
  - Line 82 presents skills and EGM loading as covered, while line 98 lists
    the same thing as unproven.
  - Line 82's mechanism is the absence of a flag. Any `machinist update` could
    add settings isolation and silently break every skill-dependent step.
- **Recommendation:** change the status to "Accepted pending spikes", or state
  a pass/fail criterion and a fallback for each spike. Mark row 82 as
  inferred. Add a smoke check that proves skills load after each engine
  update.

### design-1-3. 🟡 Major: the removal trigger is weaker than the plan around it

- **Scope:** lines 50-51, 116-117, 121-127.
- **Finding:** the spine, board and tests are removed "after the first
  machinist pipeline has passed on a real issue". Step 1 satisfies that
  literally, before the spikes, before the three pipelines exist, and before
  the lost features are rebuilt. "Passed" is not defined, and no rollback is
  described.
- **Recommendation:** tie removal to explicit criteria, for example all four
  spikes passed, the client flow run end to end, and each lost feature either
  rebuilt or explicitly waived. State how to roll back.

### design-1-4. 🟡 Major: the case against "grow fabrikmsta's own spine" is not shown to beat the chosen path's rebuild cost

- **Scope:** lines 64, 81, 84-90, 116-117.
- **Finding:** alternative 2 is rejected for "months of engine work", with no
  estimate. The chosen path then requires: a Jira bridge; loop and fan-out
  logic inside script steps; risk-based reviewer routing; parallel reviewers;
  multi-round builds; scripts for ocr, graphify, codegraph, xerj, docs and
  CHANGELOG; something to answer reviewer comments. That is orchestration
  rebuilt in shell, outside the engine. Loops hidden inside one script step
  are invisible to the gate, step view and spending dashboard, which are the
  reasons machinist was chosen.
- **Recommendation:** compare the two rebuild lists side by side with rough
  effort. State what observability is lost when the looping lives in a script.

### design-1-5. 🟡 Major: Gap 3 has no bridge, and requirement 3 is only partly met

- **Scope:** lines 27, 76, 87-90.
- **Finding:** Gaps 1 and 2 each name a workaround. Gap 3 names none, though
  the client flow ends at a PR that humans review.
  - Review, revise and re-review is a single pass, and PR Steward retries
    twice. The document does not say what state a job ends in when retries run
    out, or who is told.
  - The Jira bridge only describes Jira to run. Writing status or the PR link
    back to Jira is not addressed.
- **Recommendation:** give gap 3 a workaround or declare it a non-goal. Define
  what happens when retries are exhausted. Say whether the Jira bridge is
  one-way or two-way.

### design-1-6. 🟡 Major: the upstream dependency mitigation is thin and partly contradictory

- **Scope:** lines 37-44, 63, 66, 109, 112-113.
- **Finding:** the fallback is "the engine is MIT and the fork is a full
  copy". But line 40 says a fork build needs Go and Node, which are
  deliberately avoided, and the fork has no commits and no stated sync policy.
  - Maintaining 86k lines of Go alone is the cost alternative 4 was rejected
    for.
  - Nothing covers a breaking change to the pipeline YAML schema arriving
    through `machinist update`, at 8 commits a day with no pin.
  - "Stable release" (37) and "early-access project" (63) are in tension.
- **Recommendation:** pin a version and update deliberately. Keep the fork
  synced to the pinned tag. Name the exit path, which is to freeze on a known
  version, not to maintain the fork.

### design-1-7. 🟡 Major: the alternatives table omits viable options

- **Scope:** lines 59-66.
- **Finding:** all four options are combinations of the three existing
  projects. Missing: another off-the-shelf engine (CI-hosted agent workflows
  or another agent job runner); a hybrid that keeps the working fabrikmsta
  spine and calls it as a machinist step; staying as is. "Most stable code"
  and "months of engine work" are assertions without evidence.
- **Recommendation:** add the missing options with specific reasons, or state
  why no outside engine was surveyed.

### design-1-8. 🟡 Major: no cost, quota or capacity analysis

- **Scope:** lines 25-26, 32, 76, 80, 102-103.
- **Finding:** each job may run several review types, a second model family,
  two CI-fix requeues and context steps, across subscription accounts and API
  keys. There is no per-job cost estimate and no concurrency limit. The
  document does not say what happens when an account hits its rate limit
  mid-run.
  - Whether unattended headless use of two subscription accounts, including
    for client work, is allowed by the provider's terms is not addressed.
  - Everything runs on one Mac: a single point of failure, with behaviour on
    sleep or offline not stated.
- **Recommendation:** add a rough budget per flow, the rate-limit behaviour,
  and one line on account-terms compliance.

### design-1-9. 🟡 Major: the coverage table does not map every requirement

- **Scope:** lines 22-33 against 70-82.
- **Finding:** no row and no gap entry for Codex (requirement 6); the security
  review, design review and "check against what the ticket asked"
  (requirement 2); the personal flow (requirement 1). rs-nightshift is kept as
  "a local-model worker a pipeline step can call", but the calling interface
  is undefined, and it overlaps with rapid-mlx as a runner.
- **Recommendation:** give every numbered requirement a row marked covered,
  script, gap or inferred.

### design-1-10. 🟢 Nit: problem statement and goals are implied (lines 12-33)

The context does not say why the split is a problem. The only non-goal is
"not a product to publish". There are no success criteria for the migration.

### design-1-11. 🟢 Nit: undefined terms (lines 25, 28, 30, 79, 92-93, 114)

ocr, graphify, codegraph, xerj, ponytail, agy, pi and `resolve` are never
explained. "ocr" will be read as optical character recognition.

### design-1-12. 🟢 Nit: ambiguous Cline sentence (lines 92-94)

"Uses it as an API key through pi" is unclear. "Not a gap" conflicts with
inferred item 4. It should say "expected not to be a gap".

### design-1-13. 🟢 Nit: unverifiable sizing figures (lines 16-18)

Line and commit counts have no stated method. "8 a day" carries the argument
against alternative 4. Note how it was measured.

---

## Structural findings

**Structure map:** H1 `Decision log`, H2 for the ADR, then eleven bold labels
and no H3s. No heading levels skipped. All three tables are well-formed. The
one hyperlink is well-formed.

| Standard area | Where it is in the target | Result |
| :--- | :--- | :--- |
| Problem Statement | "Context", lines 12-18 | Present but implicit |
| Goals & Non-Goals | Goals at lines 20-33; non-goals scattered | No dedicated section |
| Proposed Architecture | "Decision", lines 35-57 | Present; data flow deferred to the later spec |
| Alternatives Considered | "Approaches considered", lines 59-66 | Present |
| Risks & Mitigations | Scattered over lines 63, 84-90, 96-105, 111-117 | No dedicated section; security absent |

### structural-1-1. 🟡 Major: sections are bold labels, not headings (lines 8-119)

Eleven logical sections, zero H3s, so none has an anchor or shows in an
outline. Line 123 already points at "the four spikes above", and the later
spec will want to cite Gaps or Inferred. When ADR-002 is added, the outline
will show only ADR titles.

### structural-1-2. 🟡 Major: no Risks & Mitigations section (lines 63, 84-90, 96-105, 111-117)

Risks are spread over four places. Mitigations are uneven: Gaps 1 and 2 name
a bridge, Gap 3 has none. Security is not addressed, although the document
has `curl | sh` (38), `login: true` (82), two accounts and API keys through
`env:` (102-105), and client work in the same factory as personal work (20).

### structural-1-3. 🟡 Major: no Goals & Non-Goals section (lines 20-33, 21, 52-57)

Goals sit inside Context. Non-goals are scattered: "not a product to publish"
(21), rs-nightshift's roadmap (53-54), and the main scope limit as the last
sentence of Decision item 5 (56-57).

### structural-1-4. 🟢 Nit: the problem is stated only by implication (lines 12-18)

### structural-1-5. 🟢 Nit: the chosen option sits in the same table as the rejected ones (lines 59-66)

The content meets the Alternatives Rule: each rejection has a concrete
trade-off.

### structural-1-6. 🟢 Nit: orphan paragraph (lines 92-94)

The Cline paragraph belongs to no labelled section, and its action (install
`pi` or set `command:`) is not in First steps.

### structural-1-7. 🟢 Nit: the same item has two statuses (lines 92 and 104-105)

Cline is "not a gap" at 92 and "inferred, to be proved" at 104-105.

### structural-1-8. 🟢 Nit: labels carry body text (lines 68 and 96)

The caveats "nothing was run" and "to be proved" would be easier to find as
the first line under a short title.

### structural-1-9. 🟢 Nit: cross-references are not links or are ambiguous (lines 53, 73-75, 122)

Bare `#17` resolves to fabrikmsta's issue 17 in this repo's Markdown, while
the context implies rs-nightshift's. `examples/pipelines/...` paths do not say
they are in the machinist repo, and machinist upstream is never linked.

### structural-1-10. 🟢 Nit: date is duplicated (lines 8-10)

---

## Style findings

The document is mostly dry and dated. The main weakness is calibration:
several statements are written as fact in one place and listed as unproven in
another.

### style-1-1. 🟡 Major: lines 82 vs 98-99, same behaviour stated as covered and as unproven

Reword line 82 as expected behaviour and point to spike 1, or move the row to
the Inferred list.

### style-1-2. 🟡 Major: lines 92-94 vs 104-105, "Cline is not a gap" outruns its evidence

Suggested: "Cline is expected to work through the `pi` harness (spike 4)".
"Uses it as an API key" is imprecise: state what is used, such as Cline's
models called with a Cline API key through pi.

### style-1-3. 🟡 Major: lines 37-41, installer and update behaviour stated as fact outside the "nothing was run" scope

"The script checks the release checksum", "`machinist update` upgrades in
place" and "would be replaced by upstream on the first update" justify the
central decision and carry no evidence marker. Say they were read from the
install script and docs on 2026-12-02, or extend the line 68 scope statement.

### style-1-4. 🟡 Major: lines 63-66, unquantified or subjective trade-off claims

- Line 63, "Most of the list exists today": uncounted, and rests on reading.
  Give a count and say "per docs and code".
- Line 64, "months of engine work": an estimate with no basis shown.
- Line 65, "Most stable code": no metric.
- Line 66, "Any feature is possible": hyperbole.

### style-1-5. 🟡 Major: line 110, "Client configuration stays private, because this repo is private"

The claim is wider than its reason. Repo visibility covers only stored files,
not what steps send to model providers, the web app, job logs or runners.
Suggested: "Client configuration is stored only in this private repo".

### style-1-6. 🟡 Major: lines 114-115, absolute claim that contradicts line 73, plus inconsistent skill names

"machinist steps never do [pause]" conflicts with the `gate:` step. Narrow it
to "agent steps cannot ask questions mid-run", or whatever is meant. Skills
are `egm-brainstorm`, `egm-draft`, `egm-review` on lines 55-56 and
`brainstorm`, `draft`, `resolve` here. Use one naming and say which skills
are interactive.

### style-1-7. 🟡 Major: lines 50-51 vs 121-127, the trigger for deleting the Python spine is ambiguous

"Passed" is undefined: merged PR, green run or opened PR. This governs an
irreversible deletion, so state one condition, such as "after step 4, once a
ported pipeline has produced a merged PR".

### style-1-8. 🟡 Major: "board" names three different things

Lines 17 and 50: fabrikmsta's dashboard. Lines 24 and 78: an issue tracker.
Lines 33 and 80: the visual job board in the web app. Use "issue tracker" for
the source and "board" for the UI, and name Jira in requirement 1 if client
work needs it.

### style-1-9. 🟡 Major: core terms and tool names are never defined

"Factory", "engine" and "spine" carry the decision as metaphors. Tool names
with no gloss: ocr, graphify, codegraph, xerj, ponytail, rapid-mlx, pi, agy,
PR Steward. Line 3 names future agents as the audience. Add a one-line
definition at first use or a short glossary.

### Style nits (🟢)

- **style-1-10, lines 3-4.** "future-you ... why things are the way they are"
  is informal. Suggested: "Records architecture and product decisions and
  their reasons."
- **style-1-11, line 23.** "easy to define" is unmeasurable. State the
  mechanism, such as "defined in a config file, without code changes".
- **style-1-12, line 25.** "Review as more than a code review" is vague; lead
  with the list.
- **style-1-13, line 27.** "CI that gets fixed when it fails" has no actor.
- **style-1-14, lines 30-31.** "wherever it fits" has no criterion. "best
  practices" needs code formatting if it is a skill name.
- **style-1-15, line 32.** "Gemini soon" has no date or condition.
- **style-1-16, lines 41, 51.** "anyway" is filler; "not before" repeats
  "after".
- **style-1-17, lines 64-65.** "a factory that is only for use" is unclear;
  reuse "not a product to publish". "Rejected: a different product" does not
  give the reason already in the row.
- **style-1-18, lines 87-88.** `revise.sh` is cited without saying where it
  lives. "is one pass" does not say whose behaviour it describes.
- **style-1-19, lines 93-94.** The install instruction sits in an analysis
  paragraph. Move it to First steps, beside spike 4.
- **style-1-20, lines 79, 101, 122.** "this Mac" is undefined for other
  readers. "the same trick" is informal. "already labeled" does not say which
  label.
- **style-1-21, lines 109, 112-113.** "One place to work: this repo"
  overstates, because the fork and rs-nightshift remain. The upstream-stall
  caveat names no operator action; add "build from the fork, which needs Go
  and Node".

### Checked and kept by the style reviewer (not findings)

- Line 68: a scoped, dated evidence statement.
- Lines 89-90: scoped to the search performed.
- Lines 96-105: the Inferred list tied to a spike before any dependency.
- Line 18, "about 8 a day": consistent with 1,112 commits over about 137 days.
