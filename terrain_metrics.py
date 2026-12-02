"""Morphometric terrain algorithms (Horn 1981 slope/aspect, Riley TRI, local relief, TPI)
and deterministic physical-geography summaries. Pure NumPy, no heavy raster ETL dependencies."""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

SLOPE_BINS: List[Tuple[str, float, float]] = [
    ("0_5", 0.0, 5.0),
    ("5_15", 5.0, 15.0),
    ("15_25", 15.0, 25.0),
    ("25_35", 25.0, 35.0),
    ("35_plus", 35.0, float("inf")),
]

ASPECT_LABELS: List[str] = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
ASPECT_NAMES_RU: Dict[str, str] = {
    "N": "Север",
    "NE": "Северо-восток",
    "E": "Восток",
    "SE": "Юго-восток",
    "S": "Юг",
    "SW": "Юго-запад",
    "W": "Запад",
    "NW": "Северо-запад",
    "flat": "Плоские (<1°)",
}

ELEVATION_BINS: List[Tuple[str, float, float, str]] = [
    ("below_0", -float("inf"), 0.0, "< 0 м"),
    ("0_100", 0.0, 100.0, "0–100 м"),
    ("100_200", 100.0, 200.0, "100–200 м"),
    ("200_500", 200.0, 500.0, "200–500 м"),
    ("500_1000", 500.0, 1000.0, "500–1000 м"),
    ("1000_2000", 1000.0, 2000.0, "1000–2000 м"),
    ("2000_plus", 2000.0, float("inf"), "≥ 2000 м"),
]

FLAT_SLOPE_THRESHOLD_DEG = 1.0
LOCAL_RELIEF_WINDOW = 5  # 5x5 pixels (~150x150 m at 30 m grid)


def compute_morphometry(
    dem: np.ndarray,
    dx_m: float,
    dy_m: float,
    nodata_mask: Optional[np.ndarray] = None,
    flat_threshold_deg: float = FLAT_SLOPE_THRESHOLD_DEG,
) -> Dict[str, np.ndarray]:
    """Compute slope (deg), aspect (deg or -1 for flat), TRI (m), local relief 5x5 (m), and TPI (m).

    Edge pixels and any neighborhood containing NoData evaluate to NaN to avoid boundary artifacts.
    """
    if dx_m <= 0 or dy_m <= 0:
        raise ValueError("Grid spacing dx_m and dy_m must be positive metres")

    arr = np.asarray(dem, dtype=np.float64)
    invalid = ~np.isfinite(arr)
    if nodata_mask is not None:
        invalid = invalid | np.asarray(nodata_mask, dtype=bool)
    arr = np.where(invalid, np.nan, arr)

    rows, cols = arr.shape
    slope = np.full((rows, cols), np.nan, dtype=np.float32)
    aspect = np.full((rows, cols), np.nan, dtype=np.float32)
    tri = np.full((rows, cols), np.nan, dtype=np.float32)
    tpi = np.full((rows, cols), np.nan, dtype=np.float32)
    relief = np.full((rows, cols), np.nan, dtype=np.float32)

    if rows >= 3 and cols >= 3:
        nw = arr[:-2, :-2]
        n = arr[:-2, 1:-1]
        ne = arr[:-2, 2:]
        w = arr[1:-1, :-2]
        c = arr[1:-1, 1:-1]
        e = arr[1:-1, 2:]
        sw = arr[2:, :-2]
        s = arr[2:, 1:-1]
        se = arr[2:, 2:]

        valid_3x3 = (
            np.isfinite(nw) & np.isfinite(n) & np.isfinite(ne)
            & np.isfinite(w) & np.isfinite(c) & np.isfinite(e)
            & np.isfinite(sw) & np.isfinite(s) & np.isfinite(se)
        )

        # Horn (1981) 3x3 weighted finite differences in metres
        dz_dx = ((ne + 2.0 * e + se) - (nw + 2.0 * w + sw)) / (8.0 * float(dx_m))
        dz_dy = ((sw + 2.0 * s + se) - (nw + 2.0 * n + ne)) / (8.0 * float(dy_m))
        grad = np.hypot(dz_dx, dz_dy)
        slope_deg = np.degrees(np.arctan(grad))

        # Azimuth clockwise from North (0..360), -1.0 for flat (< flat_threshold_deg)
        az_deg = (np.degrees(np.arctan2(-dz_dx, dz_dy)) + 360.0) % 360.0
        az_deg = np.where(slope_deg < float(flat_threshold_deg), -1.0, az_deg)

        # Riley et al. (1999) Terrain Ruggedness Index: sqrt(sum((z_i - z_0)^2)) over 8 neighbors
        tri_val = np.sqrt(
            (nw - c) ** 2 + (n - c) ** 2 + (ne - c) ** 2
            + (w - c) ** 2 + (e - c) ** 2
            + (sw - c) ** 2 + (s - c) ** 2 + (se - c) ** 2
        )

        # Topographic Position Index: z_0 - mean(8 neighbors)
        tpi_val = c - (nw + n + ne + w + e + sw + s + se) / 8.0

        slope[1:-1, 1:-1] = np.where(valid_3x3, slope_deg, np.nan).astype(np.float32)
        aspect[1:-1, 1:-1] = np.where(valid_3x3, az_deg, np.nan).astype(np.float32)
        tri[1:-1, 1:-1] = np.where(valid_3x3, tri_val, np.nan).astype(np.float32)
        tpi[1:-1, 1:-1] = np.where(valid_3x3, tpi_val, np.nan).astype(np.float32)

    if rows >= LOCAL_RELIEF_WINDOW and cols >= LOCAL_RELIEF_WINDOW:
        win = np.lib.stride_tricks.sliding_window_view(arr, (LOCAL_RELIEF_WINDOW, LOCAL_RELIEF_WINDOW))
        valid_5x5 = np.all(np.isfinite(win), axis=(-2, -1))
        safe_win = np.where(valid_5x5[..., None, None], win, 0.0)
        rel_val = np.max(safe_win, axis=(-2, -1)) - np.min(safe_win, axis=(-2, -1))
        relief[2:-2, 2:-2] = np.where(valid_5x5, rel_val, np.nan).astype(np.float32)

    return {
        "slope": slope,
        "aspect": aspect,
        "tri": tri,
        "relief": relief,
        "tpi": tpi,
    }


