# Demo video script (about 3 minutes)

Your own voice is required (AI voiceovers disqualify the entry). Speak in any
language. Lines in quotes are suggestions; say them your way. Times are targets.

**Before recording:** open https://trialsprint.onrender.com a few minutes early
(the free server sleeps), close other tabs, keep the passcode field out of
frame or masked, and do one practice run. Have your measured time from
`docs/time-saved.md` ready.

---

## 1. The problem (0:00-0:25)

"Clinical trials have long eligibility lists: often 20 or 30 rules each, mixing
lab values, past treatments and vague terms. A research coordinator reads them
by hand, so a patient gets checked against a handful of trials, not all of
them. Screening one 26-rule trial by hand took me [your measured time]. I built
TrialSprint for that coordinator."

## 2. Walkthrough: what I built and how I used Nexus (0:25-1:00)

"TrialSprint checks one patient against every recruiting trial, rule by rule,
and never guesses: each rule is meets, rules out, or missing information, and
missing facts become questions."

"I built it in one coding session with my coding agent connected through
Fireworks Nexus, using Nexus Auto with open and closed weights, so Nexus picked
the model for each turn. The app itself calls Fireworks with model auto too:
a fast first pass, a high-reasoning second pass for unsure answers, and if the
two passes disagree, the rule stays missing."

## 3. Working demo with a real input (1:00-2:20)

1. Example 1 is selected. Switch to **Run live**, enter the passcode (masked),
   press **Run live**.
   "This is an invented 62-year-old with stage IV lung cancer. It is now
   screening 50 recruiting trials live." Point at the tier cards counting up
   and the grid filling: "green meets, red rules out, grey is missing."
2. When it finishes (about 30 s): read the summary line.
   "50 trials, over 800 rules, in about 30 seconds, for about 45 cents."
3. Click the closest match: the drawer opens.
   "Every rule has a reason, and you can see both passes and whether they agreed."
4. **Questions & autopilot** tab: read the plan line, then press
   **Run autopilot interview**.
   "Now agents follow up. The questioner picks the question that could unlock
   the most trials. The chart agent answers from the patient's chart and must
   quote it; code checks the quote is really there. Then only the affected
   rules are re-checked."
   Say honestly what happens: if a trial is unlocked, show it; if a trial is
   ruled out or nothing changes, say "it stops when no answer can change the
   result, and it never invents one."
5. **Agents & Nexus** tab.
   "Every agent step is traced: model, time, cost. This run cost [cost];
   the same tokens on Claude Opus 5.5 would be about [estimate] — an estimate
   using prices from the Fireworks Usage Savings API."

## 4. Favourite Nexus feature (2:20-2:50)

Say this sentence exactly, then the example:

"**My favorite feature about Fireworks Nexus is** Auto routing. In my build,
one 50-trial run spread its calls across DeepSeek, Kimi and GLM models, and
the Nexus panel shows it cost about twelve times less than the same tokens on
Claude Opus."

(Check the models and the multiple on your own run before you say them.)

## Close (2:50-3:00)

"TrialSprint is a screening aid, not medical advice, and the demo uses
invented patients. The code, tests and evaluation are in the public repo."

---

**Do not claim** clinical accuracy, real-patient use, or a time saving you
did not measure. Limits are listed in the README under "Honest limits".
