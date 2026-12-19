# TrialSprint

**TrialSprint checks a patient against every recruiting clinical trial for their condition, rule by rule, in about 30 seconds, and never guesses.**

A patient may be able to join dozens of trials. Each trial has 20 to 30 eligibility rules (lab values, past treatments, biomarkers, stage), and a research coordinator reads them by hand, one trial at a time. TrialSprint does that reading for every trial at once, and shows its work.

**Works for any condition; measured on non-small cell lung cancer.** Type any condition into the Settings box on the page (it defaults to `non-small cell lung cancer`); the rules engine itself is not cancer-specific. The examples, the evaluation set and the autopilot's charts are lung cancer.

**Try it:** https://trialsprint.onrender.com
- A recorded run plays by itself when the page opens (free, no model calls).
- **Try it live (free)** screens your own invented patient against 10 recruiting trials, live, with no passcode.

> **Screening aid only. Not medical advice.** Use invented patient data only, never a real patient's details.

![TrialSprint playing a recorded run: headline numbers, tiers, the live verdict feed, then the rules it refused to guess](docs/demo.gif)

## What it does, in plain words

1. **It reads the patient and the trials.** The patient is a short text summary. The trials come live from ClinicalTrials.gov.
2. **It checks every rule and gives one of three answers:**
   - **meets** the rule,
   - **rules out** the patient,
   - **missing information**: the summary does not say enough to decide.
3. **It never guesses.** If the summary does not settle a rule, the rule is marked missing, not filled in. If the answer is unsure, a second, slower check reviews it; if the two checks disagree, the rule stays missing.
4. **It turns missing facts into questions**, best first: the ones whose answers could open the most trials.
5. **Agents can ask the chart.** The questioner picks a question, the chart agent answers from the patient's (invented) chart and must quote the line it used, and code checks the quote is really there. Then only the rules that answer touches are re-checked.

Every trial then lands in one of three tiers:

| Tier | Meaning |
| --- | --- |
| **Closest match** | No rule rules the patient out, at most 4 rules are missing, and at least 40% are met |
| **Need more information** | No rule rules the patient out, but more is missing |
| **Not eligible** | At least one rule rules the patient out |

**What you see on the page**

- **Headline numbers**: trials checked, seconds, cost per patient, and how much cheaper it was than the same tokens on Claude Opus 5.5 (an estimate).
- **Watch it think**: each rule, its verdict and the model's reason, streaming in live.
- **Where it refused to guess**: real cases where the two checks disagreed, shown side by side.
- **What-if chart**: drag the green box to change the rule for "closest match" and see which trials move. The official tiers never change.
- **Map**: the nearest recruiting site of each trial and its distance from the patient's city. For the example patient, the only closest match recruits in Newcastle, England, 3,145 miles from Boston.
- **Questions & autopilot**, **Agents & Nexus** (every step, model, time and cost), and a **3D constellation** where each trial is a tower coloured by tier.

![3D constellation: one tower per trial, rings by tier](docs/screenshot-3d.jpg)

![Autopilot interview: questioner, chart agent with quotes, screener re-checks](docs/screenshot-autopilot.jpg)

## Results at a glance

| | |
| --- | --- |
| Speed | 50 trials (830-910 rules) in 27-54 s; 294 trials in 140 s |
| Cost | $0.43-0.60 per 50-trial run; 12-15x below the same tokens on Claude Opus 5.5 (estimate, prices from the Fireworks Usage Savings API) |
| Accuracy | 49/50 on a hand-labelled set of 50 rules (see Evaluation) |
| Consistency | Example 1 run 3 times: same tier totals; 47/50 trials and 814/860 rules unchanged |
| Tests | 82 |
| Accessibility | axe-core: 0 WCAG 2.1 AA violations across all page states |

One recorded run: **50 trials, 829 rules, 32 seconds, $0.45**.

## Who it is for and why it matters

