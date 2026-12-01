"""Create and verify a GeoAtlas backup from a live WAL database."""

import argparse
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backup_service  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(Path(os.getenv("GEOATLAS_DATA_DIR", "/app/data")) / "geoatlas.db"))
    parser.add_argument("--retention-days", type=int, default=int(os.getenv("GEOATLAS_BACKUP_RETENTION_DAYS", "30")))
    args = parser.parse_args()
    result = backup_service.create_backup(args.db, args.retention_days)
    print(f"Backup, integrity check and isolated restore passed: {result}")


if __name__ == "__main__":
    main()
