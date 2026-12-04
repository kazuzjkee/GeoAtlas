"""Time Atlas methodology and real-data API contracts."""

from fastapi.testclient import TestClient

import server
from routers.timeline import _safe_csv
from timeline_core import aggregate, breaks, change, class_index


def test_changes_missing_zero_negative_and_aggregation():
    assert change(None, 5, "population_avg") == {"absolute": None, "relative": None}
    assert change(0, 5, "population_avg")["relative"] is None
    assert change(-2, 4, "natural_growth") == {"absolute": 6.0, "relative": None}
    assert change(10, 15, "population_avg") == {"absolute": 5.0, "relative": 50.0}
    rows = [{"area_km2": 2, "indicators": {"population_avg": {"series": {"2020": 20}}}},
            {"area_km2": 3, "indicators": {"population_avg": {"series": {"2020": 30}}}}]
    assert aggregate(rows, "population_avg", "2020")["value"] == 50
    assert aggregate(rows, "population_density", "2020")["value"] == 10
    assert aggregate(rows, "average_wage", "2020")["value"] is None
    rows[1]["indicators"]["population_avg"]["series"]["2020"] = None
    assert aggregate(rows, "population_avg", "2020")["value"] is None
    assert _safe_csv("=SUM(1,1)") == "'=SUM(1,1)"
    assert _safe_csv("  @evil") == "'  @evil"
    assert _safe_csv("Население") == "Население"


def test_classification_is_stable_and_excludes_missing():
    equal = breaks([0, 10, None, 20], "equal", 2)
    assert equal == [0, 10, 20]
    assert class_index(None, equal) is None
    assert class_index(20, equal) == 1
    assert breaks([0, 10, 20], "quantile", 2) == [0, 10, 20]
    fixed = breaks([0, 10, 20, 100], "equal", 2)
    assert fixed == breaks([0, 10, 20, 100], "equal", 2)
    assert fixed != breaks([0, 10, 20], "equal", 2)


def test_real_series_catalog_changes_and_csv(tmp_path, monkeypatch):
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(tmp_path / "app"))
    monkeypatch.setenv("DUEL_DATA_DIR", str(tmp_path / "duel"))
    client = TestClient(server.app)
    for region, count in (("rostov", 55), ("krasnodar", 44)):
        catalog = client.get("/api/timeline/catalog", params={"region": region})
        assert catalog.status_code == 200
        assert {"population_avg", "natural_growth"}.issubset({i["id"] for i in catalog.json()["indicators"]})
        data = client.get("/api/timeline/series", params={"region": region, "indicator": "population_avg"}).json()
        assert data["total"] == count and len(data["territories"]) == count
        assert all(data["coverage"][str(y)] == count for y in data["years"])
        assert "современных границах" in data["methodology_note"]
        if region == "rostov":
            assert 2008 not in data["years"] and 2009 not in data["years"]
            assert "1000" in data["quality_note"]
            density = client.get("/api/timeline/series", params={"region": region, "indicator": "population_density"}).json()
            assert 2008 not in density["years"] and 2009 not in density["years"]
        if region == "krasnodar":
            assert data["dataset"]["legacy_oktmo_mapping"]
            assert "Сириус" in data["dataset"]["sirius_limitation"]
        years = data["years"]
        change_response = client.get("/api/timeline/changes", params={"region": region, "indicator": "population_avg",
                                                              "year_a": years[0], "year_b": years[-1]})
        assert change_response.status_code == 200
        assert len(change_response.json()["territories"]) == count
        csv_response = client.get("/api/timeline/export.csv", params={"region": region, "indicator": "population_avg"})
        assert csv_response.status_code == 200 and csv_response.content.startswith(b"\xef\xbb\xbf")
        assert csv_response.text.count("\n") == count * len(years) + 1
        selected = ",".join(t["oktmo"] for t in data["territories"][:2])
        pair = client.get("/api/timeline/export.csv", params={"region": region, "items": selected})
        assert pair.status_code == 200 and pair.text.count("\n") == 2 * len(years) + 1
    assert client.get("/api/timeline/series", params={"region": "russia"}).status_code == 400
    assert client.get("/api/timeline/series", params={"indicator": "invented"}).status_code == 400
    assert client.get("/api/timeline/changes", params={"indicator": "investments_per_capita",
                                                        "year_a": 2012, "year_b": 2024}).status_code == 400
    assert client.get("/api/timeline/changes", params={"indicator": "population_avg",
                                                        "year_a": 2008, "year_b": 2024}).status_code == 400
    assert client.get("/api/timeline/changes", params={"indicator": "natural_growth",
                                                        "year_a": 2010, "year_b": 2023}).json()["relative_available"] is False
