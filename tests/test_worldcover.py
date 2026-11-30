import csv
import io

import pytest
from PIL import Image


TILES = "/api/analytics/land-cover/tiles"
POINT = "/api/analytics/land-cover/point"
VERSIONS = [("2020", "v100"), ("2021", "v200")]


def rgba(response):
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    with Image.open(io.BytesIO(response.content)) as image:
        return image.convert("RGBA")


@pytest.mark.parametrize("year", ["2020", "2021"])
def test_same_tile_is_clipped_to_each_region(anon_client, year):
    # One z=6 tile straddles both regions. Both sampled locations are inside
    # both regions' bounding rectangles but each belongs to only one polygon.
    rostov = rgba(anon_client.get(f"{TILES}/rostov/{year}/6/39/22.png"))
    krasnodar = rgba(anon_client.get(f"{TILES}/krasnodar/{year}/6/39/22.png"))
    assert rostov.size == krasnodar.size == (256, 256)
    assert rostov.getpixel((32, 147))[3] == 255
    assert krasnodar.getpixel((32, 147))[3] == 0
    assert rostov.getpixel((26, 176))[3] == 0
    assert krasnodar.getpixel((26, 176))[3] == 255

    # Same region/year/z/x/y with a different class must not reuse an unfiltered tile.
    filtered = rgba(anon_client.get(f"{TILES}/rostov/{year}/6/39/22.png?class_id=40"))
    assert filtered.getpixel((32, 147)) == (240, 150, 255, 255)
    assert filtered.getpixel((26, 176))[3] == 0
    assert {pixel[:3] for _, pixel in filtered.getcolors(65536) if pixel[3]} == {(240, 150, 255)}
    outside = rgba(anon_client.get(f"{TILES}/rostov/{year}/6/0/0.png"))
    assert outside.getbbox() is None


@pytest.mark.parametrize("year,version", VERSIONS)
@pytest.mark.parametrize(("region", "other", "lat", "lon"), [
    ("rostov", "krasnodar", 46.74, 40.1),
    ("krasnodar", "rostov", 46.31, 39.95),
])
def test_point_requires_region_and_reports_native_sampling(anon_client, year, version, region, other, lat, lon):
    params = {"region": region, "year": year, "lat": lat, "lon": lon}
    response = anon_client.get(POINT, params=params)
    assert response.status_code == 200
    point = response.json()
    assert point["has_data"] and point["class_id"]
    assert point["region"] == region
    assert point["version"] == version
    assert point["source_resolution_m"] == 10
    assert point["sample_zoom"] == 11
    assert 50 < point["sample_resolution_m"] < 56
    assert point["resampling"] == "nearest"
    assert anon_client.get(POINT, params={**params, "class_id": point["class_id"]}).json()["has_data"]
    assert not anon_client.get(POINT, params={**params, "class_id": 100}).json()["has_data"]

    for outside in ({"region": other}, {"lat": 55.75, "lon": 37.61}):
        result = anon_client.get(POINT, params={**params, **outside})
        assert result.status_code == 200
        assert result.json()["has_data"] is False
        assert result.json()["class_id"] is None

    metadata = anon_client.get("/api/analytics/land-cover", params={"region": region}).json()["raster"]
    assert metadata["source_resolution_m"] == 10
    assert metadata["min_native_zoom"] == 6
    assert metadata["point_sample_zoom"] == metadata["max_native_zoom"] == point["sample_zoom"]
    assert metadata["resampling"] == "nearest"
    assert metadata["native_pixel_size_m"][0] <= point["sample_resolution_m"] <= metadata["native_pixel_size_m"][1]


@pytest.mark.parametrize("url,status", [
    (f"{TILES}/unknown/2021/6/39/22.png", 400),
    (f"{TILES}/rostov/2022/6/39/22.png", 400),
    (f"{TILES}/rostov/2021/6/39/22.png?class_id=123", 400),
    (f"{TILES}/rostov/2021/6/64/22.png", 400),
    (f"{POINT}?region=unknown&lat=47&lon=39.4", 400),
    (f"{POINT}?lat=47&lon=39.4", 422),
    (f"{POINT}?region=rostov&lat=nan&lon=39.4", 400),
])
def test_worldcover_validates_requests(anon_client, url, status):
    assert anon_client.get(url).status_code == status


def test_worldcover_csv_identifies_aggregation_and_exports_all_requested_classes(anon_client):
    response = anon_client.get("/api/analytics/export/csv", params={
        "mode": "land_cover", "region": "krasnodar", "year": "2020", "class_id": "all",
    })
    assert response.status_code == 200
    assert "land_cover_municipal_krasnodar" in response.headers["Content-Disposition"]
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig")), delimiter=";"))
    assert {row["Тип данных"] for row in rows} == {"Агрегированная муниципальная статистика"}
    assert {row["Год"] for row in rows} == {"2020"}
    assert len({row["Показатель / Класс земного покрова"] for row in rows}) == 11
    assert len(rows) == 44 * 11
    assert all(row["Знаменатель доли, км²"] and row["Валидное покрытие, км²"] for row in rows)
    assert all(row["NoData, км²"] != "" and row["Площадь территории, км²"] for row in rows)
