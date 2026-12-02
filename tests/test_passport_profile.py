"""Municipal passport profile reuses the same statistics, geography and sources."""

import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("region,oktmo,total", [
    ("rostov", "60601000", 55),
    ("krasnodar", "03601000", 44),
])
def test_profile_contract_matches_published_passports(client, region, oktmo, total):
    response = client.get(f"/api/passports/{region}/{oktmo}/profile")
    assert response.status_code == 200
    body = response.json()
    source = json.loads((ROOT / "public" / "maps" / f"{region}_passports.json").read_text(encoding="utf-8"))
    assert body["territory"] == source["territories"][oktmo]
    assert body["metadata"] == source["metadata"]
    assert body["feature"]["geojson"]["type"] in {"Polygon", "MultiPolygon"}
    assert body["center"]["lat"] and body["center"]["lon"]
    assert all(n["oktmo"] != oktmo for n in body["neighbors"])
    assert body["land_cover"]["years"]["2021"]["classes"]
    assert {row["indicator_id"] for row in body["indicators"]} == set(source["metadata"]["indicators"])
    assert all(row["region"] == region and row["oktmo"] == oktmo for row in body["indicators"])
    for row in body["indicators"]:
        indicator = source["territories"][oktmo]["indicators"][row["indicator_id"]]
        assert row["value"] == indicator["latest_value"]
        assert row["year"] == indicator["latest_year"]
        assert row["status"] == ("available" if indicator["latest_value"] is not None else "nodata")
    assert body["metadata"]["total_territories"] == total


@pytest.mark.parametrize("region,oktmo", [("rostov", "00000000"), ("krasnodar", "bad"), ("adygey", "01000000")])
def test_profile_rejects_unknown_region_or_municipality(client, region, oktmo):
    assert client.get(f"/api/passports/{region}/{oktmo}/profile").status_code in {400, 404}


@pytest.mark.parametrize("region,total", [("rostov", 55), ("krasnodar", 44)])
def test_new_indicators_are_real_series_with_declared_slices(region, total):
    data = json.loads((ROOT / "public" / "maps" / f"{region}_passports.json").read_text(encoding="utf-8"))
    expected = {
        "migration_growth": (2023, "Человек", total),
        "average_wage": (2025, "Рубль", total),
        "preschool_places": (2025, "Единица", total if region == "krasnodar" else 54),
        "preschool_pupils": (2025, "Человек", total),
    }
    for key, (year, unit, coverage) in expected.items():
        meta = data["metadata"]["indicators"][key]
        assert (meta["latest_year"], meta["unit"], meta["coverage_latest"]) == (year, unit, coverage)
        assert meta["source_url"].startswith("https://storage.yandexcloud.net/tochno-st-catalog/")
        assert len(meta["years"]) >= 2
        for territory in data["territories"].values():
            series = territory["indicators"][key]["series"]
            assert territory["indicators"][key]["latest_value"] is None or series[str(territory["indicators"][key]["latest_year"])] is not None
            assert all(value is None or isinstance(value, (int, float)) for value in series.values())
    assert data["metadata"]["indicators"]["average_wage"]["slice_filters"] == {"indicator_period": "Январь-декабрь"}
    assert data["metadata"]["indicators"]["migration_growth"]["slice_filters"] == {
        "migr": "Миграция — всего", "grup_2": "Всего", "vozr": "Всего"}