**The user:** a clinical trial coordinator or nurse navigator who matches patients to recruiting trials.

**Today:** the coordinator opens each trial's eligibility list (20-30 rules of labs, prior treatments, biomarkers and stage) and checks it against the patient's chart by hand, one trial at a time. So a patient is checked against a handful of trials, not all of them.

**What we measured** (the builder: a developer, not a clinician, who knows some medical terms; stopwatch; no AI help):

| Trial | Rules | Time by hand | Agreed with TrialSprint on |
| --- | --- | --- | --- |
| NCT07151040 | 6 | 5-10 min | 4 / 6 rules |
| NCT05877599 | 26 | 5-10 min | 10 / 26 rules |

TrialSprint: **50 trials, 829 rules, 32 seconds, $0.45 per patient.** At 5-10 minutes per trial, 50 trials by hand is 4 to 8 hours of one person's time. The builder's estimate (not measured) is that an experienced coordinator still needs about 3-5 minutes per trial, which is 2.5 to 4 hours for 50 trials.

**Assumptions, stated plainly:**
- The builder is not a clinician (though familiar with some medical terms) and marked rules with unfamiliar terminology as missing rather than guess. That is why agreement on the 26-rule trial is low (TrialSprint marked 17 of those rules as met). A coordinator would likely be faster and agree more often; a clinician should review both sides.
- TrialSprint's verdicts are not ground truth. Its accuracy is 49/50 on the hand-labelled set in `eval/`.
- The saving is reading time, not the coordinator's judgement: TrialSprint is a screening aid, and the trial team decides eligibility.

## What it does not do (limits)

- **Invented data only.** Patients and the autopilot's charts are written for the demo.
- **Only one condition has been tested:** non-small cell lung cancer. The engine is general, but other conditions are unmeasured, and the autopilot's chart agent has charts only for the three lung-cancer examples.
- **Small evaluation, labelled by non-clinicians:** 50 rules for one invented patient. A clinician review would be the next step.
- **The only human comparison so far is the builder's own timed pass:** 4/6 and 10/26 agreement with the app, mostly because unfamiliar terminology was marked missing by hand (see "Who it is for and why it matters"). A clinician review would be the next step.
- **Not fully deterministic.** Across 3 identical runs, 8 of 860 rules flipped between meets and rules out; 3 of 50 trials changed tier.
- **Registry wording can be ambiguous.** Exclusions worded as requirements (6 of 3,120 seen) are left as "missing" with a note to check the protocol.
- **Distances are city to city**, from the patient's "City:" line to the trial site's city, not door to door.
- **Breastfeeding when only "postmenopausal" is stated** stays "missing" (eval row 32); deliberately not tuned.

## How it works (technical)

```mermaid
flowchart LR
  P[Patient summary] --> F[Fetch recruiting trials<br/>ClinicalTrials.gov]
  F --> A[Age/sex pre-filter<br/>no model]
  A --> S[Criteria splitter<br/>model, cached]
  S --> R[Code guards<br/>scales, ULN units, wording]
  R --> M1[Screener, first pass<br/>batches of 10]
  M1 -->|low confidence| M2[Second pass<br/>high reasoning]
  M2 -->|disagree| U[Missing + question]
  M1 --> T[Tiers: closest / need info / not eligible]
  M2 --> T
  T --> Q[Fewest questions<br/>ranked by trials they could unlock]
  Q --> AP

  subgraph AP[Autopilot interview]
    QA[Questioner<br/>rule] --> CA[Chart agent<br/>model, must quote]
    CA --> G[Grounding check<br/>code: quote in chart?]
    G --> SC[Screener re-checks<br/>only touched criteria]
    SC --> QA
  end
```

