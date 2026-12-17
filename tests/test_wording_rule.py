"""Exclusions worded as requirements are not decided by the model (rule-based
unknown, kept out of patient questions). Normal 'must not' exclusions are untouched."""
import asyncio

import matcher
from matcher import rule_result, wording_conflict

EX = lambda t: {"type": "exclusion", "text": t}  # noqa: E731


def test_requirement_worded_exclusions_are_flagged():
    for t in ["Not Pregnant and Not Nursing", "Must be > 28 days beyond major surgery",
              "Adequate washout of previous therapy before the first dose.",
              "Patients must have recovered from a major surgery at least 14 days prior to enrolment",
              "[Cohort A] Subjects should have an INR =< 1.5 x ULN", "Willing to use contraception"]:
        assert wording_conflict(EX(t)), t


def test_normal_exclusions_and_inclusions_are_not_flagged():
    for t in ["Participants must not have an active autoimmune disease.", "Pregnant or breastfeeding",
              "Patient should not participate in this clinical trial in the opinion of the investigator",
              "Not able to swallow oral medication", "Active infection requiring systemic therapy"]:
        assert not wording_conflict(EX(t)), t
    assert not wording_conflict({"type": "inclusion", "text": "Not pregnant and not nursing"})


def test_flagged_criterion_is_unknown_without_a_model_call(monkeypatch):
    async def boom(*a, **k):
        raise AssertionError("model must not be called")
    monkeypatch.setattr(matcher.llm, "chat_json", boom)
    r = asyncio.run(matcher.match_batch("Age 62, female, postmenopausal.", [EX("Not Pregnant and Not Nursing")]))[0]
    assert r["verdict"] == "unknown" and r["model"] == "rule:wording-conflict" and r["wording_flag"]
    assert rule_result("x", EX("Not Pregnant and Not Nursing"))["question"].startswith("Protocol check")


def test_protocol_questions_stay_out_of_patient_questions(monkeypatch):
    import main
    seen = []

    async def fake_group(texts):
        seen.extend(texts)
        return []
    monkeypatch.setattr(main, "group_questions", fake_group)
    st = main.RunState(id="w1", patient="x", condition="x")
    st.trials = [{"nct_id": "NCT1"}]
    st.criteria = [[EX("Not Pregnant and Not Nursing"), {"type": "inclusion", "text": "Consent"}]]
    st.results = [[rule_result("x", st.criteria[0][0]),
                   {"verdict": "unknown", "reason": "", "question": "Has she consented?", "model": "m"}]]
    asyncio.run(main.rank_questions(st))
    assert seen == ["Has she consented?"]
