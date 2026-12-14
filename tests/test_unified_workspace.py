"""Cross-page contracts for GeoAtlas 4.0."""
import hashlib
from pathlib import Path

import geo_statistics


def test_legacy_time_atlas_uses_one_workspace(anon_client):
    direct = anon_client.get("/timeline?region=rostov&year=2022")
    integrated = anon_client.get("/analytics?tab=timeline&region=rostov&year=2022")
    assert direct.status_code == integrated.status_code == 200
    for page in [direct.text, integrated.text]:
        for element in ("tab-timeline", "tl-map-a", "hist-map", "an-territory", "cmp-t1", "an-rows"):
            assert page.count(f'id="{element}"') == 1
        assert page.count('src="/public/timeline.js"') == 1
        assert "<!-- timeline-panel -->" not in page


def test_statistics_revision_reaches_every_reader(anon_client, monkeypatch):
    seen = []
    original = geo_statistics.overlay

    def observe(bundle, indicator=None, version=None, metadata_only=False):
        seen.append((bundle["region"], version))
        return original(bundle, indicator, version, metadata_only)

    monkeypatch.setattr(geo_statistics, "overlay", observe)
    for endpoint in ("historical", "compare", "export/csv?mode=historical", "export/csv?mode=compare"):
        seen.clear()
        join = "&" if "?" in endpoint else "?"
        response = anon_client.get(
            "/api/analytics/" + endpoint + join + "version=23&region=rostov&indicator=population_avg"
            "&year=2023&items=rostov:60601000,krasnodar:03701000"
        )
        assert response.status_code == 200
        regions = ["rostov", "krasnodar"] if "compare" in endpoint else ["rostov"]
        assert seen == [(region, 23) for region in regions]


def test_both_maps_reference_current_duel_client():
    root = Path(__file__).resolve().parents[1]
    source = (root / "quiz.js").read_bytes().replace(b"\r\n", b"\n")
    version = hashlib.sha256(source).hexdigest()[:12]
    for region in ("rostov", "krasnodar"):
        html = (root / "public/maps" / f"{region}_quiz_map.html").read_text(encoding="utf-8")
        assert html.count(f'/quiz.js?v={version}"') == 1
    assert b"generateExamToken" not in source and b"exam-token-display" not in source
