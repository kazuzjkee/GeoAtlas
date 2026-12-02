"""Terrarium encoding, private archive and terrain API regression tests."""

import io
import hashlib
import math
import sqlite3

import pytest
from PIL import Image

import terrain
from scripts import build_terrain
from scripts.build_terrain import terrarium_decode, terrarium_encode


@pytest.mark.parametrize("height", [-200.25, -0.5, 0, 123.75, 1200.125])
def test_terrarium_roundtrip_including_negative_heights(height):
    assert abs(terrarium_decode(*terrarium_encode(height)) - height) <= 1 / 256


@pytest.fixture
def terrain_archive(tmp_path, monkeypatch):
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(tmp_path))
    path = tmp_path / "terrain" / "rostov.mbtiles"
    path.parent.mkdir()
    latitude, longitude, zoom = 47.0, 40.0, 6
    fx = (longitude + 180) / 360 * (1 << zoom)
    fy = (1 - math.asinh(math.tan(math.radians(latitude))) / math.pi) / 2 * (1 << zoom)
    x, y = math.floor(fx), math.floor(fy)
    red, green, blue = terrarium_encode(127.5)
    image = Image.new("RGBA", (256, 256), (red, green, blue, 255))
    image.putpixel((0, 0), (0, 0, 0, 0))
    payload = io.BytesIO()
    image.save(payload, format="PNG")
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE metadata(name TEXT PRIMARY KEY, value TEXT)")
        db.execute("CREATE TABLE tiles(zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB)")
        db.executemany("INSERT INTO metadata VALUES (?,?)", [
            ("region", "rostov"), ("encoding", "terrarium"), ("minzoom", "6"),
            ("maxzoom", "6"), ("source", "Copernicus DEM GLO-30 Public"),
            ("notice", "Copernicus derivative attribution"),
        ])
        db.execute("INSERT INTO tiles VALUES (?,?,?,?)", (zoom, x, (1 << zoom) - 1 - y, payload.getvalue()))
    return latitude, longitude, zoom, x, y


def test_terrain_api_tile_point_profile_and_nodata(anon_client, terrain_archive):
    lat, lon, zoom, x, y = terrain_archive
    metadata = anon_client.get("/api/terrain/rostov/metadata")
    assert metadata.status_code == 200
    assert metadata.json()["source_resolution"].startswith("1 arc-second")
    assert metadata.json()["version"]
    tile = anon_client.get(f"/api/terrain/rostov/tiles/{zoom}/{x}/{y}.png")
    assert tile.status_code == 200 and tile.headers["content-type"] == "image/png"
    hypsometric = anon_client.get(f"/api/terrain/rostov/hypsometric/{zoom}/{x}/{y}.png")
    assert hypsometric.status_code == 200
    with Image.open(io.BytesIO(hypsometric.content)) as colored:
        assert colored.convert("RGBA").getpixel((0, 0))[3] == 0
        assert colored.convert("RGBA").getpixel((1, 1))[:3] != terrarium_encode(127.5)
    point = anon_client.get(f"/api/terrain/rostov/point?lat={lat}&lon={lon}")
    assert point.status_code == 200
    assert point.json()["elevation_m"] == 127.5
    assert point.json()["sample_zoom"] == 6
    assert point.json()["sample_resolution_m"] > 100
    outside = anon_client.get("/api/terrain/rostov/point?lat=0&lon=0")
    assert outside.status_code == 200 and outside.json()["nodata"] is True
    profile = anon_client.get(
        f"/api/terrain/rostov/profile?start_lat={lat}&start_lon={lon}&end_lat={lat + 0.001}&end_lon={lon + 0.001}"
    )
    assert profile.status_code == 200
    assert profile.json()["samples"] and profile.json()["range_m"] == 0
    assert profile.json()["sample_step_m"] >= 0


def test_terrain_api_validates_region_and_coordinates(anon_client, terrain_archive):
    assert anon_client.get("/api/terrain/unknown/metadata").status_code == 400
    assert anon_client.get("/api/terrain/krasnodar/metadata").status_code == 503
    assert anon_client.get("/api/terrain/rostov/tiles/6/64/0.png").status_code == 400
    assert anon_client.get("/api/terrain/rostov/point?lat=91&lon=40").status_code == 400
    assert anon_client.get("/api/terrain/rostov/profile?start_lat=0&start_lon=0&end_lat=90&end_lon=90").status_code == 400


def test_source_download_retries_truncated_response_and_preserves_checksum(tmp_path, monkeypatch):
    payload = b"valid COG bytes"
    calls = {"get": 0}

    class Response(io.BytesIO):
        def __init__(self, content):
            super().__init__(content)
            self.headers = {"Content-Length": str(len(payload)), "ETag": '"' + hashlib.md5(payload).hexdigest() + '"'}

    def fake_urlopen(request, timeout):
        if getattr(request, "method", None) == "HEAD":
            return Response(b"")
        calls["get"] += 1
        return Response(payload[:4] if calls["get"] == 1 else payload)

    monkeypatch.setattr(build_terrain, "urlopen", fake_urlopen)
    monkeypatch.setattr(build_terrain.time, "sleep", lambda seconds: None)
    destination = tmp_path / "source.tif"
    digest = build_terrain._download("https://example.test/source.tif", destination)
    assert calls["get"] == 2
    assert destination.read_bytes() == payload
    assert digest == hashlib.sha256(payload).hexdigest()
    assert build_terrain._download("https://example.test/source.tif", destination) == digest
    assert calls["get"] == 2
