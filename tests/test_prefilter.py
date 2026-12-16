from trials import patient_age_sex, prefilter, registry_age_years

DEFAULT = "Invented demo patient (not a real person).\nAge: 62. Sex: female.\nDiagnosis: NSCLC stage IV."


def T(nct, lo="18 Years", hi=None, sex="ALL"):
    return {"nct_id": nct, "title": nct, "min_age": lo, "max_age": hi, "sex": sex}


def test_registry_age_parsing():
    assert registry_age_years("18 Years") == 18
    assert registry_age_years("6 Months") == 0.5
    assert registry_age_years(None) is None


def test_patient_age_sex_formats():
    assert patient_age_sex(DEFAULT) == (62, "FEMALE")
    assert patient_age_sex("A 71-year-old man with NSCLC") == (71, "MALE")
    assert patient_age_sex("58M, stage III") == (58, "MALE")
    assert patient_age_sex("Stage IV disease") == (None, None)  # "Stage" is not "age"


def test_prefilter_drops_by_age_and_sex():
    trials = [T("ok"), T("old", hi="60 Years"), T("young", lo="65 Years"), T("men", sex="MALE"), T("women", sex="FEMALE")]
    kept, dropped, fields = prefilter(trials, DEFAULT)
    assert [t["nct_id"] for t in kept] == ["ok", "women"]
    assert {d["nct_id"] for d in dropped} == {"old", "young", "men"}
    assert fields == {"age": 62, "sex": "FEMALE"}


def test_prefilter_keeps_everything_when_unparsed():
    trials = [T("a", hi="40 Years"), T("b", sex="MALE")]
    kept, dropped, _ = prefilter(trials, "No demographics given.")
    assert len(kept) == 2 and not dropped
