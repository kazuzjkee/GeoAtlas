"""Targeted performance, concurrency, SQLite WAL, and caching tests (Stage 4)."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
import io
import json
import sqlite3
import time
from pathlib import Path

from PIL import Image
import pytest


def _isolated_db(tmp_path: Path, monkeypatch):
    import db

    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_file = data_dir / "geoatlas.db"
    monkeypatch.setattr(db, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(db_file))
    db.init_db()
    return db, db_file


def test_sqlite_pragmas_and_query_plans(tmp_path, monkeypatch):
    db, _ = _isolated_db(tmp_path, monkeypatch)
    with db._read_conn() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 10000
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
        assert conn.execute("PRAGMA temp_store").fetchone()[0] == 2  # MEMORY

        plan_sessions = [
            r[3] for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT user_id, created_at FROM user_sessions WHERE created_at >= ?",
                (0.0,),
            ).fetchall()
        ]
        assert any("idx_user_sessions_time" in p for p in plan_sessions), plan_sessions

        plan_telemetry = [
            r[3] for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT event_type, target, COUNT(*) FROM telemetry_events "
                "WHERE created_at >= ? GROUP BY event_type, target",
                (0.0,),
            ).fetchall()
        ]
        assert any("idx_telemetry_created_type" in p for p in plan_telemetry), plan_telemetry

        plan_lb = [
            r[3] for r in conn.execute(
                "EXPLAIN QUERY PLAN SELECT quiz_type, score, max_score, accuracy FROM results "
                "WHERE COALESCE(is_exam, 0) = 0 ORDER BY accuracy DESC, score DESC, created_at ASC LIMIT 25"
            ).fetchall()
        ]
        assert any("idx_results_leaderboard" in p for p in plan_lb), plan_lb


def test_atomic_migration_rollback_on_failure(tmp_path, monkeypatch):
    import db

    data_dir = tmp_path / "mig_fail"
    data_dir.mkdir(parents=True, exist_ok=True)
    db_file = data_dir / "geoatlas.db"
    monkeypatch.setattr(db, "DATA_DIR", str(data_dir))
    monkeypatch.setattr(db, "DB_FILE", str(db_file))

    def _boom(conn):
        conn.execute("CREATE TABLE IF NOT EXISTS partial_should_rollback (id INTEGER PRIMARY KEY)")
        raise RuntimeError("injected migration failure")

    monkeypatch.setattr(
        db,
        "SCHEMA_MIGRATIONS",
        (*db.SCHEMA_MIGRATIONS, (99, "injected_fail", _boom)),
    )
    with pytest.raises(RuntimeError, match="injected migration failure"):
        db.init_db()

    with sqlite3.connect(db_file) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        versions = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    assert "partial_should_rollback" not in tables
    assert 99 not in versions
    assert 9 in versions


def test_lab_stats_and_concurrent_wal_reads_writes(tmp_path, monkeypatch):
    import auth_service
    import education_store

    db, _ = _isolated_db(tmp_path, monkeypatch)
    pw = auth_service.hash_password("TestPass123!")
    t_u, _ = db.upsert_pending_registration_user("t_perf@example.test", "Teacher", pw)
    t_u = db.mark_user_email_verified("t_perf@example.test")
    t_id = int(t_u["id"])

    grp = education_store.create_group(t_id, "PerfGrp", "Geo", "Desc")
    inv = education_store.create_invite(grp["id"], t_id, 24)
    asgn = education_store.create_assignment(grp["id"], t_id, {"title": "A1", "region": "rostov"})
    education_store.set_assignment_status(asgn["id"], t_id, "published")

    stu_ids = []
    sess_hashes = []
    for i in range(6):
        u, _ = db.upsert_pending_registration_user(f"s_perf_{i}@example.test", f"Student {i}", pw)
        u = db.mark_user_email_verified(f"s_perf_{i}@example.test")
        uid = int(u["id"])
        stu_ids.append(uid)
        education_store.join_by_invite(uid, inv["token"])
        sh = f"sess-perf-{i}"
        db.create_user_session(sh, uid)
        sess_hashes.append(sh)

    errors = []

    def reader(idx: int):
        try:
            for _ in range(10):
                assert db.get_active_user_by_session_hash(sess_hashes[idx % len(sess_hashes)]) is not None
                assert len(education_store.list_assignments(stu_ids[idx % len(stu_ids)], False)) == 1
                _ = education_store.list_groups(t_id, True)
        except Exception as exc:
            errors.append(exc)

    def writer(idx: int):
        try:
            uid = stu_ids[idx % len(stu_ids)]
            p = db.create_lab_project(uid, f"Lab {idx}", "desc", "rostov", {"layers": ["dem"]})
            db.update_lab_project(uid, int(p["id"]), f"Lab {idx} upd", "desc2", "rostov", {"layers": ["dem", "slope"]})
            db.upsert_student_term_progress(uid, f"term-{idx % 3}", viewed=True, card_status="known", event_id=f"ev-{idx}")
            db.record_telemetry_event("map_open", "rostov", actor_hash=f"a{idx}")
        except Exception as exc:
            errors.append(exc)

    with ThreadPoolExecutor(max_workers=12) as ex:
        futs = [ex.submit(reader, i) for i in range(8)] + [ex.submit(writer, i) for i in range(8)]
        for f in as_completed(futs):
            f.result()

    assert errors == []
    stats = db.get_lab_stats()
    assert stats["total_projects"] == 8
    assert stats["projects_7d"] == 8
    assert stats["unique_users"] == len(set(i % len(stu_ids) for i in range(8)))
    with db._read_conn() as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_geo_statistics_cache_and_invalidation_on_publish_rollback(tmp_path, monkeypatch):
    import geo_statistics
    import server
    from statistics_table import parse

    db, _ = _isolated_db(tmp_path, monkeypatch)
    geo_statistics.clear_published_cache()

    def make_cfg(dataset=None, revision=0):
        return geo_statistics.Config(
            region="rostov",
            title="Cache Test Metric",
            dataset=dataset,
            revision=revision,
            id_col="oktmo",
            name_col="name",
            year_col="year",
            indicators=[geo_statistics.Indicator(
                field="metric_a", code="metric_a", name="Показатель А",
                category="Население", unit="ед.", kind="absolute", methodology="Методика",
            )],
            source=geo_statistics.Source(
                name="Росстат", author="Тест", url="https://rosstat.gov.ru/",
                dataset="test", received="2026-01-01", period="2024",
                terms="CC0", license="CC0", limitations="нет", rights=True,
            ),
        )

    _, rows_v1 = parse("oktmo;name;year;metric_a\n60601000;Азовский район;2024;100\n".encode("utf-8"),
                       "v1.csv", geo_statistics.Options(), inspect=False)
    v1 = geo_statistics.save(make_cfg(), rows_v1, server._load_analytics_region_bundle, draft=False)
    # Un-published version must not appear in published()
    assert geo_statistics.published("rostov")[0] == {}

    geo_statistics.publish(v1["version"], 0, server._load_analytics_region_bundle, actor=1, confirm=True)
    cat1, ser1 = geo_statistics.published("rostov")
    key = f"stat_{v1['dataset']}_metric_a"
    assert key in cat1
    assert ser1["60601000"][key]["series"]["2024"] == 100.0
    # Second call hits cache (returns identical cached objects)
    cat1_cached, ser1_cached = geo_statistics.published("rostov")
    assert cat1_cached is cat1 and ser1_cached is ser1

    # Draft save must not invalidate or leak into published
    _, rows_draft = parse("oktmo;name;year;metric_a\n60601000;Азовский район;2024;777\n".encode("utf-8"),
                          "draft.csv", geo_statistics.Options(), inspect=False)
    geo_statistics.save(make_cfg(dataset=v1["dataset"], revision=1), rows_draft,
                        server._load_analytics_region_bundle, draft=True)
    assert geo_statistics.published("rostov")[1]["60601000"][key]["series"]["2024"] == 100.0

    # Publish v2 -> cache invalidates immediately
    _, rows_v2 = parse("oktmo;name;year;metric_a\n60601000;Азовский район;2024;250\n".encode("utf-8"),
                       "v2.csv", geo_statistics.Options(), inspect=False)
    v2 = geo_statistics.save(make_cfg(dataset=v1["dataset"], revision=1), rows_v2,
                             server._load_analytics_region_bundle, draft=False)
    geo_statistics.publish(v2["version"], 1, server._load_analytics_region_bundle, actor=1, confirm=True)
    assert geo_statistics.published("rostov")[1]["60601000"][key]["series"]["2024"] == 250.0

    # Rollback to v1 -> cache invalidates immediately
    geo_statistics.publish(v1["version"], 2, server._load_analytics_region_bundle, actor=1, confirm=True)
    assert geo_statistics.published("rostov")[1]["60601000"][key]["series"]["2024"] == 100.0


def test_terrain_ro_pool_reloads_on_file_update_and_profile_works(tmp_path, monkeypatch):
    import terrain

    tdir = tmp_path / "terrain"
    tdir.mkdir(parents=True, exist_ok=True)
    mb_path = tdir / "rostov.mbtiles"

    def write_mbtiles(elev_m: int) -> None:
        val = int(round((elev_m + 32768) * 256))
        r = (val >> 16) & 0xFF
        g = (val >> 8) & 0xFF
        b = val & 0xFF
        buf = io.BytesIO()
        Image.new("RGBA", (256, 256), (r, g, b, 255)).save(buf, format="PNG")
        png_bytes = buf.getvalue()
        if mb_path.exists():
            mb_path.unlink()
        with closing(sqlite3.connect(mb_path)) as c:
            c.execute("CREATE TABLE metadata (name TEXT, value TEXT)")
            c.execute("CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB)")
            c.executemany("INSERT INTO metadata VALUES (?, ?)", [
                ("region", "rostov"), ("encoding", "terrarium"),
                ("minzoom", "8"), ("maxzoom", "8"), ("source", "test-dem"),
            ])
            # Tile (z=8, x=156, y=89) covers ~47.222N, 39.713E
            c.execute("INSERT INTO tiles VALUES (8, 156, ?, ?)", ((1 << 8) - 1 - 89, png_bytes))
            c.commit()

    monkeypatch.setenv("GEOATLAS_DATA_DIR", str(tmp_path / "empty_data"))
    monkeypatch.setenv("GEOATLAS_TERRAIN_DIR", str(tdir))
    terrain._metadata_cached.cache_clear()

    write_mbtiles(120)
    meta1 = terrain.metadata("rostov")
    assert meta1 is not None and meta1["maxzoom"] == 8
    prof = terrain.profile("rostov", (47.22, 39.71), (47.23, 39.72), 8)
    assert len(prof["samples"]) >= 2
    assert all(abs(s["elevation_m"] - 120.0) < 0.1 for s in prof["samples"] if s["elevation_m"] is not None)

    # Replace file (close thread-local handle first on Windows) and verify pool reloads cleanly
    time.sleep(0.02)
    terrain.close_cached_connections()
    write_mbtiles(345)
    terrain._metadata_cached.cache_clear()
    prof2 = terrain.profile("rostov", (47.22, 39.71), (47.23, 39.72), 8)
    assert all(abs(s["elevation_m"] - 345.0) < 0.1 for s in prof2["samples"] if s["elevation_m"] is not None)
    terrain.close_cached_connections()
