"""Explicit admin utility to migrate GeoAtlas volume ownership and permissions safely.

Designed to be invoked manually once during upgrade from root (0:0) containers to
non-root UID:GID 10001:10001 (`geoatlas:geoatlas`):
  - Uses `os.lstat` and `os.walk(..., followlinks=False)` — never follows symlinks.
  - Fails closed (zero mutations) if any symlink or special file (FIFO, socket, device) is found.
  - Strictly refuses `/app`, `/`, and application code directories.
  - Applies `0750` to directories and `0640` to regular files (never `0777`).
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import stat
import sys

DEFAULT_UID = 10001
DEFAULT_GID = 10001
DIR_MODE = 0o750
FILE_MODE = 0o640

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
        can_chown = apply_chown and hasattr(os, "chown") and os.name == "posix"
        for d in dirs:
            if can_chown:
                os.chown(d, uid, gid, follow_symlinks=False)
            os.chmod(d, DIR_MODE)
        for f in files:
            if can_chown:
                os.chown(f, uid, gid, follow_symlinks=False)
            os.chmod(f, FILE_MODE)

    return {"directories": len(dirs), "files": len(files)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("targets", nargs="+", type=Path, help="Volume directories to migrate (e.g. /app/data /app/backups)")
    parser.add_argument("--uid", type=int, default=DEFAULT_UID, help="Target UID (default: 10001)")
    parser.add_argument("--gid", type=int, default=DEFAULT_GID, help="Target GID (default: 10001)")
    parser.add_argument("--dry-run", action="store_true", help="Validate tree without changing ownership or permissions")
    parser.add_argument("--allow-custom-root", action="store_true", help="Allow paths outside /app/data and /app/backups (testing/staging)")
    parser.add_argument("--no-chown", action="store_true", help="Skip os.chown (for non-root/unit test validation)")
    args = parser.parse_args(argv)

    try:
        for target in args.targets:
            summary = migrate_directory(
                target,
                uid=args.uid,
                gid=args.gid,
                dry_run=args.dry_run,
                allow_custom_root=args.allow_custom_root,
                apply_chown=not args.no_chown,
            )
            action = "Validated (dry-run)" if args.dry_run else f"Migrated to {args.uid}:{args.gid} (0750/0640)"
            print(f"{action}: {target} ({summary['directories']} dirs, {summary['files']} files)")
    except MigrationSafetyError as exc:
        print(f"SAFETY ABORT: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
