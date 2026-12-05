"""A tiny synthetic asset tests the API; real pilot pixels are checked opt-in."""

import hashlib
from io import BytesIO

import numpy as np
import pytest
from PIL import Image
from pyproj import Transformer

import sentinel_runtime as runtime


def test_catalog_and_missing_asset(anon_client, monkeypatch, tmp_path):
    monkeypatch.setenv("GEOATLAS_SENTINEL_DIR", str(tmp_path))
    runtime._load_verified.cache_clear()
    catalog = anon_client.get("/api/remote-sensing/catalog")
    assert catalog.status_code == 200
    assert catalog.json()["regions"]["rostov"]["spring"]["available"] is False
    assert anon_client.get("/remote-sensing").status_code == 200
    assert anon_client.get("/api/remote-sensing/image?region=rostov&period=spring&mode=ndvi").status_code == 503
    assert anon_client.get("/api/remote-sensing/image?region=russia&period=spring&mode=ndvi").status_code == 400


def test_verified_numeric_asset_point_mask_difference_and_export(anon_client, monkeypatch, tmp_path):
    original = runtime.MANIFEST
    lon, lat = 39.75, 47.18
    x, y = Transformer.from_crs(4326, 32637, always_xy=True).transform(lon, lat)
    transform = [20, 0, x - 10, 0, -20, y + 10]
    manifests = {}
    for period, value in (("spring", .2), ("summer", .5)):
        arrays = {name: np.full((2, 2), .3, np.float32) for name in
                  ("blue", "green", "red", "nir", "swir16", "swir22", "ndvi", "ndwi", "ndbi", "mndwi", "ndmi")}
        arrays["ndvi"][:] = value
        arrays["ndvi"][0, 1] = np.nan
        arrays["scl"] = np.full((2, 2), 4, np.uint8)
        arrays["region_mask"] = np.array([[1, 1], [0, 1]], np.uint8)
        path = tmp_path / f"rostov_{period}.npz"
        np.savez_compressed(path, **arrays)
        manifests[period] = {"filename": path.name, "size_bytes": path.stat().st_size,
                             "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                             "scene_id": f"S2_TEST_{period}",
                             "date": f"2025-05-04T00:00:00Z" if period == "spring" else "2025-08-19T00:00:00Z",
                             "grid": {"crs": "EPSG:32637", "transform": transform,
                                      "width": 2, "height": 2, "pixel_size_m": 20}}
    monkeypatch.setattr(runtime, "MANIFEST", {**original, "regions": {"rostov": manifests}})
    monkeypatch.setenv("GEOATLAS_SENTINEL_DIR", str(tmp_path))
    runtime._load_verified.cache_clear()
    params = f"region=rostov&period=spring&index=ndvi&lon={lon}&lat={lat}"
    point = anon_client.get("/api/remote-sensing/point?" + params)
    assert point.status_code == 200 and point.json()["value"] == pytest.approx(.2)
    outside = anon_client.get("/api/remote-sensing/point?region=rostov&period=spring&index=ndvi&lon=0&lat=0")
    assert outside.json()["value"] is None and outside.json()["status"] == "NoData"
    assert anon_client.get("/api/remote-sensing/point?" + params.replace("ndvi", "fake")).status_code == 400
    png = anon_client.get("/api/remote-sensing/image?region=rostov&period=spring&mode=ndvi")
    assert png.status_code == 200
    pixels = np.array(Image.open(BytesIO(png.content)).convert("RGBA"))
    assert pixels[0, 0, 3] == 255 and pixels[0, 1, 3] == 0 and pixels[1, 0, 3] == 0
    comparison = anon_client.get("/api/remote-sensing/comparison?region=rostov&first=spring&second=summer&index=ndvi")
    assert comparison.json()["joint_valid_pixels"] == 2
    diff = anon_client.get("/api/remote-sensing/difference?region=rostov&first=spring&second=summer&index=ndvi")
    assert diff.status_code == 200 and diff.headers["content-type"] == "image/png"
    inverse = Transformer.from_crs(32637, 4326, always_xy=True)
    corners = [inverse.transform(px, py) for px, py in
               ((x - 10, y + 10), (x + 30, y + 10), (x + 30, y - 10),
                (x - 10, y - 10), (x - 10, y + 10))]
    body = {"region": "rostov", "period": "spring", "index": "ndvi",
            "geometry": {"type": "Polygon", "coordinates": [corners]}}
    zonal = anon_client.post("/api/remote-sensing/polygon", json=body)
    assert zonal.status_code == 200
    assert zonal.json()["mean"] == pytest.approx(.2)
    assert zonal.json()["valid_area_m2"] == pytest.approx(400)
    assert zonal.json()["total_area_m2"] == pytest.approx(800)
    assert zonal.json()["manifest_version"] == original["version"]
    body["geometry"] = {"type": "Point", "coordinates": [lon, lat]}
    assert anon_client.post("/api/remote-sensing/polygon", json=body).status_code == 400
    body["geometry"] = {"type": "Polygon", "coordinates": [[lon, lat]]}
    assert anon_client.post("/api/remote-sensing/polygon", json=body).status_code == 400
    path = tmp_path / "rostov_summer.npz"
    path.write_bytes(b"x" * path.stat().st_size)
    runtime._hash_matches.cache_clear()
    assert anon_client.get("/api/remote-sensing/catalog").json()["regions"]["rostov"]["summer"]["available"] is False
    assert anon_client.get("/api/remote-sensing/image?region=rostov&period=summer&mode=ndvi").status_code == 503
    runtime._load_verified.cache_clear()
