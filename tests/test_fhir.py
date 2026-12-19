"""FHIR R4 record -> patient summary (fhir.py), on the committed Synthea patient
and on small hand-made bundles. Plain code, no network, no model calls."""
import datetime as dt
import json

import pytest
from fastapi.testclient import TestClient

import fhir
import main
import trials

TODAY = dt.date(2026, 12, 19)


def bundle(*resources):
    return {"resourceType": "Bundle", "entry": [{"resource": r} for r in resources]}


PATIENT = {"resourceType": "Patient", "gender": "female", "birthDate": "1960-03-01",
           "address": [{"city": "Boston", "state": "MA", "country": "US"}]}


def enc(day):
    return {"resourceType": "Encounter", "period": {"start": f"{day}T09:00:00+00:00"}}


def test_synthea_example_reads_the_lung_cancer_record():
    r = fhir.summarize(json.loads(fhir.EXAMPLE_PATH.read_text()), today=TODAY)
    s = r["summary"]
    assert s.startswith("Synthetic patient from Synthea (not a real person)")
    assert "Age: 56. Sex: male." in s
    assert "Non-small cell carcinoma of lung, TNM stage 1" in s
    assert "Combined chemotherapy and radiation therapy (180 sessions" in s  # one line, not 180
    assert "creatinine 3.38 mg/dL" in s and "City: Chelsea, Massachusetts, USA." in s
    assert "ECOG performance status: not recorded" in s  # gaps are written as gaps
    # snapshot is the last visit before hospice care and death, shifted to today
    assert r["meta"]["snapshot_original"] == "1981-08-16" and r["meta"]["snapshot_shown"] == "2026-12-19"
    assert "Hospice" not in s and "death" not in s.lower()
    # the summary feeds the existing age/sex pre-filter and city lookup
    assert trials.patient_age_sex(s) == (56, "MALE")
    assert trials.patient_city(s) == "Chelsea, Massachusetts, USA"


def test_only_facts_known_on_the_snapshot_date_are_used():
    later_dx = {"resourceType": "Condition", "code": {"text": "Malignant neoplasm of breast (disorder)"},
                "onsetDateTime": "2026-01-01"}
    resolved = {"resourceType": "Condition", "code": {"text": "Acute bronchitis (disorder)"},
                "onsetDateTime": "2020-01-01", "abatementDateTime": "2020-02-01"}
    social = {"resourceType": "Condition", "code": {"text": "Full-time employment (finding)"}, "onsetDateTime": "2020-01-01"}
    r = fhir.summarize(bundle(PATIENT, enc("2024-05-01"), later_dx, resolved, social), today=TODAY)
    s = r["summary"]
    assert "breast" not in s and "bronchitis" not in s and "employment" not in s
    assert "no cancer diagnosis recorded" in s and "Age: 64. Sex: female." in s


def test_latest_lab_wins_and_units_are_shown():
    lab = lambda day, v: {"resourceType": "Observation", "code": {"coding": [{"code": "718-7"}]},  # noqa: E731
                          "effectiveDateTime": f"{day}T09:00:00+00:00", "valueQuantity": {"value": v, "unit": "g/dL"}}
    s = fhir.summarize(bundle(PATIENT, enc("2024-05-01"), lab("2024-01-01", 9.1), lab("2024-04-01", 12.4)),
                       today=TODAY)["summary"]
    assert "hemoglobin 12.4 g/dL" in s and "9.1" not in s


def test_not_a_bundle_is_refused():
    with pytest.raises(fhir.FhirError):
        fhir.summarize({"resourceType": "Patient"})
    with pytest.raises(fhir.FhirError):
        fhir.summarize(bundle({"resourceType": "Observation"}))


def test_fhir_endpoints():
    c = TestClient(main.app)
    r = c.get("/fhir/example")
    assert r.status_code == 200 and "Non-small cell lung cancer" in r.json()["summary"]
    r = c.post("/fhir/convert", content=json.dumps(bundle(PATIENT, enc("2024-05-01"))))
    assert r.status_code == 200 and "Sex: female" in r.json()["summary"]
    r = c.post("/fhir/convert", content=b"not json")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "fhir"
