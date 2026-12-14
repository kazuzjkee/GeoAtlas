"""Fail-closed container startup permission guard for GeoAtlas non-root runtime (UID 10001).

Exits with code 77 (EX_NOPERM) when mounted data/backup/tmp directories or existing SQLite
database files are not writable by the current non-root user (for example, legacy root-owned
0:0 Docker volumes that have not yet been migrated with scripts/migrate_volume_permissions.py).
"""

from __future__ import annotations

import os
from pathlib import Path
import stat
import sys
import tempfile

EXIT_UNMIGRATED_VOLUME = 77
EXPECTED_UID = 10001
EXPECTED_GID = 10001


def _is_posix() -> bool:
    return os.name == "posix" and hasattr(os, "geteuid")


def _probe_writable_dir(directory: Path) -> tuple[bool, str]:
    try:
        st = os.lstat(directory)
    except FileNotFoundError:
        return False, f"directory does not exist: {directory}"
    except OSError as exc:
        return False, f"cannot lstat {directory}: {exc}"

    if stat.S_ISLNK(st.st_mode):
        return False, f"refusing symlink runtime directory: {directory}"
    if not stat.S_ISDIR(st.st_mode):
        return False, f"path is not a directory: {directory}"

    euid = os.geteuid() if _is_posix() else -1
    egid = os.getegid() if _is_posix() else -1
    probe = directory / f".geoatlas_perm_probe_{os.getpid()}"
    try:
        fd = os.open(
            probe,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        try:
            os.write(fd, b"ok")
        finally:
            os.close(fd)
        probe.unlink(missing_ok=True)
    except OSError as exc:
        if _is_posix() and euid != 0 and (st.st_uid == 0 or st.st_gid == 0):
            return (
                False,
                f"unmigrated root-owned ({st.st_uid}:{st.st_gid}) volume at {directory} "
                f"is not writable by UID:GID {euid}:{egid} ({exc})",
            )
        return False, f"directory {directory} is not writable ({exc})"

    return True, ""


def _check_existing_sqlite_files(data_dir: Path) -> list[str]:
    issues: list[str] = []
    euid = os.geteuid() if _is_posix() else -1
    for name in ("geoatlas.db", "geoatlas.db-wal", "geoatlas.db-shm"):
        candidate = data_dir / name
        try:
            st = os.lstat(candidate)
        except FileNotFoundError:
            continue
        except OSError as exc:
            issues.append(f"cannot lstat {candidate}: {exc}")
            continue

        if stat.S_ISLNK(st.st_mode):
            issues.append(f"refusing symlink database file: {candidate}")
            continue
        if not stat.S_ISREG(st.st_mode):
            issues.append(f"database path is not a regular file: {candidate}")
            continue

        try:
            with candidate.open("r+b"):
                pass
        except OSError as exc:
            if _is_posix() and euid != 0 and (st.st_uid == 0 or st.st_gid == 0):
                issues.append(
                    f"unmigrated root-owned ({st.st_uid}:{st.st_gid}) file {candidate} "
                    f"cannot be opened read/write by UID {euid} ({exc})"
                )
            else:
                issues.append(f"file {candidate} is not read/write accessible ({exc})")

    user_maps = data_dir / "user_maps"
    if user_maps.exists() or os.path.islink(user_maps):
        ok, reason = _probe_writable_dir(user_maps)
        if not ok:
            issues.append(reason)
    return issues


def check_runtime_paths(
    data_dir: Path | None = None,
    duel_dir: Path | None = None,
    backup_dir: Path | None = None,
    tmp_dir: Path | None = None,
) -> list[str]:
    issues: list[str] = []
    resolved_data = data_dir or Path(os.environ.get("GEOATLAS_DATA_DIR", "/app/data"))
    resolved_duel = duel_dir or Path(os.environ.get("DUEL_DATA_DIR", str(resolved_data)))
    env_backup = os.environ.get("GEOATLAS_BACKUP_DIR", "").strip()
    resolved_backup = backup_dir if backup_dir is not None else (Path(env_backup) if env_backup else None)
    resolved_tmp = tmp_dir or Path(tempfile.gettempdir())

    checked: set[str] = set()
    for target in (resolved_data, resolved_duel, resolved_tmp):
        key = str(target)
        if key in checked:
            continue
        checked.add(key)
        ok, reason = _probe_writable_dir(target)
        if not ok:
            issues.append(reason)

    if resolved_backup is not None and (resolved_backup.exists() or os.path.islink(resolved_backup)):
        if str(resolved_backup) not in checked:
            ok, reason = _probe_writable_dir(resolved_backup)
            if not ok:
                issues.append(reason)

    if not any(str(resolved_data) in msg for msg in issues):
        issues.extend(_check_existing_sqlite_files(resolved_data))

    return issues


def main() -> int:
    issues = check_runtime_paths()
    if not issues:
        return 0

    print("FATAL: GeoAtlas startup permission check failed (exit 77).", file=sys.stderr)
    for item in issues:
        print(f"  - {item}", file=sys.stderr)
    print(
        "For legacy 0:0 volumes (including Portainer without SSH), follow docs/operations.md:\n"
        "  1. Stop geoatlas_app and backup containers.\n"
        "  2. Verify actual volume names in Portainer -> Volumes (do NOT mount a new empty volume).\n"
        "  3. Run a one-shot migration container (User 0:0, Network none) with:\n"
        "     python /app/scripts/migrate_volume_permissions.py --dry-run --require-existing-db /app/data /app/backups\n"
        "  4. Then run:\n"
        "     python /app/scripts/migrate_volume_permissions.py --require-existing-db --backup-first --verify-nonroot /app/data /app/backups\n"
        "  5. Remove the one-shot container and start geoatlas_app as unprivileged 10001:10001.",
        file=sys.stderr,
    )
    return EXIT_UNMIGRATED_VOLUME


if __name__ == "__main__":
    raise SystemExit(main())
