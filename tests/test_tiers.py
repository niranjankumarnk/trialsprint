"""Result tiers: strong match / needs more information / not eligible."""
import scoring
from scoring import rank, score_trial, tier_counts


def results(p=0, f=0, u=0, na=0):
    rows = [{"verdict": "pass", "not_applicable": i < na, "criterion": {"text": "x"}, "question": ""} for i in range(p)]
    rows += [{"verdict": "fail", "criterion": {"text": "x"}, "question": ""} for _ in range(f)]
    rows += [{"verdict": "unknown", "criterion": {"text": "x"}, "question": "q"} for _ in range(u)]
    return rows


def test_tiers_with_proposed_thresholds():
    assert scoring.STRONG_MAX_UNKNOWN == 4 and scoring.STRONG_MIN_PASS_SHARE == 0.4
    assert score_trial({"nct_id": "a"}, results(p=6, u=4))["tier"] == "strong match"
    assert score_trial({"nct_id": "b"}, results(p=6, u=5))["tier"] == "needs more information"  # too many unknowns
    assert score_trial({"nct_id": "c"}, results(p=1, u=3))["tier"] == "needs more information"  # 25% pass
    assert score_trial({"nct_id": "d"}, results(p=9, f=1))["tier"] == "not eligible"


def test_not_applicable_passes_do_not_make_a_strong_match():
    # 4 passes, but 3 are "not applicable": pass share 1/4 < 40%
    assert score_trial({"nct_id": "e"}, results(p=4, u=3, na=3))["tier"] == "needs more information"


def test_strong_matches_rank_first():
    scores = [score_trial({"nct_id": "need"}, results(p=9, u=6)),
              score_trial({"nct_id": "ne"}, results(p=9, f=1)),
              score_trial({"nct_id": "strong"}, results(p=2, u=2))]
    assert [s["nct_id"] for s in rank(scores)] == ["strong", "need", "ne"]
    assert tier_counts(scores) == {"strong match": 1, "needs more information": 1, "not eligible": 1}
