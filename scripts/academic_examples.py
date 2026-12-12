"""Run with python -m scripts.academic_examples, using existing DEM and Sentinel assets."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from pyproj import Geod


def results(tmp):
    import lab_engine
    import sentinel_core
    import sentinel_runtime
    import server
    import terrain
    import timeline_core

    bundle = server._load_analytics_region_bundle
    population = bundle("rostov")["territories"]["60601000"]["indicators"]["population_avg"]["series"]
    series = {y: population[y] for y in ("2022", "2023", "2024")}
    change = timeline_core.change(series["2022"], series["2024"], "population_avg")

    region = "krasnodar"
    ring = [[38.05, 44.60], [38.10, 44.60], [38.10, 44.65], [38.05, 44.65], [38.05, 44.60]]
    polygon = {"type": "Polygon", "coordinates": [ring]}
    # Exclude unrelated WorldCover. Only the installed DEM is required here.
    analysis = lab_engine.analyze_territory(region, polygon, bundle(region), tmp / "unused.mbtiles")
    zone = analysis["terrain"]
    if not zone.get("available"):
        raise RuntimeError("Install the project DEM before running this example")
    profile = terrain.profile(region, tuple(reversed(ring[0])), tuple(reversed(ring[2])), 11)
    n = len(profile.pop("samples"))
    geod = Geod(ellps="WGS84")
    area = geod.polygon_area_perimeter(*zip(*ring))[0] / 1e6
    distance = geod.inv(*ring[0], *ring[2])[2]

    scenes, layers, errors = [], [], []
    for period in ("spring", "summer"):
        meta, data = sentinel_runtime.load("rostov", period)
        scenes.append(meta["scene_id"])
        ndvi = data["ndvi"]
        valid = np.isfinite(ndvi)
        nir, red = (data[k][valid].astype(float) for k in ("nir", "red"))
        errors.append(float(np.max(np.abs((nir - red) / (nir + red) - ndvi[valid]))))
        layers.append(ndvi)
    delta, count = sentinel_core.paired_difference(*layers)
    paired = np.isfinite(delta)
    return {
        "population": dict(series=series, change=change),
        "terrain": dict(area_km2=analysis["area_km2"], geod_km2=area, geod_m=distance,
                        samples=n, profile=profile, mean_slope=zone["slope_mean_deg"],
                        mean_m=zone["elev_mean_m"], pixels=zone["valid_pixels"],
                        min_m=zone["elev_min_m"], max_m=zone["elev_max_m"],
                        parts={p["oktmo"]: p["intersection_area_km2"]
                               for p in analysis["intersected_municipalities"]}),
        "ndvi": dict(scenes=scenes, max_error=errors, valid=count, percentage=100 * count / delta.size,
                     means=[float(v[paired].mean(dtype=float)) for v in (*layers, delta)],
                     signs=[int(np.count_nonzero(test)) for test in (delta < 0, delta == 0, delta > 0)]),
    }


if __name__ == "__main__":
    with TemporaryDirectory(prefix="geoatlas-academic-") as directory:
        root = Path(directory)
        os.environ.update(GEOATLAS_DATA_DIR=str(root), DUEL_DATA_DIR=str(root / "duel"), ENVIRONMENT="development")
        os.environ.setdefault("GEOATLAS_SENTINEL_DIR", str(Path(__file__).resolve().parents[1] / "geodata/sentinel"))
        print(json.dumps(results(root), indent=2, ensure_ascii=False))
