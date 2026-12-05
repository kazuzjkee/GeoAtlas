"""Build a bounded, reproducible 2025 Sentinel-2 L2A pilot from COG windows.

ETL dependencies (rasterio/pyproj) stay outside the production requirements.
The script never downloads a complete Sentinel archive and resumes completed scenes.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import sys

import numpy as np
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sentinel_core import BANDS, indices, reflectance  # noqa: E402

BASE = Path(__file__).resolve().parent
DEFAULT_CONFIG = BASE / "sentinel_pilot.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def stac_item(config: dict, scene_id: str, cache_dir: Path) -> dict:
    path = cache_dir / f"{scene_id}.json"
    if path.exists():
        item = json.loads(path.read_text(encoding="utf-8"))
    else:
        url = f"{config['source']}/collections/{config['collection']}/items/{scene_id}"
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        item = response.json()
        cache_dir.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8")
    if item.get("id") != scene_id or item.get("collection") != config["collection"]:
        raise ValueError(f"Unexpected STAC item: {scene_id}")
    return item


def grid(config: dict, region: dict):
    from pyproj import Transformer
    from rasterio.transform import from_origin

    x, y = Transformer.from_crs("EPSG:4326", config["grid_crs"], always_xy=True).transform(
        *region["center_lonlat"])
    size = config["pixel_size_m"]
    width, height = config["width"], config["height"]
    transform = from_origin(x - width * size / 2, y + height * size / 2, size, size)
    return transform


def region_mask(region_key: str, config: dict, affine) -> np.ndarray:
    from pyproj import Transformer
    from rasterio.features import rasterize
    from shapely.geometry import shape
    from shapely.ops import transform as transform_shape

    boundaries = BASE.parent / "public" / "maps" / "worldcover_boundaries.json.gz"
    with gzip.open(boundaries, "rt", encoding="utf-8") as source:
        catalog = json.load(source)
    to_grid = Transformer.from_crs(catalog["crs"], config["grid_crs"], always_xy=True).transform
    polygon = transform_shape(to_grid, shape(catalog["regions"][region_key]))
    return rasterize([(polygon, 1)], out_shape=(config["height"], config["width"]),
                     transform=affine, all_touched=False, dtype=np.uint8).astype(bool)


def save_arrays(target: Path, arrays: dict[str, np.ndarray]) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".npz.building")
    with temporary.open("wb") as stream:
        np.savez_compressed(stream, **arrays)
    with np.load(temporary, allow_pickle=False) as check:
        if set(check.files) != set(arrays) or check["ndvi"].shape != arrays["ndvi"].shape:
            raise RuntimeError("Generated numerical raster failed verification")
    os.replace(temporary, target)


def mask_arrays(arrays: dict[str, np.ndarray], mask: np.ndarray) -> dict[str, np.ndarray]:
    for name in (*BANDS, "ndvi", "ndwi", "ndbi", "mndwi", "ndmi"):
        arrays[name][~mask] = np.nan
    arrays["scl"][~mask] = 0
    arrays["region_mask"] = mask.astype(np.uint8)
    return arrays


def read_asset(asset: dict, config: dict, transform, *, categorical: bool,
               boa_offset_applied: bool) -> tuple[np.ndarray, dict]:
    import rasterio
    from rasterio.enums import Resampling
    from rasterio.vrt import WarpedVRT

    href = asset.get("href", "")
    if not href.startswith("https://sentinel-cogs.s3.us-west-2.amazonaws.com/") or not href.endswith(".tif"):
        raise ValueError("Unverified Sentinel COG host or format")
    bands = asset.get("raster:bands") or []
    if len(bands) != 1 or not categorical and ("scale" not in bands[0] or "offset" not in bands[0]):
        raise ValueError("STAC radiometric metadata is missing")
    meta = bands[0]
    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="YES", CPL_VSIL_CURL_ALLOWED_EXTENSIONS=".tif",
                      GDAL_HTTP_MAX_RETRY="3", GDAL_HTTP_RETRY_DELAY="1"):
        with rasterio.open(href) as source:
            with WarpedVRT(source, crs=config["grid_crs"], transform=transform,
                           width=config["width"], height=config["height"],
                           resampling=Resampling.nearest if categorical else Resampling.bilinear,
                           nodata=0) as vrt:
                raw = vrt.read(1, masked=True).filled(0)
    if categorical:
        return raw.astype(np.uint8), meta
    # Earth Search can retain -0.1 in raster:bands after the COG conversion
    # has already harmonized the DN. Use the scene-level flag, never both.
    effective_offset = 0.0 if boa_offset_applied else meta["offset"]
    return reflectance(raw, meta["scale"], effective_offset, meta.get("nodata", 0)), {
        **meta, "catalog_offset": meta["offset"], "effective_offset": effective_offset}


def build_one(config: dict, region_key: str, period: str, cache_dir: Path,
              out_dir: Path, existing: dict) -> dict:
    from pyproj import Transformer
    from rasterio.transform import array_bounds
    from shapely.geometry import box, shape
    from shapely.ops import transform as transform_shape

    region = config["regions"][region_key]
    scene_id = region["periods"][period]
    filename = f"{region_key}_{period}.npz"
    target = out_dir / filename
    previous = existing.get(region_key, {}).get(period)
    if previous and target.exists() and previous.get("sha256") == sha256(target):
        with np.load(target, allow_pickle=False) as content:
            if "region_mask" in content.files and previous.get("calculation_version") == 2:
                print(f"reuse {filename}")
                return previous
            arrays = {name: content[name] for name in content.files}
        mask = arrays.get("region_mask")
        if mask is None:
            mask = region_mask(region_key, config, grid(config, region))
        mask = mask.astype(bool)
        arrays.update(indices({name: arrays[name] for name in BANDS}, arrays["scl"]))
        save_arrays(target, mask_arrays(arrays, mask))
        valid = np.isfinite(arrays["ndvi"])
        return {**previous, "size_bytes": target.stat().st_size, "sha256": sha256(target),
                "local_valid_pct": round(float(valid.sum() / mask.sum() * 100), 3),
                "region_grid_pct": round(float(mask.mean() * 100), 3), "region_masked": True,
                "calculation_version": 2}
    item = stac_item(config, scene_id, cache_dir)
    offset_applied = item["properties"].get("earthsearch:boa_offset_applied")
    if offset_applied is not True:
        raise ValueError(f"BOA offset state is unverified for pilot scene: {scene_id}")
    affine = grid(config, region)
    bounds = array_bounds(config["height"], config["width"], affine)
    to_geo = Transformer.from_crs(config["grid_crs"], "EPSG:4326", always_xy=True).transform
    footprint = transform_shape(to_geo, box(*bounds))
    if not shape(item["geometry"]).covers(footprint):
        raise ValueError(f"Scene does not cover pilot grid: {scene_id}")
    if item["properties"].get("datetime", "")[:4] != "2025":
        raise ValueError("Pilot scene must be from 2025")
    arrays, band_meta = {}, {}
    for name in (*BANDS, "scl"):
        print(f"read {scene_id} {name}", flush=True)
        arrays[name], band_meta[name] = read_asset(item["assets"][name], config, affine,
                                                   categorical=name == "scl",
                                                   boa_offset_applied=offset_applied)
    arrays.update(indices({name: arrays[name] for name in BANDS}, arrays["scl"]))
    mask = region_mask(region_key, config, affine)
    mask_arrays(arrays, mask)
    save_arrays(target, arrays)
    valid = np.isfinite(arrays["ndvi"])
    west, south, east, north = bounds
    corners = [to_geo(west, north), to_geo(east, north), to_geo(east, south), to_geo(west, south)]
    return {"scene_id": scene_id, "date": item["properties"]["datetime"],
            "platform": item["properties"].get("platform"),
            "processing_baseline": item["properties"].get("s2:processing_baseline"),
            "boa_offset_applied": offset_applied,
            "scene_cloud_pct": item["properties"].get("eo:cloud_cover"),
            "local_valid_pct": round(float(valid.sum() / mask.sum() * 100), 3),
            "region_grid_pct": round(float(mask.mean() * 100), 3), "region_masked": True,
            "calculation_version": 2,
            "product_uri": item["properties"].get("s2:product_uri"),
            "filename": filename, "size_bytes": target.stat().st_size, "sha256": sha256(target),
            "grid": {"crs": config["grid_crs"], "transform": list(affine)[:6],
                     "width": config["width"], "height": config["height"],
                     "pixel_size_m": config["pixel_size_m"], "corners_lonlat": corners},
            "bands": {name: {"source_resolution_m": band_meta[name].get("spatial_resolution"),
                             "scale": band_meta[name].get("scale"),
                             "catalog_offset": band_meta[name].get("catalog_offset"),
                             "effective_offset": band_meta[name].get("effective_offset")}
                      for name in (*BANDS, "scl")}}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--region", choices=["rostov", "krasnodar", "both"], default="both")
    parser.add_argument("--period", choices=["spring", "summer", "autumn", "all"], default="all")
    parser.add_argument("--cache", type=Path, default=BASE.parent / "geodata" / "sentinel-cache")
    parser.add_argument("--output", type=Path, default=BASE.parent / "geodata" / "sentinel")
    args = parser.parse_args()
    config = json.loads(args.config.read_text(encoding="utf-8"))
    manifest_path = args.output / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {
        "version": config["version"], "collection": config["collection"], "catalog": config["source"],
        "repository": "kazuzjkee/GeoAtlas", "release_tag": "sentinel-v1",
        "license": "Copernicus Sentinel Data Terms and Conditions; attribution: Copernicus Sentinel data 2025",
        "method": "One real L2A acquisition per season, not a seasonal mosaic; SCL 2/4/5/6 valid; "
                  "STAC scale applied once; BOA offset already applied in these COGs according to the scene flag. "
                  "Bilinear spectral and nearest SCL resampling to a 20 m UTM pilot grid.",
        "regions": {}}
    if manifest["version"] not in {config["version"], "sentinel-pilot-2025-v2", "sentinel-pilot-2025-v3"}:
        raise ValueError("Incompatible output manifest version")
    manifest["version"] = config["version"]
    manifest["repository"] = "kazuzjkee/GeoAtlas"
    manifest["release_tag"] = "sentinel-v1"
    regions = config["regions"] if args.region == "both" else {args.region: config["regions"][args.region]}
    for region_key, region in regions.items():
        for period in region["periods"]:
            if args.period != "all" and args.period != period:
                continue
            result = build_one(config, region_key, period, args.cache, args.output,
                               manifest["regions"])
            manifest["regions"].setdefault(region_key, {})[period] = result
            args.output.mkdir(parents=True, exist_ok=True)
            temporary = manifest_path.with_suffix(".json.building")
            temporary.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temporary, manifest_path)
            print(f"complete {region_key}/{period}: {result['local_valid_pct']}% valid, "
                  f"{result['size_bytes']} bytes", flush=True)


if __name__ == "__main__":
    main()
