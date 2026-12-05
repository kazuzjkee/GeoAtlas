"""Reproducible load test for GeoAtlas (individual endpoints + sustained mixed scenario with CPU/RAM)."""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import subprocess
import sys
import time
from typing import Any

import httpx

SAMPLE_POLY = {
    "type": "Polygon",
    "coordinates": [[
        [39.68, 47.20], [39.75, 47.20], [39.75, 47.26], [39.68, 47.26], [39.68, 47.20]
    ]],
}
SAMPLE_POINT = {"type": "Point", "coordinates": [39.713, 47.222]}


def _pct(vals: list[float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 2)


def _sample_process_metrics(pid: int | None) -> tuple[float | None, float | None]:
    """Return (cpu_seconds_total, rss_mb) for target PID using psutil or Windows/proc fallback."""
    if pid is None:
        return None, None
    try:
        import psutil
        proc = psutil.Process(pid)
        t = proc.cpu_times()
        return float(t.user + t.system), float(proc.memory_info().rss) / (1024 * 1024)
    except Exception:
        pass
    if os.name == "nt":
        try:
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command",
                 f"$p=Get-Process -Id {int(pid)} -ErrorAction SilentlyContinue; if($p){{\"$($p.CPU)|$($p.WorkingSet64)\"}}"],
                text=True, timeout=3,
            ).strip()
            if "|" in out:
                cpu_s, ws_b = out.split("|", 1)
                return float(cpu_s.replace(",", ".")), float(ws_b) / (1024 * 1024)
        except Exception:
            pass
    return None, None


async def _hit(client: httpx.AsyncClient, method: str, path: str, payload: Any = None) -> tuple[str, float, bool]:
    t0 = time.perf_counter()
    try:
        if method == "POST":
            r = await client.post(path, json=payload)
        else:
            r = await client.get(path)
        ok = r.status_code == 200
    except Exception:
        ok = False
    return path, (time.perf_counter() - t0) * 1000.0, ok


async def run_sustained_mixed(
    base_url: str, concurrency: int, duration_s: float, server_pid: int | None
) -> dict[str, Any]:
    """Run a sustained mixed workload (normal + heavy endpoints) and collect per-endpoint metrics + CPU/RAM."""
    limits = httpx.Limits(max_connections=max(concurrency * 2, 100), max_keepalive_connections=concurrency)
    per_endpoint: dict[str, list[float]] = {}
    errors = 0
    total = 0
    ram_samples: list[float] = []
    cpu_start, _ = _sample_process_metrics(server_pid)
    t_start = time.perf_counter()
    deadline = t_start + duration_s

    async with httpx.AsyncClient(base_url=base_url, timeout=30.0, limits=limits) as client:
        async def worker(wid: int) -> None:
            nonlocal errors, total
            step = wid
            while time.perf_counter() < deadline:
                mod = step % 12
                if mod < 3:
                    path, lat, ok = await _hit(client, "GET", "/")
                elif mod < 5:
                    path, lat, ok = await _hit(client, "GET", "/api/methodology")
                elif mod < 7:
                    path, lat, ok = await _hit(client, "GET", "/analytics")
                elif mod < 9:
                    path, lat, ok = await _hit(client, "GET", "/api/atlases")
                elif mod == 9:
                    path, lat, ok = await _hit(client, "GET", "/atlases")
                elif mod == 10:
                    path, lat, ok = await _hit(client, "POST", "/api/laboratory/spatial/buffer",
                                               {"geometry": SAMPLE_POINT, "radius_m": 2500})
                else:
                    path, lat, ok = await _hit(client, "POST", "/api/laboratory/spatial/analyze",
                                               {"region": "rostov", "geometry": SAMPLE_POLY})
                per_endpoint.setdefault(path, []).append(lat)
                total += 1
                if not ok:
                    errors += 1
                step += 1

        async def sampler() -> None:
            while time.perf_counter() < deadline:
                _, ram = _sample_process_metrics(server_pid)
                if ram is not None:
                    ram_samples.append(ram)
                await asyncio.sleep(0.5)

        await asyncio.gather(*(worker(i) for i in range(concurrency)), sampler())

    elapsed = max(0.001, time.perf_counter() - t_start)
    cpu_end, ram_end = _sample_process_metrics(server_pid)
    if ram_end is not None:
        ram_samples.append(ram_end)
    cpu_pct = None
    if cpu_start is not None and cpu_end is not None:
        cpu_pct = round(100.0 * max(0.0, cpu_end - cpu_start) / elapsed, 1)

    all_lats = [v for vals in per_endpoint.values() for v in vals]
    endpoints_summary = {
        ep: {
            "requests": len(vals),
            "avg_ms": round(statistics.mean(vals), 2),
            "p50_ms": _pct(vals, 50),
            "p95_ms": _pct(vals, 95),
            "p99_ms": _pct(vals, 99),
        }
        for ep, vals in sorted(per_endpoint.items())
    }
    return {
        "concurrency": concurrency,
        "duration_s": round(elapsed, 2),
        "total_requests": total,
        "rps": round(total / elapsed, 2),
        "errors": errors,
        "error_rate_pct": round(100.0 * errors / max(1, total), 2),
        "p50_ms": _pct(all_lats, 50),
        "p95_ms": _pct(all_lats, 95),
        "p99_ms": _pct(all_lats, 99),
        "cpu_pct": cpu_pct,
        "ram_peak_mb": round(max(ram_samples), 1) if ram_samples else None,
        "endpoints": endpoints_summary,
    }


def _resolve_server_pid(base_url: str, fallback_pid: int | None) -> int | None:
    """Resolve the actual listening server PID on Windows from base_url port."""
    if os.name == "nt":
        try:
            port = int(base_url.rstrip("/").split(":")[-1].split("/")[0])
            out = subprocess.check_output(
                ["powershell", "-NoProfile", "-Command",
                 f"(Get-NetTCPConnection -LocalPort {port} -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1).OwningProcess"],
                text=True, timeout=3,
            ).strip()
            if out.isdigit() and int(out) > 0:
                return int(out)
        except Exception:
            pass
    return fallback_pid


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--users", default="10,25,50")
    parser.add_argument("--duration", type=float, default=8.0)
    parser.add_argument("--pid", type=int, default=None)
    args = parser.parse_args()
    levels = [int(x.strip()) for x in args.users.split(",") if x.strip()]
    server_pid = _resolve_server_pid(args.base_url, args.pid)

    results = []
    for n in levels:
        results.append(asyncio.run(run_sustained_mixed(args.base_url, n, args.duration, server_pid)))
    print(json.dumps({"mixed_sustained": results}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
