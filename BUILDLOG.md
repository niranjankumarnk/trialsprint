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

Proposed and implemented with configurable thresholds: **strong match** = no
fails, at most 4 unknowns, at least 40% passes; **needs more information** =
no fails otherwise; **not eligible** = any fail. The never-guess rule leaves
many unknowns (median possibly-eligible trial: 10 unknowns, about 75% of its
criteria), so the limit is an absolute count, with a pass-share floor.

Counts on the saved 294-trial run:

| Strong if no fails and | Strong | Needs more info | Not eligible |
|---|---|---|---|
| <=3 unknowns, >=50% pass | 5 | 106 | 183 |
| **<=4 unknowns, >=40% pass (in use)** | **11** | **100** | 183 |
| <=5 unknowns, >=40% pass | 13 | 98 | 183 |

Awaiting confirmation of the thresholds.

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
