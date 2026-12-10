"""Rebuild the landing river overlay from the already published OSM river GeoJSON.

This is a visual derivative at exactly the same z8 crop as the DEM preview;
the authoritative hydrography and source files are never modified.
"""

from __future__ import annotations

import gzip
import json
import math
from pathlib import Path

from shapely.geometry import box, shape
from shapely.ops import transform


ROOT = Path(__file__).resolve().parents[1]
NAMES = {"Кубань", "Лаба", "Белая", "Мзымта"}
Z, X0, Y0 = 8, 156, 92
WIDTH, HEIGHT = 478, 512


def project(lon: float, lat: float, _z: float | None = None):
    lat = max(-85.05112878, min(85.05112878, lat))
    px = (lon + 180) / 360 * (2**Z * 256) - X0 * 256
    py = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * (2**Z * 256) - Y0 * 256
    return px, py


def main() -> None:
    sources = list((ROOT / "public" / "maps").glob("krasnodar_rivers_*.geojson.gz"))
    if len(sources) != 1:
        raise SystemExit("Expected one existing Krasnodar river resource")
    with gzip.open(sources[0], "rt", encoding="utf-8") as source:
        features = json.load(source)["features"]
    clip = box(0, 0, WIDTH, HEIGHT)
    paths = []
    for feature in features:
        if feature["properties"].get("clean_name") not in NAMES:
            continue
        geometry = transform(project, shape(feature["geometry"])).intersection(clip).simplify(0.7)
        lines = [geometry] if geometry.geom_type == "LineString" else getattr(geometry, "geoms", [])
        for line in lines:
            if line.geom_type != "LineString" or line.length < 2:
                continue
            coords = " ".join(("M" if i == 0 else "L") + f"{x:.1f},{y:.1f}"
                              for i, (x, y) in enumerate(line.coords))
            paths.append(f'<path d="{coords}"/>')
    if not paths:
        raise SystemExit("No named rivers intersect the DEM preview")
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" '
           f'role="img" aria-label="Реки Краснодарского края — данные OpenStreetMap">'
           '<g fill="none" stroke="#9ce5df" stroke-width="1.5" stroke-linecap="round" '
           'stroke-linejoin="round" opacity=".9">' + "".join(paths) + '</g></svg>')
    target = ROOT / "public" / "images" / "krasnodar-rivers-overlay.svg"
    target.write_text(svg, encoding="utf-8")
    print(f"{len(paths)} river paths, {target.stat().st_size} bytes")


if __name__ == "__main__":
    main()
