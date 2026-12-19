"""Trial sites for the map: the patient's city line, its coordinates, and the
/locations endpoint. No network: the registry call is faked."""
from fastapi.testclient import TestClient

import main
import trials

SITES = {"NCT00000001": [{"facility": "Dana-Farber", "city": "Boston", "state": "Massachusetts", "country": "United States",
                          "status": "RECRUITING", "lat": 42.3584, "lon": -71.0598}],
         "NCT00000002": []}


def test_patient_city_line():
    assert trials.patient_city("Age: 62.\nCity: Boston, Massachusetts, USA.\n") == "Boston, Massachusetts, USA"
    assert trials.patient_city("Age: 62. No city given.") is None


def test_city_from_a_trial_site_first_then_the_table():
    hit = trials.locate_city("Boston, Massachusetts, USA", SITES)
    assert hit["source"] == "registry" and hit["lat"] == 42.3584
    hit = trials.locate_city("Houston, Texas, USA", SITES)
    assert hit["source"] == "table" and round(hit["lat"]) == 30
    assert trials.locate_city("Nowhereville", SITES) is None and trials.locate_city(None, SITES) is None


def test_locations_endpoint(monkeypatch):
    seen = {}

    async def fake(ids):
        seen["ids"] = ids
        return {i: SITES.get(i, []) for i in ids}
    monkeypatch.setattr(main, "fetch_locations", fake)
    r = TestClient(main.app).post("/locations", json={"ids": ["NCT00000001", "NCT00000002"],
                                                     "patient": "Invented.\nCity: Boston, Massachusetts, USA."})
    assert r.status_code == 200
    body = r.json()
    assert body["sites"]["NCT00000001"][0]["city"] == "Boston" and body["patient"]["source"] == "registry"


def test_only_real_nct_ids_are_sent_to_the_registry():
    assert all(trials.NCT_RE.match(i) for i in ["NCT01234567"]) and not trials.NCT_RE.match("NCT1; DROP")
