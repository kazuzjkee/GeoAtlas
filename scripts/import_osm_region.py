"""Import regional OSM geometry from a pinned PBF and municipal configuration.

Inputs may be supplied as local paths or fetched once into a temporary cache.
No municipal center or OKTMO is inferred from geometry or settlement type.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import tempfile
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

import geopandas as gpd
from shapely.ops import unary_union

ROOT = Path(__file__).resolve().parents[1]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def materialize(path: Path | None, url: str, expected: str, cache: Path, name: str) -> Path:
    target = path or cache / name
    if not target.is_file():
        if path is not None:
            raise FileNotFoundError(target)
        cache.mkdir(parents=True, exist_ok=True)
        request = urllib.request.Request(url, headers={"User-Agent": "GeoAtlas regional import/1.0"})
        with urllib.request.urlopen(request, timeout=240) as response, target.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
    actual = sha256(target)
    if actual != expected:
        raise ValueError(f"{name} SHA-256 mismatch: {actual}; review source version")
    return target


def verify_reference(config: dict, archive: Path) -> None:
    """Check every code and name against independent Rosstat/BDMO observations."""
    expected = {m["oktmo"]: m["reference_name"] for m in config["municipalities"]}
    if len(expected) != len(config["municipalities"]):
        raise ValueError("Duplicate configured OKTMO")
    observed = {}
    with zipfile.ZipFile(archive) as source:
        members = [name for name in source.namelist() if name.lower().endswith(".csv")]
        if len(members) != 1:
            raise ValueError("Reference ZIP must contain one CSV")
        with source.open(members[0]) as raw:
            rows = csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8"), delimiter=";")
            for row in rows:
                if (row.get("region_name") != config["reference_region"] or
                        row.get("mun_level") != "Муниципальное образование верхнего уровня" or
                        row.get("year") != config["reference_year"]):
                    continue
                code = str(row.get("oktmo") or "")[:8]
                if code in config.get("reference_aggregate_codes", []):
                    continue
                recode = config.get("reference_recode", {}).get(code)
                if recode:
                    if not recode.get("source_url") or not recode.get("effective_date"):
                        raise ValueError(f"Unverified reference recode {code}")
                    code = recode["current_oktmo"]
                if code in observed:
                    raise ValueError(f"Duplicate reference OKTMO {code}")
                observed[code] = row.get("municipality") or ""
    if observed != expected:
        raise ValueError(f"Independent reference differs: {observed!r} != {expected!r}")


def overpass_url(config: dict) -> str:
    ids = [config["region_osm_id"], *(m["osm_id"] for m in config["municipalities"])]
    query = f"[out:json][timeout:180];relation(id:{','.join(map(str, ids))});out geom;"
    return "https://overpass-api.de/api/interpreter?" + urllib.parse.urlencode({"data": query})


def load_layers(config: dict, pbf: Path, relation_path: Path) -> dict[str, gpd.GeoDataFrame]:
    snapshot = json.loads(relation_path.read_text(encoding="utf-8"))
    relations = {str(item["id"]): item for item in snapshot.get("elements", [])
                 if item.get("type") == "relation"}
    polygons = gpd.read_file(pbf, layer="multipolygons", on_invalid="ignore")
    polygons["osm_id"] = polygons["osm_id"].astype(str)
    region_id = str(config["region_osm_id"])
    configured = config["municipalities"]
    ids = [str(m["osm_id"]) for m in configured]
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate municipal relation ID")
    by_id = polygons[polygons["osm_id"].isin([region_id, *ids])].set_index("osm_id", drop=False)
    if by_id.index.has_duplicates:
        raise ValueError("Duplicate configured boundary ID in PBF")
    if region_id not in by_id.index or region_id not in relations:
        raise ValueError("Missing region boundary or relation")
    region_row = by_id.loc[region_id]
    region_geom = region_row.geometry
    if region_row["admin_level"] != "4" or not region_geom.is_valid or region_geom.is_empty:
        raise ValueError("Invalid OSM region boundary")

    selected = by_id.reindex(ids)
    if selected.geometry.isna().any():
        raise ValueError("Municipal boundary missing from PBF")
    if any(selected["admin_level"] != "6") or any(selected["boundary"] != "administrative"):
        raise ValueError("Municipality is not an administrative level 6 boundary")
    if list(selected["name"]) != [m["name"] for m in configured]:
        raise ValueError("OSM municipality name differs from configuration")
    if not selected.geometry.is_valid.all() or selected.geometry.is_empty.any():
        raise ValueError("Invalid municipal geometry")

    equal_area = selected.to_crs("EPSG:6933")
    region_metric = gpd.GeoSeries([region_geom], crs="EPSG:4326").to_crs("EPSG:6933").iloc[0]
    if region_metric.symmetric_difference(unary_union(equal_area.geometry)).area > 1:
        raise ValueError("Municipal polygons do not cover the region")
    for pos, first in enumerate(equal_area.geometry):
        for second in equal_area.geometry.iloc[pos + 1:]:
            if first.intersection(second).area > 1:
                raise ValueError("Municipal polygons overlap")

    point_source = gpd.read_file(pbf, layer="points", on_invalid="ignore")
    point_source["osm_id"] = point_source["osm_id"].astype(str)
    points = point_source.set_index("osm_id", drop=False)
    centers = []
    for municipality in configured:
        relation_id = str(municipality["osm_id"])
        relation = relations.get(relation_id)
        if not relation or relation.get("tags", {}).get("admin_level") != "6":
            raise ValueError(f"Missing level 6 relation {relation_id}")
        linked = [str(member["ref"]) for member in relation.get("members", [])
                  if member.get("role") == "admin_centre" and member.get("type") == "node"]
        node_id = str(municipality["center_node_id"])
        if linked != [node_id] or node_id not in points.index:
            raise ValueError(f"Invalid admin_centre link for {relation_id}")
        point = points.loc[node_id]
        if point["name"] != municipality["center_name"] or not point.geometry.is_valid:
            raise ValueError(f"Center name or geometry differs for {relation_id}")
        if not selected.loc[relation_id].geometry.covers(point.geometry):
            if not municipality.get("center_outside_boundary_source_url"):
                raise ValueError(f"Unverified center outside municipality {relation_id}")
        centers.append({"NAME": point["name"], "NAME_RU": point["name"],
                        "OFFICIAL_S": "административный центр", "OSM_ID": node_id,
                        "municipality_oktmo": municipality["oktmo"], "geometry": point.geometry})

    municipalities = selected.copy()
    municipalities["NAME"] = [m["name"] for m in configured]
    municipalities["NAME_RU"] = municipalities["NAME"]
    municipalities["OSM_ID"] = ids
    municipalities["oktmo"] = [m["oktmo"] for m in configured]
    municipalities = municipalities[["NAME", "NAME_RU", "OSM_ID", "oktmo", "geometry"]].reset_index(drop=True)
    region = gpd.GeoDataFrame([{"NAME": config["title"], "OSM_ID": region_id,
                                "geometry": region_geom}], crs="EPSG:4326")
    center_layer = gpd.GeoDataFrame(centers, crs="EPSG:4326")

    river_source = gpd.read_file(pbf, layer="lines", on_invalid="ignore")
    rivers = river_source[river_source["waterway"].isin(["river", "stream", "canal"])].copy()
    rivers = gpd.clip(rivers, region_geom, keep_geom_type=True)
    rivers = rivers[rivers.geometry.notna() & rivers.geometry.is_valid & ~rivers.geometry.is_empty]
    rivers = rivers[["osm_id", "name", "waterway", "geometry"]].rename(
        columns={"osm_id": "OSM_ID", "name": "NAME"})
    rivers["NAME"] = rivers["NAME"].fillna("")
    rivers = rivers.dissolve(by="OSM_ID", as_index=False, aggfunc="first")

    water = polygons[polygons["natural"] == "water"].copy()
    water = gpd.clip(water, region_geom, keep_geom_type=True)
    water = water[water.geometry.notna() & water.geometry.is_valid & ~water.geometry.is_empty]
    water["OSM_ID"] = water["osm_id"].fillna(water["osm_way_id"]).astype(str)
    water = water[["OSM_ID", "name", "geometry"]].rename(columns={"name": "NAME"})
    water["NAME"] = water["NAME"].fillna("")
    water = water.dissolve(by="OSM_ID", as_index=False, aggfunc="first")
    return {"region": region, "municipalities": municipalities, "centers": center_layer,
            "rivers": rivers, "water_bodies": water}


def write_layers(config: dict, layers: dict, output: Path, inputs: dict[str, Path]) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    for name, layer in layers.items():
        layer.to_file(output / f"{name}.gpkg", driver="GPKG")
    municipalities = layers["municipalities"]
    neighbors = {}
    for _, first in municipalities.iterrows():
        neighbors[first["oktmo"]] = sorted(
            str(second["oktmo"]) for _, second in municipalities.iterrows()
            if second["oktmo"] != first["oktmo"]
            and first.geometry.boundary.intersection(second.geometry.boundary).length > 0
        )
    relations = json.loads(inputs["relations"].read_text(encoding="utf-8"))
    manifest = {
        "region": config["region"], "title": config["title"],
        "source_date": config["source_date"], "source_url": config["source_url"],
        "source_sha256": sha256(inputs["pbf"]),
        "relation_sha256": sha256(inputs["relations"]),
        "relation_osm_base": relations.get("osm3s", {}).get("timestamp_osm_base"),
        "reference_url": config["reference_url"],
        "reference_sha256": sha256(inputs["reference"]),
        "reference_year": config["reference_year"],
        "reference_recode": config.get("reference_recode", {}),
        "relation_source_url": config.get("relation_source_url", overpass_url(config)),
        "official_municipalities_url": config["official_municipalities_url"],
        "licenses": {"geometry": config["osm_license"], "reference": config["reference_license"]},
        "transformations": [
            "OSM relations and admin_centre links validated against pinned IDs",
            "municipal OKTMO and names validated against independent BDMO CSV",
            "hydrography clipped to exact region boundary in EPSG:4326",
            "geometry validity, union coverage and overlap checked in EPSG:6933",
        ],
        "counts": {name: len(layer) for name, layer in layers.items()},
        "neighbors_by_oktmo": neighbors,
    }
    (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                                          encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--pbf", type=Path)
    parser.add_argument("--relations-json", type=Path)
    parser.add_argument("--reference-zip", type=Path)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--cache-dir", type=Path)
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    if not config["region"].replace("_", "").isalnum():
        raise ValueError("Invalid region slug")
    cache = args.cache_dir or Path(tempfile.gettempdir()) / "geoatlas-region-cache" / config["region"]
    pbf = materialize(args.pbf, config["source_url"], config["source_sha256"], cache,
                      f"{config['region']}.osm.pbf")
    snapshot = config.get("relation_snapshot")
    relation_path = args.relations_json or (ROOT / snapshot if snapshot else None)
    relations = materialize(relation_path, overpass_url(config), config["relation_sha256"],
                            cache, f"{config['region']}-relations.json")
    reference = materialize(args.reference_zip, config["reference_url"], config["reference_sha256"],
                            cache, f"{config['region']}-reference.zip")
    verify_reference(config, reference)
    layers = load_layers(config, pbf, relations)
    output = args.output_dir or ROOT / "Py_Geo" / "shape" / config["region"]
    manifest = write_layers(config, layers, output,
                            {"pbf": pbf, "relations": relations, "reference": reference})
    print(json.dumps({"output": str(output), "counts": manifest["counts"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
