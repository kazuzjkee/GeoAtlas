"""Pure, missing-data-aware calculations for historical municipal series."""

from __future__ import annotations

import math
from typing import Iterable


SIGNED = {"natural_growth", "migration_growth"}
EXCLUDED_YEARS = {("rostov", "population_avg"): {2008, 2009},
                  ("rostov", "population_density"): {2008, 2009}}
ADDITIVE = {"population_avg", "births", "deaths", "migration_growth", "natural_growth",
            "agriculture_output", "housing_commissioned", "preschool_places", "preschool_pupils"}


def finite(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def change(a: object, b: object, indicator: str) -> dict[str, float | None]:
    first, last = finite(a), finite(b)
    if first is None or last is None:
        return {"absolute": None, "relative": None}
    absolute = last - first
    relative = 100 * absolute / first if first > 0 and indicator not in SIGNED else None
    return {"absolute": absolute, "relative": relative}


def breaks(values: Iterable[object], method: str = "equal", bins: int = 5) -> list[float]:
    numbers = sorted(v for raw in values if (v := finite(raw)) is not None)
    if not numbers:
        return []
    if method not in {"equal", "quantile"} or not 1 <= bins <= 9:
        raise ValueError("Invalid classification")
    if numbers[0] == numbers[-1]:
        return [numbers[0], numbers[-1]]
    if method == "equal":
        return [numbers[0] + (numbers[-1] - numbers[0]) * i / bins for i in range(bins + 1)]
    n = len(numbers)
    result = []
    for i in range(bins + 1):
        pos = (n - 1) * i / bins
        low = int(pos)
        weight = pos - low
        result.append(numbers[low] * (1 - weight) + numbers[min(low + 1, n - 1)] * weight)
    return result


def class_index(value: object, limits: list[float]) -> int | None:
    number = finite(value)
    if number is None or len(limits) < 2:
        return None
    return min(len(limits) - 2, next((i for i in range(len(limits) - 1) if number <= limits[i + 1]), len(limits) - 2))


def aggregate(rows: Iterable[dict], indicator: str, year: str) -> dict[str, float | None]:
    """Only sums and area-weighted density are supported; no generic mean."""
    rows = list(rows)
    if indicator == "population_density":
        population = 0.0
        area = 0.0
        for row in rows:
            value = finite((row.get("indicators", {}).get("population_avg") or {}).get("series", {}).get(year))
            size = finite(row.get("area_km2"))
            if value is None or size is None or size <= 0:
                return {"value": None, "coverage": 0, "total": len(rows)}
            population += value
            area += size
        return {"value": population / area if area else None, "coverage": len(rows), "total": len(rows)}
    if indicator not in ADDITIVE:
        return {"value": None, "coverage": 0, "total": len(rows)}
    values = [finite((row.get("indicators", {}).get(indicator) or {}).get("series", {}).get(year)) for row in rows]
    coverage = sum(value is not None for value in values)
    return {"value": sum(value for value in values if value is not None) if coverage == len(rows) else None,
            "coverage": coverage, "total": len(rows)}
