# Demo video script (about 3 minutes)

Your own voice is required (AI voiceovers disqualify the entry). Speak in any
language. Lines in quotes are suggestions; say them your way. Times are targets.

**Before recording**

- Open https://trialsprint.onrender.com a few minutes early. The free server
  can take 20-30 seconds to wake up; the first page load is the slow one.
- Close other tabs and notifications. Use a clean browser window (no bookmarks
  bar with personal details).
- The live run below needs no passcode (a visitor gets up to 10 trials free),
  so nothing secret is on screen.
- Do one practice run so the timing is smooth.
- Have your measured times from `docs/time-saved.md` in front of you.

---

## 1. The problem (0:00-0:25)

Shown: the front page, scrolled slowly to the three cited facts.

"The user is a clinical trial coordinator or nurse navigator, the person who
matches patients to trials. Clinical trials have long eligibility lists, often
twenty or thirty rules each, mixing lab values, past treatments and vague
terms. The coordinator reads them by hand, one trial at a time, so a patient
gets checked against a handful of trials, not all of them. Screening one
26-rule trial by hand took me five to ten minutes, and it's not just me:
one published study measured 150 hours of manual eligibility review against
2 hours with a matching system, and another puts matching at up to an hour
per patient by hand. I built TrialSprint for that coordinator."

## 2. What it does, on the front page (0:25-0:55)

Shown: the hero rule card changing on its own; then the "You be the screener"
quiz.

"TrialSprint checks one patient against every recruiting trial for their
condition, rule by rule, and never guesses. Each rule is one of three things:
meets, rules out, or missing information, and missing facts become questions.
This card on the front page is showing real rule decisions from a recorded run.

Try it yourself here. Pick a verdict for this rule, then see what the app
said. Same rules the app saw. The honest answer is usually the cautious one:
if the chart doesn't say, the rule is missing, not a yes or a no."

## 3. The screener (0:55-1:35)

Click **Open the screener**.

"Before we run it: I built this in one coding session with my coding agent
connected through Fireworks Nexus, using Nexus Auto, which picked the model
for each turn from open and closed models. I'll show that side at the end.
This is the app it built."

On a first visit Example 1 replays by itself; if it does not, click
**Example 1** and press **Run screening**.

1. While it runs: point at the tier cards counting up and the "Watch it think"
   box.
   "This is an invented 62-year-old with stage IV lung cancer. It is checking
   50 recruiting trials now, 829 rules. Green meets, red rules out, grey is
   missing. The box here is showing the rules where the two passes disagreed."
2. If the guided tour appears, let it step through: hero numbers, tier bar,
   the thinking feed, the what-if chart, the Map tab, the recording box. It
   takes about a minute; press Escape to stop early.
3. On the Dashboard, drag the what-if slider.
   "Drag here and it shows how many trials would open up if this one missing
   fact were known. That tells the coordinator which question is worth asking
   first."
4. Read the one-line summary.
   "50 trials, 829 rules, 32 seconds, 45 cents for this run."

## 4. Map tab (1:35-1:55)

Click the **Map** tab.

"Every trial site is on the map. The patient is in Boston. The closest match
in this run is in Newcastle, about three thousand miles away, and the nearest
recruiting trial is in the same city. Distance matters as much as the rules."

(Check the distances on your screen before you say them.)

## 5. A live run on a real input (1:55-2:30)

Go back to **Example 4 · From an EHR record (FHIR)**. This loads a synthetic
Synthea record, a full FHIR bundle, and switches the page to live mode. Press
**Run screening**.

"This is a real FHIR bundle from Synthea, a synthetic patient generator. The
app reads it directly: conditions, labs, treatments, and it writes the
patient summary in plain code, no model call. Age 56, male, stage one lung
cancer, from Chelsea, Massachusetts. Dates in the record were shifted to
today.

Now it is screening live, up to ten trials on the free tier. This took about
twenty seconds and cost about twelve cents of model usage."

When it finishes, read the tier line honestly (the last local run gave
0 closest match, 3 need more information, 7 not eligible).

"Most trials rule this patient out, and the ones that stay open are missing
facts, not guesses."

## 6. Agents & Nexus (2:30-2:50)

Click the **Agents & Nexus** tab.

"Every model call is traced: which model, how long, how much. The app calls
Fireworks with model auto, a fast first pass, then a reasoning pass for
unsure rules, and if the two passes disagree the rule stays missing. This run
cost [cost on screen]. The same tokens on Claude Opus 5.5 would be about
[estimate on screen]; that is an estimate from the Fireworks Usage Savings
API, not a bill."

## 7. Favourite Nexus feature (2:50-3:05)

Say this sentence exactly, then the example:

"**My favorite feature about Fireworks Nexus is** Auto routing. I built
TrialSprint in one session with my coding agent connected through Nexus using
Nexus Auto, which routed each turn across open and closed weight models. The
app itself uses auto too, so a single run spreads its calls across models and
comes out about twelve to fifteen times cheaper than one large model would."

(Check the models and multiple on your own Agents & Nexus tab before saying
them.)

## Close (3:05-3:15)

"TrialSprint is a screening aid, not medical advice. The demo uses invented
patients and one public synthetic FHIR record. The code, the 88 tests and the
evaluation are in the public repo."

---

**Do not claim** clinical accuracy, real-patient use, or a time saving you did
not measure. Say "my estimate" for the 3-5 minute coordinator pace and for the
Opus comparison. Limits are listed in the README under "What it does not do
(limits)".
