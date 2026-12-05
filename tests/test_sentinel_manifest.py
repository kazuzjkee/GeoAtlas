"""Frozen pilot metadata and asset hashes are part of the public API contract."""

import json
from pathlib import Path

from scripts.fetch_sentinel_assets import verified
from education_templates import TEMPLATES


def test_sentinel_manifest_metadata_and_reproducible_paths(tmp_path):
    manifest = json.loads((Path(__file__).parents[1] / "scripts/sentinel_manifest.json").read_text(encoding="utf-8"))
    assert manifest["release_tag"] == "sentinel-v1"
    assert manifest["license"].startswith("Copernicus Sentinel")
    assert set(manifest["regions"]) == {"rostov", "krasnodar"}
    for region, periods in manifest["regions"].items():
        assert set(periods) == {"spring", "summer", "autumn"}
        for period, entry in periods.items():
            assert entry["filename"] == f"{region}_{period}.npz"
            assert len(entry["sha256"]) == 64 and entry["size_bytes"] > 1_000_000
            assert entry["date"].startswith("2025-") and entry["scene_id"].startswith("S2")
            assert entry["boa_offset_applied"] is True
            assert entry["grid"]["pixel_size_m"] == 20
            assert entry["grid"]["width"] == entry["grid"]["height"] == 512
            assert entry["region_masked"] is True
    sample = tmp_path / "sample.npz"
    sample.write_bytes(b"not a satellite asset")
    assert not verified(sample, sample.stat().st_size, "0" * 64)


def test_education_pilot_templates_use_existing_assignment_types():
    templates = [item for item in TEMPLATES if item["id"].startswith("sentinel_")]
    assert len(templates) == 5
    assert all(item["kind"] == "laboratory" and item["region"] in {"rostov", "krasnodar"}
               and "sentinel" in item["layers"] for item in templates)
