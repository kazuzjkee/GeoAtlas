"""Independent controls and CC BY statistical imports. All writes use a disposable DB."""
from pathlib import Path

import numpy as np
from PIL import Image
from pyproj import Geod
import pytest

import db
import geo_statistics as stats
import sentinel_core
import server
import studio_core
import terrain
import terrain_contours
import terrain_metrics
import timeline_core
from statistics_table import parse

ROOT = Path(__file__).resolve().parents[1]


def test_spatial_reference_controls():
    a, b = (44.6, 38.05), (44.65, 38.10)
    ring = [a, (a[0], b[1]), b, (b[0], a[1])]
    geod = Geod(ellps="WGS84")
    ref_area, ref_length = geod.polygon_area_perimeter(*zip(*[(lon, lat) for lat, lon in ring]))
    area, perimeter = terrain_contours.geodesic_polygon_area_m2_and_perimeter_m(ring)
    assert area == pytest.approx(abs(ref_area), rel=2e-5)
    assert perimeter == pytest.approx(ref_length, abs=0.01)
    ref_distance = geod.inv(a[1], a[0], b[1], b[0])[2]
    assert terrain_contours.geodesic_distance_and_azimuth(*a, *b)[0] == pytest.approx(ref_distance, abs=0.01)
    assert terrain.distance_m(*a, *b) == pytest.approx(ref_distance, rel=0.001)


def test_intersection_with_geodesic_check(client):
    coords = [[38.05, 44.6], [38.10, 44.6], [38.1, 44.65], [38.05, 44.65], [38.05, 44.6]]
    result = client.post("/api/laboratory/spatial/analyze", json={
        "region": "krasnodar", "geometry": {"type": "Polygon", "coordinates": [coords]}})
    assert result.status_code == 200
    report = result.json()
    area = Geod(ellps="WGS84").polygon_area_perimeter(*zip(*coords))[0] / 1e6
    parts = report["intersected_municipalities"]
    assert {p["oktmo"] for p in parts} == {"03708000", "03601000"}
    assert sum(p["intersection_area_km2"] for p in parts) == pytest.approx(area, abs=0.002)
    assert report["area_km2"] == pytest.approx(area, abs=0.001)


def test_height_profile_and_morphometry(monkeypatch):
    import io
    tile = io.BytesIO()
    Image.new("RGBA", (256, 256), (128, 123, 128, 255)).save(tile, "PNG")
    monkeypatch.setattr(terrain, "tile", lambda *a: tile.getvalue())
    profile = terrain.profile("rostov", (47, 39), (47.01, 39.01), 11)
    assert profile["min_m"] == profile["max_m"] == 123.5
    assert profile["samples"][-1]["distance_m"] == profile["length_m"]
    dem = np.tile(np.arange(7), (7, 1))
    assert terrain_metrics.compute_morphometry(dem, 1, 1)["slope"][3, 3] == pytest.approx(45, abs=1e-5)


def test_indices_classes_and_demographic_changes():
    index = sentinel_core.index(np.array([.6, 0, 1]), np.array([.2, 0, 1]), np.array([True, True, False]))
    assert index[0] == pytest.approx(.5, abs=1e-6)
    assert np.isnan(index[1:]).all()
    zone = sentinel_core.summarize(np.array([.2, .8, np.nan]), 400, np.array([1., .5, 1.]))
    assert zone["mean"] == pytest.approx(.4, abs=1e-6)
    assert zone["valid_area_m2"] == 600
    assert studio_core.classify([0, 1, None, 2, 3, 4], "equal", 2) == [0, 2, 4]
    assert timeline_core.change(100, 90, "population_avg") == {"absolute": -10, "relative": -10}
    assert timeline_core.change(0, 90, "population_avg")["relative"] is None
    row = server._load_analytics_region_bundle("rostov")["territories"]["60601000"]["indicators"]
    val = lambda k: row[k]["series"]["2023"]
    assert val("natural_growth") == val("births") - val("deaths")


@pytest.mark.parametrize("region,total", [("rostov", 55), ("krasnodar", 44)])
def test_real_import(tmp_path, monkeypatch, region, total, client):
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "academic.db"))
    monkeypatch.setattr(db, "DATA_DIR", str(tmp_path))
    db.init_db()
    files = [ROOT / "docs/imports/mun-demography" / f"{region}.{ext}" for ext in ("csv", "xlsx")]
    tables = [parse(f.read_bytes(), f.name, stats.Options())[1] for f in files]
    codes = ("birth_per_1000", "death_per_1000", "migration_per_1000")
    def numbers(rows):
        return [(r["oktmo"], r["year"], *(float(r[c]) for c in codes)) for _, r in rows]
    assert numbers(tables[0]) == numbers(tables[1])
    assert len(tables[0]) == 2 * total
    cfg = stats.Config(region=region, title="Коэффициенты демографии", id_col="oktmo", year_col="year",
        indicators=[dict(code=code, field=code, name=name, unit="‰", kind="relative", category="Демография",
                         precision=3, comparable=True, signed=code.startswith("migration"),
                         methodology="Коэффициент исходной таблицы × 1000")
                    for code, name in zip(codes, ["Рождаемость", "Смертность", "Миграционный прирост"])],
        source=dict(name="Росстат", author="Если быть точным", dataset="Демографические показатели МО России",
                    url="https://tochno.st/datasets/mun_demography", received="2026-12-12",
                    period="2022–2023", version="v20261126", license="CC BY 4.0", rights=True,
                    terms="С указанием авторства и изменений", limitations="Ретроспективный пересчёт населения"))
    f = files[int(region == "krasnodar")]
    result = client.post("/api/admin/statistics/import", files={"file": (f.name, f.read_bytes())},
                         data={"config": cfg.model_dump_json()}).json()
    assert result["errors"] == result["warnings"] == 0
    assert result["observations"] == total * 6
    assert client.post(f"/api/admin/statistics/{result['version']}/publish?revision=0").status_code == 200
    for code in codes:
        key = f"stat_{result['dataset']}_{code}"
        series = client.get(f"/api/timeline/series?region={region}&indicator={key}").json()
        assert series["coverage"] == {"2022": total, "2023": total}
        assert series["metadata"]["unit"] == "‰"
        actual = {row["oktmo"]: row["series"] for row in series["territories"]}
        for _, row in tables[0]:
            assert float(row[code]) == actual[row["oktmo"]][row["year"]]
