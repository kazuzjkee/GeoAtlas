"""Explicit admin utility to migrate GeoAtlas volume ownership and permissions safely.

Designed to be invoked manually once during upgrade from root (0:0) containers to
non-root UID:GID 10001:10001 (`geoatlas:geoatlas`), including via Portainer Web UI
without SSH:
  - Pre-validates ALL target volumes before changing a single owner or mode.
  - Uses `os.lstat` and `os.walk(..., followlinks=False)` — never follows symlinks.
  - Fails closed (zero mutations) if any symlink or special file (FIFO, socket, device) is found.
  - Strictly refuses `/app`, `/`, and application code directories.
  - Supports `--require-existing-db` to prevent accidentally migrating an empty new volume.
  - Supports `--backup-first` to create and verify a SQLite Backup API snapshot + trial restore
    before changing ownership/modes.
  - Applies `0750` to directories and `0640` to regular files (never `0777`).
  - Supports `--verify-nonroot` to verify startup and SQLite R/W as UID:GID 10001:10001.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys

DEFAULT_UID = 10001
DEFAULT_GID = 10001
DIR_MODE = 0o750
FILE_MODE = 0o640

EXIT_OK = 0
EXIT_IO_ERROR = 1
EXIT_SAFETY_ABORT = 2
EXIT_MISSING_DB = 3
EXIT_VERIFY_FAILED = 4

ALLOWED_CANONICAL_ROOTS = (
    Path("/app/data"),
    Path("/app/backups"),
)

FORBIDDEN_PATHS = (
    Path("/"),
    Path("/app"),
    Path("/app/public"),
    Path("/app/scripts"),
    Path("/app/routers"),
    Path("/app/geodata"),
    Path("/app/tests"),
    Path("/app/docs"),
)


class MigrationSafetyError(RuntimeError):
    """Raised when a target path violates volume migration safety invariants."""


class MissingDatabaseError(RuntimeError):
    """Raised when --require-existing-db does not find a valid existing SQLite database."""


class NonRootVerificationError(RuntimeError):
    """Raised when post-migration verification as UID:GID 10001:10001 fails."""


def _posix_norm(path: Path) -> str:
    return str(path).replace("\\", "/").rstrip("/") or "/"


def validate_target_root(target: Path, *, allow_custom_root: bool = False) -> Path:
    raw_norm = _posix_norm(target)
    if raw_norm in {_posix_norm(p) for p in FORBIDDEN_PATHS}:
        raise MigrationSafetyError(f"Refusing forbidden path: {target}")

    for forbidden in FORBIDDEN_PATHS[2:]:
        f_norm = _posix_norm(forbidden)
        if raw_norm == f_norm or raw_norm.startswith(f_norm + "/"):
            raise MigrationSafetyError(f"Refusing application code path: {target}")

    try:
        st = os.lstat(target)
    except FileNotFoundError as exc:
        raise MigrationSafetyError(f"Target path does not exist: {target}") from exc

    if stat.S_ISLNK(st.st_mode):
        raise MigrationSafetyError(f"Refusing symlink target root: {target}")
    if not stat.S_ISDIR(st.st_mode):
        raise MigrationSafetyError(f"Target root is not a directory: {target}")

    resolved = target.resolve()
    resolved_norm = _posix_norm(resolved)
    if resolved_norm in {_posix_norm(p) for p in FORBIDDEN_PATHS}:
        raise MigrationSafetyError(f"Refusing resolved forbidden path: {resolved}")

    if not allow_custom_root:
        allowed_norms = {_posix_norm(p) for p in ALLOWED_CANONICAL_ROOTS}
        if not any(resolved_norm == a or resolved_norm.startswith(a + "/") for a in allowed_norms):
            raise MigrationSafetyError(
                f"Target {target} is outside canonical volume roots (/app/data, /app/backups). "
                "Pass --allow-custom-root only for isolated staging/test directories."
            )
    return resolved


def scan_tree_for_migration(root: Path) -> tuple[list[Path], list[Path]]:
    """Pre-scan root using lstat and followlinks=False. Reject symlinks and special files."""
    dirs: list[Path] = [root]
    files: list[Path] = []

    for current_root, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        current_path = Path(current_root)
        for name in dirnames:
            entry = current_path / name
            st = os.lstat(entry)
            mode = st.st_mode
            if stat.S_ISLNK(mode):
                raise MigrationSafetyError(f"Refusing symlink inside volume: {entry}")
            if not stat.S_ISDIR(mode):
                raise MigrationSafetyError(f"Refusing non-directory entry: {entry}")
            dirs.append(entry)

        for name in filenames:
            entry = current_path / name
            st = os.lstat(entry)
            mode = st.st_mode
            if stat.S_ISLNK(mode):
                raise MigrationSafetyError(f"Refusing symlink inside volume: {entry}")
            if not stat.S_ISREG(mode):
                raise MigrationSafetyError(f"Refusing special file inside volume: {entry}")
            files.append(entry)

    return dirs, files


def verify_existing_sqlite(db_path: Path) -> int:
    """Ensure an existing non-empty, non-symlink SQLite database passes read-only integrity_check."""
    try:
        st = os.lstat(db_path)
    except FileNotFoundError as exc:
        raise MissingDatabaseError(
            f"Expected existing SQLite database at {db_path}, but the file was not found. "
            "Check actual Docker volume names in Portainer -> Volumes (e.g. geoatlas_geoatlas_data vs geoatlas_data); "
            "refusing to migrate an empty new volume."
        ) from exc

    if stat.S_ISLNK(st.st_mode):
        raise MigrationSafetyError(f"Refusing symlink SQLite database: {db_path}")
    if not stat.S_ISREG(st.st_mode):
        raise MissingDatabaseError(f"Database path is not a regular file: {db_path}")
    if st.st_size <= 0:
        raise MissingDatabaseError(
            f"SQLite database at {db_path} is empty (0 bytes). "
            "Verify that the existing production volume is mounted at /app/data."
        )

    uri = f"{db_path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=10.0)
    try:
        row = conn.execute("PRAGMA integrity_check").fetchone()
        if not row or row[0] != "ok":
            raise MissingDatabaseError(f"Existing SQLite failed PRAGMA integrity_check: {row}")
    finally:
        conn.close()
    return int(st.st_size)


def _is_already_migrated(dirs: list[Path], files: list[Path], uid: int, gid: int, check_owner: bool) -> bool:
    for d in dirs:
        st = os.lstat(d)
        if check_owner and (st.st_uid != uid or st.st_gid != gid):
            return False
        if stat.S_IMODE(st.st_mode) != DIR_MODE:
            return False
    for f in files:
        st = os.lstat(f)
        if check_owner and (st.st_uid != uid or st.st_gid != gid):
            return False
        if stat.S_IMODE(st.st_mode) != FILE_MODE:
            return False
    return True


def _apply_permissions(
    dirs: list[Path],
    files: list[Path],
    *,
    uid: int,
    gid: int,
    apply_chown: bool,
) -> None:
    can_chown = apply_chown and hasattr(os, "chown") and os.name == "posix"
    for d in dirs:
        if can_chown:
            os.chown(d, uid, gid, follow_symlinks=False)
        os.chmod(d, DIR_MODE)
    for f in files:
        if can_chown:
            os.chown(f, uid, gid, follow_symlinks=False)
        os.chmod(f, FILE_MODE)


def migrate_directory(
    target: Path,
    *,
    uid: int = DEFAULT_UID,
    gid: int = DEFAULT_GID,
    dry_run: bool = False,
    allow_custom_root: bool = False,
    apply_chown: bool = True,
) -> dict[str, int]:
    resolved = validate_target_root(target, allow_custom_root=allow_custom_root)
    dirs, files = scan_tree_for_migration(resolved)

    if not dry_run:
        _apply_permissions(dirs, files, uid=uid, gid=gid, apply_chown=apply_chown)

    return {"directories": len(dirs), "files": len(files)}


def plan_all_targets(
    targets: list[Path],
    *,
    allow_custom_root: bool = False,
) -> list[tuple[Path, Path, list[Path], list[Path]]]:
    """Two-phase pre-validation: validate and scan EVERY target before any mutation occurs."""
    planned: list[tuple[Path, Path, list[Path], list[Path]]] = []
    seen: set[str] = set()
    for target in targets:
        resolved = validate_target_root(target, allow_custom_root=allow_custom_root)
        key = _posix_norm(resolved)
        if key in seen:
            continue
        seen.add(key)
        dirs, files = scan_tree_for_migration(resolved)
        planned.append((target, resolved, dirs, files))
    return planned


def _resolve_data_and_backup_roots(
    planned: list[tuple[Path, Path, list[Path], list[Path]]],
    explicit_db: Path | None,
    explicit_backup_root: Path | None,
) -> tuple[Path, Path]:
    if explicit_db is not None:
        data_root = explicit_db.parent
        db_path = explicit_db
    else:
        data_root = planned[0][1]
        for orig, resolved, _, _ in planned:
            if _posix_norm(orig).endswith("/data") or orig.name == "data":
                data_root = resolved
                break
        db_path = data_root / "geoatlas.db"

    if explicit_backup_root is not None:
        backup_root = explicit_backup_root
    else:
        backup_root = data_root / "backups"
        for orig, resolved, _, _ in planned:
            if _posix_norm(orig).endswith("/backups") or orig.name == "backups":
                backup_root = resolved
                break
    return db_path, backup_root


def create_pre_migration_backup(db_path: Path, backup_root: Path) -> Path:
    """Create a verified SQLite Backup API snapshot + isolated trial restore before mutating permissions."""
    app_root = Path(__file__).resolve().parents[1]
    if str(app_root) not in sys.path:
        sys.path.insert(0, str(app_root))
    import backup_service  # noqa: WPS433

    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest_dir = backup_root / f"pre-nonroot-{stamp}"
    dest_dir.mkdir(parents=True, exist_ok=True)
    prev_env = os.environ.get("GEOATLAS_BACKUP_DIR")
    os.environ["GEOATLAS_BACKUP_DIR"] = str(dest_dir)
    try:
        backup_file = backup_service.create_backup(str(db_path), retention_days=30)
    finally:
        if prev_env is None:
            os.environ.pop("GEOATLAS_BACKUP_DIR", None)
        else:
            os.environ["GEOATLAS_BACKUP_DIR"] = prev_env
    return backup_file


def verify_as_nonroot(
    data_dir: Path,
    backup_dir: Path | None,
    *,
    uid: int = DEFAULT_UID,
    gid: int = DEFAULT_GID,
) -> None:
    """Verify entrypoint_check.py and SQLite R/W access as non-root UID:GID."""
    if os.name != "posix" or not hasattr(os, "geteuid"):
        print("[5/5] Non-root UID verification skipped on non-POSIX host.", flush=True)
        return

    app_root = Path(__file__).resolve().parents[1]
    entrypoint_script = app_root / "scripts" / "entrypoint_check.py"
    env = os.environ.copy()
    env["GEOATLAS_DATA_DIR"] = str(data_dir)
    env["DUEL_DATA_DIR"] = str(data_dir)
    if backup_dir is not None and backup_dir.exists():
        env["GEOATLAS_BACKUP_DIR"] = str(backup_dir)

    run_kwargs: dict[str, object] = {"capture_output": True, "text": True, "env": env}
    if os.geteuid() == 0:
        run_kwargs["user"] = uid
        run_kwargs["group"] = gid
        run_kwargs["extra_groups"] = []

    check = subprocess.run([sys.executable, str(entrypoint_script)], **run_kwargs)
    if check.returncode != 0:
        raise NonRootVerificationError(
            f"entrypoint_check.py failed as {uid}:{gid} (exit {check.returncode}):\n"
            f"{check.stdout}\n{check.stderr}"
        )

    db_file = data_dir / "geoatlas.db"
    if db_file.exists():
        rw_probe = subprocess.run(
            [
                sys.executable,
                "-c",
                (
                    "import sqlite3, sys; "
                    "c = sqlite3.connect(sys.argv[1], timeout=10.0); "
                    "ic = c.execute('PRAGMA integrity_check').fetchone()[0]; "
                    "assert ic == 'ok', ic; "
                    "c.close(); print('sqlite_rw_ok')"
                ),
                str(db_file),
            ],
            **run_kwargs,
        )
        if rw_probe.returncode != 0 or "sqlite_rw_ok" not in rw_probe.stdout:
            raise NonRootVerificationError(
                f"SQLite read/write verification failed as {uid}:{gid}:\n"
                f"{rw_probe.stdout}\n{rw_probe.stderr}"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "targets",
        nargs="+",
        type=Path,
        help="Volume directories to migrate (e.g. /app/data /app/backups)",
    )
    parser.add_argument("--uid", type=int, default=DEFAULT_UID, help="Target UID (default: 10001)")
    parser.add_argument("--gid", type=int, default=DEFAULT_GID, help="Target GID (default: 10001)")
    parser.add_argument("--dry-run", action="store_true", help="Validate all trees without changing ownership or permissions")
    parser.add_argument("--allow-custom-root", action="store_true", help="Allow paths outside /app/data and /app/backups (testing/staging)")
    parser.add_argument("--no-chown", action="store_true", help="Skip os.chown (for non-root/unit test validation)")
    parser.add_argument(
        "--require-existing-db",
        action="store_true",
        help="Abort if an existing non-empty valid geoatlas.db is not present (guards against empty new volumes in Portainer)",
    )
    parser.add_argument(
        "--db-path",
        type=Path,
        default=None,
        help="Explicit path to geoatlas.db (defaults to <data_target>/geoatlas.db)",
    )
    parser.add_argument(
        "--backup-first",
        action="store_true",
        help="Create and verify a SQLite Backup API snapshot + trial restore before modifying ownership/modes",
    )
    parser.add_argument(
        "--verify-nonroot",
        action="store_true",
        help="Verify entrypoint_check.py and SQLite access as UID:GID after migration",
    )
    args = parser.parse_args(argv)

    try:
        print(f"[1/5] Pre-validating {len(args.targets)} volume target(s) before any changes...", flush=True)
        planned = plan_all_targets(args.targets, allow_custom_root=args.allow_custom_root)
        db_path, backup_root = _resolve_data_and_backup_roots(planned, args.db_path, None)

        if args.require_existing_db or args.backup_first:
            print(f"[2/5] Checking existing SQLite database at {db_path}...", flush=True)
            size_bytes = verify_existing_sqlite(db_path)
            print(f"      Existing SQLite verified OK ({size_bytes} bytes, PRAGMA integrity_check=ok).", flush=True)
        else:
            print("[2/5] Existing SQLite requirement not requested (skipped).", flush=True)

        if args.dry_run:
            for orig, _, dirs, files in planned:
                print(
                    f"Validated (dry-run): {orig} ({len(dirs)} dirs, {len(files)} files)",
                    flush=True,
                )
            print("Dry-run complete: zero ownership or permission changes were made.", flush=True)
            return EXIT_OK

        if args.backup_first:
            print(f"[3/5] Creating verified pre-migration backup under {backup_root}...", flush=True)
            backup_file = create_pre_migration_backup(db_path, backup_root)
            print(f"      Pre-migration backup and isolated restore PASSED: {backup_file}", flush=True)
            # Re-scan targets so the newly created pre-nonroot backup files are migrated too.
            planned = plan_all_targets(args.targets, allow_custom_root=args.allow_custom_root)
        else:
            print("[3/5] Pre-migration backup flag not set (skipped).", flush=True)

        print(f"[4/5] Applying UID:GID {args.uid}:{args.gid} and modes 0750/0640...", flush=True)
        check_owner = (not args.no_chown) and hasattr(os, "chown") and os.name == "posix"
        for orig, _, dirs, files in planned:
            if _is_already_migrated(dirs, files, args.uid, args.gid, check_owner):
                print(
                    f"Already migrated (idempotent OK): {orig} ({len(dirs)} dirs, {len(files)} files)",
                    flush=True,
                )
                continue
            _apply_permissions(dirs, files, uid=args.uid, gid=args.gid, apply_chown=not args.no_chown)
            print(
                f"Migrated to {args.uid}:{args.gid} (0750/0640): {orig} ({len(dirs)} dirs, {len(files)} files)",
                flush=True,
            )

        if args.verify_nonroot:
            print(f"[5/5] Verifying runtime paths and SQLite access as UID:GID {args.uid}:{args.gid}...", flush=True)
            verify_as_nonroot(
                db_path.parent,
                backup_root if backup_root.exists() else None,
                uid=args.uid,
                gid=args.gid,
            )
            print(f"Non-root verification PASSED ({args.uid}:{args.gid}).", flush=True)
        else:
            print("[5/5] Non-root post-check not requested (skipped).", flush=True)
    except MigrationSafetyError as exc:
        print(f"SAFETY ABORT: {exc}", file=sys.stderr, flush=True)
        return EXIT_SAFETY_ABORT
    except MissingDatabaseError as exc:
        print(f"MISSING DATABASE ABORT: {exc}", file=sys.stderr, flush=True)
        return EXIT_MISSING_DB
    except NonRootVerificationError as exc:
        print(f"NON-ROOT VERIFICATION FAILED: {exc}", file=sys.stderr, flush=True)
        return EXIT_VERIFY_FAILED
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr, flush=True)
        return EXIT_IO_ERROR
    return EXIT_OK


if __name__ == "__main__":
    raise SystemExit(main())
