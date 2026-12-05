"""Numerical Sentinel-2 L2A operations. RGB renderings are never used as data."""

from __future__ import annotations

import numpy as np
from PIL import Image
import io

BANDS = ("blue", "green", "red", "nir", "swir16", "swir22")
INDEX_BANDS = {
    "ndvi": ("nir", "red"),
    "ndwi": ("green", "nir"),  # McFeeters open-water NDWI
    "ndbi": ("swir16", "nir"),
    "mndwi": ("green", "swir16"),
    "ndmi": ("nir", "swir16"),
}
VALID_SCL = np.array([2, 4, 5, 6], dtype=np.uint8)


def reflectance(dn: np.ndarray, scale: float, offset: float, nodata: int = 0) -> np.ndarray:
    """Apply STAC raster:bands scale/offset exactly once to raw COG digital numbers."""
    if not np.isfinite(scale) or scale <= 0 or not np.isfinite(offset):
        raise ValueError("Invalid radiometric scale or offset")
    raw = np.asarray(dn)
    values = raw.astype(np.float32) * np.float32(scale) + np.float32(offset)
    values[(raw == nodata) | ~np.isfinite(values)] = np.nan
    return values


def valid_mask(scl: np.ndarray, bands: dict[str, np.ndarray]) -> np.ndarray:
    """SCL excludes defects, cloud, shadow, cirrus and snow; zero is NoData."""
    mask = np.isin(scl, VALID_SCL)
    for band in bands.values():
        mask &= np.isfinite(band) & (band >= 0) & (band <= 1.5)
    return mask


def index(numerator_band: np.ndarray, denominator_band: np.ndarray,
          mask: np.ndarray, epsilon: float = 1e-6) -> np.ndarray:
    a = np.asarray(numerator_band, dtype=np.float32)
    b = np.asarray(denominator_band, dtype=np.float32)
    denominator = a + b
    valid = mask & np.isfinite(a) & np.isfinite(b) & (np.abs(denominator) > epsilon)
    result = np.full(a.shape, np.nan, dtype=np.float32)
    np.divide(a - b, denominator, out=result, where=valid)
    result[~valid | (result < -1) | (result > 1)] = np.nan
    return result


def indices(bands: dict[str, np.ndarray], scl: np.ndarray) -> dict[str, np.ndarray]:
    if set(BANDS) - bands.keys():
        raise ValueError("Missing spectral bands")
    return {name: index(bands[one], bands[two], valid_mask(scl, {one: bands[one], two: bands[two]}))
            for name, (one, two) in INDEX_BANDS.items()}


def paired_difference(first: np.ndarray, second: np.ndarray) -> tuple[np.ndarray, int]:
    if first.shape != second.shape:
        raise ValueError("Different grids cannot be compared")
    common = np.isfinite(first) & np.isfinite(second)
    difference = np.full(first.shape, np.nan, dtype=np.float32)
    np.subtract(second, first, out=difference, where=common)
    return difference, int(common.sum())


def summarize(values: np.ndarray, pixel_area_m2: float, weights: np.ndarray | None = None) -> dict:
    """Area-weighted summary on the numerical grid; boundary weights affect quantiles."""
    if pixel_area_m2 <= 0:
        raise ValueError("Invalid pixel area")
    array = np.asarray(values, dtype=np.float32)
    coverage = np.ones(array.shape, dtype=np.float32) if weights is None else np.asarray(weights, dtype=np.float32)
    if coverage.shape != array.shape or np.any((coverage < 0) | (coverage > 1)):
        raise ValueError("Invalid coverage weights")
    valid = np.isfinite(array) & (coverage > 0)
    total_area = float(coverage.sum(dtype=np.float64) * pixel_area_m2)
    valid_area = float(coverage[valid].sum(dtype=np.float64) * pixel_area_m2)
    edges = np.array([-1, 0, .2, .4, .6, .8, 1], dtype=np.float32)
    if not valid.any():
        return {"mean": None, "median": None, "p10": None, "p90": None,
                "valid_pixels": 0, "valid_area_m2": 0.0, "total_area_m2": total_area,
                "coverage_pct": 0.0, "distribution": [
                    {"from": float(lower), "to": float(upper), "area_m2": 0.0}
                    for lower, upper in zip(edges[:-1], edges[1:])]}
    sample = array[valid]
    sample_weights = coverage[valid]
    order = np.argsort(sample)
    ranked = sample[order]
    ranked_weights = sample_weights[order]
    positions = (np.cumsum(ranked_weights, dtype=np.float64) - ranked_weights / 2) / ranked_weights.sum()
    quantiles = np.interp([.1, .5, .9], positions, ranked)
    distribution = []
    for lower, upper in zip(edges[:-1], edges[1:]):
        selected = (sample >= lower) & (sample <= upper if upper == 1 else sample < upper)
        distribution.append({"from": float(lower), "to": float(upper),
                             "area_m2": float(sample_weights[selected].sum(dtype=np.float64) * pixel_area_m2)})
    return {"mean": float(np.average(sample, weights=coverage[valid])),
            "median": float(quantiles[1]), "p10": float(quantiles[0]),
            "p90": float(quantiles[2]), "valid_pixels": int(valid.sum()),
            "valid_area_m2": valid_area, "total_area_m2": total_area,
            "coverage_pct": valid_area / total_area * 100 if total_area else 0.0,
            "distribution": distribution}


def render_png(arrays: dict[str, np.ndarray], mode: str) -> bytes:
    """Fixed display scales; scientific calculations always use the arrays above."""
    if mode in {"natural", "false", "swir"}:
        channels = {"natural": ("red", "green", "blue"),
                    "false": ("nir", "red", "green"),
                    "swir": ("swir16", "nir", "red")}[mode]
        upper = {"natural": .35, "false": .55, "swir": .55}[mode]
        color = np.stack([np.sqrt(np.clip(arrays[name] / upper, 0, 1)) * 255
                          for name in channels], axis=-1)
        valid = np.logical_and.reduce([np.isfinite(arrays[name]) for name in channels])
    elif mode in INDEX_BANDS:
        values = arrays[mode]
        stops = np.array([-1, -.5, 0, .25, .5, .75, 1], dtype=np.float32)
        palette = np.array([[49, 54, 149], [69, 117, 180], [247, 247, 247],
                            [254, 224, 139], [145, 207, 96], [26, 152, 80], [0, 104, 55]],
                           dtype=np.uint8)
        color = np.stack([np.interp(np.nan_to_num(values, nan=0), stops, palette[:, c])
                          for c in range(3)], axis=-1)
        valid = np.isfinite(values)
    elif mode.startswith("difference:") and mode.split(":", 1)[1] in INDEX_BANDS:
        values = arrays[mode]
        stops = np.array([-.6, -.3, 0, .3, .6], dtype=np.float32)
        palette = np.array([[33, 102, 172], [146, 197, 222], [247, 247, 247],
                            [244, 165, 130], [178, 24, 43]], dtype=np.uint8)
        color = np.stack([np.interp(np.nan_to_num(values, nan=0), stops, palette[:, c])
                          for c in range(3)], axis=-1)
        valid = np.isfinite(values)
    else:
        raise ValueError("Unsupported render mode")
    valid &= arrays["region_mask"].astype(bool)
    rgba = np.empty((*valid.shape, 4), dtype=np.uint8)
    rgba[:, :, :3] = np.nan_to_num(color, nan=0).astype(np.uint8)
    rgba[:, :, 3] = valid.astype(np.uint8) * 255
    output = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(output, format="PNG", optimize=True)
    return output.getvalue()
