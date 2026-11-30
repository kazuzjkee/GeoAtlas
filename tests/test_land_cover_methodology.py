import json
from pathlib import Path

import geodata_monitor
from scripts.build_land_cover import _class_shares


BASE = Path(__file__).resolve().parents[1]


def test_class_share_denominator_and_no_data_are_distinct():
    partial = _class_shares({10: 6.0, 20: 2.0}, 8.0)
    assert partial["10"] == {"area_km2": 6.0, "share_pct": 75.0}
    assert partial["20"] == {"area_km2": 2.0, "share_pct": 25.0}
    assert partial["30"] == {"area_km2": 0.0, "share_pct": 0.0}
    assert sum(item["share_pct"] for item in partial.values()) == 100.0

    absent = _class_shares({}, 0.0)
    assert all(item == {"area_km2": 0.0, "share_pct": None} for item in absent.values())


def test_zero_coverage_is_reported_as_missing_data_not_zero_share(tmp_path):
    source = json.loads((BASE / "public/maps/land_cover_summary.json").read_text(encoding="utf-8"))
    assert source["metadata"]["share_denominator"] == "valid_area_km2"
    assert all("changes_2020_2021" not in territory
               for region in source["regions"].values() for territory in region["territories"].values())
    territory = next(iter(source["regions"]["rostov"]["territories"].values()))
    year = territory["years"]["2020"]
    year["valid_area_km2"] = 0.0
    year["valid_coverage_pct"] = 0.0
    year["nodata_km2"] = territory["area_km2"]
    year["classes"] = _class_shares({}, 0.0)
    path = tmp_path / "public/maps/land_cover_summary.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
    entry = next(item for item in geodata_monitor.DATA_REGISTRY if item["id"] == "esa_worldcover_10m")
    result = geodata_monitor._validate_land_cover_json(entry, tmp_path)
    assert result["check_result"] == "warn"
    assert any("Полностью отсутствует валидное покрытие" in warning for warning in result["warnings"])
    assert not result["errors"]
