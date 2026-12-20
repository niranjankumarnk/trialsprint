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
| NCT07151040 | 6 | 5-10 min (self-timed) | 4 / 6 |
| NCT05877599 | 26 | 5-10 min (self-timed) | 10 / 26 |

Who did the manual screening: the builder, a developer who is not a clinician
but knows some medical terms, with no AI help. Some rules used medical terminology the builder did not understand;
those were marked missing information rather than guessed, which is the
cautious answer and also why the agreement on the 26-rule trial is low
(TrialSprint marked 17 of its rules as met). A clinician review is the next
step; TrialSprint's verdicts are not ground truth.

TrialSprint's verdicts on the same two trials (for the agreement count):
NCT07151040: 3 meets, 3 missing, 0 rules out. NCT05877599: 17 meets,
9 missing, 0 rules out.

## Published numbers (for context, not our measurement)

- Wang et al. (BMC Cancer, 2024): 1,053 liver-cancer patients, two trials; eligibility review took 150 hours by hand vs 2 hours with a matching system.
- Wornow et al. (NEJM AI, 2024): matching takes up to 1 hour per patient by hand.
- Jin et al. (Nature Communications, 2024; TrialGPT): 42.6% less screening time in a user study.

These are different settings and patient counts; quote them as context, not as
our own result.

## How to report it

"I am not a clinician. Screening one 6-rule trial by hand took me 5 to 10
minutes, and one 26-rule trial 5 to 10 minutes; where the wording was medical
terminology I did not know, I marked the rule missing rather than guess. I
agreed with TrialSprint on 4 of 6 rules and 10 of 26 rules. TrialSprint
screened 50 trials (829 rules) in 32 seconds for $0.45. A real coordinator
may be faster than me, and a clinician should review both sides."

Assumption stated plainly: at 5-10 minutes per trial, 50 trials by hand is
4 to 8 hours of one person's time, against 32 seconds and $0.45. The
builder's pace is not a coordinator's pace.

Estimate, not measured: the builder's own estimate is that an experienced
person (a coordinator who knows the terminology) still takes about 3-5 minutes
per trial by hand. At that pace, 50 trials is about 2.5 to 4 hours. This has
not been timed with a coordinator and is labelled an estimate wherever it is
used.
