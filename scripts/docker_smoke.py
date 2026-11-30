"""Run the production image against disposable storage and inspect its real HTTP API."""

from __future__ import annotations

import json
import struct
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import uuid


def docker(*args: str, check: bool = True) -> str:
    result = subprocess.run(["docker", *args], capture_output=True, text=True)
    output = (result.stdout + result.stderr).strip()
    if check and result.returncode:
        raise RuntimeError(f"docker {' '.join(args)} failed ({result.returncode}):\n{output}")
    return output


def wait_for_health(container: str, url: str) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        state = docker("inspect", "--format", "{{.State.Status}}", container)
        if state != "running":
            raise RuntimeError(f"Container stopped before health check: {state}")
        try:
            with urllib.request.urlopen(url + "/api/health", timeout=3) as response:
                payload = json.load(response)
                if response.status == 200 and payload == {"status": "ok"}:
                    return
                raise RuntimeError(f"Unexpected health response: {response.status} {payload}")
        except (OSError, urllib.error.URLError):
            time.sleep(1)
    raise TimeoutError("Uvicorn did not pass /api/health within 60 seconds")


def main(image: str) -> None:
    suffix = uuid.uuid4().hex[:12]
    container = "geoatlas_smoke_" + suffix
    volume = "geoatlas_smoke_data_" + suffix
    volume_created = False
    container_created = False
    passed = False
    try:
        platform = docker("image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", image)
        print(f"Image platform: {platform}", flush=True)
        if platform != "linux/amd64":
            raise RuntimeError(f"Unexpected image platform: {platform}")

        docker("volume", "create", volume)
        volume_created = True
        docker(
            "run", "--detach", "--name", container,
            "--mount", f"type=volume,src={volume},dst=/app/data",
            "--publish", "127.0.0.1::8000", image,
        )
        container_created = True
        binding = docker("port", container, "8000/tcp").splitlines()[0]
        url = "http://127.0.0.1:" + binding.rsplit(":", 1)[1]
        wait_for_health(container, url)

        import_check = """
import numpy as np
import worldcover
from numpy._core import _multiarray_umath
baseline = {str(feature).upper() for feature in _multiarray_umath.__cpu_baseline__}
forbidden = {'X86_V2', 'SSE4_1', 'SSE4_2', 'SSE41', 'SSE42', 'SSSE3', 'POPCNT'}
assert not baseline.intersection(forbidden), f'Old x86-64 CPU incompatible with {baseline}'
assert worldcover.TILE_DB.is_file(), 'WorldCover MBTiles missing from image'
print(f'NumPy {np.__version__}; CPU baseline {sorted(baseline)}; worldcover import OK')
"""
        print(docker("exec", container, "python", "-c", import_check), flush=True)

        tile_url = url + "/api/analytics/land-cover/tiles/rostov/2021/6/39/22.png"
        with urllib.request.urlopen(tile_url, timeout=15) as response:
            tile = response.read()
            content_type = response.headers.get("Content-Type", "")
            if response.status != 200 or not content_type.startswith("image/png"):
                raise RuntimeError(f"Unexpected tile response: {response.status} {content_type}")
            if not tile.startswith(b"\x89PNG\r\n\x1a\n") or struct.unpack(">II", tile[16:24]) != (256, 256):
                raise RuntimeError("WorldCover tile is missing or transparent fallback was returned")
        print(f"Uvicorn health OK; WorldCover tile OK ({len(tile)} bytes)", flush=True)
        passed = True
    finally:
        if container_created:
            if not passed:
                print("Full container status and log:", file=sys.stderr, flush=True)
                print(docker("inspect", "--format", "{{json .State}}", container, check=False), file=sys.stderr)
                print(docker("logs", container, check=False), file=sys.stderr)
            docker("rm", "--force", container, check=False)
        if volume_created:
            docker("volume", "rm", volume, check=False)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except Exception:
        traceback.print_exc()
        sys.exit(1)
