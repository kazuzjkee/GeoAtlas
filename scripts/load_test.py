"""Reproducible local load test for GeoAtlas (10, 25, 50 concurrent virtual users)."""
from __future__ import annotations

import argparse
import json
import math
import statistics
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

ANALYZE_PAYLOAD = json.dumps({
    "region": "rostov",
    "geometry": {
        "type": "Polygon",
        "coordinates": [[[39.65, 47.15], [39.85, 47.15], [39.85, 47.30], [39.65, 47.30], [39.65, 47.15]]],
    },
}).encode("utf-8")


def _percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, max(0, int(math.ceil((pct / 100.0) * len(sorted_vals))) - 1))
    return round(sorted_vals[idx], 1)


def _hit_regular(base_url: str) -> tuple[bool, float]:
    t0 = time.perf_counter()
    try:
        for path in ("/api/health", "/api/methodology", "/api/terrain/rostov/metadata"):
            with urllib.request.urlopen(base_url + path, timeout=10) as r:
                if r.status != 200:
                    return False, (time.perf_counter() - t0) * 1000.0
                r.read()
        return True, (time.perf_counter() - t0) * 1000.0
    except Exception:
        return False, (time.perf_counter() - t0) * 1000.0


def _hit_heavy(base_url: str) -> tuple[bool, float]:
    t0 = time.perf_counter()
    try:
        req = urllib.request.Request(
            base_url + "/api/laboratory/spatial/analyze",
            data=ANALYZE_PAYLOAD,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as r:
            if r.status != 200:
                return False, (time.perf_counter() - t0) * 1000.0
            r.read()
        return True, (time.perf_counter() - t0) * 1000.0
    except Exception:
        return False, (time.perf_counter() - t0) * 1000.0


def run_stage(base_url: str, concurrency: int, mode: str) -> dict:
    fn = _hit_heavy if mode == "heavy" else _hit_regular
    latencies: list[float] = []
    errors = 0
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futs = [pool.submit(fn, base_url) for _ in range(concurrency)]
        for fut in as_completed(futs):
            ok, ms = fut.result()
            latencies.append(ms)
            if not ok:
                errors += 1
    latencies.sort()
    return {
        "concurrency": concurrency,
        "mode": mode,
        "requests": len(latencies),
        "errors": errors,
        "error_rate_pct": round(100.0 * errors / max(1, len(latencies)), 2),
        "avg_ms": round(statistics.mean(latencies), 1) if latencies else 0.0,
        "p50_ms": _percentile(latencies, 50),
        "p95_ms": _percentile(latencies, 95),
        "p99_ms": _percentile(latencies, 99),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8780")
    args = parser.parse_args()
    results = []
    for c in (10, 25, 50):
        results.append(run_stage(args.url, c, "regular"))
    for c in (10, 25):
        results.append(run_stage(args.url, c, "heavy"))
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
