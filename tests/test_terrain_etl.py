"""Opt-in checks against cached source COGs and built private MBTiles."""

import json
import os
from pathlib import Path

import pytest

import terrain


CACHE = os.environ.get("GEOATLAS_DEM_CACHE")
ARCHIVES = os.environ.get("GEOATLAS_DEM_ARCHIVES")
pytestmark = pytest.mark.skipif(not CACHE or not ARCHIVES,
                                reason="Set GEOATLAS_DEM_CACHE and GEOATLAS_DEM_ARCHIVES")
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def use_isolated_terrain_archives(monkeypatch):
    if ARCHIVES:
        monkeypatch.setenv("GEOATLAS_DATA_DIR", ARCHIVES)


@pytest.mark.parametrize("region,points", [
    ("rostov", [(47.01, 40.01), (47.2, 40.3)]),
    ("krasnodar", [(44.8649528, 38.1578189), (44.4618046, 39.741048), (43.8, 40.2)]),
])
def test_web_heights_match_source_with_resampling_tolerance(region, points):
    rasterio = pytest.importorskip("rasterio")
    meta = terrain.metadata(region)
    assert meta and meta["maxzoom"] == 11
    assert meta["source_sha256"] != "{}"
    for lat, lon in points:
        name = f"Copernicus_DSM_COG_10_N{int(lat):02d}_00_E{int(lon):03d}_00_DEM"
        source = Path(CACHE) / f"{name}.tif"
        assert source.is_file()
        with rasterio.open(source) as image:
            raw = float(next(image.sample([(lon, lat)]))[0])
        web = terrain.point(region, lat, lon, 11)
        assert web is not None
        assert abs(raw - web) < 5, (region, lat, lon, raw, web)


@pytest.mark.parametrize("region", ["rostov", "krasnodar"])
def test_archive_covers_verified_administrative_centers(region):
    metadata = json.loads((ROOT / "public" / "maps" / f"{region}_meta.json").read_text(encoding="utf-8"))
    centers = metadata["EMBEDDED_CENTERS"]
    assert centers
    gaps = [item["name"] for item in centers if terrain.point(region, item["lat"], item["lon"], 11) is None]
    assert not gaps, gaps
