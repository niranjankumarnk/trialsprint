# TrialSprint build log

What was built, what was measured, and what was decided, in order. Numbers are
from real runs against Fireworks (`model: "auto"`) and ClinicalTrials.gov.
Patient data is invented.

## 2026-12-15: first version (`a8780a7`)

- FastAPI backend, one-page UI, SSE streaming, registry cache.
- 25 trials: ~30 s, ~460 calls, almost all served by
  `deepseek-v4p1-flash-1214-ultrafast`.
- Fixed during build: long protocols spent the whole token budget on hidden
  reasoning while splitting criteria (now `reasoning_effort="none"`);
  multi-cohort trials gave false fails (cohort labels + "not applicable").

## 2026-12-15: second round

- **Scale rule** (`662b822`): different scale or unit than the summary
  (Karnofsky vs ECOG, x ULN without ULN) is unknown with a question; never
  converted. Enforced in code before any model call.
- **Top questions** (`394de0c`): merged unknown questions, answer in the page,
  re-check only the affected criteria.
- **Second pass** (`a95e754`): low-confidence answers re-checked with
  `reasoning_effort="high"`. It changed 22-38% of the verdicts it re-checked,
  and in 97-99% of cases `auto` sent it to the same model as the first pass.
- **Scale to 300** (`ecbbdc1`): age/sex pre-filter from registry fields (6 of
  300 dropped), exclusions first (~900 inclusion checks skipped per run).
  Single-call, 294 trials:

  | Concurrency | Time | 429s (retried) | Errors | Cost |
  |---|---|---|---|---|
  | 20 | 776 s | 0 | 0 | $3.35 |
  | **40 (kept)** | **360 s** | 1,246 | 0 | $3.44 |
  | 80 | 384 s | 143 | 0 | $3.23 |

- **Eval set** (`2b87f02`): 40 criteria from 40 trials, blank labels.

## Decision: when the two passes disagree, the verdict is unknown (`7af364e`)

The high-effort pass alone was more willing to read "not mentioned" as "not
present". Now both passes must agree; otherwise unknown with a question. The
detail view shows "passes agreed" / "passes disagreed".

## 2026-12-15: batching (`8fcfb33`)

- Up to 10 criteria of one trial per call; single-call fallback for missing or
  malformed items. Default run raised to 50 trials. Live counter added.
- Found and fixed: reasoning tokens cut off ~4% of single replies (limit 1500)
  and ~6% of batches. Earlier numbers, including the concurrency table above,
  were affected.
- Same 25 cached trials, concurrency 40, after the fix:

  | | Time | Requests | 429s | Cost | Fails |
  |---|---|---|---|---|---|
  | Single | 27.2 s | 420 | 0 | $0.203 | 30 |
  | Batched | 30.4 s | 83 | 0 | $0.228 | 20 |

  6-8% of verdicts differ between modes vs ~3% between two single runs.

## 2026-12-16: labelled eval (`559a94e`)

50 rows labelled from `eval/patient.txt` only: the 40 sampled rows plus 10
rows the patient text clearly fails. Labels: 23 unknown, 16 pass, 11 fail. A
cohort criterion the patient is clearly outside is labelled `pass` (the app
reports "not applicable" as pass). Row 30 changed to unknown (solid component
not stated) and row 32 to pass (postmenopausal) after review.

First run (`scripts/eval.py --mode both`):

| | Overall | pass | fail | unknown |
|---|---|---|---|---|
| Single | 47/50 (94%) | 15/16 | 11/11 | 21/23 |
| Batched | 46/50 (92%) | 15/16 | 11/11 | 20/23 |

Disagreements: rows 3 and 27 (both modes: app settled LMD / carcinomatous
meningitis from "no brain metastases"), row 5 (single: fail on a cohort
criterion), row 30 (batched: pass), row 32 (batched: unknown).

## Decisions 2026-12-16 (`9a17c62`)

1. **CNS rule.** "No brain metastases" settles criteria about brain,
   intracranial or CNS metastases in general. Criteria naming leptomeningeal
   disease, carcinomatous meningitis, spinal cord involvement or seizures stay
   unknown with a question unless the summary mentions that item. Enforced in
   code before any model call; tests use eval rows 3 and 27.
