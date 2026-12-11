"""Render the public landing previews from the same municipal boundaries as main.py."""

from pathlib import Path
import geopandas as gpd
from PIL import Image, ImageDraw


ROOT = Path(__file__).resolve().parents[1]
REGIONS = {
    "rostov": ROOT / "Py_Geo/shape/rostov/raion.shp",
    "krasnodar": ROOT / "Py_Geo/shape/krasnodar/boundary-3857.shp",
}
COLORS = ("#c3d6c5", "#b0cbbf", "#d2dec8", "#a9c5b8", "#c5d5b6")


def build() -> None:
    for slug, source in REGIONS.items():
        areas = gpd.read_file(source).to_crs(3857)
        xmin, ymin, xmax, ymax = areas.total_bounds
        width, height = 1200, 440
        scale = min(width * .86 / (xmax - xmin), height * .86 / (ymax - ymin))
        center_x, center_y = (xmin + xmax) / 2, (ymin + ymax) / 2
        point = lambda xy: (round(width / 2 + (xy[0] - center_x) * scale),
                            round(height / 2 - (xy[1] - center_y) * scale))
        image = Image.new("RGB", (width, height), "#e8efeb")
        draw = ImageDraw.Draw(image)
        for index, geom in enumerate(areas.geometry):
            polygons = geom.geoms if geom.geom_type == "MultiPolygon" else [geom]
            for polygon in polygons:
                draw.polygon([point(xy) for xy in polygon.exterior.coords],
                             fill=COLORS[index % len(COLORS)], outline="#f7faf6", width=2)
                for hole in polygon.interiors:
                    draw.polygon([point(xy) for xy in hole.coords], fill="#e8efeb")
        image.save(ROOT / f"public/images/{slug}-region-preview.webp", "WEBP", quality=82, method=6)
        print(f"{slug}: {len(areas)} municipal boundaries")


if __name__ == "__main__":
    build()
