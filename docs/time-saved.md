# Time saved: measure it yourself

TrialSprint's side is measured from the recorded Example 1 run
(`demo_runs/example1_50trials.json.gz`). The manual side has to be measured by
a person: please time yourself, and do not estimate.

## TrialSprint (Example 1, recorded run)

| | |
| --- | --- |
| Trials screened | 50 |
| Criteria checked | 829 |
| Wall-clock time | 32.0 s (first result after about 1 s) |
| Model cost | $0.45 |
| NCT07151040 (6 criteria) | finished at 12.4 s |
| NCT05877599 (26 criteria) | finished at 10.8 s |

Trials are screened in parallel, so the per-trial time is not 32 s / 50.

## Manual screening (fill in)

1. Open Example 1's summary (the first example patient on the page).
2. For each trial below, open `https://clinicaltrials.gov/study/<NCT ID>`,
   read the eligibility section, and decide for every criterion: meets, rules
   out, or missing information. Start a timer when the page opens; stop when
   every criterion has a verdict.
3. Write down the time, then compare your verdicts with the trial's drawer in
   TrialSprint (replay Example 1, click the trial).

| Trial | Criteria | Your time | Your verdicts agree with the app on |
| --- | --- | --- | --- |
| NCT07151040 | 6 | ___ min | ___ / 6 |
| NCT05877599 | 26 | ___ min | ___ / 26 |

## How to report it

Use your measured numbers only, for example: "Screening one 26-criterion trial
by hand took me N minutes; TrialSprint screened 50 trials (829 criteria) in
32 seconds, and agreed with me on X of 26 criteria." Say who did the manual
screening (for example: "a non-clinician developer").