Quickstart:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cp .env.example .env                       # add FIREWORKS_API_KEY=...
.venv/bin/uvicorn main:app --port 8000     # open http://localhost:8000
.venv/bin/python -m pytest -q tests        # 82 tests (offline, plus a few live calls)
```

## Related work

How TrialSprint sits next to published research:

**LLMs matching patients to trials**
- Jin et al., *Matching patients to clinical trials with large language models* (Nature Communications, 2024; TrialGPT): retrieval, rule-level eligibility and ranking; 87.3% accuracy on 1,015 patient-rule pairs with explanations, and 42.6% less screening time in a user study. [paper](https://consensus.app/papers/details/w:5ff869c2-d925-46a9-939b-46d37e16b26a/?utm_source=claude_code)
- Wornow et al., *Zero-Shot Clinical Trial Patient Matching with LLMs* (NEJM AI, 2024): notes matching takes up to 1 hour per patient by hand; natural-language justifications judged coherent by clinicians. [paper](https://consensus.app/papers/details/w:5d282691-9e81-4e01-836a-7782e2d66269/?utm_source=claude_code)
- Gupta et al., *PRISM* (npj Digital Medicine, 2024) and Abdallah et al., *TrialMatchAI* (Nature Communications, 2026): end-to-end matching on real records with fine-tuned or open models, over 90% rule-level accuracy in expert review. [PRISM](https://consensus.app/papers/details/w:afe96333-97a3-45bd-936e-ec4f2daa3d6c/?utm_source=claude_code) · [TrialMatchAI](https://consensus.app/papers/details/w:78c9ee0d-cb0c-4fd8-8c4b-e8a092d186de/?utm_source=claude_code)
- Chen et al., *Enhancing Patient-Trial Matching With Large Language Models: A Scoping Review* (JCO Clinical Cancer Informatics, 2025): 24 systems; recurring limits are performance variability, interpretability and synthetic data. [paper](https://consensus.app/papers/details/w:7ce15e7e-e670-492a-826d-323431ce8fbc/?utm_source=claude_code)
- Datta et al., *AutoCriteria* (JAMIA, 2023): LLM extraction of eligibility rules and their context, F1 89.4 across 9 diseases. [paper](https://consensus.app/papers/details/w:39cbb8e6-a4b9-4370-95fe-a4850e95afbf/?utm_source=claude_code)
- Kaskovich et al. (JCO CCI, 2023): rule-based NLP matching, about 4 seconds automated vs several hours by hand, the pre-LLM baseline. [paper](https://consensus.app/papers/details/w:8f9a4f2f-bf4b-4127-a39b-76ccd8c0d69c/?utm_source=claude_code)

**Why the problem matters**
- Peterson et al. (JCO, 2021): median eligibility text more than doubled from 2008 to 2018 (214 to 417 words); trials with the longest criteria failed to accrue at 29.4% vs 11.8%. [paper](https://consensus.app/papers/details/w:18a7f626-a9ef-4a91-b391-a846eae5d1df/?utm_source=claude_code)
- Kim et al. (JCO, 2017; Clinical Cancer Research, 2021): overly restrictive criteria slow accrual; ASCO-Friends recommendations to broaden them. [2017](https://consensus.app/papers/details/w:efbf3c7a-71d0-4e93-9995-835eacd9d411/?utm_source=claude_code) · [2021](https://consensus.app/papers/details/w:37e4c8af-d6ea-4a77-be23-387183792f1e/?utm_source=claude_code)
- Borno et al. (The Oncologist, 2018) and Kirkwood et al. (JCO Oncology Practice, 2024): travel burden (median 25.8 miles one way, more for lower-income patients) and 70% of US counties with no active trial in 2022. This is why the map shows distance to the nearest site. [Borno](https://consensus.app/papers/details/w:59cbcd63-50f0-4f18-adcd-d53e32a1cf53/?utm_source=claude_code) · [Kirkwood](https://consensus.app/papers/details/w:c6927e71-f920-40ac-a3e2-6f4fba0cb8d7/?utm_source=claude_code)

What TrialSprint adds to this line of work: a rule stays missing when two checks disagree (it never fills a gap with a guess), the chart agent must quote its source, live cost routing through `model="auto"`, distance to the nearest site, and a free public demo. What it lacks: those studies evaluate hundreds of patients; TrialSprint's evaluation is 50 rules for one invented patient (see "What it does not do").

## Built with Fireworks Nexus

TrialSprint was built in one coding session with a coding agent connected to Fireworks Nexus, using **Nexus Auto** (open and closed models): Nexus picked the model for each turn while the app was designed, written, tested and debugged. Usage and savings are shown in the Nexus Analytics and Savings dashboards (screenshots: `docs/nexus-analytics.png`, `docs/nexus-savings.png`).

The app itself calls the Fireworks inference API directly (`llm.py`), also with `model="auto"`, so each run routes its calls across the models Fireworks picks (DeepSeek, Kimi and GLM families appear in the stats bar). Model settings:

| Where | Setting |
| --- | --- |
| Model | `auto` (Fireworks picks the model per call; the page shows which one answered) |
| Splitting eligibility into rules | `reasoning_effort="none"`, `temperature=0` |
| First-pass rule checks (batches of up to 10) | default reasoning, `temperature=0` |
| Second pass for low-confidence rules | `reasoning_effort="high"`, `temperature=0` |
| Output | strict JSON asked for in the prompt and parsed by code; malformed batches fall back to single calls |
| Cost | read from Fireworks `usage.cost` and shown per run on the page |

## How this was built (disclosure)

- Built during the Fireworks Ultra-fast Buildathon (December 14-20, 2026); `BUILDLOG.md` lists what was added when.
- Pair-built with an AI coding assistant connected to Fireworks Nexus with **Nexus Auto** (open and closed models). Nexus routed the model for each turn of the build session, and the Nexus Analytics and Savings dashboards show that session's usage.
- At runtime the app calls the Fireworks inference API with `model="auto"` for screening, question merging and the autopilot's chart agent.
- Third-party software and data: FastAPI, httpx, uvicorn, ClinicalTrials.gov API v2 (trial data and sites), Three.js (MIT), Leaflet (BSD-2-Clause), Esri light-gray basemap tiles. The rest was written during the buildathon.
- The evaluation labels come from `eval/patient.txt`; results are in `eval/` and `BUILDLOG.md`. Numbers marked "estimate" are estimates.

For the submission: [video script](docs/video-script.md) · [measure the time saved](docs/time-saved.md).

## Setup

Requires Python 3.10+ (developed on 3.12).

```bash
cd Trialsprint
python3 -m venv .venv            # or: uv venv --python 3.12 .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env             # then put your Fireworks key in .env
.venv/bin/python scripts/smoke_test.py   # one test call; prints reply + model
.venv/bin/python -m pytest -q tests      # offline tests + a few live model calls
```

## Run

```bash
.venv/bin/uvicorn main:app --port 8000
```

Open http://localhost:8000, pick one of the three invented example patients
(or edit the text), and press **Run screening**. The default run screens the
patient against 50 recruiting "non-small cell lung cancer" trials (about 35-60
seconds and $0.50, depending on API latency; the first run for a new trial
count also fetches the registry). The trial count box goes up to 500; 300
trials took 140 s batched ($2.23). The stats bar shows trials finished, checks
per second and seconds elapsed live.

Results come in three tiers, closest matches first:

- **Closest matches**: no fails, at most 4 unknowns and at least 40% passes
  (`TRIALSPRINT_CLOSEST_MAX_UNKNOWN`, `TRIALSPRINT_CLOSEST_MIN_PASS_SHARE`).
- **Needs more information**: no fails, but more unknowns or fewer passes.
- **Not eligible**: at least one fail.

If a run cannot work (missing, rejected or out-of-credit API key, registry
unreachable, server down, summary too short), the page says so in plain words;
the server stops a run at the first key or credit error.

Batched mode (up to 10 criteria per call) is the default; pick "Single call
per criterion" in the mode box, or send `"mode": "single"` to the API.

Every run is saved to `runs/` with the timing of each event. Open **Replay a
saved run** under the Run button to play one back (1x, 10x, 50x or instant)
with no model calls. A replay shows a "Replay of a saved run" banner, and the
stats bar shows the original run's total time, time to first result and checks
per second instead of live counters. Replays are re-scored with the current
tier rules. After a replay, the questions load only when you click the
button, because merging questions uses the model.

### Fewest questions to ask

TrialSprint never guesses a missing fact, so a run leaves unknowns. Instead of
a long list, the **Fewest questions to ask** panel turns them into a short
interview:

- Unknowns from still-possible trials are merged into questions, and each is
  ranked by how many trials it **could turn into closest matches** if the
  answer is favourable (`impact.py`, no model calls), then by how many trials
  and criteria it decides.
- A headline gives the plan: "Answer 2 questions → up to 2 more closest
  matches (now 1)". It is a greedy pick of up to 3 questions, best case only.
- The best question is marked **Ask next**. Type an answer and press Apply:
  it is added to the patient summary and only the affected criteria are
  re-checked, live.
- The interview log shows what each answer actually did ("+1 closest match",
  "2 ruled out") and the running total of closest matches.

### Autopilot interview (agents)

For the three example patients, **Run autopilot interview** lets a team of
agents do a coordinator's follow-up work:

| Agent | Job | Model? |
| --- | --- | --- |
| Questioner | picks the question that could unlock the most closest matches (`impact.py`) | no, rule-based |
| Chart agent | answers it from the patient's fuller invented chart (`charts.py`), quoting the chart; a "no" only if the chart says so explicitly | yes |
| Grounding check | the quote must appear in the chart word for word, or the answer is dropped as "not documented" | no, code |
| Screener | re-checks only the criteria the answer touches | yes |

It repeats until no question could unlock another closest match (or 6
rounds), never asks a question the chart could not answer twice, and shows
the conversation round by round. The screener never sees the chart, only the
answers. On Example 1: 4 questions, closest matches 1 → 2, about $0.03.

### Agent trace

Every step of a run, answer or autopilot is streamed as an `agent` event and
shown in the **Agent trace** panel: agent, model, seconds, cost and a note
(the trial or question). Rule-based steps and cache hits are listed too.
Per-agent totals sit at the top; the costs add up to the run's cost.

### 3D constellation (Three.js)

The Trials tab has two views: **Grid** and **3D constellation**. In 3D each
trial is a tower with one block per criterion, standing on a ring by tier:
closest matches in the centre, need information in the middle, not eligible
outside, and trials still being screened at the edge. Blocks light up as
verdicts stream in, and when an answer or the autopilot changes a trial's tier
its tower glides to the new ring. Filters and search dim the other towers.

Accessibility: the grid stays the screen-reader friendly view and the 3D view
mirrors it. Verdicts are shown by block size as well as colour (meets = full
block, rules out = wide, missing = small). The view is keyboard operable: ←/→
(or ↑/↓, Home/End) move between trials with a visible focus ring, Enter opens
the trial's criteria, R resets the camera, P pauses rotation; a live region
reads each focused trial (tier, rank, counts, title). With "reduce motion" set,
nothing rotates or glides. Three.js (pinned 0.160.0, from jsDelivr) loads only
when the 3D view is opened; without WebGL the page says so and shows the grid.
3D is the default on wide screens; phones and reduced-motion users start on
the grid; the choice is remembered. 294 trials (5,775 blocks) render at 60 fps
using instanced meshes.

### Accessibility

Checked with axe-core 4.10 (WCAG 2.1 A/AA plus best practices) in every state:
empty page, grid with the help panel open, trial drawer, Questions tab with an
autopilot conversation, Agents & Nexus tab, Run-live mode and the 3D view: no
violations. What that took: text and verdict colours darkened to at least
4.5:1 (squares at least 3:1), the trial drawer is a modal dialog that keeps
focus inside it (the page behind is inert) and returns focus on close, tabs
and toggles expose their selected/pressed state, answer boxes are labelled,
headings do not skip levels, and scrollable logs are keyboard reachable.
Verdicts never rely on colour alone (✓ ✕ ? in the grid, block size in 3D).
Not yet tested with a real screen reader.

### Nexus panel

Above the results, the **Nexus panel** shows, for the current run:

- **Cost:** the real cost (Fireworks `usage.cost`) next to an **estimate** of
  the same tokens on Claude Opus 5.5. The Opus prices are not hard-coded: the
  server reads the account's rows from the Fireworks
  [Usage Savings API](https://docs.fireworks.ai/api-reference/query-usage-savings)
  (`savings.py`, `GET /savings-basis`), recovers the baseline per-token prices
  by least squares, and uses them only if they reproduce every row within
  0.5% (December 2026: $4 input, $0.20 cached input, $20 output per million
  tokens). The run's uncached, cached and output tokens come from each call's
  `usage`. If the API or the fit fails, the line says the estimate is
  unavailable.
- **Speed:** average response time and output tokens per second for
  first-pass and second-pass calls.
- **Routing:** fast (first-pass) and escalated (second-pass) calls, other
  model calls by agent, criteria cache hits, prompt-cache share and failed
  requests when there are any.

Replays rebuild the panel from the saved per-call trace and label it
"original run". Runs saved before the trace existed (the committed demo runs
until they are re-recorded) show only their cost, overall response time and
call count.

## Public demo mode

Set `PUBLIC_DEMO=1` to run the app as a public demo (off by default):

| Setting | Default | Effect |
|---|---|---|
| `PUBLIC_DEMO` | off | Demo mode on |
| `DEMO_PASSCODE` | none | Passcode for full-size live runs |
| `DEMO_OPEN_TRIALS` | 10 | Visitors without the passcode may run live on up to this many trials, 4 runs an hour per address (0 = passcode only) |
| `DEMO_MAX_TRIALS` | 50 | Trials per live run |
| `DEMO_DAILY_CAP_USD` | 5 | Stop live model use once today's (UTC) spend reaches this |

Visitors can watch the committed example runs in `demo_runs/` without a
passcode, and run small live screenings (10 trials) for free. The passcode
unlocks full-size runs and downloads. Every live call counts toward the daily
spend cap, and wrong passcodes are rate-limited. Only one live run can stream at a
time, and runs recorded on the server are not listed publicly. After a live
run the page offers "Download this run (JSON)"
(`GET /runs/download?name=...`, passcode-protected in demo mode): put the
file in `demo_runs/` to make it replayable for visitors. The stats bar also
shows each run's model cost (from Fireworks `usage.cost`). The spend
counter lives in memory and resets on restart, so also set a spending limit
on the Fireworks account. To re-record the example runs (about $1.50):
`scripts/record_demo_runs.py`.

### Deploying on Render

- **Build command:** `pip install -r requirements.txt`
- **Start command:** `uvicorn main:app --host 0.0.0.0 --port $PORT`
- **Health check path:** `/healthz`
- **Environment variables:**
  - `PYTHON_VERSION=3.12.13`
  - `PUBLIC_DEMO=1`
  - `FIREWORKS_API_KEY` (secret)
  - `DEMO_PASSCODE` (secret)

## How a run works

1. **Fetch** recruiting trials (cached on disk).
2. **Pre-filter** on the registry's structured age and sex fields, before any
   model call. Patient age and sex are parsed from the summary with regexes; if
   either cannot be parsed, that field is not used.
3. **Split** each trial's eligibility text into single criteria (cached).
4. **Match** each criterion, **exclusions first**: if any exclusion fails, the
   trial is not eligible and its inclusion criteria are skipped (no calls).
   Criteria of one trial are checked **in batches of up to 10 per call**
   (env `TRIALSPRINT_BATCH`, `1` = one call per criterion). Any criterion whose
   batch answer is missing or malformed is re-checked with a single call.
5. **Second pass**: criteria the model answers with low confidence are
   re-checked once with `reasoning_effort="high"`. If the passes disagree, the
   verdict is `unknown` with a question; the detail view says "passes agreed"
   or "passes disagreed". Both passes (model, verdict, confidence) are kept
   and shown in the detail view.
6. **Rank**: closest matches, then needs more information (each by share of
   passes, then fewest unknowns), then not eligible.

### Rules the matcher enforces

- **Never guess**: information missing from the summary means `unknown`, with a
  question to ask.
- **Never convert scales or units**: a criterion on a different scale or unit
  than the summary (Karnofsky vs ECOG, mg/dL vs umol/L, "x ULN" without the
  lab's ULN) is `unknown`, with a question asking for the value on the
  criterion's scale. Performance scales and ULN thresholds are enforced in code
  before any model call (`matcher.scale_mismatch`, `matcher.uln_mismatch`);
  other units by the prompt.
- **Brain and CNS**: "no brain metastases" settles criteria about brain,
  intracranial or CNS metastases in general. A criterion naming leptomeningeal
  disease, meningitis, spinal cord involvement or seizures (not mentioned in
  the summary) can still **fail** on another part, e.g. "stage III without LMD"
  for a stage IV patient; otherwise it is `unknown` with a question, never
  pass (enforced in code after the model call, `matcher.cap_cns`).
- Pass/fail is decided in code from the model's met / not_met judgement, so
  exclusion logic cannot be flipped.
- Criteria for a cohort the patient is clearly not in pass as "not applicable"
  and are left out of the pass share.

## Files

| File | Role |
|---|---|
| `llm.py` | One shared async client for every model call (Fireworks, model `"auto"`). Records response `model`, latency, tokens and cost per call. Concurrency limit 40 (env `TRIALSPRINT_CONCURRENCY`); retries with backoff on 429, timeouts (25 s per call) and 5xx. |
| `trials.py` | Registry fetch (with pagination) and the age/sex pre-filter. |
| `criteria.py` | Splits eligibility text into criteria (strict JSON, `reasoning_effort="none"`). |
| `matcher.py` | Per-criterion verdicts, scale/unit guards, confidence and second pass. |
| `questions.py` | Merges unknown questions that ask for the same fact. |
| `scoring.py` | Trial status, tiers and ranking. |
| `main.py` | API (below); keeps the last 5 runs in memory for questions/answers. |
| `demo.py` | Public demo mode: free small runs, passcode for full runs, one live run at a time, trial cap, daily spend cap. |
| `demo_runs/` | Committed example runs that the public demo replays. |
| `static/index.html` | Single page, no build step. |
| `scripts/bench.py` | Concurrency benchmark; results in `bench/results.json`. |
| `scripts/compare_batch.py` | Batched vs single-call on the same cached trials; results in `bench/batch_compare.json`. |

### API

```bash
# stream a run (SSE: status, prefilter, trials, criteria, criterion, trial_done, done)
curl -N -X POST localhost:8000/run -H 'Content-Type: application/json' \
  -d '{"patient": "Invented: 62F, stage IV NSCLC, ECOG 1 ...", "condition": "non-small cell lung cancer", "max_trials": 50}'

