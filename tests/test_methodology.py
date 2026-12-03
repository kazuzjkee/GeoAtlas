"""Tests for /methodology, schema_migrations idempotency, and synthetic SQLite backup/restore."""
from __future__ import annotations

from fastapi.testclient import TestClient

import backup_service
import db
import server


def test_methodology_page_and_api():
    client = TestClient(server.app)
    page = client.get("/methodology")
    assert page.status_code == 200
    assert "Источники данных и методология" in page.text

    api = client.get("/api/methodology")
    assert api.status_code == 200
    data = api.json()
    ids = {d.get("id") for d in data["datasets"]}
    assert "copernicus_dem_glo30" in ids
    assert "terrain_morphometry" in ids
    assert "topographic_contours" in ids
    assert any("DSM" in a["name"] for a in data["algorithms"])


def test_schema_migrations_and_synthetic_backup_restore(tmp_path, monkeypatch):
    data_dir = tmp_path / "db_mig"
    data_dir.mkdir()
    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(data_dir / "geoatlas.db"))

    db.init_db()
    db.init_db()  # idempotent re-run
    with db._conn() as conn:
        rows = conn.execute("SELECT version, name FROM schema_migrations ORDER BY version").fetchall()
        versions = [r["version"] for r in rows]
        assert 1 in versions and 2 in versions
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"

    backup_dir = data_dir / "backups"
    backup_dir.mkdir(exist_ok=True)
    bfile = backup_service.create_backup(db.DB_FILE, retention_days=7)
    assert backup_service.verify_integrity(bfile)
    assert backup_service.verify_restore(bfile)


def test_partial_pixel_coverage_and_nonblocking_semaphore():
    import asyncio
    import time
    from shapely.geometry import box
    import httpx
    import lab_engine

    # Partial pixel coverage: box covering half of a tile + subpixel edge
    cov = lab_engine._rasterize_polygon_coverage(
        box(-lab_engine.HALF * 0.123, -lab_engine.HALF * 0.123, lab_engine.HALF * 0.123, lab_engine.HALF * 0.123),
        0, 0, 0,
    )
    assert cov.shape == (256, 256)
    assert float(cov.max()) == 1.0
    assert any(0.0 < float(v) < 1.0 for v in cov.ravel())

    # Event loop stays responsive even when _SPATIAL_SEMAPHORE is saturated
    async def _probe():
        for _ in range(4):
            lab_engine._SPATIAL_SEMAPHORE.acquire()
        try:
            transport = httpx.ASGITransport(app=server.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
                t0 = time.perf_counter()
                r = await client.get("/api/methodology")
                dt_ms = (time.perf_counter() - t0) * 1000.0
                assert r.status_code == 200
                assert dt_ms < 2000.0
        finally:
            for _ in range(4):
                lab_engine._SPATIAL_SEMAPHORE.release()

    asyncio.run(_probe())
