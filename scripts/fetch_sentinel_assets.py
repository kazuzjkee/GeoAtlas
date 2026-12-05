"""Stage immutable, SHA-256 verified Sentinel pilot arrays from a GitHub Release."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import time
from urllib.request import Request, urlopen

BASE = Path(__file__).resolve().parents[1]
MANIFEST = BASE / "scripts" / "sentinel_manifest.json"


def verified(path: Path, size: int, digest: str) -> bool:
    if not path.is_file() or path.stat().st_size != size:
        return False
    current = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            current.update(block)
    return current.hexdigest() == digest


def stage(manifest_path: Path = MANIFEST, target_dir: Path = BASE / "geodata" / "sentinel",
          *, no_remote: bool = False) -> list[str]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    repository, tag = manifest["repository"], manifest["release_tag"]
    if repository != "kazuzjkee/GeoAtlas" or tag != "sentinel-v1":
        raise ValueError("Unrecognized satellite release")
    target_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for region, periods in manifest["regions"].items():
        for period, entry in periods.items():
            filename = entry["filename"]
            if filename != f"{region}_{period}.npz":
                raise ValueError("Invalid satellite asset name")
            destination = target_dir / filename
            if verified(destination, entry["size_bytes"], entry["sha256"]):
                results.append(f"{filename}: verified_existing")
                continue
            if no_remote:
                raise FileNotFoundError(filename)
            url = f"https://github.com/{repository}/releases/download/{tag}/{filename}"
            temporary = destination.with_suffix(".npz.partial")
            for attempt in range(3):
                try:
                    request = Request(url, headers={"User-Agent": "GeoAtlas-Sentinel-Fetcher/1.0"})
                    with urlopen(request, timeout=120) as response, temporary.open("wb") as output:
                        for block in iter(lambda: response.read(1024 * 1024), b""):
                            output.write(block)
                    if not verified(temporary, entry["size_bytes"], entry["sha256"]):
                        raise ValueError(f"Satellite asset checksum failed: {filename}")
                    os.replace(temporary, destination)
                    results.append(f"{filename}: downloaded")
                    break
                except Exception:
                    temporary.unlink(missing_ok=True)
                    if attempt == 2:
                        raise
                    time.sleep(2 ** attempt)
    (target_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--target-dir", type=Path, default=BASE / "geodata" / "sentinel")
    parser.add_argument("--no-remote", action="store_true")
    args = parser.parse_args()
    for result in stage(args.manifest, args.target_dir, no_remote=args.no_remote):
        print(result)
