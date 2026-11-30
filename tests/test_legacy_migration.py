import json
import sqlite3

import pytest

import db


@pytest.fixture
def isolated_legacy_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_FILE", str(tmp_path / "geoatlas.db"))
    db.init_db()
    return tmp_path


def test_legacy_import_is_complete_repeatable_and_keeps_sources(isolated_legacy_db):
    base = isolated_legacy_db
    (base / "quiz_results.json").write_text(json.dumps([
        {"email": "one@example.test", "score": 3, "mistakes_log": []},
        {"email": "two@example.test", "score": 4, "mistakes_log": []},
    ]), encoding="utf-8")
    (base / "groups.json").write_text("[]", encoding="utf-8")

    assert db.migrate_legacy_json(str(base)) == {
        "quiz_results.json": "imported", "groups.json": "imported"
    }
    assert db.migrate_legacy_json(str(base)) == {
        "quiz_results.json": "already_imported", "groups.json": "already_imported"
    }
    with sqlite3.connect(db.DB_FILE) as conn:
        assert conn.execute("SELECT COUNT(*) FROM results").fetchone()[0] == 2
        assert conn.execute("SELECT source_count, verified_count FROM legacy_migrations WHERE source_name='groups.json'").fetchone() == (0, 0)
    assert (base / "quiz_results.json").exists()
    assert (base / "groups.json").exists()


def test_corrupt_or_partial_legacy_source_is_preserved(isolated_legacy_db):
    base = isolated_legacy_db
    source = base / "quiz_results.json"
    source.write_text("{invalid", encoding="utf-8")
    with pytest.raises(ValueError, match="invalid JSON"):
        db.migrate_legacy_json(str(base))
    assert source.read_text(encoding="utf-8") == "{invalid"

    source.write_text(json.dumps([{"email": "one@example.test"}, {"score": 9}]), encoding="utf-8")
    with pytest.raises(ValueError, match="missing email"):
        db.migrate_legacy_json(str(base))
    with sqlite3.connect(db.DB_FILE) as conn:
        assert conn.execute("SELECT COUNT(*) FROM results").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM legacy_migrations").fetchone()[0] == 0


def test_legacy_write_failure_rolls_back_and_keeps_source(isolated_legacy_db):
    base = isolated_legacy_db
    source = base / "teachers.json"
    source.write_text(json.dumps([
        {"teacher_id": "t1", "username": "same", "password_hash": "hash"},
        {"teacher_id": "t2", "username": "same", "password_hash": "hash"},
    ]), encoding="utf-8")
    with pytest.raises(sqlite3.IntegrityError):
        db.migrate_legacy_json(str(base))
    with sqlite3.connect(db.DB_FILE) as conn:
        assert conn.execute("SELECT COUNT(*) FROM teachers").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM legacy_migrations").fetchone()[0] == 0
    assert source.exists()


def test_old_schema_additions_and_backup_copy_preserve_original(tmp_path, monkeypatch):
    original = tmp_path / "original.db"
    with sqlite3.connect(original) as conn:
        conn.executescript("""
            CREATE TABLE results (
                submission_id TEXT PRIMARY KEY,date TEXT,email TEXT,name TEXT,grp TEXT,quiz_type TEXT,
                score INTEGER,max_score INTEGER,accuracy INTEGER,time_spent TEXT,is_exam INTEGER,
                exam_token TEXT,violations INTEGER,exam_status TEXT,session_id TEXT,teacher_id TEXT,
                mistakes_log TEXT,client_timestamp INTEGER,created_at REAL
            );
            CREATE TABLE telemetry_events (
                id INTEGER PRIMARY KEY,event_type TEXT,target TEXT,meta_json TEXT,created_at REAL
            );
        """)
        conn.execute("INSERT INTO results (submission_id,email,score) VALUES ('historical','past@example.test',4)")

    backup = tmp_path / "backup.db"
    with sqlite3.connect(original) as source, sqlite3.connect(backup) as destination:
        source.backup(destination)
    monkeypatch.setattr(db, "DB_FILE", str(backup))
    db.init_db()
    db.init_db()
    with sqlite3.connect(backup) as conn:
        assert conn.execute("SELECT score,verification_status FROM results WHERE submission_id='historical'").fetchone() == (4, "legacy_unverified")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(results)")}
        assert {"is_adaptive", "user_id", "verification_status"} <= columns
    with sqlite3.connect(original) as conn:
        assert conn.execute("SELECT score FROM results WHERE submission_id='historical'").fetchone() == (4,)
        assert "verification_status" not in {row[1] for row in conn.execute("PRAGMA table_info(results)")}
