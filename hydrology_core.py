"""Topology and measurements for documented HydroSHEDS v1 source identifiers.

This module has no raster ETL dependency and never treats modeled flow as discharge.
"""

from __future__ import annotations

from collections import defaultdict
from math import pi, sqrt
from typing import Mapping


def validate_links(next_down: Mapping[int, int]) -> None:
    """Reject dangling links and cycles before a clipped network is exported."""
    identifiers = set(next_down)
    dangling = {down for down in next_down.values() if down and down not in identifiers}
    if dangling:
        raise ValueError(f"Downstream IDs absent from source: {sorted(dangling)[:5]}")
    states: dict[int, int] = {}
    for start in identifiers:
        if states.get(start) == 2:
            continue
        current = start
        chain: list[int] = []
        while current and states.get(current) != 2:
            if states.get(current) == 1:
                raise ValueError(f"Cycle in river/basin network at {current}")
            states[current] = 1
            chain.append(current)
            current = next_down[current]
        for item in chain:
            states[item] = 2


def upstream_closure(targets: set[int], next_down: Mapping[int, int], *, limit: int = 1_000_000) -> set[int]:
    """Return complete upstream topology including selected downstream objects."""
    if not targets <= next_down.keys():
        raise ValueError("Unknown network target")
    upstream: dict[int, list[int]] = defaultdict(list)
    for item, down in next_down.items():
        if down:
            upstream[down].append(item)
    result = set(targets)
    pending = list(targets)
    while pending:
        for item in upstream[pending.pop()]:
            if item not in result:
                result.add(item)
                pending.append(item)
                if len(result) > limit:
                    raise ValueError("Network query exceeds permitted size")
    return result


def downstream_chain(start: int, next_down: Mapping[int, int], *, limit: int = 10_000) -> list[int]:
    if start not in next_down:
        raise ValueError("Unknown network target")
    result: list[int] = []
    seen: set[int] = set()
    current = start
    while current:
        if current in seen or len(result) >= limit:
            raise ValueError("Invalid or oversized downstream chain")
        result.append(current)
        seen.add(current)
        current = next_down[current]
        if current and current not in next_down:
            raise ValueError("Incomplete downstream chain")
    return result


def stream_density(total_length_km: float | None, area_km2: float | None) -> float | None:
    """Kilometers of a specified river product per square kilometer of watershed."""
    if total_length_km is None or area_km2 is None or area_km2 <= 0 or total_length_km < 0:
        return None
    return total_length_km / area_km2


def compactness(perimeter_km: float | None, area_km2: float | None) -> float | None:
    """Gravelius coefficient, P/(2 sqrt(pi A)); null for invalid polygons."""
    if perimeter_km is None or area_km2 is None or perimeter_km <= 0 or area_km2 <= 0:
        return None
    return perimeter_km / (2 * sqrt(pi * area_km2))


def profile_summary(samples: list[dict]) -> dict:
    """Describe a surface DSM profile without inventing values in NoData gaps."""
    valid = [item for item in samples if item.get("elevation_m") is not None]
    length = samples[-1]["distance_m"] if samples else 0.0
    fall = valid[0]["elevation_m"] - valid[-1]["elevation_m"] if len(valid) >= 2 else None
    return {"length_m": length, "nodata_count": len(samples) - len(valid),
            "min_m": min((item["elevation_m"] for item in valid), default=None),
            "max_m": max((item["elevation_m"] for item in valid), default=None),
            "surface_fall_m": fall,
            "mean_surface_slope_m_per_km": fall / (length / 1000) if fall is not None and length > 0 else None}
