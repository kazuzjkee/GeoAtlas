import json
from pathlib import Path

import server


BASE = Path(__file__).resolve().parents[1]


def test_public_home_counts_only_existing_enabled_material(anon_client, monkeypatch):
    overview = anon_client.get("/api/stats/overview")
    assert overview.status_code == 200
    data = overview.json()
    assert data["available_maps"] == 2
    assert data["municipal_passports"] == sum(
        len(json.loads((BASE / f"public/maps/{region}_passports.json").read_text(encoding="utf-8"))["territories"])
        for region in ("rostov", "krasnodar")
    )
    assert data["dictionary_terms"] == len(json.loads((BASE / "public/dictionary.json").read_text(encoding="utf-8"))["terms"])

    monkeypatch.setattr(server, "RUSSIA_MAP_ENABLED", True)
    assert anon_client.get("/api/stats/overview").json()["available_maps"] == 3


def test_home_does_not_present_simulated_metrics_as_measured(anon_client):
    html = anon_client.get("/").text
    assert "85+ субъектов" not in html
    assert "Стран масштабирования" not in html
    assert "100% Health" not in html
    assert "Anti-Cheat контроль" not in html
    assert "Расчётный ВРП территории" not in html
    assert "calcDynamicGrp" not in html
    assert "DEMO-0000-0000" not in html
    assert "Live GIS Health" not in html
    assert "Условный студент" not in html
