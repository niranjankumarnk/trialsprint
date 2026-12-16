"""Option 3: when the two passes disagree, the verdict is unknown with a question."""
from matcher import _result, combine_passes

CRIT = {"type": "exclusion", "text": "Any other disease giving reasonable suspicion of a contraindication"}


def r(verdict, reason="r", question="", model="m"):
    return _result(verdict, reason, question, model, confidence="low")


def test_agreeing_passes_keep_verdict():
    out = combine_passes(r("pass", model="a"), r("pass", model="b"), CRIT)
    assert out["verdict"] == "pass"
    assert out["passes"] == "agreed"
    assert out["first_pass"]["model"] == "a" and out["second_pass"]["model"] == "b"
    assert not out["changed"]


def test_disagreeing_passes_become_unknown_with_question():
    out = combine_passes(r("unknown", question="Any other diseases?"), r("pass"), CRIT)
    assert out["verdict"] == "unknown"
    assert out["passes"] == "disagreed"
    assert out["question"]
    assert out["first_pass"]["verdict"] == "unknown" and out["second_pass"]["verdict"] == "pass"


def test_disagreement_without_any_question_still_asks_one():
    out = combine_passes(r("pass"), r("fail"), CRIT)
    assert out["verdict"] == "unknown"
    assert CRIT["text"] in out["question"]
    assert out["changed"]  # pass -> unknown