def classify_aspect(az_deg: float) -> str:
    if az_deg < 0:
        return "flat"
    idx = int(((az_deg + 22.5) % 360.0) // 45.0)
    return ASPECT_LABELS[idx]


def build_deterministic_summary(
    name: str,
    stats: Dict[str, Any],
    region_stats: Optional[Dict[str, Any]] = None,
) -> List[str]:
    """Generate factual, rule-based geographical statements strictly from DEM/morphometric numbers."""
    lines: List[str] = []
    elev_min = stats.get("elev_min_m")
    elev_max = stats.get("elev_max_m")
    elev_range = stats.get("elev_range_m")
    elev_mean = stats.get("elev_mean_m")
    slope_mean = stats.get("slope_mean_deg")
    slope_bins = stats.get("slope_bins_pct") or {}
    aspect_bins = stats.get("aspect_bins_pct") or {}
    tri_mean = stats.get("tri_mean_m")

    if elev_min is not None and elev_max is not None and elev_range is not None:
        lines.append(
            f"Высотный диапазон территории составляет от {elev_min:.1f} м до {elev_max:.1f} м "
            f"(перепад {elev_range:.1f} м, средняя высота {elev_mean:.1f} м в системе EGM2008)."
        )

    if slope_mean is not None:
        gentle_pct = float(slope_bins.get("0_5", 0.0))
        steep_pct = float(slope_bins.get("15_25", 0.0)) + float(slope_bins.get("25_35", 0.0)) + float(slope_bins.get("35_plus", 0.0))
        if gentle_pct >= 80.0 and slope_mean < 3.0:
            character = "Преобладает слабонаклонный и равнинный рельеф"
        elif steep_pct >= 25.0 or slope_mean >= 10.0:
            character = "Выражен сильно расчленённый среднегорный или крутосклонный рельеф"
        else:
            character = "Характерен умеренно пересечённый и увалистый рельеф"
        lines.append(
            f"{character}: средний уклон составляет {slope_mean:.1f}°, "
            f"доля пологих участков (0–5°) — {gentle_pct:.1f}%."
        )

    if aspect_bins:
        non_flat = [(k, float(v)) for k, v in aspect_bins.items() if k != "flat"]
        flat_pct = float(aspect_bins.get("flat", 0.0))
        if flat_pct >= 50.0:
            lines.append(f"Значительную долю ({flat_pct:.1f}%) занимают плоские поверхности (уклон < 1°).")
        elif non_flat:
            top_dir, top_val = max(non_flat, key=lambda kv: kv[1])
            lines.append(
                f"Среди склоновых поверхностей наиболее распространена экспозиция «{ASPECT_NAMES_RU.get(top_dir, top_dir)}» ({top_val:.1f}%)."
            )

    if region_stats and elev_mean is not None and region_stats.get("elev_mean_m") is not None:
        reg_elev = float(region_stats["elev_mean_m"])
        diff_elev = elev_mean - reg_elev
        reg_slope = float(region_stats.get("slope_mean_deg") or 0.0)
        diff_slope = (slope_mean - reg_slope) if slope_mean is not None else 0.0
        elev_cmp = "выше" if diff_elev > 5 else "ниже" if diff_elev < -5 else "близка к"
        slope_cmp = "круче" if diff_slope > 0.5 else "положе" if diff_slope < -0.5 else "близка к"
        lines.append(
            f"По сравнению со среднерегиональными значениями (ср. высота {reg_elev:.1f} м, уклон {reg_slope:.1f}°) "
            f"территория {elev_cmp} среднего уровня ({diff_elev:+.1f} м) и {slope_cmp} по уклону ({diff_slope:+.1f}°)."
        )

    if tri_mean is not None:
        lines.append(f"Средний индекс неоднородности рельефа (TRI, 3×3) равен {tri_mean:.1f} м (данные DSM Copernicus GLO-30).")

    return lines
