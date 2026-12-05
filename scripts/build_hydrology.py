"""Build a *private* HydroSHEDS v1 pilot from licensed local source archives.

The output is intentionally excluded from Git and Docker. HydroSHEDS redistribution
requires an end-user license review; running this ETL does not publish the data.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))

from hydrology_core import upstream_closure, validate_links  # noqa: E402


def digest(path: Path) -> str:
    sha = hashlib.sha256()
    with path.open("rb") as source:
        for part in iter(lambda: source.read(1024 * 1024), b""):
            sha.update(part)
    return sha.hexdigest()


def build(basins_path: Path, rivers_path: Path, output: Path) -> dict:
    import geopandas as gpd
    from pyproj import Transformer
    from shapely.geometry import mapping, shape
    from shapely.ops import transform, unary_union
    from shapely.validation import make_valid

    if not basins_path.is_file() or not rivers_path.is_file():
        raise FileNotFoundError("Supply local HydroBASINS level 6 and HydroRIVERS v1 shapefiles")
    with gzip.open(BASE / "public/maps/worldcover_boundaries.json.gz", "rt", encoding="utf-8") as source:
        boundaries = json.load(source)
    if boundaries.get("crs") != "EPSG:3857":
        raise ValueError("Unexpected GeoAtlas boundary CRS")
    transformer = Transformer.from_crs(3857, 4326, always_xy=True).transform
    regions = {name: transform(transformer, shape(geometry)) for name, geometry in boundaries["regions"].items()
               if name in ("rostov", "krasnodar")}

    basins = gpd.read_file(basins_path)
    if str(basins.crs).upper() not in ("EPSG:4326", "GEOGCS[\"WGS 84\"") and basins.crs.to_epsg() != 4326:
        raise ValueError("HydroBASINS source is not WGS84")
    basin_ids = [int(value) for value in basins.HYBAS_ID]
    if len(basin_ids) != len(set(basin_ids)):
        raise ValueError("Duplicated HydroBASINS polygons")
    basin_next = dict(zip(basin_ids, map(int, basins.NEXT_DOWN)))
    validate_links(basin_next)
    region_basin_ids: dict[str, list[int]] = {}
    selected_basin_ids: set[int] = set()
    for name, boundary in regions.items():
        seeds = set(int(value) for value in basins.loc[basins.intersects(boundary), "HYBAS_ID"])
        region_basin_ids[name] = sorted(seeds)
        selected_basin_ids.update(upstream_closure(seeds, basin_next))
    basins = basins[basins.HYBAS_ID.isin(selected_basin_ids)]
    repaired = 0
    max_area_change = 0.0
    def valid_polygon(geometry):
        nonlocal repaired, max_area_change
        if geometry.is_valid:
            return geometry
        fixed = make_valid(geometry)
        parts = [part for part in getattr(fixed, "geoms", [fixed]) if part.geom_type in ("Polygon", "MultiPolygon")]
        fixed = unary_union(parts)
        if fixed.is_empty or not fixed.is_valid:
            raise ValueError("Unrepairable HydroBASINS geometry")
        change = abs(fixed.area - geometry.area) / max(geometry.area, 1e-15)
        if change > 0.0001:
            raise ValueError(f"HydroBASINS repair changed polygon area by {change:.3%}")
        repaired += 1
        max_area_change = max(max_area_change, change)
        return fixed
    basins = basins.copy()
    basins.geometry = basins.geometry.map(valid_polygon)

    river_attributes = gpd.read_file(rivers_path, ignore_geometry=True)
    river_ids = [int(value) for value in river_attributes.HYRIV_ID]
    if len(river_ids) != len(set(river_ids)):
        raise ValueError("Duplicate HydroRIVERS IDs")
    river_next = dict(zip(river_ids, map(int, river_attributes.NEXT_DOWN)))
    validate_links(river_next)
    bounds = regions["rostov"].union(regions["krasnodar"]).bounds
    nearby = gpd.read_file(rivers_path, bbox=bounds)
    region_river_ids: dict[str, list[int]] = {}
    main_ids: set[int] = set()
    for name, boundary in regions.items():
        items = nearby[nearby.intersects(boundary)]
        region_river_ids[name] = sorted(int(value) for value in items.HYRIV_ID)
        main_ids.update(int(value) for value in items.MAIN_RIV)
    if not main_ids:
        raise ValueError("No river systems intersect the supported regions")
    # Selecting by the product's MAIN_RIV preserves all upstream/downstream reaches,
    # including parts outside regional borders; no geographic clipping occurs here.
    where = "MAIN_RIV IN (" + ",".join(str(value) for value in sorted(main_ids)) + ")"
    rivers = gpd.read_file(rivers_path, where=where)
    selected_river_ids = set(int(value) for value in rivers.HYRIV_ID)
    if not rivers.geometry.is_valid.all() or any(int(value) and int(value) not in selected_river_ids
                                                for value in rivers.NEXT_DOWN):
        raise ValueError("Selected river systems contain invalid geometry or broken topology")

    product = {
        "version": "hydro-local-v1", "public_distribution": False,
        "source": {"basins": "HydroBASINS v1.c standard level 6, Europe",
                   "rivers": "HydroRIVERS v1.0, Europe", "publisher": "WWF / HydroSHEDS",
                   "source_resolution": "15 arc-seconds (~500 m at equator)",
                   "basins_file_sha256": digest(basins_path), "rivers_file_sha256": digest(rivers_path),
                   "license": "HydroSHEDS v1 license; derivative redistribution requires review",
                   "attribution": "HydroSHEDS v1 © World Wildlife Fund, Inc. (2006–2022); Lehner et al. (2008); Lehner & Grill (2013)"},
        "regions": {name: {"basin_ids": ids, "river_ids": region_river_ids[name]}
                    for name, ids in region_basin_ids.items()},
        "basins": {}, "rivers": {},
    }
    for row in basins.itertuples():
        product["basins"][str(int(row.HYBAS_ID))] = {
            "id": int(row.HYBAS_ID), "next_down": int(row.NEXT_DOWN), "main_bas": int(row.MAIN_BAS),
            "pfaf_id": int(row.PFAF_ID), "sub_area_km2_source": float(row.SUB_AREA),
            "up_area_km2_source": float(row.UP_AREA), "geometry": mapping(row.geometry)}
    for row in rivers.itertuples():
        product["rivers"][str(int(row.HYRIV_ID))] = {
            "id": int(row.HYRIV_ID), "next_down": int(row.NEXT_DOWN), "main_riv": int(row.MAIN_RIV),
            "length_km_source": float(row.LENGTH_KM), "strahler_order_source": int(row.ORD_STRA),
            "hybas_l12": int(row.HYBAS_L12), "geometry": mapping(row.geometry)}
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".partial")
    with gzip.open(temporary, "wt", encoding="utf-8", compresslevel=6) as destination:
        json.dump(product, destination, ensure_ascii=False, separators=(",", ":"))
    temporary.replace(output)
    manifest = {"filename": output.name, "sha256": digest(output), "size_bytes": output.stat().st_size,
                "version": product["version"], "source": product["source"],
                "geometry_repairs": repaired, "max_relative_area_change": max_area_change,
                "counts": {"basins": len(product["basins"]), "rivers": len(product["rivers"]),
                           "regions": {name: {"basins": len(entry["basin_ids"]), "rivers": len(entry["river_ids"])}
                                       for name, entry in product["regions"].items()}}}
    output.with_suffix(".manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--basins", type=Path, required=True)
    parser.add_argument("--rivers", type=Path, required=True)
    parser.add_argument("--output", type=Path, default=BASE / "geodata/hydrology/hydro_local_v1.json.gz")
    args = parser.parse_args()
    print(json.dumps(build(args.basins, args.rivers, args.output), ensure_ascii=False, indent=2))
