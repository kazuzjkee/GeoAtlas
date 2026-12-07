"""Synthetic end-to-end check of the existing, provisional Shapefile importer."""

from io import BytesIO
from pathlib import Path
import zipfile

import geopandas as gpd
from shapely.geometry import Polygon


def test_upload_map_generates_real_html_from_synthetic_zip(client, tmp_path, monkeypatch):
    import main
    import server

    maps_dir = tmp_path / "maps"
    monkeypatch.setattr(main, "MAPS_DIR", str(maps_dir))
    monkeypatch.setattr(server, "MAPS_DIR", str(maps_dir))
    shp = tmp_path / "districts.shp"
    gpd.GeoDataFrame(
        {"NAME": ["Synthetic district"]},
        geometry=[Polygon([(38, 47), (38.2, 47), (38.2, 47.2), (38, 47.2)])],
        crs="EPSG:4326",
    ).to_file(shp, encoding="utf-8")
    archive = BytesIO()
    with zipfile.ZipFile(archive, "w") as out:
        for part in tmp_path.glob("districts.*"):
            out.write(part, part.name)

    try:
        response = client.post(
            "/api/upload-map",
            files={"file": ("synthetic.zip", archive.getvalue(), "application/zip")},
            data={"region_name": "Synthetic UX Test"},
        )
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["districts_count"] == 1
        html = (maps_dir / result["filename"]).read_text(encoding="utf-8")
        assert "Synthetic district" in html
        assert "leaflet" in html.lower()
        assert (maps_dir / f"{result['slug']}_meta.json").is_file()
        assert result["slug"] in server.REGIONS_INFO
    finally:
        server.REGIONS_INFO.pop("synthetic_ux_test", None)
