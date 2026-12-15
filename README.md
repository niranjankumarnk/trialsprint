# TrialSprint

A screening aid that checks one patient against recruiting clinical trials from
ClinicalTrials.gov, criterion by criterion, and shows **pass / fail / unknown**
for each criterion as results stream in.

> **Screening aid only. Not medical advice.** Use only invented patient data.

## Setup

Requires Python 3.10+ (developed on 3.12).

```bash
cd Trialsprint
python3 -m venv .venv            # or: uv venv --python 3.12 .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env             # then put your Fireworks key in .env
.venv/bin/python scripts/smoke_test.py   # one test call; prints reply + model
```

## Run

```bash
.venv/bin/uvicorn main:app --port 8000
```

Open http://localhost:8000 and press **Run**. The default run screens the
pre-filled invented patient against 25 recruiting "non-small cell lung cancer"
trials (takes about 30-40 seconds).

## How it works

| File | Role |
|---|---|
| `llm.py` | One shared async client for every model call (Fireworks, model `"auto"`). Records the response `model` field, latency and tokens per call. At most 20 calls at once; retries with exponential backoff on rate limits, timeouts and 5xx. |
| `trials.py` | Fetches recruiting studies from the ClinicalTrials.gov v2 API and extracts NCT ID, title, phase and eligibility text. Cached in `cache/trials/`. |
| `criteria.py` | Splits eligibility text into single criteria tagged inclusion/exclusion (strict JSON). Cohort-specific criteria get a `[cohort]` prefix. Cached in `cache/criteria/`. |
| `matcher.py` | Checks one criterion against the patient. The model says whether the criterion is `met` / `not_met` / `unknown` / `not_applicable`; code maps that to pass/fail/unknown, so exclusion logic cannot be flipped. Missing information is always `unknown`, with a question to ask. |
| `scoring.py` | Any fail means "not eligible". Otherwise trials are ranked by share of passes (not-applicable cohort criteria excluded), then by fewest unknowns. |
| `main.py` | `POST /run` streams server-sent events; `GET /stats` returns cumulative totals; `/` serves the page. |
| `static/index.html` | Single page, no build step. |

### API

```bash
# stream a run (SSE events: status, trials, criteria, criterion, trial_done, done)
curl -N -X POST localhost:8000/run -H 'Content-Type: application/json' \
  -d '{"patient": "Invented: 62F, stage IV NSCLC, ECOG 1 ...", "condition": "non-small cell lung cancer", "max_trials": 25}'

# totals since server start: calls, calls per model, avg latency, tokens, total time
curl localhost:8000/stats
```

### Caching

Registry results and criteria splits are cached as JSON under `cache/`. Repeat
runs do not call the registry and only make the per-criterion matching calls.
Delete `cache/` to fetch fresh trials.

## Known limits

- The model decides; it can be wrong. Every verdict shows its reason and the model that answered.
- Splitting is capped at 60 criteria per trial.
- Criteria for cohorts the patient is clearly not in are marked pass (not applicable).
