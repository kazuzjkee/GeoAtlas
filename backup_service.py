"""Consistent SQLite backups and isolated restore checks for operations."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import tempfile


PREFIX = "geoatlas-backup-"


def backup_directory(db_path: str) -> Path:
    directory = Path(os.environ.get("GEOATLAS_BACKUP_DIR") or Path(db_path).parent / "backups").resolve()
    public = (Path(__file__).resolve().parent / "public").resolve()
    if directory == public or public in directory.parents:
        raise ValueError("Backup directory must be outside public resources")
    return directory


def _read_only(path: Path, *, immutable: bool = False) -> sqlite3.Connection:
    # Live WAL databases must see committed WAL pages. Completed standalone copies
    # can be opened immutable, including on read-only mounts without a -shm file.
    options = "mode=ro&immutable=1" if immutable else "mode=ro"
    return sqlite3.connect(f"{path.resolve().as_uri()}?{options}", uri=True, timeout=30)


def verify_integrity(path: Path) -> bool:
    with closing(_read_only(path, immutable=True)) as connection:
        return connection.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def verify_restore(path: Path) -> bool:
    """Restore into a disposable database; never open the live database for writing."""
    with tempfile.TemporaryDirectory(prefix="geoatlas-restore-") as temp_dir:
        restored = Path(temp_dir) / "restored.db"
        with closing(_read_only(path, immutable=True)) as source, closing(sqlite3.connect(restored)) as target:
            source.backup(target)
        return verify_integrity(restored)


def _manifest(path: Path) -> Path:
    return path.with_suffix(".json")


def create_backup(db_path: str, retention_days: int = 30) -> Path:
    if not 1 <= retention_days <= 3650:
        raise ValueError("retention_days must be between 1 and 3650")
    source_path = Path(db_path).resolve()
    if not source_path.is_file():
        raise FileNotFoundError(source_path)
    directory = backup_directory(db_path)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    destination = directory / f"{PREFIX}{stamp}.db"
    temporary = directory / f".{destination.name}.partial"
    try:
        with closing(_read_only(source_path)) as source, closing(sqlite3.connect(temporary)) as target:
            source.backup(target, pages=256, sleep=0.1)
        if not verify_integrity(temporary):
            raise RuntimeError("Backup integrity_check failed")
        if not verify_restore(temporary):
            raise RuntimeError("Backup restore verification failed")
        temporary.replace(destination)
        destination.chmod(0o600)
        manifest_path = _manifest(destination)
        manifest_path.write_text(json.dumps({
            "backup": destination.name,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "size_bytes": destination.stat().st_size,
            "modified_ns": destination.stat().st_mtime_ns,
            "integrity": "pass",
            "restore": "pass",
        }), encoding="utf-8")
        manifest_path.chmod(0o600)
        _prune_managed(directory, retention_days)
        return destination
    finally:
        temporary.unlink(missing_ok=True)


def _prune_managed(directory: Path, retention_days: int) -> None:
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    for path in directory.glob(f"{PREFIX}*.db"):
        manifest_path = _manifest(path)
        if not manifest_path.is_file():
            continue  # Existing or independently managed copies are never removed.
        if datetime.fromtimestamp(path.stat().st_mtime, timezone.utc) < cutoff:
            try:
                path.unlink()
                manifest_path.unlink()
            except OSError:
                continue  # An in-use copy must not turn a successful backup into a failure.


def backup_status(db_path: str, run_check: bool = False) -> dict:
    directory = backup_directory(db_path)
    files = sorted((p for p in directory.iterdir() if p.is_file() and not p.name.startswith(".")
                    and p.suffix.lower() in {".db", ".sqlite", ".bak", ".gz", ".zip"}
                    and p.stat().st_size > 0), key=lambda p: p.stat().st_mtime) if directory.is_dir() else []
    latest = files[-1] if files else None
    metadata = {}
    if latest and _manifest(latest).is_file():
        try:
            metadata = json.loads(_manifest(latest).read_text(encoding="utf-8"))
            if (metadata.get("backup") != latest.name
                    or metadata.get("size_bytes") != latest.stat().st_size
                    or metadata.get("modified_ns") != latest.stat().st_mtime_ns):
                metadata = {}
        except (ValueError, OSError):
            metadata = {}
    integrity = "pass" if metadata.get("integrity") == "pass" else "not_checked"
    if run_check and latest and latest.suffix.lower() in {".db", ".sqlite"}:
        try:
            integrity = "pass" if verify_integrity(latest) else "fail"
        except (sqlite3.DatabaseError, OSError):
            integrity = "fail"
    return {
        "count": len(files),
        "latest_name": latest.name if latest else None,
        "latest_at": datetime.fromtimestamp(latest.stat().st_mtime, timezone.utc).isoformat() if latest else None,
        "integrity": integrity,
        "restore_at": metadata.get("created_at") if metadata.get("restore") == "pass" else None,
        "verified": bool(metadata) and integrity == "pass" and metadata.get("restore") == "pass",
        "items": [{"name": p.name, "size_kb": round(p.stat().st_size / 1024, 1),
                   "modified_msk": datetime.fromtimestamp(p.stat().st_mtime, timezone(timedelta(hours=3))).strftime("%Y-%m-%d %H:%M:%S")}
                  for p in files[-5:]],
    }
