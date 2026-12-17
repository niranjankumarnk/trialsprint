"""Which trials an answer could turn into closest matches, and the greedy plan.
Pure functions, no model calls. Thresholds: <=4 unknowns and >=40% passes."""
from impact import plan, unlocks


def trial(i):
    return {"nct_id": f"NCT{i}"}


def crits(n):
    return [{"type": "inclusion", "text": f"c{k}"} for k in range(n)]


def res(*verdicts):
    return [{"verdict": v, "reason": "", "question": "q" if v == "unknown" else ""} for v in verdicts]


# Trial 0: 5 pass + 5 unknown -> needs more info; resolving any 1 unknown makes it closest (4 unknowns).
# Trial 1: 2 pass + 8 unknown -> resolving 1 leaves 7 unknowns: still needs more info.
# Trial 2: already failed -> never unlocked.
# Trial 3: already closest -> not counted as unlocked.
TRIALS = [trial(i) for i in range(4)]
CRITERIA = [crits(10), crits(10), crits(3), crits(5)]
RESULTS = [
    res(*["pass"] * 5, *["unknown"] * 5),
    res(*["pass"] * 2, *["unknown"] * 8),
    res("fail", "unknown", "pass"),
    res("pass", "pass", "pass", "unknown", "pass"),
]


def test_one_answer_can_unlock_a_trial_near_the_threshold():
    assert unlocks(TRIALS, CRITERIA, RESULTS, [(0, 5)]) == [0]


def test_trial_far_from_threshold_is_not_unlocked():
    assert unlocks(TRIALS, CRITERIA, RESULTS, [(1, 2)]) == []


def test_failed_and_already_closest_trials_are_not_counted():
    assert unlocks(TRIALS, CRITERIA, RESULTS, [(2, 1), (3, 3)]) == []


def test_unlock_needs_enough_passes_not_just_few_unknowns():
    # 1 pass + 4 unknown + 5 fail-free unknown-turned... : 10 criteria, 1 pass, 5 unknown.
    t, c = [trial(9)], [crits(6)]
    r = [res("pass", *["unknown"] * 5)]
    # resolving 1 -> 2 pass of 6 = 33% < 40%: still not closest
    assert unlocks(t, c, r, [(0, 1)]) == []
    # resolving 2 -> 3 of 6 = 50%, 3 unknowns: closest
    assert unlocks(t, c, r, [(0, 1), (0, 2)]) == [0]


def test_inputs_are_not_modified():
    before = [list(map(dict, rs)) for rs in RESULTS]
    unlocks(TRIALS, CRITERIA, RESULTS, [(0, 5), (1, 2)])
    assert RESULTS == before


def test_plan_picks_the_questions_that_unlock_most_and_stops_when_nothing_helps():
    groups = [
        {"id": "a", "members": [(1, 2)]},            # unlocks nothing alone
        {"id": "b", "members": [(0, 5)]},            # unlocks trial 0
        {"id": "c", "members": [(2, 1), (3, 3)]},    # never helps
    ]
    p = plan(TRIALS, CRITERIA, RESULTS, groups)
    assert p["question_ids"] == ["b"] and p["unlocks"] == 1 and p["trials"] == [0]


def test_plan_combines_questions_that_only_help_together():
    t, c = [trial(9)], [crits(6)]
    r = [res("pass", *["unknown"] * 5)]
    groups = [{"id": "x", "members": [(0, 1)]}, {"id": "y", "members": [(0, 2)]}]
    # neither alone unlocks, so greedy cannot start: plan is empty (honest, never overclaims)
    assert plan(t, c, r, groups)["unlocks"] == 0
    groups.append({"id": "z", "members": [(0, 1), (0, 2)]})
    assert plan(t, c, r, groups) == {"question_ids": ["z"], "unlocks": 1, "trials": [0]}