2. **Batched stays the default.** Single-call is kept as an option (page mode
   box, `"mode": "single"` in the API, or `TRIALSPRINT_BATCH=1`).

Also added: every run is saved to `runs/` with event timing; the page can
replay a saved run with no model calls.

### Eval after the CNS rule (batched)

| | Overall | pass | fail | unknown |
|---|---|---|---|---|
| Batched | **48/50 (96%)** | 15/16 | 11/11 | 22/23 |

Rows 3 and 27 now agree. Remaining disagreements:

- Row 30 (tumour >= 1 cm with a solid component): label unknown, app pass
  ("3.1 cm mass" read as solid).
- Row 32 (pregnant or breastfeeding): label pass, app unknown (breastfeeding
  not stated).

Caveat: 50 rows, one run. About 3% of verdicts change between identical runs,
so a 1-2 row difference is within noise.

## 2026-12-16: 300-trial batched run (approved, est. $2.70)

Through `POST /run`, batched, concurrency 40, default patient, cached trials
and criteria splits.

| Metric | Result |
|---|---|
| Trials | 300 fetched, 6 dropped by age/sex, 294 screened |
| Criteria | 5,775: 4,991 checked, 784 inclusions skipped after a failed exclusion |
| Total time | 139.9 s |
| Time to first result | 2.4 s |
| Requests | 960 (all succeeded) |
| Rate-limit retries | 0 |
| Timeouts / errors / cut-off replies | 0 / 0 / 1 |
| Cost | $2.23 |
| Possibly eligible | 111 of 294 |
| Second pass | 273 re-checked: 216 agreed, 57 disagreed (set to unknown) |
| Models (`auto`) | deepseek-v4p1-flash-1214-ultrafast 632, deepseek-v4p1-flash-1214 271, glm-5p3 37, glm-5p3-flash 20 |

Compared with the single-call 300-trial run at concurrency 40 (360 s, 5,164
calls, 1,246 rate-limit retries, $3.44): about 2.6x faster with about 80%
fewer requests and no rate limiting. That run predates the token-limit fix,
the disagreement rule and the CNS rule, so its cost and its 95 "possibly
eligible" are not a like-for-like comparison.

Saved as `runs/20261216-115057_294trials_batch_566150b4071e.json` (6.4 MB,
6,367 events; `runs/` is not in git). Replayed in the page at 50x: all 294
trials and the ranking, 0 model calls.

## 2026-12-16: next round

### 1. CNS rule: a clear fail wins (`2e1cc11`)

The earlier rule returned unknown before any model call, so "stage III
without LMD" came out unknown for a stage IV patient instead of fail. Now
criteria naming leptomeningeal disease, meningitis, spinal cord involvement or
seizures go to the model; afterwards the result is kept if it is fail and
otherwise becomes unknown with a question (never pass). Test: "stage III
without LMD" fails (fake model and live model).

Eval after the change (batched): **49/50 (98%)**; pass 15/16, fail 11/11,
unknown 23/23. Only row 32 (breastfeeding) disagrees. Row 30 agreed this time
but has no CNS item, so that is run-to-run variation, not this change.

### 2. Result tiers (`3baa44c`)

Proposed and implemented with configurable thresholds: **Closest matches**
(first called "strong match"; renamed 2026-12-16) = no
fails, at most 4 unknowns, at least 40% passes; **needs more information** =
no fails otherwise; **not eligible** = any fail. The never-guess rule leaves
many unknowns (median possibly-eligible trial: 10 unknowns, about 75% of its
criteria), so the limit is an absolute count, with a pass-share floor.

Counts on the saved 294-trial run:

| Closest match if no fails and | Closest | Needs more info | Not eligible |
|---|---|---|---|
| <=3 unknowns, >=50% pass | 5 | 106 | 183 |
| **<=4 unknowns, >=40% pass (in use)** | **11** | **100** | 183 |
| <=5 unknowns, >=40% pass | 13 | 98 | 183 |

Thresholds confirmed on 2026-12-16 (see below).

### 3. Replay honesty (`420dd65`)