# saved runs, and replay one with no model calls (speed 1 = original timing, 0 = instant)
curl localhost:8000/runs
curl -N -X POST localhost:8000/replay -H 'Content-Type: application/json' -d '{"name": "...json", "speed": 10}'

# top 5 merged questions, ranked by closest matches they could unlock, plus the plan
curl -X POST localhost:8000/questions -H 'Content-Type: application/json' -d '{"run_id": "..."}'

# answer one; streams the re-checked criteria (SSE)
curl -N -X POST localhost:8000/answer -H 'Content-Type: application/json' \
  -d '{"run_id": "...", "question_id": "...", "answer": "No other cancers."}'

# autopilot interview for a run (SSE: interview, agent, criterion, trial_done, done)
curl -N -X POST localhost:8000/autopilot -H 'Content-Type: application/json' -d '{"run_id": "RUN_ID", "max_rounds": 6}'

# second-pass report for a run: how often it changed verdicts, models per pass
curl 'localhost:8000/second-pass?run_id=...'

# Opus baseline prices recovered from the Usage Savings API (cached 6 h)
curl localhost:8000/savings-basis

# totals since server start: calls, calls per model, latency, tokens, cost, 429s
curl localhost:8000/stats
```

## Benchmark (294 trials, 5,775 criteria, December 2026)

```bash
.venv/bin/python scripts/bench.py --trials 300 --steps 20 40 80
```

| Concurrency | Time | Calls/s | 429s (retried) | Timeouts (retried) | Errors | p95 latency | Cost |
|---|---|---|---|---|---|---|---|
| 20 | 776 s | 6.6 | 0 | 53 | 0 | 8.7 s | $3.35 |
| **40** | **360 s** | **14.3** | 1,246 | 9 | 0 | 7.5 s | $3.44 |
| 80 | 384 s | 13.4 | 143 | 83 | 0 | 15.3 s | $3.23 |

40 is the default. At 80, per-call latency roughly doubled, so it was slower
overall. Exclusion-first skipped about 900 inclusion checks per run.

## Batched vs single-call (25 cached trials, concurrency 40)

```bash
.venv/bin/python scripts/compare_batch.py --trials 25 --modes single batch single
```

After raising token limits (reasoning was cutting off ~4% of replies):

| | Time | Requests | 429 retries | Cost | Fails |
|---|---|---|---|---|---|
| Single call | 27.2 s | 420 | 0 | $0.203 | 30 |
| Batched (10) | 30.4 s | 83 | 0 | $0.228 | 20 |

Batching cuts requests by about 80% but, at this size, is not faster or
cheaper. 6-8% of verdicts differ between modes, against about 3% between two
single-call runs; batching consistently gives fewer fails. Use
`scripts/eval.py --mode both` with your labels to see which mode is right.

## Evaluation

`eval/criteria.csv` holds 50 labelled criteria: 40 sampled from 40 different
trials (20 inclusion, 20 exclusion) and 10 the patient clearly fails, with
`my_label`, `label_reason` and `label_confidence` columns. The app's verdicts
are not in the file. A cohort criterion the patient is clearly outside is
labelled `pass` (the app reports "not applicable" as pass). Labels are
`pass`, `fail` or `unknown` (or `p` / `f` / `u`) for the patient in
`eval/patient.txt`. Latest batched result: 49/50. Run:

```bash
.venv/bin/python scripts/eval.py
```

It runs the current matcher on every labelled row (`--mode batch` by default,
`--mode single`, or `--mode both` to compare them), then
prints accuracy, a confusion table and every disagreement with the app's
reason and models. The app's answers are saved to `eval/last_run.json`.
To draw a new sample: `.venv/bin/python scripts/make_eval_set.py --seed 8`
(this overwrites `eval/criteria.csv`, including any labels).

## Caching

Registry results and criteria splits are cached as JSON under `cache/`. Repeat
runs do not call the registry and only make the matching calls. Delete `cache/`
to fetch fresh trials.

## Known limits

- The model decides; it can be wrong. Every verdict shows its reason and the model(s) that answered.
- Second pass: if the two passes disagree, the verdict is "unknown" with a question (the high-effort pass alone was more willing to read "not mentioned" as "not present").
- Splitting is capped at 60 criteria per trial.

## License

MIT, see [LICENSE](LICENSE).
