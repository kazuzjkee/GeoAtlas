"""Create and verify a GeoAtlas backup from a live WAL database."""

import argparse
import os
from pathlib import Path
import sys
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import backup_service  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=str(Path(os.getenv("GEOATLAS_DATA_DIR", "/app/data")) / "geoatlas.db"))
    parser.add_argument("--retention-days", type=int, default=int(os.getenv("GEOATLAS_BACKUP_RETENTION_DAYS", "30")))
    parser.add_argument("--daily", action="store_true", help="Run daily at 03:00 Europe/Moscow")
    args = parser.parse_args()
    if not args.daily:
        result = backup_service.create_backup(args.db, args.retention_days)
        print(f"Backup, integrity check and isolated restore passed: {result}", flush=True)
        return
    timezone = ZoneInfo("Europe/Moscow")
    while True:
        now = datetime.now(timezone)
        planned = now.replace(hour=3, minute=0, second=0, microsecond=0)
        if planned <= now:
            planned += timedelta(days=1)
        time.sleep(max(1, (planned - now).total_seconds()))
        try:
            result = backup_service.create_backup(args.db, args.retention_days)
            print(f"Daily backup, integrity and restore passed: {result.name}", flush=True)
        except Exception:
            import logging
            logging.exception("Daily GeoAtlas backup failed")


if __name__ == "__main__":
    main()