Replays show a "Replay of a saved run" banner and the original run's total
time, time to first result and checks per second, not live counters. Pages
are now served with `Cache-Control: no-cache` (a cached old page hid the new
UI during testing; copies cached before this change need one hard refresh).

### 4. First screen (`8043c21`)

One-line explanation, three invented example patients, a "Run screening"
button, and plain-language errors. Tested: summary too short; rejected API key
(run stops after 1.7 s instead of finishing with every criterion "model
error"); server unreachable.

### 5. Public demo

Plan proposed (replay by default, passcode for live runs, spend cap); not
deployed, awaiting approval.

### 6. GitHub

Pushed to a **private** repository: https://github.com/niranjankumarnk/trialsprint.
History checked for secrets first: `.env`, `cache/` and `runs/` were never
tracked.

## 2026-12-16: decisions and public demo

Decisions:

1. **Tiers confirmed**: no fails, at most 4 unknowns, at least 40% passes.
   Renamed "strong match" to **Closest matches** everywhere (`64ec39b`).
2. **Public demo approved**: Render, replay for visitors, passcode for live
   runs, live runs capped at 50 trials, one live run at a time, $5 daily cap.
3. **No further tuning on eval rows.** Row 32 (breastfeeding) stays a
   disagreement; matcher behaviour is not changed to fit eval rows.

### Demo mode (`f93e380`)

`PUBLIC_DEMO=1` turns it on (off by default, so local use is unchanged).
`/run`, `/questions` and `/answer` (the endpoints that call the model) need
`DEMO_PASSCODE` in a request header. Other protections:
- 10 wrong tries per hour per IP,
- one live run at a time,
- at most 50 trials per live run,
- $5 per UTC day, checked before and during runs.

Visitors see only the committed demo runs. Runs recorded on the server, which
contain the text passcode holders typed, are not listed. The page opens on
"Watch saved run" and shows a notice when the server is slow to answer
(free-tier wake-up). Tested locally in demo mode:
- watching a saved run without a passcode,
- refusal without the passcode,
- the wake notice, with requests delayed artificially,
- a 2-trial live run with a local test passcode; the run slot was taken
  during the run and freed afterwards.

Limitation: the daily spend counter lives in memory and resets when the
server restarts, which happens when a free instance spins down. Keep a
spending limit on the Fireworks account as a backstop.

### Demo runs (`2244ee3`)

Recorded through `POST /run`, batched, 50 trials each, $1.47 in total:

| Example | Time | Requests | Cost | Closest / needs info / not eligible |
|---|---|---|---|---|
| 1: stage IV, after treatment | 24.4 s | 163 | $0.52 | 1 / 13 / 36 |
| 2: stage III, EGFR, untreated | 22.8 s | 157 | $0.54 | 2 / 5 / 43 |
| 3: stage IV squamous, 2 prior lines | 62.0 s | 165 | $0.41 | 1 / 9 / 40 |

The 294-trial run (11 / 100 / 183) is included too. All four are gzipped in
`demo_runs/` (1.4 MB) and committed. Not deployed yet: the Render service is
to be created by the owner.

## Fewest questions to ask, autopilot interview and agent trace (2026-12-16)

**Fewest questions to ask** (`6ad79f1`). Merged questions are ranked by how
many trials they could turn into closest matches if answered favourably
(`impact.py`, no model calls), with a greedy plan of up to 3 questions shown
as a headline, "Ask next" on the best one, and a log of what each answer
actually changed.

**Autopilot interview.** Questioner (rule-based) → chart agent (model, answers
only from an invented fuller chart for each example patient and must quote
it) → grounding check (code: quote must be in the chart) → screener re-checks
only the touched criteria. Stops when nothing more can be unlocked.

First live test on Example 1 (replay + live autopilot) found the chart agent
too loose: it answered "no condition documented" by absence, which is
inference. Prompt tightened: a "no" only when the chart says so explicitly;
partial answers allowed and labelled. Second test: 4 questions, closest
matches 1 → 2, $0.03; consent stayed unknown because the chart says she is
*willing* to consent, not that she has consented.

Seen during testing, not changed: NCT07619339 lists "Not Pregnant and Not
Nursing" under exclusions. The screener says "met", which maps to fail for
an exclusion, so the trial is ruled out after the breastfeeding answer. The
registry text files a requirement as an exclusion; the matcher follows the
section it is in.

**Agent trace.** Every model call carries an agent label (contextvar in
`llm.py`); each run streams one `agent` event per step, saved with the run.
Checked: trace costs sum exactly to the run cost (3-trial run, $0.0177).

Tests: 64 (impact, plan, grounding, chart agent, full autopilot loop with fake
models, labels).

## Nexus panel (2026-12-16)

Savings: the Fireworks Usage Savings API (`POST /v1/accounts/{id}/usageSavings:query`)
works with the project key (account found via `GET /v1/accounts`), baseline
Claude Opus 5.5 at public list prices. It reports per day and model, not per
run, so the baseline per-token prices are recovered from its rows: 9 daily rows
fit $4.00 input / $0.20 cache read / $20.00 output per million tokens with zero
error (price version global-public-list-20261208T180000Z-r44). Cache-write
tokens never appeared, so they have no rate and would be reported as unpriced.

Check on a 5-trial live run: $0.039 actual vs ~$0.477 estimated on Opus
(6.3k input, 8.7k cached, 22.5k output tokens); first pass 4.6 s avg, 417
output tok/s, 9 calls; second pass 2.1 s, 495 tok/s, 3 calls; 2 splitter
calls, 3 criteria cache hits, 58% of input tokens from the prompt cache. The
replay of that run showed identical figures, labelled "original run".

No changes to the matcher or scoring. Trace records now carry prompt,
completion, cached and cache-write tokens. 69 tests.

## UI/UX redesign (2026-12-16)

Same single HTML page, same element IDs and request flow; layout, styles and
navigation rebuilt:

- Left: numbered steps. Example patients as cards, the summary collapsed to a
  one-line preview ("Edit" opens it), a Watch saved run / Run live switch with
  one primary button each; condition, trial count and mode under Settings.
- Results: three tier cards (live counts, click to filter), a progress bar and
  one highlight line (trials, time, criteria, cost, Opus estimate); detailed
  stats folded under "Run details".
- Tabs: Trials (filter chips, NCT/title search, ✓ ✕ ? inside the squares so
  verdicts do not rely on colour), Questions & autopilot (plan and questions
  beside the agent conversation), Agents & Nexus (panel and trace).
- Trial detail opens in a side drawer (Esc closes, focus returns to the row);
  on phones each criterion is a stacked card.
- Header pill shows Ready / Live / Replay / Autopilot. "unknown" is shown as
  "missing" everywhere on the page (data unchanged).
- Honesty fix found while testing: after a replay, live follow-up calls
  (answers, autopilot) were summed into the headline as if they were the
  run's figures. The highlight now shows the original run's time and cost
  plus "+ $X live follow-up", and the Nexus panel says when it covers only
  the live calls (recordings without a per-call trace).

Checked in Chrome: replay, filters, search, drawer (mouse and keyboard),
questions + live autopilot, wrong-passcode error, demo and non-demo modes, and
a 390 px phone layout (no sideways overflow). No console errors. 69 tests.

## Demo runs re-recorded with the agent trace (2026-12-16)

Same three example patients, 50 trials, batched, $1.48 in total. Each file now
carries the per-call trace (about 200 agent steps with tokens), so public
replays show the Nexus panel and agent trace as "original run". Trace costs
equal each run's cost exactly. The 294-trial run is unchanged (no trace).

| Example | Time | Requests | Cost | Closest / needs info / not eligible | Opus estimate |
|---|---|---|---|---|---|
| 1: stage IV, after treatment | 32.0 s | 154 | $0.453 | 1 / 11 / 38 | ~$5.45 (12x) |
| 2: stage III, EGFR, untreated | 26.8 s | 168 | $0.600 | 2 / 5 / 43 | |
| 3: stage IV squamous, 2 prior lines | 54.1 s | 163 | $0.428 | 1 / 7 / 42 | |

Tier counts moved slightly from the first recording (1/13/36, 2/5/43,
1/9/40): model routing and the second pass vary run to run.

## Wording-conflict rule (2026-12-17)

Found with the autopilot: NCT07619339 lists "Not Pregnant and Not Nursing"
under exclusions, so "met" ruled the patient out for meeting a requirement.
A scan of all 3,120 cached exclusions found 6 written as positive requirements
("Must be > 28 days beyond major surgery", "Adequate washout...", "Patients
must have recovered...", "Subjects should have an INR...", "Must have not had
prior systemic therapy within 21 days", "Not Pregnant and Not Nursing").
"Must not have X" exclusions (17 more) are normal and not matched.

Rule (code, before any model call, like the scale and ULN guards): such a
criterion is "unknown" with a protocol-check note, never pass or fail, and it
is kept out of the patient questions and the autopilot. No eval row matches the
rule. Batched eval after the change: 49/50, same as before (only row 32).
73 tests.

## Run-to-run consistency (2026-12-17)

`scripts/consistency.py`: Example 1, 50 trials, batched, three fresh runs
($1.47), compared trial by trial and criterion by criterion
(`bench/consistency.json`).

- Tier totals identical in all three runs: 1 closest / 14 need info / 35 not eligible.
- Trials with the same tier in every run: 47/50 (94%). The 3 that moved went
  between "needs more information" and "not eligible".
- Criteria with the same verdict in every run: 814/860 (94.7%). Of the 46
  that flipped, 34 went pass <-> unknown (the cautious direction), 4
  fail <-> unknown and 8 fail <-> pass. The 8 fail/pass flips are the ones
  that matter: borderline criteria where routing or the second pass decides
  differently. Not tuned; reported as a known limit.

Temperature is 0, but model "auto" can route to different models between
runs, so identical replies are not guaranteed.

## Autopilot loop fix (2026-12-17)

Found while checking which example demos best: on Example 3 the autopilot
asked the consent question six times. The chart agent answered it (willing to
consent, not yet signed), the screener rightly kept the criteria unknown, and
the question merger produced the same question reworded each round. Only
questions the chart could not answer were remembered. Now every criterion the
autopilot asked about and could not settle is remembered, whatever the answer.
A test reproduces the bug (fails on the old code, passes now). After the fix
Example 3 asks 6 different questions and stops; closest matches 1 -> 1.

## 3D constellation view (2026-12-17)

Three.js view added beside the grid (same page, no build step; Three.js 0.160.0
from jsDelivr through an import map, loaded only when the view opens). Towers
of criterion blocks on tier rings; towers glide between rings when tiers
change; instanced meshes (5,775 blocks for the 294-trial run at 60 fps).

Accessibility: grid stays primary for screen readers; size encodes verdicts as
well as colour; keyboard navigation with focus ring, Enter opens the drawer and
Escape returns focus to the view; aria-live announcements; reduced motion
disables rotation and gliding; WebGL failure falls back to the grid; rendering
stops when the view, its tab or the browser tab is hidden.

Bugs found while testing: the grid legend stayed visible ("hidden" overridden
by CSS display; added [hidden] { display:none !important }); clicks and hover
missed every tower because three caches an InstancedMesh bounding sphere once
(radius -1 when first computed empty) - bounds are now reset after each draw;
the busy state disabled the new view switch (scoped to the left column).

## Accessibility pass and polish (2026-12-17)

axe-core 4.10 (WCAG 2.1 A/AA + best practices) first found 42 contrast
failures from four colour pairs (green text 3.1-3.3:1, red pills 4.41:1, grey
hint 4.44:1), then, across the other states, heading levels skipping, an
unreachable scrollable log, a low-contrast badge and a dialog role on <aside>.
Fixed at the colour tokens (pass #15803d, fail #b91c1c, unknown #64748b, muted
#5f6672), plus: drawer is a modal dialog with the page behind made inert;
tabs/toggles/chips/tier cards expose aria-selected/aria-pressed; answer boxes
labelled; h3 -> h2; logs focusable. Re-audit: 0 violations in all 8 states
checked (empty grid/3D, grid + help, drawer, questions with conversation,
agents, run-live, 3D with results).

Also: estimated model cost shown under "Run live" ($0.43-0.60 per 50 trials,
scaled to the trial count, from the recorded runs), a "How to read a result"
panel, and an MIT LICENSE.
