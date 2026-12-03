"""Fetch, verify (SHA-256 + SQLite PRAGMA integrity_check), and stage immutable DEM MBTiles."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

BASE_DIR = Path(__file__).resolve().parents[1]
DEFAULT_MANIFEST = BASE_DIR / "scripts" / "terrain_manifest.json"
DEFAULT_TARGET_DIR = BASE_DIR / "geodata" / "terrain"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest().lower()


def verify_mbtiles(path: Path, expected_sha256: str | None = None, expected_size: int | None = None,
                   expected_region: str | None = None, expected_layer: str | None = None) -> tuple[bool, str]:
    if not path.is_file():
        return False, "missing"
    actual_size = path.stat().st_size
    if expected_size is not None and actual_size != int(expected_size):
        return False, f"size mismatch: {actual_size} != {expected_size}"
    if expected_sha256:
        actual_sha = file_sha256(path)
        if actual_sha != expected_sha256.lower():
            return False, f"sha256 mismatch: {actual_sha} != {expected_sha256}"
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
            ic = db.execute("PRAGMA integrity_check").fetchone()
            if not ic or str(ic[0]).lower() != "ok":
                return False, f"integrity_check failed: {ic}"
            meta = dict(db.execute("SELECT name, value FROM metadata").fetchall())
            enc = meta.get("encoding")
            if expected_layer in (None, "dem"):
                if enc != "terrarium":
                    return False, f"invalid encoding: {enc}"
            elif expected_layer == "contours":
                if enc != "mvt":
                    return False, f"invalid contour encoding: {enc}"
            elif enc not in ("quantized_uint8", "categorical_uint8", "terrarium"):
                return False, f"invalid derived encoding: {enc}"
            if expected_region and meta.get("region") != expected_region:
                return False, f"region mismatch: {meta.get('region')} != {expected_region}"
            cnt = db.execute("SELECT COUNT(*) FROM tiles").fetchone()[0]
            if int(cnt) <= 0:
                return False, "empty tiles table"
    except sqlite3.Error as exc:
        return False, f"sqlite error: {exc}"
    return True, "ok"


def download_with_resume(url: str, dest: Path, expected_size: int | None = None) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".partial")
    for attempt in range(4):
        try:
            req = Request(url, headers={"User-Agent": "GeoAtlas-Terrain-Fetcher/1.0"})
            with urlopen(req, timeout=180) as resp, tmp_path.open("wb") as out:
                while chunk := resp.read(1024 * 1024):
                    out.write(chunk)
            if expected_size is not None and tmp_path.stat().st_size != int(expected_size):
                raise OSError(f"Downloaded size {tmp_path.stat().st_size} != expected {expected_size}")
            tmp_path.replace(dest)
            return
        except (HTTPError, URLError, OSError) as exc:
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            if isinstance(exc, HTTPError) and exc.code == 404:
                raise
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)


def stage_assets(
    manifest_path: Path = DEFAULT_MANIFEST,
    target_dir: Path = DEFAULT_TARGET_DIR,
    cache_dirs: list[Path] | None = None,
    allow_remote: bool = True,
    optional: bool = False,
) -> list[dict]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    target_dir.mkdir(parents=True, exist_ok=True)

    candidates = list(cache_dirs or [])
    env_cache = os.environ.get("GEOATLAS_TERRAIN_CACHE", "").strip()
    if env_cache:
        candidates.append(Path(env_cache))
    candidates.append(Path(tempfile.gettempdir()) / "geoatlas-2-2-3-data" / "terrain")

    results: list[dict] = []
    for asset in manifest.get("assets", []):
        filename = asset["filename"]
        dest = target_dir / filename
        sha = asset.get("sha256")
        size = asset.get("size_bytes")
        region = asset.get("region")
        layer = asset.get("layer")

        ok, reason = verify_mbtiles(dest, expected_sha256=sha, expected_size=size, expected_region=region, expected_layer=layer)
        if ok:
            results.append({"filename": filename, "status": "verified_existing", "sha256": sha})
            continue

        copied = False
        for cdir in candidates:
            src = cdir / filename
            src_ok, _ = verify_mbtiles(src, expected_sha256=sha, expected_size=size, expected_region=region, expected_layer=layer)
            if src_ok:
                tmp_copy = dest.with_suffix(dest.suffix + ".partial")
                shutil.copy2(src, tmp_copy)
                tmp_copy.replace(dest)
                copied = True
                results.append({"filename": filename, "status": "copied_from_cache", "sha256": sha})
                break
        if copied:
            continue

        if allow_remote and asset.get("url"):
            try:
                download_with_resume(asset["url"], dest, expected_size=size)
                dl_ok, dl_reason = verify_mbtiles(dest, expected_sha256=sha, expected_size=size, expected_region=region, expected_layer=layer)
                if not dl_ok:
                    dest.unlink(missing_ok=True)
                    raise RuntimeError(f"Verification failed for {filename}: {dl_reason}")
                results.append({"filename": filename, "status": "downloaded", "sha256": sha})
                continue
            except Exception as exc:
                if not optional:
                    raise RuntimeError(f"Failed to fetch {filename} from {asset['url']}: {exc}") from exc
                results.append({"filename": filename, "status": "missing_optional", "reason": str(exc)})
                continue

        if not optional:
            raise RuntimeError(f"Terrain asset {filename} unavailable in {target_dir} ({reason})")
        results.append({"filename": filename, "status": "missing_optional", "reason": reason})

    staged_manifest = target_dir / "manifest.json"
    staged_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return results


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch and verify GeoAtlas DEM MBTiles assets.")
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--target-dir", type=Path, default=DEFAULT_TARGET_DIR)
    parser.add_argument("--cache-dir", type=Path, action="append", default=[])
    parser.add_argument("--no-remote", action="store_true")
    parser.add_argument("--optional", action="store_true")
    args = parser.parse_args()

    res = stage_assets(
        manifest_path=args.manifest,
        target_dir=args.target_dir,
        cache_dirs=args.cache_dir,
        allow_remote=not args.no_remote,
        optional=args.optional,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
