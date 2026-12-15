import os
import json
import sqlite3
import threading
import time
import tempfile
import hashlib
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Tuple

DATA_DIR = os.environ.get("GEOATLAS_DATA_DIR", tempfile.gettempdir())
os.makedirs(DATA_DIR, exist_ok=True)
DB_FILE = os.path.join(DATA_DIR, "geoatlas.db")
_lock = threading.Lock()
TEACHERS_CACHE_VERSION: int = 0
BRANDING_CACHE_VERSION: int = 0


def _conn():
    c = sqlite3.connect(DB_FILE, timeout=10.0)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA busy_timeout=10000;")
    c.execute("PRAGMA synchronous=NORMAL;")
    c.execute("PRAGMA temp_store=MEMORY;")
    return c


@contextmanager
def _read_conn():
    """Open an isolated read connection for concurrent WAL reads without global lock contention."""
    conn = _conn()
    try:
        yield conn
    finally:
        conn.close()


def _exec_sql_statements(conn: sqlite3.Connection, sql: str) -> None:
    """Execute semicolon-separated DDL statements inside the caller's transaction."""
    for stmt in sql.split(";"):
        clean = stmt.strip()
        if clean:
            conn.execute(clean)


def _assert_writable_data_paths() -> None:
    """Fail closed if DATA_DIR or DB_FILE is a symlink or not writable by the current UID."""
    if os.path.islink(DATA_DIR):
        raise PermissionError(
            f"Refusing to use symlinked GEOATLAS_DATA_DIR: {DATA_DIR}"
        )
    if not os.path.isdir(DATA_DIR):
        os.makedirs(DATA_DIR, exist_ok=True)
    if os.path.exists(DB_FILE) and os.path.islink(DB_FILE):
        raise PermissionError(
            f"Refusing to open symlinked SQLite database: {DB_FILE}"
        )
    if not os.access(DATA_DIR, os.R_OK | os.W_OK):
        raise PermissionError(
            f"GEOATLAS_DATA_DIR is not writable ({DATA_DIR}). "
            "If upgrading a legacy root-owned Docker volume, run scripts/migrate_volume_permissions.py."
        )
    if os.path.exists(DB_FILE) and not os.access(DB_FILE, os.R_OK | os.W_OK):
        raise PermissionError(
            f"SQLite database is not writable ({DB_FILE}). "
            "If upgrading a legacy root-owned Docker volume, run scripts/migrate_volume_permissions.py."
        )


def init_db():
    with _lock:
        _assert_writable_data_paths()
        conn = _conn()
        try:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            _exec_sql_statements(conn, """
                CREATE TABLE IF NOT EXISTS results (
                    submission_id TEXT PRIMARY KEY,
                    date TEXT,
                    email TEXT,
                    name TEXT,
                    grp TEXT,
                    quiz_type TEXT,
                    region TEXT,
                    mode TEXT,
                    score INTEGER,
                    max_score INTEGER,
                    accuracy INTEGER,
                    time_spent TEXT,
                    is_exam INTEGER,
                    verification_status TEXT NOT NULL DEFAULT 'legacy_unverified',
                    is_adaptive INTEGER DEFAULT 0,
                    exam_token TEXT,
                    violations INTEGER,
                    exam_status TEXT,
                    session_id TEXT,
                    teacher_id TEXT,
                    mistakes_log TEXT,
                    client_timestamp INTEGER,
                    created_at REAL
                );
                CREATE INDEX IF NOT EXISTS idx_results_email ON results(email);
                CREATE INDEX IF NOT EXISTS idx_results_email_normalized ON results(lower(email));
                CREATE INDEX IF NOT EXISTS idx_results_teacher ON results(teacher_id);
                CREATE INDEX IF NOT EXISTS idx_results_created_at ON results(created_at);
                CREATE INDEX IF NOT EXISTS idx_results_session ON results(session_id);
                CREATE INDEX IF NOT EXISTS idx_results_exam_token ON results(exam_token);

                CREATE TABLE IF NOT EXISTS groups (
                    id TEXT PRIMARY KEY,
                    name TEXT,
                    description TEXT,
                    students TEXT,
                    teacher_id TEXT,
                    created_at TEXT,
                    updated_at REAL
                );
                CREATE INDEX IF NOT EXISTS idx_groups_teacher ON groups(teacher_id);

                CREATE TABLE IF NOT EXISTS auth_sessions (
                    email TEXT PRIMARY KEY,
                    code TEXT,
                    expires_at REAL,
                    name TEXT,
                    grp TEXT
                );

                CREATE TABLE IF NOT EXISTS sessions_history (
                    session_id TEXT PRIMARY KEY,
                    data TEXT,
                    updated_at REAL
                );

                CREATE TABLE IF NOT EXISTS teachers (
                    teacher_id TEXT PRIMARY KEY,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    full_name TEXT,
                    organization TEXT,
                    department TEXT,
                    role TEXT
                );

                CREATE TABLE IF NOT EXISTS branding (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS active_session (
                    id INTEGER PRIMARY KEY CHECK (id = 1),
                    session_data TEXT NOT NULL,
                    updated_at REAL
                );

                CREATE TABLE IF NOT EXISTS exam_sessions (
                    session_id TEXT PRIMARY KEY,
                    teacher_id TEXT NOT NULL,
                    group_id TEXT NOT NULL,
                    session_data TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at_ms INTEGER NOT NULL,
                    end_at_ms INTEGER NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_exam_sessions_teacher ON exam_sessions(teacher_id,status,started_at_ms);
                CREATE INDEX IF NOT EXISTS idx_exam_sessions_group ON exam_sessions(group_id,status,started_at_ms);
                CREATE UNIQUE INDEX IF NOT EXISTS idx_exam_active_group ON exam_sessions(group_id) WHERE status='active';

                CREATE TABLE IF NOT EXISTS legacy_migrations (
                    source_name TEXT PRIMARY KEY,
                    source_sha256 TEXT NOT NULL,
                    source_count INTEGER NOT NULL,
                    verified_count INTEGER NOT NULL,
                    completed_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS site_stats (
                    key TEXT PRIMARY KEY,
                    value INTEGER NOT NULL DEFAULT 0,
                    updated_at REAL
                );

                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT UNIQUE NOT NULL,
                    full_name TEXT NOT NULL DEFAULT '',
                    grp TEXT NOT NULL DEFAULT '',
                    password_hash TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL DEFAULT 'student',
                    email_verified INTEGER NOT NULL DEFAULT 0,
                    email_verified_at REAL,
                    university_verified INTEGER NOT NULL DEFAULT 0,
                    university_email_verified INTEGER NOT NULL DEFAULT 0,
                    university_auth_provider TEXT NOT NULL DEFAULT '',
                    university_verified_at REAL,
                    oidc_subject TEXT,
                    oidc_issuer TEXT,
                    accepted_terms_at REAL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE UNIQUE INDEX IF NOT EXISTS idx_users_oidc_sub ON users(oidc_issuer, oidc_subject) WHERE oidc_subject IS NOT NULL;

                CREATE TABLE IF NOT EXISTS user_sessions (
                    session_id_hash TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    auth_method TEXT NOT NULL DEFAULT 'password'
                );
                CREATE INDEX IF NOT EXISTS idx_user_sessions_user ON user_sessions(user_id);

                CREATE TABLE IF NOT EXISTS email_verifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL,
                    purpose TEXT NOT NULL,
                    code_hash TEXT NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 5,
                    expires_at REAL NOT NULL,
                    used_at REAL,
                    created_at REAL NOT NULL,
                    resend_available_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_email_verif_lookup ON email_verifications(email, purpose, created_at);

                CREATE TABLE IF NOT EXISTS oidc_states (
                    state_hash TEXT PRIMARY KEY,
                    nonce TEXT NOT NULL,
                    code_verifier TEXT NOT NULL,
                    next_url TEXT NOT NULL DEFAULT '/',
                    expires_at REAL NOT NULL,
                    used_at REAL
                );

                CREATE TABLE IF NOT EXISTS auth_login_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    auth_method TEXT NOT NULL DEFAULT 'password',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_auth_login_events_time ON auth_login_events(created_at);
                CREATE INDEX IF NOT EXISTS idx_auth_login_events_user ON auth_login_events(user_id, created_at);

                CREATE TABLE IF NOT EXISTS telemetry_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    target TEXT NOT NULL DEFAULT '',
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_telemetry_events_type_time ON telemetry_events(event_type, created_at);

                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    actor_role TEXT NOT NULL DEFAULT 'system',
                    summary TEXT NOT NULL,
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_audit_events_type_time ON audit_events(event_type, created_at);

                CREATE TABLE IF NOT EXISTS student_term_progress (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    term_slug TEXT NOT NULL,
                    viewed_at REAL,
                    card_status TEXT NOT NULL DEFAULT 'none',
                    repetitions INTEGER NOT NULL DEFAULT 0,
                    last_reviewed_at REAL,
                    next_review_at REAL,
                    verified_at REAL,
                    updated_at REAL NOT NULL,
                    UNIQUE(user_id, term_slug)
                );
                CREATE INDEX IF NOT EXISTS idx_stp_user_term ON student_term_progress(user_id, term_slug);
                CREATE INDEX IF NOT EXISTS idx_stp_user_review ON student_term_progress(user_id, next_review_at);

                CREATE TABLE IF NOT EXISTS student_term_events (
                    user_id INTEGER NOT NULL,
                    event_id TEXT NOT NULL,
                    term_slug TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (user_id, event_id)
                );

                CREATE TABLE IF NOT EXISTS practice_attempts (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    submission_id TEXT NOT NULL UNIQUE,
                    user_id INTEGER NOT NULL,
                    task_id TEXT NOT NULL,
                    task_type TEXT NOT NULL,
                    region TEXT NOT NULL,
                    difficulty TEXT NOT NULL DEFAULT 'basic',
                    target_object_id TEXT DEFAULT '',
                    target_object_name TEXT DEFAULT '',
                    user_answer TEXT DEFAULT '',
                    correct_answer TEXT DEFAULT '',
                    is_correct INTEGER NOT NULL,
                    term_slug TEXT DEFAULT '',
                    source_info TEXT DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_pa_user_time ON practice_attempts(user_id, created_at);
                CREATE INDEX IF NOT EXISTS idx_pa_user_type ON practice_attempts(user_id, task_type);

                CREATE TABLE IF NOT EXISTS app_error_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'http_5xx',
                    route TEXT NOT NULL,
                    status_code INTEGER NOT NULL DEFAULT 500,
                    duration_ms REAL NOT NULL DEFAULT 0.0,
                    error_type TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_app_errors_time ON app_error_events(created_at);

                CREATE TABLE IF NOT EXISTS lab_projects (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    region TEXT NOT NULL DEFAULT 'rostov',
                    state_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_lab_projects_user ON lab_projects(user_id, updated_at DESC);

                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version INTEGER PRIMARY KEY,
                    name TEXT NOT NULL,
                    applied_at REAL NOT NULL
                );
            """)
            conn.commit()
            _run_schema_migrations(conn)
            conn.commit()
            global TEACHERS_CACHE_VERSION, BRANDING_CACHE_VERSION
            TEACHERS_CACHE_VERSION += 1
            BRANDING_CACHE_VERSION += 1
        finally:
            conn.close()


def _migrate_v1_core_columns_and_indexes(conn: sqlite3.Connection) -> None:
    for table, column, declaration in (
        ("results", "is_adaptive", "INTEGER DEFAULT 0"),
        ("results", "user_id", "INTEGER DEFAULT NULL"),
        ("results", "verification_status", "TEXT NOT NULL DEFAULT 'legacy_unverified'"),
        ("results", "region", "TEXT DEFAULT NULL"),
        ("results", "mode", "TEXT DEFAULT NULL"),
        ("telemetry_events", "actor_hash", "TEXT NOT NULL DEFAULT ''"),
    ):
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {declaration}")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_telemetry_actor ON telemetry_events(actor_hash, event_type, created_at)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_results_user_id ON results(user_id)")


def _migrate_v2_lab_and_error_indexes(conn: sqlite3.Connection) -> None:
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lab_projects_user ON lab_projects(user_id, updated_at DESC)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_app_errors_time ON app_error_events(created_at)")


def _migrate_v3_education(conn: sqlite3.Connection) -> None:
    _exec_sql_statements(conn, """
        CREATE TABLE IF NOT EXISTS edu_groups (
            id TEXT PRIMARY KEY, owner_id INTEGER NOT NULL REFERENCES users(id),
            name TEXT NOT NULL, discipline TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
            archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
            created_at REAL NOT NULL, updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_edu_groups_owner ON edu_groups(owner_id,archived);
        CREATE TABLE IF NOT EXISTS edu_members (
            group_id TEXT NOT NULL REFERENCES edu_groups(id),
            user_id INTEGER NOT NULL REFERENCES users(id),
            joined_at REAL NOT NULL,
            PRIMARY KEY(group_id,user_id)
        );
        CREATE INDEX IF NOT EXISTS idx_edu_members_user ON edu_members(user_id);
        CREATE TABLE IF NOT EXISTS edu_invites (
            id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES edu_groups(id),
            token_hash TEXT NOT NULL UNIQUE, expires_at REAL NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0 CHECK(revoked IN (0,1)),
            created_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_edu_invites_group ON edu_invites(group_id);
        CREATE TABLE IF NOT EXISTS edu_assignments (
            id TEXT PRIMARY KEY, group_id TEXT NOT NULL REFERENCES edu_groups(id),
            current_version INTEGER NOT NULL DEFAULT 1,
            status TEXT NOT NULL CHECK(status IN ('draft','published','archived')),
            created_at REAL NOT NULL, updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_edu_assignments_group ON edu_assignments(group_id,status);
        CREATE TABLE IF NOT EXISTS edu_assignment_versions (
            assignment_id TEXT NOT NULL REFERENCES edu_assignments(id),
            version INTEGER NOT NULL, specification_json TEXT NOT NULL,
            created_at REAL NOT NULL,
            PRIMARY KEY(assignment_id,version)
        );
        CREATE TABLE IF NOT EXISTS edu_submissions (
            id TEXT PRIMARY KEY, assignment_id TEXT NOT NULL REFERENCES edu_assignments(id),
            student_id INTEGER NOT NULL REFERENCES users(id),
            attempt INTEGER NOT NULL, assignment_version INTEGER NOT NULL,
            project_id INTEGER REFERENCES lab_projects(id) ON DELETE SET NULL,
            snapshot_json TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('submitted','revision','reviewed')),
            submitted_at REAL NOT NULL,
            UNIQUE(assignment_id,student_id,attempt)
        );
        CREATE INDEX IF NOT EXISTS idx_edu_submissions_student ON edu_submissions(student_id,submitted_at);
        CREATE INDEX IF NOT EXISTS idx_edu_submissions_assignment ON edu_submissions(assignment_id,status);
        CREATE TABLE IF NOT EXISTS edu_reviews (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            submission_id TEXT NOT NULL REFERENCES edu_submissions(id),
            reviewer_id INTEGER NOT NULL REFERENCES users(id),
            action TEXT NOT NULL CHECK(action IN ('revision','reviewed')),
            score REAL, comment TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_edu_reviews_submission ON edu_reviews(submission_id,created_at);
        CREATE TABLE IF NOT EXISTS edu_notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            kind TEXT NOT NULL, ref_id TEXT NOT NULL,
            message TEXT NOT NULL, created_at REAL NOT NULL,
            read_at REAL, UNIQUE(user_id,kind,ref_id)
        );
        CREATE INDEX IF NOT EXISTS idx_edu_notifications_user ON edu_notifications(user_id,read_at,created_at);
    """)


def _migrate_v4_education_work(conn: sqlite3.Connection) -> None:
    conn.execute("""CREATE TABLE IF NOT EXISTS edu_work (
        assignment_id TEXT NOT NULL REFERENCES edu_assignments(id),
        student_id INTEGER NOT NULL REFERENCES users(id),
        project_id INTEGER NOT NULL REFERENCES lab_projects(id) ON DELETE CASCADE,
        updated_at REAL NOT NULL,
        PRIMARY KEY(assignment_id,student_id)
    )""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_edu_work_student ON edu_work(student_id)")


def _migrate_v5_edu_atlases(conn: sqlite3.Connection) -> None:
    _exec_sql_statements(conn, """
        CREATE TABLE IF NOT EXISTS edu_atlases (
            id TEXT PRIMARY KEY,
            owner_id INTEGER REFERENCES users(id),
            is_system INTEGER NOT NULL DEFAULT 0 CHECK(is_system IN (0,1)),
            title TEXT NOT NULL,
            discipline TEXT NOT NULL,
            region TEXT NOT NULL CHECK(region IN ('rostov','krasnodar','both')),
            category TEXT NOT NULL DEFAULT 'regional',
            description TEXT NOT NULL DEFAULT '',
            goals TEXT NOT NULL DEFAULT '',
            visibility TEXT NOT NULL DEFAULT 'private' CHECK(visibility IN ('private','group','published')),
            status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','published','archived')),
            current_version INTEGER NOT NULL DEFAULT 0,
            draft_json TEXT NOT NULL,
            draft_rev INTEGER NOT NULL DEFAULT 1,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_edu_atlases_owner ON edu_atlases(owner_id, status, updated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_edu_atlases_pub ON edu_atlases(visibility, status, region);

        CREATE TABLE IF NOT EXISTS edu_atlas_versions (
            atlas_id TEXT NOT NULL REFERENCES edu_atlases(id) ON DELETE CASCADE,
            version INTEGER NOT NULL,
            title TEXT NOT NULL,
            discipline TEXT NOT NULL,
            region TEXT NOT NULL,
            category TEXT NOT NULL,
            description TEXT NOT NULL,
            goals TEXT NOT NULL,
            snapshot_json TEXT NOT NULL,
            published_by INTEGER REFERENCES users(id),
            published_at REAL NOT NULL,
            PRIMARY KEY(atlas_id, version)
        );

        CREATE TABLE IF NOT EXISTS edu_atlas_assignments (
            id TEXT PRIMARY KEY,
            atlas_id TEXT NOT NULL REFERENCES edu_atlases(id),
            atlas_version INTEGER NOT NULL,
            group_id TEXT NOT NULL REFERENCES edu_groups(id),
            chapter_ids_json TEXT NOT NULL DEFAULT '[]',
            linked_assignment_ids_json TEXT NOT NULL DEFAULT '[]',
            due_at REAL,
            assigned_by INTEGER NOT NULL REFERENCES users(id),
            created_at REAL NOT NULL,
            UNIQUE(atlas_id, group_id)
        );
        CREATE INDEX IF NOT EXISTS idx_edu_atlas_assign_group ON edu_atlas_assignments(group_id, due_at);

        CREATE TABLE IF NOT EXISTS edu_atlas_progress (
            user_id INTEGER NOT NULL REFERENCES users(id),
            atlas_id TEXT NOT NULL REFERENCES edu_atlases(id),
            atlas_version INTEGER NOT NULL,
            chapter_id TEXT NOT NULL,
            viewed_at REAL,
            self_completed_at REAL,
            updated_at REAL NOT NULL,
            PRIMARY KEY(user_id, atlas_id, atlas_version, chapter_id)
        );
        CREATE INDEX IF NOT EXISTS idx_edu_atlas_prog_user ON edu_atlas_progress(user_id, atlas_id);
    """)


def _migrate_v6_legal_compliance(conn: sqlite3.Connection) -> None:
    """Create schema tables for legal document versioning, consents, privacy requests, and moderation."""
    _exec_sql_statements(conn, """
        CREATE TABLE IF NOT EXISTS legal_document_versions (
            doc_key TEXT NOT NULL,
            version TEXT NOT NULL,
            title TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'draft',
            effective_at REAL,
            content_sha256 TEXT NOT NULL,
            approved_by_label TEXT NOT NULL DEFAULT '',
            updated_at REAL NOT NULL,
            PRIMARY KEY(doc_key, version)
        );

        CREATE TABLE IF NOT EXISTS user_consents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL REFERENCES users(id),
            doc_key TEXT NOT NULL,
            doc_version TEXT NOT NULL,
            purpose TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'granted',
            granted_at REAL NOT NULL,
            revoked_at REAL,
            doc_sha256 TEXT NOT NULL DEFAULT '',
            evidence_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE INDEX IF NOT EXISTS idx_user_consents_user ON user_consents(user_id, doc_key, granted_at DESC);

        CREATE TABLE IF NOT EXISTS privacy_requests (
            id TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id),
            request_type TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            payload_json TEXT NOT NULL DEFAULT '{}',
            resolution_note TEXT NOT NULL DEFAULT '',
            reviewed_by INTEGER REFERENCES users(id),
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_privacy_requests_user ON privacy_requests(user_id, created_at DESC);

        CREATE TABLE IF NOT EXISTS user_privacy_prefs (
            user_id INTEGER PRIMARY KEY REFERENCES users(id),
            optional_email_notifications INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL
        );

        CREATE TABLE IF NOT EXISTS content_reports (
            id TEXT PRIMARY KEY,
            reporter_user_id INTEGER REFERENCES users(id),
            target_type TEXT NOT NULL,
            target_id TEXT NOT NULL,
            reason TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            admin_note TEXT NOT NULL DEFAULT '',
            reviewed_by INTEGER REFERENCES users(id),
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_content_reports_status ON content_reports(status, created_at DESC);

        CREATE TABLE IF NOT EXISTS content_restrictions (
            target_type TEXT NOT NULL,
            target_id TEXT NOT NULL,
            restricted_at REAL NOT NULL,
            restricted_by INTEGER REFERENCES users(id),
            reason TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(target_type, target_id)
        );
    """)


def _migrate_v7_user_maps(conn: sqlite3.Connection) -> None:
    """Persistent, versioned maps stored separately from bundled cartography."""
    _exec_sql_statements(conn, """
        CREATE TABLE IF NOT EXISTS user_maps (
            id TEXT PRIMARY KEY,
            slug TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','verified','published','hidden','error')),
            current_version INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS user_map_versions (
            map_id TEXT NOT NULL REFERENCES user_maps(id) ON DELETE CASCADE,
            version INTEGER NOT NULL,
            status TEXT NOT NULL DEFAULT 'draft' CHECK(status IN ('draft','verified','published','hidden','error')),
            staging_name TEXT NOT NULL DEFAULT '',
            geometry_path TEXT NOT NULL DEFAULT '',
            sha256 TEXT NOT NULL DEFAULT '',
            size_bytes INTEGER NOT NULL DEFAULT 0,
            object_count INTEGER NOT NULL DEFAULT 0,
            crs TEXT NOT NULL DEFAULT '',
            fields_json TEXT NOT NULL DEFAULT '[]',
            name_field TEXT NOT NULL DEFAULT '',
            id_field TEXT NOT NULL DEFAULT '',
            source TEXT NOT NULL DEFAULT '',
            license TEXT NOT NULL DEFAULT '',
            source_date TEXT NOT NULL DEFAULT '',
            rights_confirmed INTEGER NOT NULL DEFAULT 0,
            legal_reviewed INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            PRIMARY KEY(map_id, version)
        );
        CREATE INDEX IF NOT EXISTS idx_user_maps_status ON user_maps(status, updated_at DESC);
    """)


def _migrate_statistics(conn):
    from geo_statistics import migrate
    migrate(conn)


def _migrate_v9_perf_indexes(conn: sqlite3.Connection) -> None:
    """Add missing indexes identified by EXPLAIN QUERY PLAN for analytics and leaderboard."""
    conn.execute("CREATE INDEX IF NOT EXISTS idx_user_sessions_time ON user_sessions(created_at)")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_telemetry_created_type "
        "ON telemetry_events(created_at, event_type, target)"
    )
    existing_cols = {row["name"] for row in conn.execute("PRAGMA table_info(results)")}
    if {"is_exam", "accuracy", "score", "created_at"} <= existing_cols:
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_results_leaderboard "
            "ON results(COALESCE(is_exam, 0), accuracy DESC, score DESC, created_at ASC)"
        )


def _migrate_v10_technical_feedback(conn: sqlite3.Connection) -> None:
    """Create technical_feedback table for safe user issue reporting and admin triage."""
    _exec_sql_statements(conn, """
        CREATE TABLE IF NOT EXISTS technical_feedback (
            id TEXT PRIMARY KEY,
            user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
            category TEXT NOT NULL CHECK(category IN (
                'map_layer','data_stats','ui_a11y','auth_access','performance','education','other'
            )),
            module TEXT NOT NULL DEFAULT '',
            app_version TEXT NOT NULL DEFAULT '',
            region TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL,
            details TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new','in_review','resolved','closed')),
            admin_note TEXT NOT NULL DEFAULT '',
            history_json TEXT NOT NULL DEFAULT '[]',
            reviewed_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_tech_feedback_status ON technical_feedback(status, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_tech_feedback_category ON technical_feedback(category, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_tech_feedback_user ON technical_feedback(user_id, created_at DESC);
    """)


def _migrate_v11_personal_workspace(conn: sqlite3.Connection) -> None:
    _exec_sql_statements(conn, """
        CREATE TABLE IF NOT EXISTS user_achievements (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            achievement_id TEXT NOT NULL,
            earned_at REAL NOT NULL,
            PRIMARY KEY(user_id, achievement_id)
        );
        CREATE TABLE IF NOT EXISTS personal_duels (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            match_key TEXT NOT NULL,
            mode TEXT NOT NULL, region TEXT NOT NULL,
            outcome TEXT NOT NULL CHECK(outcome IN ('win','loss','draw')),
            score INTEGER NOT NULL, opponent_score INTEGER NOT NULL,
            finished_at REAL NOT NULL,
            streak INTEGER NOT NULL, fast INTEGER NOT NULL, perfect_puzzle INTEGER NOT NULL,
            PRIMARY KEY(user_id, match_key)
        );
        CREATE INDEX IF NOT EXISTS idx_personal_duels_time ON personal_duels(user_id, finished_at DESC);
    """)


SCHEMA_MIGRATIONS = (
    (1, "2.3.1_core_and_lab_projects", _migrate_v1_core_columns_and_indexes),
    (2, "2.3.1_lab_and_error_indexes", _migrate_v2_lab_and_error_indexes),
    (3, "2.3.2_education", _migrate_v3_education),
    (4, "2.3.2_education_work", _migrate_v4_education_work),
    (5, "3.0.0_edu_atlases", _migrate_v5_edu_atlases),
    (6, "3.0.0_rc2_legal_compliance", _migrate_v6_legal_compliance),
    (7, "3.1.1_persistent_user_maps", _migrate_v7_user_maps),
    (8, "3.4.0_statistics", _migrate_statistics),
    (9, "3.6.0_perf_indexes", _migrate_v9_perf_indexes),
    (10, "3.8.0_technical_feedback", _migrate_v10_technical_feedback),
    (11, "4.1.2_personal_workspace", _migrate_v11_personal_workspace),
)


def _run_schema_migrations(conn: sqlite3.Connection) -> None:
    applied = {
        int(row["version"])
        for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
    }
    for version, name, fn in SCHEMA_MIGRATIONS:
        if version in applied:
            continue
        if not conn.in_transaction:
            conn.execute("BEGIN IMMEDIATE")
        try:
            fn(conn)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, time.time()),
            )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        applied.add(version)

# Results

def load_results(*, email: Optional[str] = None, user_id: Optional[int] = None,
                 emails: Optional[List[str]] = None, verification_status: Optional[str] = None,
                 limit: Optional[int] = None, offset: int = 0) -> List[Dict[str, Any]]:
    with _read_conn() as conn:
        clauses = []
        params: List[Any] = []
        if email is not None and user_id is not None:
            clauses.append("(lower(email) = ? OR user_id = ?)")
            params.extend((email.strip().lower(), user_id))
        elif email is not None:
            clauses.append("lower(email) = ?")
            params.append(email.strip().lower())
        elif user_id is not None:
            clauses.append("user_id = ?")
            params.append(user_id)
        if emails is not None:
            if not emails:
                return []
            normalized = sorted({str(value).strip().lower() for value in emails if value})
            if not normalized:
                return []
            clauses.append(f"lower(email) IN ({','.join('?' for _ in normalized)})")
            params.extend(normalized)
        if verification_status is not None:
            clauses.append("verification_status = ?")
            params.append(verification_status)
        query = "SELECT * FROM results"
        if clauses:
            query += " WHERE " + " AND ".join(clauses)
        query += " ORDER BY created_at ASC"
        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            params.extend((max(1, min(int(limit), 500)), max(0, int(offset))))
        cur = conn.execute(query, params)
        out = []
        for row in cur.fetchall():
            d = dict(row)
            d["is_exam"] = bool(d.get("is_exam"))
            d["is_adaptive"] = bool(d.get("is_adaptive", 0))
            d["max_score"] = d.get("max_score") or 0
            d["accuracy"] = d.get("accuracy") or 0
            try:
                d["mistakes_log"] = json.loads(d.get("mistakes_log") or "[]")
            except Exception:
                d["mistakes_log"] = []
            d["group"] = d.pop("grp", "")
            if not d.get("teacher_id"):
                d["teacher_id"] = "teacher-petrov" if "эконом" in str(d.get("group", "")).lower() else "teacher-ivanov"
            out.append(d)
        return out


def load_public_leaderboard(limit: int = 25) -> List[Dict[str, Any]]:
    """Return an explicit public projection of training results only."""
    with _read_conn() as conn:
        rows = conn.execute("""
            SELECT quiz_type, score, max_score, accuracy
            FROM results WHERE COALESCE(is_exam, 0) = 0
            ORDER BY accuracy DESC, score DESC, created_at ASC
            LIMIT ?
        """, (min(max(int(limit), 1), 25),)).fetchall()
        return [
            {
                "rank": index,
                "name": f"Участник №{index}",
                "quiz_type": row["quiz_type"],
                "score": row["score"],
                "max_score": row["max_score"],
                "accuracy": row["accuracy"],
            }
            for index, row in enumerate(rows, start=1)
        ]

def save_result(result: Dict[str, Any]) -> Dict[str, Any]:
    sub_id = str(result.get("submission_id") or "").strip()
    if not sub_id:
        return {"status": "error", "detail": "submission_id required"}
    with _lock:
        conn = _conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT user_id, email, score, accuracy, verification_status FROM results WHERE submission_id = ?",
                (sub_id,)
            ).fetchone()
            if existing:
                if (result.get("user_id") is not None and existing["user_id"] != result.get("user_id")) or \
                   (result.get("user_id") is None and str(existing["email"] or "").lower() != str(result.get("email") or "").lower()):
                    return {"status": "conflict", "detail": "submission_id belongs to another user"}
                return {"status": "ok", "deduplicated": True, "updated": False,
                        "score": existing["score"], "accuracy": existing["accuracy"],
                        "verification_status": existing["verification_status"]}
            conn.execute("""
                INSERT INTO results (
                    submission_id, date, email, name, grp, quiz_type,
                    region, mode,
                    score, max_score, accuracy, time_spent, is_exam, is_adaptive,
                    exam_token, violations, exam_status, session_id,
                    teacher_id, mistakes_log, client_timestamp, created_at,
                    user_id, verification_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                sub_id,
                result.get("date", ""),
                result.get("email", ""),
                result.get("name", ""),
                result.get("group", ""),
                result.get("quiz_type", ""),
                result.get("region"),
                result.get("mode"),
                result.get("score", 0),
                result.get("max_score", 0),
                result.get("accuracy", 0),
                result.get("time_spent", ""),
                1 if result.get("is_exam") else 0,
                1 if result.get("is_adaptive") else 0,
                result.get("exam_token", ""),
                result.get("violations", 0),
                result.get("exam_status", "Сдано"),
                result.get("session_id", ""),
                result.get("teacher_id", ""),
                json.dumps(result.get("mistakes_log", []), ensure_ascii=False),
                result.get("client_timestamp", 0),
                time.time(),
                result.get("user_id"),
                result.get("verification_status", "legacy_unverified"),
            ))
            conn.commit()
            return {"status": "ok", "deduplicated": False,
                    "score": result.get("score", 0), "accuracy": result.get("accuracy", 0),
                    "verification_status": result.get("verification_status", "legacy_unverified")}
        finally:
            conn.close()

# Groups

def load_groups() -> List[Dict[str, Any]]:
    with _read_conn() as conn:
        cur = conn.execute("SELECT * FROM groups ORDER BY created_at ASC")
        out = []
        for row in cur.fetchall():
            d = dict(row)
            try:
                d["students"] = json.loads(d.get("students") or "[]")
            except Exception:
                d["students"] = []
            out.append(d)
        return out

def save_group(group: Dict[str, Any]) -> None:
    with _lock:
        conn = _conn()
        try:
            conn.execute("""
                INSERT INTO groups (id, name, description, students, teacher_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name,
                    description=excluded.description,
                    students=excluded.students,
                    teacher_id=excluded.teacher_id,
                    updated_at=excluded.updated_at
            """, (
                group.get("id", ""),
                group.get("name", ""),
                group.get("description", ""),
                json.dumps(group.get("students", []), ensure_ascii=False),
                group.get("teacher_id", "teacher-ivanov"),
                group.get("created_at", ""),
                time.time()
            ))
            conn.commit()
        finally:
            conn.close()

def delete_group(group_id: str) -> None:
    with _lock:
        conn = _conn()
        try:
            conn.execute("DELETE FROM groups WHERE id = ?", (group_id,))
            conn.commit()
        finally:
            conn.close()

# Auth

def save_auth_session(email: str, record: Dict[str, Any]) -> None:
    with _lock:
        conn = _conn()
        try:
            conn.execute("""
                INSERT INTO auth_sessions (email, code, expires_at, name, grp)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(email) DO UPDATE SET
                    code=excluded.code,
                    expires_at=excluded.expires_at,
                    name=excluded.name,
                    grp=excluded.grp
            """, (
                email,
                record.get("code", ""),
                record.get("expires_at", 0),
                record.get("name", ""),
                record.get("group", "")
            ))
            conn.commit()
        finally:
            conn.close()

def pop_auth_session(email: str) -> Optional[Dict[str, Any]]:
    with _lock:
        conn = _conn()
        try:
            row = conn.execute("SELECT * FROM auth_sessions WHERE email = ?", (email,)).fetchone()
            if not row:
                return None
            conn.execute("DELETE FROM auth_sessions WHERE email = ?", (email,))
            conn.commit()
            d = dict(row)
            d["group"] = d.pop("grp", "")
            return d
        finally:
            conn.close()

def cleanup_expired_auth() -> None:
    with _lock:
        conn = _conn()
        try:
            conn.execute("DELETE FROM auth_sessions WHERE expires_at < ?", (time.time(),))
            conn.commit()
        finally:
            conn.close()

# Sessions History

def load_sessions_history() -> List[Dict[str, Any]]:
    with _read_conn() as conn:
        cur = conn.execute("SELECT data FROM sessions_history ORDER BY updated_at ASC")
        out = []
        for row in cur.fetchall():
            try:
                out.append(json.loads(row["data"]))
            except Exception:
                pass
        return out

def record_session_history(session_data: Dict[str, Any]) -> None:
    sess_id = session_data.get("sessionId") or session_data.get("session_id")
    if not sess_id:
        return
    with _lock:
        conn = _conn()
        try:
            conn.execute("""
                INSERT INTO sessions_history (session_id, data, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    data=excluded.data,
                    updated_at=excluded.updated_at
            """, (sess_id, json.dumps(session_data, ensure_ascii=False), time.time()))
            conn.commit()
        finally:
            conn.close()

# Heatmap Analytics

def get_student_mistakes_heatmap(email: str, region: Optional[str] = None, user_id: Optional[int] = None) -> Dict[str, Any]:
    """Агрегирует статистику ошибок студента по объектам и категориям (обратная совместимость + практика)."""
    email_clean = (email or "").strip().lower()
    if not email_clean and user_id is None:
        return {"by_object": {}, "by_type": {}, "total_tests": 0}

    with _read_conn() as conn:
        if user_id is not None and email_clean:
            cur = conn.execute(
                "SELECT quiz_type, mistakes_log, accuracy, date, session_id "
                "FROM results WHERE user_id = ? OR LOWER(email) = ? ORDER BY created_at ASC",
                (user_id, email_clean),
            )
        elif user_id is not None:
            cur = conn.execute(
                "SELECT quiz_type, mistakes_log, accuracy, date, session_id "
                "FROM results WHERE user_id = ? ORDER BY created_at ASC",
                (user_id,),
            )
        else:
            cur = conn.execute(
                "SELECT quiz_type, mistakes_log, accuracy, date, session_id "
                "FROM results WHERE LOWER(email) = ? ORDER BY created_at ASC",
                (email_clean,),
            )
        rows = cur.fetchall()
        pa_rows = []
        if user_id is not None:
            pa_rows = conn.execute(
                "SELECT task_id, task_type, region, target_object_id, target_object_name, "
                "user_answer, correct_answer, is_correct, term_slug, source_info, created_at "
                "FROM practice_attempts WHERE user_id = ? ORDER BY created_at ASC",
                (user_id,),
            ).fetchall()

    by_object: Dict[str, Dict[str, Any]] = {}
    by_type: Dict[str, Dict[str, Any]] = {}
    total_tests = len(rows)

    for row in rows:
        quiz_type = str(row["quiz_type"] or "").lower()
        date_str = str(row["date"] or "")
        try:
            mistakes = json.loads(row["mistakes_log"] or "[]")
            if not isinstance(mistakes, list):
                mistakes = []
        except Exception:
            mistakes = []

        if "река" in quiz_type or "river" in quiz_type or "гидро" in quiz_type:
            q_type = "river"
        elif "центр" in quiz_type or "center" in quiz_type:
            q_type = "center"
        elif "тополог" in quiz_type or "сосед" in quiz_type or "neighbor" in quiz_type:
            q_type = "neighbor"
        elif "пазл" in quiz_type or "puzzle" in quiz_type:
            q_type = "puzzle"
        else:
            q_type = "district"

        if q_type not in by_type:
            by_type[q_type] = {"errors": 0, "total_tests": 0}
        by_type[q_type]["total_tests"] += 1
        by_type[q_type]["errors"] += len(mistakes)

        for entry in mistakes:
            if isinstance(entry, dict):
                name = str(entry.get("object_name") or entry.get("correct_answer") or "").strip()
                entry_type = str(entry.get("task_type") or q_type)
                entry_date = str(entry.get("date") or date_str)
                term_slug = str(entry.get("term_slug") or "")
                obj_id = str(entry.get("object_id") or "")
            else:
                name = str(entry).strip()
                entry_type = q_type
                entry_date = date_str
                term_slug = ""
                obj_id = ""
            if not name:
                continue
            if name not in by_object:
                by_object[name] = {
                    "errors": 0,
                    "verified_attempts": 0,
                    "verified_correct": 0,
                    "type": entry_type,
                    "last_date": entry_date,
                    "term_slug": term_slug,
                    "object_id": obj_id,
                }
            by_object[name]["errors"] += 1
            by_object[name]["last_date"] = entry_date
            if term_slug and not by_object[name]["term_slug"]:
                by_object[name]["term_slug"] = term_slug
            if obj_id and not by_object[name]["object_id"]:
                by_object[name]["object_id"] = obj_id

    for pa in pa_rows:
        if region and pa["region"] != region:
            continue
        name = str(pa["target_object_name"] or pa["correct_answer"] or "").strip()
        if not name:
            continue
        q_type = str(pa["task_type"] or "practicum")
        dt_str = time.strftime("%d.%m.%Y", time.localtime(float(pa["created_at"])))
        if q_type not in by_type:
            by_type[q_type] = {"errors": 0, "total_tests": 0}
        by_type[q_type]["total_tests"] += 1
        if not pa["is_correct"]:
            by_type[q_type]["errors"] += 1

        if name not in by_object:
            by_object[name] = {
                "errors": 0,
                "verified_attempts": 0,
                "verified_correct": 0,
                "type": q_type,
                "last_date": dt_str,
                "term_slug": str(pa["term_slug"] or ""),
                "object_id": str(pa["target_object_id"] or ""),
            }
        by_object[name]["verified_attempts"] += 1
        if pa["is_correct"]:
            by_object[name]["verified_correct"] += 1
        else:
            by_object[name]["errors"] += 1
            by_object[name]["last_date"] = dt_str

    result_objects = {}
    for name, data in by_object.items():
        if data["errors"] == 0 and data["verified_attempts"] == 0:
            continue
        va = data["verified_attempts"]
        if va > 0:
            accuracy: Optional[int] = round((data["verified_correct"] / va) * 100)
            has_valid_accuracy = True
        else:
            # Legacy mistakes_log has no per-object denominator: never fabricate a fake percentage
            accuracy = None
            has_valid_accuracy = False
        result_objects[name] = {
            "errors": data["errors"],
            "total_attempts": va if va > 0 else None,
            "accuracy": accuracy,
            "has_valid_accuracy": has_valid_accuracy,
            "last_date": data["last_date"],
            "type": data["type"],
            "term_slug": data["term_slug"],
            "object_id": data["object_id"],
        }

    return {
        "by_object": result_objects,
        "by_type": by_type,
        "total_tests": total_tests,
        "last_updated": time.strftime("%d.%m.%Y %H:%M", time.localtime()),
    }

# Branding & Configuration

DEFAULT_BRANDING = {
    "org_name": "Институт наук о Земле ЮФУ",
    "org_short": "ЮФУ",
    "brand_title": "GeoAtlas",
    "brand_tag": "SFEDU GIS",
    "sub_title": "Электронная ведомость проверочных работ, контрольных срезов и мониторинг успеваемости",
    "logo_emoji": "🎓",
    "logo_url": "",
    "allowed_email_domain": "sfedu.ru",
    "primary_color": "#2563EB",
    "primary_hover": "#1D4ED8",
    "secondary_color": "#0284C7",
    "accent_color": "#7C3AED",
    "footer_text": "Институт наук о Земле (ИНоЗ) ЮФУ • Кафедра социально-экономической географии и природопользования",
    "university_short": "ЮФУ",
    "university_name": "Институт наук о Земле ЮФУ",
    "portal_title": "GeoAtlas"
}

def _format_branding_map(out: Dict[str, Any]) -> Dict[str, Any]:
    res = DEFAULT_BRANDING.copy()
    res.update(out)
    if "org_short" in res and "university_short" not in res:
        res["university_short"] = res["org_short"]
    elif "university_short" in res and "org_short" not in res:
        res["org_short"] = res["university_short"]
    if "org_name" in res and "university_name" not in res:
        res["university_name"] = res["org_name"]
    elif "university_name" in res and "org_name" not in res:
        res["org_name"] = res["university_name"]
    if "brand_title" in res and "portal_title" not in res:
        res["portal_title"] = res["brand_title"]
    elif "portal_title" in res and "brand_title" not in res:
        res["brand_title"] = res["portal_title"]
    return res


def load_branding_db() -> Dict[str, Any]:
    with _read_conn() as conn:
        cur = conn.execute("SELECT key, value FROM branding")
        out = {}
        for row in cur.fetchall():
            k = row["key"]
            v = row["value"]
            try:
                out[k] = json.loads(v)
            except Exception:
                out[k] = v
        if out:
            return _format_branding_map(out)
    with _lock:
        conn = _conn()
        try:
            cur = conn.execute("SELECT key, value FROM branding")
            out = {}
            for row in cur.fetchall():
                k = row["key"]
                v = row["value"]
                try:
                    out[k] = json.loads(v)
                except Exception:
                    out[k] = v
            if not out:
                for k, v in DEFAULT_BRANDING.items():
                    val_str = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
                    conn.execute("INSERT OR REPLACE INTO branding (key, value) VALUES (?, ?)", (k, val_str))
                conn.commit()
                global BRANDING_CACHE_VERSION
                BRANDING_CACHE_VERSION += 1
                return DEFAULT_BRANDING.copy()
            return _format_branding_map(out)
        finally:
            conn.close()

def save_branding_db(data: Dict[str, Any]) -> None:
    with _lock:
        conn = _conn()
        try:
            for k, v in data.items():
                val_str = json.dumps(v, ensure_ascii=False) if not isinstance(v, str) else v
                conn.execute("INSERT OR REPLACE INTO branding (key, value) VALUES (?, ?)", (k, val_str))
            conn.commit()
            global BRANDING_CACHE_VERSION
            BRANDING_CACHE_VERSION += 1
        finally:
            conn.close()

# Teachers

DEFAULT_TEACHERS = [
    {
        "teacher_id": "teacher-ivanov",
        "username": "prof_ivanov",
        "password_hash": "6f0424d3ac26d28a4326294b3a8d580934f06f603067fb397234caf44952684c",
        "full_name": "Проф. Иванов И. И.",
        "organization": "Институт наук о Земле ЮФУ",
        "department": "Кафедра социально-экономической географии и природопользования",
        "role": "teacher"
    },
    {
        "teacher_id": "teacher-petrov",
        "username": "prof_petrov",
        "password_hash": "d43801ed6e81b4819cb58151905e8ea24dfe483710c99425c4e63bb3b20d5c3f",
        "full_name": "Доц. Петров П. П.",
        "organization": "Экономический факультет ЮФУ",
        "department": "Кафедра экономической географии",
        "role": "teacher"
    },
    {
        "teacher_id": "dean-geo",
        "username": "dean_geo",
        "password_hash": "26192eefa0331ca09ed90b188972f5c678b0140e3ed1ed0804dbaaa164b5cfaf",
        "full_name": "Декан наук о Земле ЮФУ",
        "organization": "Институт наук о Земле ЮФУ",
        "department": "Дирекция Института наук о Земле (ИНоЗ) ЮФУ",
        "role": "dean"
    },
    {
        "teacher_id": "teacher-admin",
        "username": "admin",
        "password_hash": "8c6976e5b5410415bde908bd4dee15dfb167a9c873fc4bb8a81f6f2ab448a918",
        "full_name": "Главный администратор",
        "organization": "Южный федеральный университет",
        "department": "Центр цифровых образовательных технологий",
        "role": "dean"
    },
    {
        "teacher_id": "teacher-smirnov",
        "username": "prof_geo",
        "password_hash": "1205ca9652c34025de31248c15fbf1506be77c22fb7c8e129321fe4a534f3f08",
        "full_name": "Проф. Смирнов А. В.",
        "organization": "Институт наук о Земле ЮФУ",
        "department": "Кафедра социально-экономической географии и природопользования",
        "role": "teacher"
    },
    {
        "teacher_id": "teacher-kuznetsova",
        "username": "prof_eco",
        "password_hash": "e285965f8e5c677a00a73b6dfa08c2e99e6cf58520dd95e19c39ba9bcfa3a700",
        "full_name": "Доц. Кузнецова М. И.",
        "organization": "Экономический факультет ЮФУ",
        "department": "Кафедра экономической географии",
        "role": "teacher"
    },
    {
        "teacher_id": "sfedu-admin",
        "username": "sfedu_admin",
        "password_hash": "81ca427e9d9e82149815dd15876388c60c11c29a86e1e582636b448de6c11d50",
        "full_name": "Деканат наук о Земле",
        "organization": "Институт наук о Земле ЮФУ",
        "department": "Деканат",
        "role": "dean"
    }
]

def ensure_bootstrap_admin() -> None:
    """Idempotently bootstraps an admin account in production without overwriting existing passwords/roles."""
    env_mode = os.environ.get("ENVIRONMENT", "development").strip().lower()
    if env_mode != "production":
        return

    boot_user = os.environ.get("ADMIN_BOOTSTRAP_USERNAME", "").strip()
    boot_pass = os.environ.get("ADMIN_BOOTSTRAP_PASSWORD", "").strip()
    if not boot_user or not boot_pass:
        return

    import auth_service

    is_email = "@" in boot_user
    target_email = boot_user.lower() if is_email else f"{boot_user.lower()}@geoatlas.local"
    now = time.time()

    with _lock:
        conn = _conn()
        try:
            # Idempotency guard: if an admin already exists in users or teachers, never create another or reset credentials
            has_admin_user = conn.execute("SELECT 1 FROM users WHERE role = 'admin' LIMIT 1").fetchone()
            has_admin_teacher = conn.execute("SELECT 1 FROM teachers WHERE role = 'admin' LIMIT 1").fetchone()
            if has_admin_user is not None and has_admin_teacher is not None:
                return

            existing_user = conn.execute(
                "SELECT * FROM users WHERE lower(email) = ?",
                (target_email,),
            ).fetchone()

            allow_teacher_sync = False

            if existing_user is not None:
                user_dict = dict(existing_user)
                if user_dict.get("role") == "admin":
                    allow_teacher_sync = True
                else:
                    # Existing non-admin user matched by exact email: require exact password match before promoting
                    stored_hash = user_dict.get("password_hash") or ""
                    if stored_hash and auth_service.verify_password(boot_pass, stored_hash):
                        conn.execute(
                            "UPDATE users SET role = 'admin', email_verified = 1, email_verified_at = COALESCE(email_verified_at, ?), updated_at = ? WHERE id = ?",
                            (now, now, user_dict["id"]),
                        )
                        conn.execute(
                            "INSERT INTO audit_events (event_type, actor_role, summary, meta_json, created_at) VALUES (?, ?, ?, ?, ?)",
                            ("role_changed", "system", "Назначена роль admin через bootstrap", json.dumps({"user_id": user_dict["id"], "new_role": "admin"}), now),
                        )
                        conn.commit()
                        allow_teacher_sync = True
                    else:
                        return
            else:
                if has_admin_user is not None or has_admin_teacher is not None:
                    return
                existing_teacher = conn.execute(
                    "SELECT * FROM teachers WHERE username = ?",
                    (boot_user,),
                ).fetchone()
                if existing_teacher is not None:
                    t_dict = dict(existing_teacher)
                    t_hash = t_dict.get("password_hash") or ""
                    if t_dict.get("role") == "admin" and t_hash:
                        # Sync into users using existing teacher hash without resetting password
                        conn.execute(
                            """
                            INSERT OR IGNORE INTO users (
                                email, full_name, grp, password_hash, role, email_verified, email_verified_at,
                                university_verified, university_email_verified, created_at, updated_at
                            ) VALUES (?, ?, '', ?, 'admin', 1, ?, 0, 0, ?, ?)
                            """,
                            (target_email, t_dict.get("full_name") or "Администратор платформы", t_hash, now, now, now),
                        )
                        conn.commit()
                    return

                pw_hash = auth_service.hash_password(boot_pass)
                conn.execute(
                    """
                    INSERT INTO users (
                        email, full_name, grp, password_hash, role, email_verified, email_verified_at,
                        university_verified, university_email_verified, created_at, updated_at
                    ) VALUES (?, ?, '', ?, 'admin', 1, ?, 0, 0, ?, ?)
                    """,
                    (target_email, "Администратор платформы", pw_hash, now, now, now),
                )
                conn.commit()
                allow_teacher_sync = True

            if allow_teacher_sync:
                existing_teacher = conn.execute(
                    "SELECT 1 FROM teachers WHERE username = ?",
                    (boot_user,),
                ).fetchone()
                if existing_teacher is None:
                    u_row = conn.execute(
                        "SELECT password_hash, full_name FROM users WHERE lower(email) = ?",
                        (target_email,),
                    ).fetchone()
                    t_hash = u_row["password_hash"] if u_row else auth_service.hash_password(boot_pass)
                    t_name = (u_row["full_name"] if u_row and u_row["full_name"] else "Администратор платформы")
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO teachers (
                            teacher_id, username, password_hash, full_name, organization, department, role
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            f"admin-{boot_user}",
                            boot_user,
                            t_hash,
                            t_name,
                            "GeoAtlas",
                            "",
                            "admin",
                        ),
                    )
                    conn.commit()
                    global TEACHERS_CACHE_VERSION
                    TEACHERS_CACHE_VERSION += 1
        finally:
            conn.close()


def load_teachers_db() -> List[Dict[str, Any]]:
    ensure_bootstrap_admin()
    with _read_conn() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM teachers ORDER BY teacher_id ASC").fetchall()]
        if rows:
            return rows
    with _lock:
        conn = _conn()
        try:
            cur = conn.execute("SELECT * FROM teachers ORDER BY teacher_id ASC")
            rows = [dict(r) for r in cur.fetchall()]
            if not rows:
                env_mode = os.environ.get("ENVIRONMENT", "development").strip().lower()
                if env_mode != "production":
                    for t in DEFAULT_TEACHERS:
                        conn.execute("""
                            INSERT OR REPLACE INTO teachers (
                                teacher_id, username, password_hash, full_name, organization, department, role
                            ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        """, (
                            t["teacher_id"], t["username"], t["password_hash"],
                            t.get("full_name", ""), t.get("organization", ""),
                            t.get("department", ""), t.get("role", "teacher")
                        ))
                    conn.commit()
                    global TEACHERS_CACHE_VERSION
                    TEACHERS_CACHE_VERSION += 1
                cur = conn.execute("SELECT * FROM teachers ORDER BY teacher_id ASC")
                rows = [dict(r) for r in cur.fetchall()]
            return rows
        finally:
            conn.close()

def save_teacher_db(teacher: Dict[str, Any]) -> None:
    pw_hash = teacher.get("password_hash", "")
    if not pw_hash and teacher.get("password"):
        import hashlib
        pw_hash = hashlib.sha256(teacher["password"].encode("utf-8")).hexdigest()
    with _lock:
        conn = _conn()
        try:
            conn.execute("""
                INSERT OR REPLACE INTO teachers (
                    teacher_id, username, password_hash, full_name, organization, department, role
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                teacher.get("teacher_id"),
                teacher.get("username"),
                pw_hash,
                teacher.get("full_name", ""),
                teacher.get("organization", ""),
                teacher.get("department", ""),
                teacher.get("role", "teacher")
            ))
            conn.commit()
            global TEACHERS_CACHE_VERSION
            TEACHERS_CACHE_VERSION += 1
        finally:
            conn.close()

# Active Exam Session

def load_active_session_db() -> Optional[Dict[str, Any]]:
    with _read_conn() as conn:
        try:
            cur = conn.execute("SELECT session_data FROM active_session WHERE id = 1")
            row = cur.fetchone()
            if not row or not row["session_data"]:
                return None
            data = json.loads(row["session_data"])
            if not data or not isinstance(data, dict):
                return None
            return data
        except Exception:
            return None

def save_active_session_db(data: Optional[Dict[str, Any]]) -> None:
    with _lock:
        conn = _conn()
        try:
            if not data:
                conn.execute("DELETE FROM active_session WHERE id = 1")
            else:
                conn.execute("""
                    INSERT OR REPLACE INTO active_session (id, session_data, updated_at)
                    VALUES (1, ?, ?)
                """, (json.dumps(data, ensure_ascii=False), time.time()))
            conn.commit()
        finally:
            conn.close()


def create_exam_session(data: Dict[str, Any]) -> Dict[str, Any]:
    now_ms = int(time.time() * 1000)
    with _lock:
        conn = _conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("""UPDATE exam_sessions SET status='completed',updated_at=?
                WHERE status='active' AND end_at_ms<=?""", (time.time(), now_ms))
            existing = conn.execute("SELECT session_id FROM exam_sessions WHERE group_id=? AND status='active'", (data["group_id"],)).fetchone()
            if existing:
                conn.rollback()
                raise ValueError("У группы уже есть активная сессия")
            conn.execute("""INSERT INTO exam_sessions
                (session_id,teacher_id,group_id,session_data,status,started_at_ms,end_at_ms,updated_at)
                VALUES (?,?,?,?,?,?,?,?)""", (
                data["session_id"], data["teacher_id"], data["group_id"],
                json.dumps(data, ensure_ascii=False), "active", data["started_at"], data["end_time"], time.time(),
            ))
            conn.commit()
            return data
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def load_exam_session(session_id: Optional[str] = None, group_id: Optional[str] = None,
                      teacher_id: Optional[str] = None, active_only: bool = True) -> Optional[Dict[str, Any]]:
    now_ms = int(time.time() * 1000)
    with _lock:
        conn = _conn()
        try:
            conn.execute("""UPDATE exam_sessions SET status='completed',updated_at=?
                WHERE status='active' AND end_at_ms<=?""", (time.time(), now_ms))
            conn.commit()
            conditions = ["1=1"]
            params: List[Any] = []
            for column, value in (("session_id", session_id), ("group_id", group_id), ("teacher_id", teacher_id)):
                if value is not None:
                    conditions.append(f"{column}=?")
                    params.append(value)
            if active_only:
                conditions.append("status='active'")
            row = conn.execute("SELECT * FROM exam_sessions WHERE " + " AND ".join(conditions) +
                               " ORDER BY started_at_ms DESC LIMIT 1", params).fetchone()
            if not row:
                return None
            data = json.loads(row["session_data"])
            data["status"] = row["status"]
            return data
        finally:
            conn.close()


def stop_exam_session(session_id: str, teacher_id: Optional[str] = None) -> bool:
    with _lock:
        conn = _conn()
        try:
            sql = "UPDATE exam_sessions SET status='stopped',updated_at=? WHERE session_id=? AND status='active'"
            args: List[Any] = [time.time(), session_id]
            if teacher_id is not None:
                sql += " AND teacher_id=?"
                args.append(teacher_id)
            changed = conn.execute(sql, args).rowcount
            conn.commit()
            return changed == 1
        finally:
            conn.close()

# Legacy Migration

_LEGACY_SOURCES = {
    "quiz_results.json": ("results", list),
    "groups.json": ("groups", list),
    "sessions_history.json": ("sessions_history", list),
    "teachers.json": ("teachers", list),
    "branding.json": ("branding", dict),
    "active_session.json": ("active_session", dict),
}


def _legacy_items(source_name: str, data: Any) -> List[Tuple[str, Dict[str, Any]]]:
    """Validate the complete source before any row is written."""
    expected_type = _LEGACY_SOURCES[source_name][1]
    if not isinstance(data, expected_type):
        raise ValueError(f"{source_name}: expected {expected_type.__name__}")
    if isinstance(data, dict):
        if source_name == "branding.json":
            if not all(isinstance(k, str) and k and isinstance(v, (str, int, float, bool, list, dict, type(None))) for k, v in data.items()):
                raise ValueError(f"{source_name}: invalid branding entry")
            return [(key, {"value": value}) for key, value in data.items()]
        return [("1", data)] if data else []

    items = []
    seen = set()
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise ValueError(f"{source_name}: item {index} is not an object")
        if source_name == "quiz_results.json":
            if not isinstance(item.get("email"), str) or not item["email"].strip():
                raise ValueError(f"{source_name}: missing email at item {index}")
            key = str(item.get("submission_id") or "").strip() or "legacy_" + hashlib.sha256(
                json.dumps(item, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest()[:32]
        elif source_name == "groups.json":
            key = str(item.get("id") or "").strip()
            if not isinstance(item.get("students", []), list):
                raise ValueError(f"{source_name}: invalid students at item {index}")
        elif source_name == "sessions_history.json":
            key = str(item.get("sessionId") or item.get("session_id") or "").strip()
        else:
            username = str(item.get("username") or "").strip()
            key = str(item.get("teacher_id") or "").strip() or ("teacher-" + username if username else "")
            if not username or not isinstance(item.get("password_hash"), str) or not item["password_hash"]:
                raise ValueError(f"{source_name}: invalid teacher at item {index}")
        if not key or key in seen:
            raise ValueError(f"{source_name}: missing or duplicate key at item {index}")
        seen.add(key)
        items.append((key, item))
    return items


def _insert_legacy_item(conn: sqlite3.Connection, source_name: str, key: str, item: Dict[str, Any]) -> None:
    if source_name == "quiz_results.json":
        conn.execute("""INSERT INTO results (
            submission_id, date, email, name, grp, quiz_type, score, max_score,
            accuracy, time_spent, is_exam, is_adaptive, exam_token, violations,
            exam_status, session_id, teacher_id, mistakes_log, client_timestamp, created_at
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            key, item.get("date", ""), item["email"], item.get("name", ""),
            item.get("group", ""), item.get("quiz_type", ""), item.get("score", 0),
            item.get("max_score", 0), item.get("accuracy", 0), item.get("time_spent", ""),
            int(bool(item.get("is_exam"))), int(bool(item.get("is_adaptive"))),
            item.get("exam_token", ""), item.get("violations", 0),
            item.get("exam_status", "Сдано"), item.get("session_id", ""),
            item.get("teacher_id", ""), json.dumps(item.get("mistakes_log", []), ensure_ascii=False),
            item.get("client_timestamp", 0), time.time(),
        ))
    elif source_name == "groups.json":
        conn.execute("INSERT INTO groups (id,name,description,students,teacher_id,created_at,updated_at) VALUES (?,?,?,?,?,?,?)", (
            key, item.get("name", ""), item.get("description", ""),
            json.dumps(item.get("students", []), ensure_ascii=False),
            item.get("teacher_id", "teacher-ivanov"), item.get("created_at", ""), time.time(),
        ))
    elif source_name == "sessions_history.json":
        conn.execute("INSERT INTO sessions_history (session_id,data,updated_at) VALUES (?,?,?)", (
            key, json.dumps(item, ensure_ascii=False), time.time(),
        ))
    elif source_name == "teachers.json":
        conn.execute("INSERT INTO teachers (teacher_id,username,password_hash,full_name,organization,department,role) VALUES (?,?,?,?,?,?,?)", (
            key, item["username"], item["password_hash"], item.get("full_name", ""),
            item.get("organization", ""), item.get("department", ""), item.get("role", "teacher"),
        ))
    elif source_name == "branding.json":
        value = item["value"]
        conn.execute("INSERT INTO branding (key,value) VALUES (?,?)", (
            key, value if isinstance(value, str) else json.dumps(value, ensure_ascii=False),
        ))
    else:
        conn.execute("INSERT INTO active_session (id,session_data,updated_at) VALUES (1,?,?)", (
            json.dumps(item, ensure_ascii=False), time.time(),
        ))


def migrate_legacy_json(base_dir: str) -> Dict[str, str]:
    """Import each complete legacy source once; leave originals available for recovery."""
    sources = []
    for name in _LEGACY_SOURCES:
        path = os.path.join(base_dir, name)
        if not os.path.isfile(path):
            continue
        raw = open(path, "rb").read()
        try:
            data = json.loads(raw.decode("utf-8-sig"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise ValueError(f"{name}: invalid JSON") from exc
        sources.append((name, hashlib.sha256(raw).hexdigest(), _legacy_items(name, data)))

    outcomes = {}
    with _lock:
        conn = _conn()
        try:
            for name, digest, items in sources:
                table = _LEGACY_SOURCES[name][0]
                conn.execute("BEGIN IMMEDIATE")
                try:
                    completed = conn.execute("SELECT source_sha256 FROM legacy_migrations WHERE source_name=?", (name,)).fetchone()
                    if completed:
                        if completed["source_sha256"] != digest:
                            raise ValueError(f"{name}: source changed after migration")
                        outcomes[name] = "already_imported"
                        conn.rollback()
                        continue
                    existing = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                    if existing:
                        outcomes[name] = "skipped_nonempty_destination"
                        conn.rollback()
                        continue
                    key_column = {"quiz_results.json": "submission_id", "groups.json": "id",
                                  "sessions_history.json": "session_id", "teachers.json": "teacher_id",
                                  "branding.json": "key", "active_session.json": "id"}[name]
                    for key, item in items:
                        _insert_legacy_item(conn, name, key, item)
                    verified = sum(conn.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE {key_column}=?", (key,)
                    ).fetchone()[0] for key, _ in items)
                    if verified != len(items):
                        raise RuntimeError(f"{name}: transferred {verified}/{len(items)} rows")
                    conn.execute("INSERT INTO legacy_migrations VALUES (?,?,?,?,?)", (
                        name, digest, len(items), verified, time.time(),
                    ))
                    conn.commit()
                    if name == "teachers.json":
                        global TEACHERS_CACHE_VERSION
                        TEACHERS_CACHE_VERSION += 1
                    elif name == "branding.json":
                        global BRANDING_CACHE_VERSION
                        BRANDING_CACHE_VERSION += 1
                    outcomes[name] = "imported"
                except Exception:
                    conn.rollback()
                    raise
        finally:
            conn.close()
    return outcomes


def get_site_stat(key: str = "site_visits") -> int:
    """Returns persisted integer metric value (0 if not initialized yet)."""
    with _read_conn() as conn:
        row = conn.execute(
            "SELECT value FROM site_stats WHERE key = ?",
            (key,),
        ).fetchone()
        return int(row["value"]) if row and row["value"] is not None else 0


def increment_site_stat(key: str = "site_visits") -> int:
    """Atomically increments a persisted SQLite counter and returns the updated total."""
    with _lock:
        conn = _conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO site_stats (key, value, updated_at)
                VALUES (?, 1, ?)
                ON CONFLICT(key) DO UPDATE SET
                    value = site_stats.value + 1,
                    updated_at = excluded.updated_at
                """,
                (key, time.time()),
            )
            row = conn.execute(
                "SELECT value FROM site_stats WHERE key = ?",
                (key,),
            ).fetchone()
            conn.commit()
            return int(row["value"]) if row else 1
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


# ==================== AUTHENTICATION 2.0 (USERS, SESSIONS, CODES, OIDC) ====================

def _format_user_row(row: Optional[sqlite3.Row]) -> Optional[Dict[str, Any]]:
    if not row:
        return None
    d = dict(row)
    d["group"] = d.pop("grp", "")
    d["email_verified"] = bool(d.get("email_verified"))
    d["university_verified"] = bool(d.get("university_verified"))
    d["university_email_verified"] = bool(d.get("university_email_verified"))
    return d


def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
    clean = (email or "").strip().lower()
    if not clean:
        return None
    with _read_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE LOWER(email) = ?", (clean,)).fetchone()
        return _format_user_row(row)


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    with _read_conn() as conn:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        return _format_user_row(row)


def get_user_by_oidc(issuer: str, subject: str) -> Optional[Dict[str, Any]]:
    with _read_conn() as conn:
        row = conn.execute(
            "SELECT * FROM users WHERE oidc_issuer = ? AND oidc_subject = ?",
            (issuer, subject),
        ).fetchone()
        return _format_user_row(row)


def upsert_pending_registration_user(
    email: str,
    full_name: str,
    password_hash: str,
    grp: str = "",
    accepted_terms_at: Optional[float] = None,
) -> Tuple[Dict[str, Any], bool]:
    """Creates an unverified student user or updates an unverified pending record.
    Returns (user_dict, is_already_verified). Never overwrites an already verified account!"""
    clean_email = (email or "").strip().lower()
    now = time.time()
    with _lock:
        conn = _conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM users WHERE LOWER(email) = ?",
                (clean_email,),
            ).fetchone()
            if existing:
                if existing["email_verified"]:
                    conn.commit()
                    return _format_user_row(existing), True
                conn.execute(
                    """
                    UPDATE users
                    SET full_name = ?, grp = ?, password_hash = ?, accepted_terms_at = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (full_name, grp, password_hash, accepted_terms_at or now, now, existing["id"]),
                )
                row = conn.execute("SELECT * FROM users WHERE id = ?", (existing["id"],)).fetchone()
                conn.commit()
                return _format_user_row(row), False

            cur = conn.execute(
                """
                INSERT INTO users (
                    email, full_name, grp, password_hash, role,
                    email_verified, university_verified, university_email_verified,
                    accepted_terms_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, 'student', 0, 0, 0, ?, ?, ?)
                """,
                (clean_email, full_name, grp, password_hash, accepted_terms_at or now, now, now),
            )
            row = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
            conn.commit()
            return _format_user_row(row), False
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def upsert_oidc_user(
    email: str,
    full_name: str,
    issuer: str,
    subject: str,
    university_verified: bool = True,
) -> Dict[str, Any]:
    clean_email = (email or "").strip().lower()
    now = time.time()
    with _lock:
        conn = _conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM users WHERE oidc_issuer = ? AND oidc_subject = ?",
                (issuer, subject),
            ).fetchone()
            if not row:
                row = conn.execute(
                    "SELECT * FROM users WHERE LOWER(email) = ?",
                    (clean_email,),
                ).fetchone()

            if row:
                conn.execute(
                    """
                    UPDATE users
                    SET full_name = CASE WHEN full_name = '' THEN ? ELSE full_name END,
                        email_verified = 1,
                        email_verified_at = COALESCE(email_verified_at, ?),
                        university_verified = CASE WHEN ? THEN 1 ELSE university_verified END,
                        university_email_verified = 1,
                        university_auth_provider = 'oidc',
                        university_verified_at = COALESCE(university_verified_at, ?),
                        oidc_issuer = ?,
                        oidc_subject = ?,
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        full_name,
                        now,
                        1 if university_verified else 0,
                        now,
                        issuer,
                        subject,
                        now,
                        row["id"],
                    ),
                )
                updated = conn.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
                conn.commit()
                return _format_user_row(updated)

            cur = conn.execute(
                """
                INSERT INTO users (
                    email, full_name, grp, password_hash, role,
                    email_verified, email_verified_at,
                    university_verified, university_email_verified,
                    university_auth_provider, university_verified_at,
                    oidc_issuer, oidc_subject, accepted_terms_at, created_at, updated_at
                ) VALUES (?, ?, '', '', 'student', 1, ?, ?, 1, 'oidc', ?, ?, ?, ?, ?, ?)
                """,
                (
                    clean_email,
                    full_name or clean_email,
                    now,
                    1 if university_verified else 0,
                    now,
                    issuer,
                    subject,
                    now,
                    now,
                    now,
                ),
            )
            created = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
            conn.commit()
            return _format_user_row(created)
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def mark_user_email_verified(email: str, university_email_verified: bool = False) -> Optional[Dict[str, Any]]:
    clean_email = (email or "").strip().lower()
    now = time.time()
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                """
                UPDATE users
                SET email_verified = 1,
                    email_verified_at = COALESCE(email_verified_at, ?),
                    university_email_verified = CASE WHEN ? THEN 1 ELSE university_email_verified END,
                    updated_at = ?
                WHERE LOWER(email) = ?
                """,
                (now, 1 if university_email_verified else 0, now, clean_email),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE LOWER(email) = ?", (clean_email,)).fetchone()
            return _format_user_row(row)
        finally:
            conn.close()


def update_user_password(user_id: int, new_password_hash: str) -> None:
    now = time.time()
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
                (new_password_hash, now, user_id),
            )
            conn.commit()
        finally:
            conn.close()


def set_user_university_verified(user_id: int, verified: bool, provider: str = "admin") -> Optional[Dict[str, Any]]:
    now = time.time()
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                """
                UPDATE users
                SET university_verified = ?,
                    university_auth_provider = ?,
                    university_verified_at = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (1 if verified else 0, provider if verified else "", now if verified else None, now, user_id),
            )
            conn.commit()
            row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            return _format_user_row(row)
        finally:
            conn.close()


def create_email_verification_code(
    email: str,
    purpose: str,
    code_hash: str,
    ttl_seconds: int = 600,
    resend_cooldown: int = 60,
    max_attempts: int = 5,
) -> Tuple[bool, int]:
    """Stores a single-use hashed verification/reset code. Returns (created, retry_after_seconds)."""
    clean_email = (email or "").strip().lower()
    now = time.time()
    with _lock:
        conn = _conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            latest = conn.execute(
                """
                SELECT resend_available_at FROM email_verifications
                WHERE email = ? AND purpose = ? AND used_at IS NULL AND expires_at > ?
                ORDER BY created_at DESC LIMIT 1
                """,
                (clean_email, purpose, now),
            ).fetchone()
            if latest and latest["resend_available_at"] > now:
                retry_after = max(1, int(latest["resend_available_at"] - now))
                conn.commit()
                return False, retry_after

            # Invalidate prior active codes for the same email/purpose
            conn.execute(
                "UPDATE email_verifications SET used_at = ? WHERE email = ? AND purpose = ? AND used_at IS NULL",
                (now, clean_email, purpose),
            )
            conn.execute(
                """
                INSERT INTO email_verifications (
                    email, purpose, code_hash, attempts, max_attempts,
                    expires_at, used_at, created_at, resend_available_at
                ) VALUES (?, ?, ?, 0, ?, ?, NULL, ?, ?)
                """,
                (clean_email, purpose, code_hash, max_attempts, now + ttl_seconds, now, now + resend_cooldown),
            )
            conn.commit()
            return True, 0
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def verify_email_code_atomic(email: str, purpose: str, candidate_code_hash: str) -> Tuple[bool, str]:
    """Verifies a hashed single-use code atomically with max_attempts enforcement."""
    clean_email = (email or "").strip().lower()
    now = time.time()
    with _lock:
        conn = _conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                """
                SELECT * FROM email_verifications
                WHERE email = ? AND purpose = ? AND used_at IS NULL
                ORDER BY created_at DESC LIMIT 1
                """,
                (clean_email, purpose),
            ).fetchone()
            if not row:
                conn.commit()
                return False, "Код подтверждения не найден или уже использован."
            if now > row["expires_at"]:
                conn.execute("UPDATE email_verifications SET used_at = ? WHERE id = ?", (now, row["id"]))
                conn.commit()
                return False, "Срок действия кода истёк. Запросите новый код."
            if row["attempts"] >= row["max_attempts"]:
                conn.execute("UPDATE email_verifications SET used_at = ? WHERE id = ?", (now, row["id"]))
                conn.commit()
                return False, "Превышено максимальное количество попыток (5). Запросите новый код."

            import hmac as _hmac
            if not _hmac.compare_digest(row["code_hash"], candidate_code_hash):
                new_attempts = row["attempts"] + 1
                if new_attempts >= row["max_attempts"]:
                    conn.execute(
                        "UPDATE email_verifications SET attempts = ?, used_at = ? WHERE id = ?",
                        (new_attempts, now, row["id"]),
                    )
                    conn.commit()
                    return False, "Превышено максимальное количество попыток (5). Запросите новый код."
                conn.execute("UPDATE email_verifications SET attempts = ? WHERE id = ?", (new_attempts, row["id"]))
                conn.commit()
                return False, "Неверный код подтверждения."

            conn.execute("UPDATE email_verifications SET used_at = ? WHERE id = ?", (now, row["id"]))
            conn.commit()
            return True, "ok"
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def create_user_session(session_id_hash: str, user_id: int, ttl_seconds: int = 7 * 24 * 3600, auth_method: str = "password") -> None:
    now = time.time()
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                """
                INSERT INTO user_sessions (session_id_hash, user_id, created_at, expires_at, revoked, auth_method)
                VALUES (?, ?, ?, ?, 0, ?)
                """,
                (session_id_hash, user_id, now, now + ttl_seconds, auth_method),
            )
            conn.commit()
        finally:
            conn.close()


def get_active_user_by_session_hash(session_id_hash: str) -> Optional[Dict[str, Any]]:
    if not session_id_hash:
        return None
    now = time.time()
    with _read_conn() as conn:
        row = conn.execute(
            """
            SELECT u.*, s.auth_method as session_auth_method, s.expires_at as session_expires_at
            FROM user_sessions s
            JOIN users u ON u.id = s.user_id
            WHERE s.session_id_hash = ? AND s.revoked = 0 AND s.expires_at > ?
            """,
            (session_id_hash, now),
        ).fetchone()
        return _format_user_row(row)


def revoke_session_by_hash(session_id_hash: str) -> None:
    if not session_id_hash:
        return
    with _lock:
        conn = _conn()
        try:
            conn.execute("UPDATE user_sessions SET revoked = 1 WHERE session_id_hash = ?", (session_id_hash,))
            conn.commit()
        finally:
            conn.close()


def revoke_all_user_sessions(user_id: int) -> None:
    with _lock:
        conn = _conn()
        try:
            conn.execute("UPDATE user_sessions SET revoked = 1 WHERE user_id = ?", (user_id,))
            conn.commit()
        finally:
            conn.close()


def update_teacher_password_hash(teacher_id: str, new_password_hash: str) -> None:
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                "UPDATE teachers SET password_hash = ? WHERE teacher_id = ?",
                (new_password_hash, teacher_id),
            )
            conn.commit()
            global TEACHERS_CACHE_VERSION
            TEACHERS_CACHE_VERSION += 1
        finally:
            conn.close()


def save_oidc_state(state_hash: str, nonce: str, code_verifier: str, next_url: str = "/", ttl_seconds: int = 600) -> None:
    now = time.time()
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                """
                INSERT INTO oidc_states (state_hash, nonce, code_verifier, next_url, expires_at, used_at)
                VALUES (?, ?, ?, ?, ?, NULL)
                """,
                (state_hash, nonce, code_verifier, next_url, now + ttl_seconds),
            )
            conn.commit()
        finally:
            conn.close()


def pop_oidc_state(state_hash: str) -> Optional[Dict[str, Any]]:
    now = time.time()
    with _lock:
        conn = _conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM oidc_states WHERE state_hash = ? AND used_at IS NULL AND expires_at > ?",
                (state_hash, now),
            ).fetchone()
            if not row:
                conn.commit()
                return None
            conn.execute("UPDATE oidc_states SET used_at = ? WHERE state_hash = ?", (now, state_hash))
            conn.commit()
            return dict(row)
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def get_user_analytics_stats(days: int = 30) -> Dict[str, Any]:
    """Aggregated, non-PII user, activity, test and map usage metrics for the admin dashboard (Europe/Moscow)."""
    from datetime import datetime, timedelta

    allowed_days = {7, 14, 30, 90}
    period_days = days if days in allowed_days else 30

    msk = _moscow_tz()
    msk_offset_sec = 10800
    now_dt = datetime.now(msk)
    today_start_dt = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    today_start_ts = today_start_dt.timestamp()
    cutoff_7d_ts = (today_start_dt - timedelta(days=6)).timestamp()
    cutoff_30d_ts = (today_start_dt - timedelta(days=29)).timestamp()
    series_start_dt = today_start_dt - timedelta(days=period_days - 1)
    series_start_ts = series_start_dt.timestamp()

    with _read_conn() as conn:
        u_row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_users,
                COALESCE(SUM(CASE WHEN email_verified = 1 THEN 1 ELSE 0 END), 0) AS verified_users,
                COALESCE(SUM(CASE WHEN email_verified = 0 THEN 1 ELSE 0 END), 0) AS unverified_users,
                COALESCE(SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END), 0) AS reg_today,
                COALESCE(SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END), 0) AS reg_7d,
                COALESCE(SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END), 0) AS reg_30d
            FROM users
            """,
            (today_start_ts, cutoff_7d_ts, cutoff_30d_ts),
        ).fetchone()

        act_row = conn.execute(
            """
            SELECT
                COUNT(DISTINCT CASE WHEN ts >= ? THEN user_id END) AS active_7d,
                COUNT(DISTINCT CASE WHEN ts >= ? THEN user_id END) AS active_30d
            FROM (
                SELECT user_id, created_at AS ts FROM user_sessions WHERE created_at >= ?
                UNION ALL
                SELECT user_id, created_at AS ts FROM auth_login_events WHERE created_at >= ?
            )
            """,
            (cutoff_7d_ts, cutoff_30d_ts, cutoff_30d_ts, cutoff_30d_ts),
        ).fetchone()

        reg_daily_rows = conn.execute(
            f"""
            SELECT strftime('%Y-%m-%d', created_at + {msk_offset_sec}, 'unixepoch') AS day, COUNT(*) AS cnt
            FROM users
            WHERE created_at >= ?
            GROUP BY day
            """,
            (series_start_ts,),
        ).fetchall()
        reg_by_day = {r["day"]: int(r["cnt"]) for r in reg_daily_rows if r["day"]}

        act_daily_rows = conn.execute(
            f"""
            SELECT strftime('%Y-%m-%d', ts + {msk_offset_sec}, 'unixepoch') AS day, COUNT(DISTINCT user_id) AS cnt
            FROM (
                SELECT user_id, created_at AS ts FROM user_sessions WHERE created_at >= ?
                UNION ALL
                SELECT user_id, created_at AS ts FROM auth_login_events WHERE created_at >= ?
            )
            GROUP BY day
            """,
            (series_start_ts, series_start_ts),
        ).fetchall()
        act_by_day = {r["day"]: int(r["cnt"]) for r in act_daily_rows if r["day"]}

        completed_tests = int(conn.execute("SELECT COUNT(*) FROM results").fetchone()[0])

        map_rows = conn.execute(
            """
            SELECT quiz_type AS region, COUNT(*) AS cnt
            FROM results
            WHERE quiz_type IS NOT NULL AND TRIM(quiz_type) != ''
            GROUP BY quiz_type
            ORDER BY cnt DESC
            LIMIT 12
            """
        ).fetchall()
        map_usage = [{"region": r["region"], "count": int(r["cnt"])} for r in map_rows]

        stat_row = conn.execute("SELECT value FROM site_stats WHERE key = 'site_visits'").fetchone()
        site_visits = int(stat_row["value"]) if stat_row else 0

    registrations_series = []
    active_users_series = []
    for offset in range(period_days):
        day_str = (series_start_dt + timedelta(days=offset)).strftime("%Y-%m-%d")
        registrations_series.append({"date": day_str, "count": reg_by_day.get(day_str, 0)})
        active_users_series.append({"date": day_str, "count": act_by_day.get(day_str, 0)})

    return {
        "period_days": period_days,
        "users": {
            "total": int(u_row["total_users"] or 0),
            "verified": int(u_row["verified_users"] or 0),
            "unverified": int(u_row["unverified_users"] or 0),
            "registrations_today": int(u_row["reg_today"] or 0),
            "registrations_7d": int(u_row["reg_7d"] or 0),
            "registrations_30d": int(u_row["reg_30d"] or 0),
            "active_7d": int(act_row["active_7d"] or 0),
            "active_30d": int(act_row["active_30d"] or 0),
            "activity_source": "user_sessions",
        },
        "charts": {
            "registrations_by_day": registrations_series,
            "active_users_by_day": active_users_series,
        },
        "platform": {
            "completed_tests": completed_tests,
            "site_visits": site_visits,
            "map_usage": map_usage,
        },
    }


def _moscow_tz():
    from datetime import timedelta, timezone
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Moscow")
    except Exception:
        return timezone(timedelta(hours=3))


def record_auth_login_event(user_id: int, auth_method: str = "password", created_at: Optional[float] = None) -> None:
    """Records a successful authentication event (no secrets, tokens, or IPs)."""
    ts = float(created_at) if created_at is not None else time.time()
    method = (auth_method or "password")[:32]
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                "INSERT INTO auth_login_events (user_id, auth_method, created_at) VALUES (?, ?, ?)",
                (int(user_id), method, ts),
            )
            conn.commit()
        finally:
            conn.close()


def get_auth_login_analytics(days: str = "30", target_date: Optional[str] = None) -> Dict[str, Any]:
    """Aggregated hourly & daily authentication analytics in Europe/Moscow without PII."""
    from datetime import datetime, timedelta

    msk = _moscow_tz()
    now_msk = datetime.now(msk)
    today_msk = now_msk.date()

    # Validate target_date (YYYY-MM-DD in Europe/Moscow)
    selected_date = today_msk
    if target_date:
        try:
            selected_date = datetime.strptime(target_date.strip(), "%Y-%m-%d").date()
        except ValueError:
            selected_date = today_msk

    day_start_dt = datetime(selected_date.year, selected_date.month, selected_date.day, 0, 0, 0, tzinfo=msk)
    day_end_dt = day_start_dt + timedelta(days=1)
    day_start_ts = day_start_dt.timestamp()
    day_end_ts = day_end_dt.timestamp()

    today_start_dt = datetime(today_msk.year, today_msk.month, today_msk.day, 0, 0, 0, tzinfo=msk)
    today_end_dt = today_start_dt + timedelta(days=1)

    raw_days = str(days or "30").strip().lower()
    if raw_days == "all":
        period_key = "all"
        period_start_ts = None
        series_start_date = None
    else:
        period_num = int(raw_days) if raw_days in ("7", "30", "90") else 30
        period_key = str(period_num)
        series_start_date = today_msk - timedelta(days=period_num - 1)
        period_start_ts = datetime(
            series_start_date.year, series_start_date.month, series_start_date.day, 0, 0, 0, tzinfo=msk
        ).timestamp()

    # Europe/Moscow is fixed UTC+3 (+10800s) for SQLite strftime bucketing
    msk_offset_sec = 10800

    with _read_conn() as conn:
        if period_start_ts is not None:
            p_row = conn.execute(
                """
                SELECT COUNT(*) AS total_logins, COUNT(DISTINCT user_id) AS unique_users
                FROM auth_login_events
                WHERE created_at >= ?
                """,
                (period_start_ts,),
            ).fetchone()
            daily_rows = conn.execute(
                f"""
                SELECT
                    strftime('%Y-%m-%d', created_at + {msk_offset_sec}, 'unixepoch') AS day,
                    COUNT(*) AS logins,
                    COUNT(DISTINCT user_id) AS unique_users
                FROM auth_login_events
                WHERE created_at >= ?
                GROUP BY day
                ORDER BY day ASC
                """,
                (period_start_ts,),
            ).fetchall()
        else:
            p_row = conn.execute(
                "SELECT COUNT(*) AS total_logins, COUNT(DISTINCT user_id) AS unique_users FROM auth_login_events"
            ).fetchone()
            daily_rows = conn.execute(
                f"""
                SELECT
                    strftime('%Y-%m-%d', created_at + {msk_offset_sec}, 'unixepoch') AS day,
                    COUNT(*) AS logins,
                    COUNT(DISTINCT user_id) AS unique_users
                FROM auth_login_events
                GROUP BY day
                ORDER BY day ASC
                """
            ).fetchall()

        today_row = conn.execute(
            """
            SELECT COUNT(DISTINCT user_id) AS today_unique_users
            FROM auth_login_events
            WHERE created_at >= ? AND created_at < ?
            """,
            (today_start_dt.timestamp(), today_end_dt.timestamp()),
        ).fetchone()

        wau_ts = (today_start_dt - timedelta(days=6)).timestamp()
        mau_ts = (today_start_dt - timedelta(days=29)).timestamp()
        wm_row = conn.execute(
            """
            SELECT
                COUNT(DISTINCT CASE WHEN created_at >= ? THEN user_id END) AS wau,
                COUNT(DISTINCT CASE WHEN created_at >= ? THEN user_id END) AS mau
            FROM auth_login_events
            """,
            (wau_ts, mau_ts),
        ).fetchone()

        # Returning users (2+ logins in selected period)
        if period_start_ts is not None:
            ret_users_row = conn.execute(
                """
                SELECT COUNT(*) AS returning_users FROM (
                    SELECT user_id FROM auth_login_events
                    WHERE created_at >= ?
                    GROUP BY user_id HAVING COUNT(*) >= 2
                )
                """,
                (period_start_ts,),
            ).fetchone()
        else:
            ret_users_row = conn.execute(
                """
                SELECT COUNT(*) AS returning_users FROM (
                    SELECT user_id FROM auth_login_events
                    GROUP BY user_id HAVING COUNT(*) >= 2
                )
                """
            ).fetchone()

        # Cohort retention D1, D7, D30 based on users.created_at and auth_login_events.created_at
        retention_data: Dict[str, Any] = {}
        for d_n in (1, 7, 30):
            cohort_max_created = (today_start_dt - timedelta(days=d_n)).timestamp()
            c_row = conn.execute(
                """
                SELECT
                    COUNT(DISTINCT u.id) AS cohort_size,
                    COUNT(DISTINCT CASE WHEN e.created_at >= u.created_at + ? AND e.created_at < u.created_at + ? THEN u.id END) AS retained
                FROM users u
                LEFT JOIN auth_login_events e ON e.user_id = u.id
                WHERE u.created_at <= ?
                """,
                (d_n * 86400, (d_n + 1) * 86400, cohort_max_created),
            ).fetchone()
            c_size = int(c_row["cohort_size"] or 0) if c_row else 0
            c_ret = int(c_row["retained"] or 0) if c_row else 0
            retention_data[f"d{d_n}"] = {
                "cohort_size": c_size,
                "retained": c_ret,
                "rate_pct": round((c_ret / c_size) * 100.0, 1) if c_size > 0 else None,
            }

        hourly_rows = conn.execute(
            f"""
            SELECT
                CAST(strftime('%H', created_at + {msk_offset_sec}, 'unixepoch') AS INTEGER) AS hr,
                COUNT(*) AS logins,
                COUNT(DISTINCT user_id) AS unique_users
            FROM auth_login_events
            WHERE created_at >= ? AND created_at < ?
            GROUP BY hr
            ORDER BY hr ASC
            """,
            (day_start_ts, day_end_ts),
        ).fetchall()

    total_logins = int(p_row["total_logins"] or 0)
    unique_users = int(p_row["unique_users"] or 0)
    repeat_logins = max(0, total_logins - unique_users)
    today_unique_users = int(today_row["today_unique_users"] or 0)
    wau = int(wm_row["wau"] or 0) if wm_row else 0
    mau = int(wm_row["mau"] or 0) if wm_row else 0
    returning_users = int(ret_users_row["returning_users"] or 0) if ret_users_row else 0
    returning_rate_pct = round((returning_users / unique_users) * 100.0, 1) if unique_users > 0 else 0.0

    hourly_map = {
        int(r["hr"]): {"logins": int(r["logins"]), "unique_users": int(r["unique_users"])}
        for r in hourly_rows
        if r["hr"] is not None
    }
    hourly_series = []
    peak_hour = None
    peak_hour_logins = 0
    for hr in range(24):
        item = hourly_map.get(hr, {"logins": 0, "unique_users": 0})
        hourly_series.append({
            "hour": hr,
            "label": f"{hr:02d}:00",
            "logins": item["logins"],
            "unique_users": item["unique_users"],
        })
        if item["logins"] > peak_hour_logins:
            peak_hour_logins = item["logins"]
            peak_hour = hr

    daily_map = {
        r["day"]: {"logins": int(r["logins"]), "unique_users": int(r["unique_users"])}
        for r in daily_rows
        if r["day"]
    }
    daily_series = []
    if series_start_date is not None:
        num_days = int(period_key)
        for offset in range(num_days):
            d_str = (series_start_date + timedelta(days=offset)).strftime("%Y-%m-%d")
            item = daily_map.get(d_str, {"logins": 0, "unique_users": 0})
            daily_series.append({"date": d_str, "logins": item["logins"], "unique_users": item["unique_users"]})
    else:
        if daily_map:
            first_day = datetime.strptime(min(daily_map.keys()), "%Y-%m-%d").date()
            span = (today_msk - first_day).days + 1
            for offset in range(max(1, span)):
                d_str = (first_day + timedelta(days=offset)).strftime("%Y-%m-%d")
                item = daily_map.get(d_str, {"logins": 0, "unique_users": 0})
                daily_series.append({"date": d_str, "logins": item["logins"], "unique_users": item["unique_users"]})

    return {
        "timezone": "Europe/Moscow",
        "period": period_key,
        "selected_date": selected_date.strftime("%Y-%m-%d"),
        "summary": {
            "total_logins": total_logins,
            "unique_users": unique_users,
            "repeat_logins": repeat_logins,
            "today_unique_users": today_unique_users,
            "dau": today_unique_users,
            "wau": wau,
            "mau": mau,
            "returning_users": returning_users,
            "returning_rate_pct": returning_rate_pct,
            "retention": retention_data,
            "peak_hour": peak_hour,
            "peak_hour_label": f"{peak_hour:02d}:00–{(peak_hour + 1) % 24:02d}:00" if peak_hour is not None else "—",
            "peak_hour_logins": peak_hour_logins,
        },
        "hourly": hourly_series,
        "daily": daily_series,
    }


def record_telemetry_event(
    event_type: str,
    target: str = "",
    meta: Optional[Dict[str, Any]] = None,
    actor_hash: str = "",
) -> None:
    """Stores lightweight non-PII product usage telemetry (maps, passports, layers, quiz_start, analytics_mode)."""
    now = time.time()
    meta_str = json.dumps(meta or {}, ensure_ascii=False)[:1000]
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                "INSERT INTO telemetry_events (event_type, target, meta_json, actor_hash, created_at) VALUES (?, ?, ?, ?, ?)",
                (event_type[:48], (target or "")[:120], meta_str, (actor_hash or "")[:32], now),
            )
            conn.commit()
        finally:
            conn.close()


def record_audit_event(
    event_type: str,
    actor_role: str = "system",
    summary: str = "",
    meta: Optional[Dict[str, Any]] = None,
) -> None:
    """Records a sanitized security/admin audit event without secrets or PII."""
    now = time.time()
    meta_str = json.dumps(meta or {}, ensure_ascii=False)[:1000]
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                "INSERT INTO audit_events (event_type, actor_role, summary, meta_json, created_at) VALUES (?, ?, ?, ?, ?)",
                (event_type[:48], (actor_role or "system")[:32], (summary or "")[:240], meta_str, now),
            )
            conn.commit()
        finally:
            conn.close()


def get_geoatlas_usage_analytics(days: str = "30") -> Dict[str, Any]:
    """Aggregated analytics for maps, passports, layers, and learning outcomes (no PII)."""
    from collections import Counter
    from datetime import datetime, timedelta

    msk = _moscow_tz()
    today_msk = datetime.now(msk).date()
    raw_days = str(days or "30").strip().lower()
    if raw_days == "all":
        period_start_ts = None
        period_key = "all"
    else:
        num = int(raw_days) if raw_days in ("7", "30", "90") else 30
        period_key = str(num)
        start_d = today_msk - timedelta(days=num - 1)
        period_start_ts = datetime(start_d.year, start_d.month, start_d.day, 0, 0, 0, tzinfo=msk).timestamp()

    with _read_conn() as conn:
        if period_start_ts is not None:
            te_rows = conn.execute(
                "SELECT event_type, target, COUNT(*) AS cnt FROM telemetry_events WHERE created_at >= ? GROUP BY event_type, target ORDER BY cnt DESC",
                (period_start_ts,),
            ).fetchall()
            uniq_map_row = conn.execute(
                "SELECT COUNT(DISTINCT actor_hash) AS uniq_users FROM telemetry_events WHERE event_type = 'map_open' AND actor_hash != '' AND created_at >= ?",
                (period_start_ts,),
            ).fetchone()
            res_rows = conn.execute(
                "SELECT quiz_type, score, max_score, accuracy, mistakes_log FROM results WHERE created_at >= ?",
                (period_start_ts,),
            ).fetchall()
            pa_rows = conn.execute(
                "SELECT task_type, region, is_correct FROM practice_attempts WHERE created_at >= ?",
                (period_start_ts,),
            ).fetchall()
            stp_rows = conn.execute(
                "SELECT card_status, viewed_at, verified_at FROM student_term_progress WHERE updated_at >= ?",
                (period_start_ts,),
            ).fetchall()
        else:
            te_rows = conn.execute(
                "SELECT event_type, target, COUNT(*) AS cnt FROM telemetry_events GROUP BY event_type, target ORDER BY cnt DESC"
            ).fetchall()
            uniq_map_row = conn.execute(
                "SELECT COUNT(DISTINCT actor_hash) AS uniq_users FROM telemetry_events WHERE event_type = 'map_open' AND actor_hash != ''"
            ).fetchone()
            res_rows = conn.execute(
                "SELECT quiz_type, score, max_score, accuracy, mistakes_log FROM results"
            ).fetchall()
            pa_rows = conn.execute(
                "SELECT task_type, region, is_correct FROM practice_attempts"
            ).fetchall()
            stp_rows = conn.execute(
                "SELECT card_status, viewed_at, verified_at FROM student_term_progress"
            ).fetchall()

    maps_opened: Dict[str, int] = {}
    passports_opened: Dict[str, int] = {}
    layers_used: Dict[str, int] = {}
    analytics_modes: Dict[str, int] = {}
    dictionary_categories: Dict[str, int] = {}
    quiz_starts = 0
    for r in te_rows:
        et = r["event_type"]
        tgt = r["target"] or "unknown"
        cnt = int(r["cnt"] or 0)
        if et == "map_open":
            maps_opened[tgt] = maps_opened.get(tgt, 0) + cnt
        elif et == "passport_open":
            passports_opened[tgt] = passports_opened.get(tgt, 0) + cnt
        elif et == "layer_toggle":
            layers_used[tgt] = layers_used.get(tgt, 0) + cnt
        elif et == "analytics_mode":
            analytics_modes[tgt] = analytics_modes.get(tgt, 0) + cnt
        elif et == "dictionary_view":
            dictionary_categories[tgt] = dictionary_categories.get(tgt, 0) + cnt
        elif et == "quiz_start":
            quiz_starts += cnt

    completed_tests = len(res_rows)
    total_score = 0
    total_max = 0
    acc_sum = 0
    topic_stats: Dict[str, Dict[str, Any]] = {}
    mistake_counter: Counter = Counter()

    for row in res_rows:
        sc = int(row["score"] or 0)
        mx = int(row["max_score"] or 0)
        ac = int(row["accuracy"] or 0)
        qt = row["quiz_type"] or "unknown"
        total_score += sc
        total_max += mx
        acc_sum += ac

        ts = topic_stats.setdefault(qt, {"topic": qt, "count": 0, "acc_sum": 0})
        ts["count"] += 1
        ts["acc_sum"] += ac

        raw_m = row["mistakes_log"]
        if raw_m:
            try:
                parsed = json.loads(raw_m) if isinstance(raw_m, str) else raw_m
                if isinstance(parsed, list):
                    for item in parsed:
                        if isinstance(item, dict):
                            q_name = item.get("object_name") or item.get("name") or item.get("target") or item.get("correct_answer")
                        elif isinstance(item, str):
                            q_name = item
                        else:
                            q_name = None
                        if q_name:
                            mistake_counter[str(q_name)[:80]] += 1
            except Exception:
                pass

    hardest_topics = sorted(
        [
            {"topic": k, "attempts": v["count"], "avg_accuracy": round(v["acc_sum"] / v["count"], 1)}
            for k, v in topic_stats.items() if v["count"] > 0
        ],
        key=lambda x: x["avg_accuracy"],
    )[:10]

    hardest_questions = [
        {"question": q, "mistakes": cnt} for q, cnt in mistake_counter.most_common(10)
    ]

    unfinished_attempts = max(0, quiz_starts - completed_tests) if quiz_starts > 0 else None

    pa_total = len(pa_rows)
    pa_correct = sum(1 for p in pa_rows if int(p["is_correct"] or 0) == 1)
    pa_by_type: Dict[str, Dict[str, int]] = {}
    for p in pa_rows:
        pt = p["task_type"] or "unknown"
        bucket = pa_by_type.setdefault(pt, {"attempts": 0, "correct": 0})
        bucket["attempts"] += 1
        if int(p["is_correct"] or 0) == 1:
            bucket["correct"] += 1

    terms_viewed = sum(1 for s in stp_rows if s["viewed_at"] is not None)
    terms_repeat = sum(1 for s in stp_rows if s["card_status"] == "repeat")
    terms_known = sum(1 for s in stp_rows if s["card_status"] == "known")
    terms_verified = sum(1 for s in stp_rows if s["verified_at"] is not None)

    return {
        "period": period_key,
        "maps": {
            "total_map_opens": sum(maps_opened.values()),
            "unique_map_users": int(uniq_map_row["uniq_users"] or 0) if uniq_map_row else 0,
            "total_passport_opens": sum(passports_opened.values()),
            "total_layer_toggles": sum(layers_used.values()),
            "by_map": [{"map": k, "count": v} for k, v in sorted(maps_opened.items(), key=lambda x: -x[1])],
            "by_passport": [{"territory": k, "count": v} for k, v in sorted(passports_opened.items(), key=lambda x: -x[1])[:12]],
            "by_layer": [{"layer": k, "count": v} for k, v in sorted(layers_used.items(), key=lambda x: -x[1])],
            "by_analytics_mode": [{"mode": k, "count": v} for k, v in sorted(analytics_modes.items(), key=lambda x: -x[1])],
            "note": "События открытия карт, паспортов, режимов аналитики и слоёв накапливаются с момента внедрения телеметрии.",
        },
        "learning": {
            "completed_tests": completed_tests,
            "avg_score": round(total_score / completed_tests, 2) if completed_tests > 0 else None,
            "avg_accuracy_pct": round(acc_sum / completed_tests, 1) if completed_tests > 0 else None,
            "correct_answers_pct": round((total_score / total_max) * 100.0, 1) if total_max > 0 else None,
            "started_attempts": quiz_starts if quiz_starts > 0 else None,
            "unfinished_attempts": unfinished_attempts,
            "hardest_topics": hardest_topics,
            "hardest_questions": hardest_questions,
            "practicum": {
                "attempts": pa_total,
                "correct": pa_correct,
                "wrong": max(0, pa_total - pa_correct),
                "accuracy_pct": round((pa_correct / pa_total) * 100.0, 1) if pa_total > 0 else None,
                "by_type": [
                    {"task_type": k, "attempts": v["attempts"], "correct": v["correct"]}
                    for k, v in sorted(pa_by_type.items(), key=lambda x: -x[1]["attempts"])
                ],
            },
            "dictionary": {
                "terms_tracked": len(stp_rows),
                "terms_viewed": terms_viewed,
                "terms_repeat": terms_repeat,
                "terms_known": terms_known,
                "terms_verified": terms_verified,
                "popular_categories": [
                    {"category": k, "count": v}
                    for k, v in sorted(dictionary_categories.items(), key=lambda x: -x[1])[:10]
                ],
            },
        },
    }


def _classify_audit_event(event_type: str, meta_obj: Dict[str, Any]) -> tuple[str, str]:
    et = (event_type or "").lower()
    if et in ("user_register", "email_verified", "login_success", "role_changed"):
        cat = "auth"
    elif et in ("branding_updated", "group_updated", "group_deleted", "map_uploaded", "map_deleted", "config_changed"):
        cat = "admin"
    elif et in ("geodata_error", "geodata_check"):
        cat = "geodata"
    elif et in ("test_completed", "duel_finished", "practicum_completed"):
        cat = "learning"
    else:
        cat = "system"

    status = str(meta_obj.get("status") or "").lower()
    if status not in ("success", "warning", "error"):
        if "error" in et or "fail" in et:
            status = "error"
        elif "warn" in et or "stale" in et:
            status = "warning"
        else:
            status = "success"
    return cat, status


def get_audit_log(
    event_type: Optional[str] = None,
    days: str = "30",
    limit: int = 100,
    category: Optional[str] = None,
    status: Optional[str] = None,
    search_id: Optional[str] = None,
    page: int = 0,
) -> Dict[str, Any]:
    """Returns recent non-PII audit events filtered by event_type, category, status, id, and period."""
    from datetime import datetime, timedelta

    msk = _moscow_tz()
    today_msk = datetime.now(msk).date()
    raw_days = str(days or "30").strip().lower()
    clauses = []
    params: List[Any] = []

    if raw_days != "all":
        num = int(raw_days) if raw_days in ("7", "30", "90") else 30
        start_d = today_msk - timedelta(days=num - 1)
        start_ts = datetime(start_d.year, start_d.month, start_d.day, 0, 0, 0, tzinfo=msk).timestamp()
        clauses.append("created_at >= ?")
        params.append(start_ts)

    if event_type and event_type.strip() and event_type.strip().lower() != "all":
        clauses.append("event_type = ?")
        params.append(event_type.strip())

    sid = (search_id or "").strip()
    if sid:
        cleaned_id = sid.upper().replace("EVT-", "").lstrip("#")
        if cleaned_id.isdigit():
            clauses.append("id = ?")
            params.append(int(cleaned_id))
        else:
            clauses.append("(event_type LIKE ? OR summary LIKE ? OR meta_json LIKE ?)")
            like_q = f"%{sid}%"
            params.extend([like_q, like_q, like_q])

    where_sql = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    safe_limit = max(1, min(int(limit or 100), 300))
    safe_page = max(0, min(int(page), 10))
    # Category/status are derived from sanitized metadata, so scan a bounded
    # window before slicing the matching rows into pages.
    fetch_limit = min(3000, (safe_page + 1) * safe_limit * 3 + 1)

    with _read_conn() as conn:
        rows = conn.execute(
            f"SELECT id, event_type, actor_role, summary, meta_json, created_at FROM audit_events {where_sql} ORDER BY created_at DESC, id DESC LIMIT ?",
            (*params, fetch_limit),
        ).fetchall()

    cat_filter = (category or "").strip().lower()
    st_filter = (status or "").strip().lower()

    events = []
    for r in rows:
        dt_msk = datetime.fromtimestamp(float(r["created_at"]), tz=msk).strftime("%Y-%m-%d %H:%M:%S")
        try:
            meta_obj = json.loads(r["meta_json"] or "{}")
        except Exception:
            meta_obj = {}
        ev_cat, ev_status = _classify_audit_event(r["event_type"], meta_obj)
        if cat_filter and cat_filter != "all" and ev_cat != cat_filter:
            continue
        if st_filter and st_filter != "all" and ev_status != st_filter:
            continue
        ev_id = int(r["id"])
        events.append({
            "id": ev_id,
            "event_code": f"EVT-{ev_id:05d}",
            "event_type": r["event_type"],
            "category": ev_cat,
            "status": ev_status,
            "actor_role": r["actor_role"],
            "summary": r["summary"],
            "meta": meta_obj,
            "created_at_msk": dt_msk,
        })
        if len(events) >= (safe_page + 1) * safe_limit + 1:
            break
    offset = safe_page * safe_limit
    return {"timezone": "Europe/Moscow", "events": events[offset:offset + safe_limit],
            "page": safe_page, "has_more": len(events) > offset + safe_limit}


def record_app_error_event(
    event_id: str,
    route: str,
    status_code: int = 500,
    duration_ms: float = 0.0,
    category: str = "http_5xx",
    error_type: str = "",
) -> None:
    """Records a sanitized technical error event (no query strings, secrets, or PII) with bounded retention."""
    now = time.time()
    cutoff_30d = now - 30 * 86400
    clean_route = (route or "/").split("?", 1)[0][:180]
    with _lock:
        conn = _conn()
        try:
            conn.execute(
                """
                INSERT INTO app_error_events (event_id, category, route, status_code, duration_ms, error_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    (event_id or "")[:32],
                    (category or "http_5xx")[:32],
                    clean_route,
                    int(status_code),
                    round(float(duration_ms), 2),
                    (error_type or "")[:64],
                    now,
                ),
            )
            # Retention: drop technical error records older than 30 days and cap at 5000 rows
            conn.execute("DELETE FROM app_error_events WHERE created_at < ?", (cutoff_30d,))
            conn.execute(
                "DELETE FROM app_error_events WHERE id NOT IN (SELECT id FROM app_error_events ORDER BY id DESC LIMIT 5000)"
            )
            conn.commit()
        finally:
            conn.close()


def get_app_error_summary(hours: int = 24, limit: int = 15) -> Dict[str, Any]:
    """Returns recent sanitized technical error aggregates without PII or request payloads."""
    from datetime import datetime
    msk = _moscow_tz()
    cutoff = time.time() - max(1, int(hours)) * 3600
    with _read_conn() as conn:
        recent_rows = conn.execute(
            """
            SELECT event_id, category, route, status_code, duration_ms, error_type, created_at
            FROM app_error_events
            WHERE created_at >= ?
            ORDER BY created_at DESC
            LIMIT ?
            """,
            (cutoff, max(1, min(int(limit), 50))),
        ).fetchall()
        by_route_rows = conn.execute(
            """
            SELECT route, status_code, COUNT(*) AS cnt, MAX(created_at) AS last_ts
            FROM app_error_events
            WHERE created_at >= ?
            GROUP BY route, status_code
            ORDER BY cnt DESC
            LIMIT 10
            """,
            (cutoff,),
        ).fetchall()
        total_24h = int(
            conn.execute("SELECT COUNT(*) FROM app_error_events WHERE created_at >= ?", (cutoff,)).fetchone()[0]
        )

    recent = []
    for r in recent_rows:
        recent.append({
            "event_id": r["event_id"],
            "category": r["category"],
            "route": r["route"],
            "status_code": int(r["status_code"]),
            "duration_ms": float(r["duration_ms"]),
            "error_type": r["error_type"],
            "created_at_msk": datetime.fromtimestamp(float(r["created_at"]), tz=msk).strftime("%Y-%m-%d %H:%M:%S"),
        })
    by_route = [
        {
            "route": r["route"],
            "status_code": int(r["status_code"]),
            "count": int(r["cnt"]),
            "last_at_msk": datetime.fromtimestamp(float(r["last_ts"]), tz=msk).strftime("%Y-%m-%d %H:%M:%S"),
        }
        for r in by_route_rows
    ]
    return {"hours": hours, "total_errors": total_24h, "recent": recent, "by_route": by_route}


def get_sqlite_health_details(run_quick_check: bool = False) -> Dict[str, Any]:
    """Non-destructive SQLite inspection. PRAGMA quick_check runs only when explicitly requested."""
    expected_tables = {
        "results", "groups", "teachers", "branding", "active_session",
        "site_stats", "users", "user_sessions", "auth_login_events",
        "telemetry_events", "audit_events", "student_term_progress",
        "practice_attempts", "app_error_events",
    }
    db_ok = False
    db_integrity = "not_run"
    db_size_bytes = 0
    wal_size_bytes = 0
    tables_found: List[str] = []
    indexes_count = 0
    error_note = None

    try:
        if os.path.exists(DB_FILE):
            db_size_bytes = os.path.getsize(DB_FILE)
        wal_path = DB_FILE + "-wal"
        if os.path.exists(wal_path):
            wal_size_bytes = os.path.getsize(wal_path)

        conn = _conn()
        try:
            conn.execute("SELECT 1").fetchone()
            t_rows = conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            tables_found = [str(r["name"]) for r in t_rows]
            idx_row = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index'").fetchone()
            indexes_count = int(idx_row[0]) if idx_row else 0
            if run_quick_check:
                qc = conn.execute("PRAGMA quick_check").fetchone()
                db_integrity = str(qc[0]) if qc else "ok"
            db_ok = True
        finally:
            conn.close()
    except Exception as exc:
        db_integrity = f"error: {type(exc).__name__}"
        error_note = type(exc).__name__

    missing_tables = sorted(expected_tables - set(tables_found))
    return {
        "sqlite_ok": db_ok,
        "sqlite_integrity": db_integrity,
        "quick_check_executed": bool(run_quick_check),
        "sqlite_size_bytes": db_size_bytes,
        "wal_size_bytes": wal_size_bytes,
        "tables_count": len(tables_found),
        "indexes_count": indexes_count,
        "missing_tables": missing_tables,
        "error": error_note,
    }


# Educational Learning System (Term Progress, Flashcards & Map Practicum)

def _compute_next_review(card_status: str, repetitions: int, now_ts: float) -> Optional[float]:
    if card_status == "repeat":
        return now_ts + 600.0  # 10 минут / ближайшая сессия
    if card_status == "known":
        intervals_days = (1, 3, 7, 14)
        idx = min(max(0, repetitions - 1), len(intervals_days) - 1)
        return now_ts + intervals_days[idx] * 86400.0
    return None


def upsert_student_term_progress(
    user_id: int,
    term_slug: str,
    viewed: bool = False,
    card_status: Optional[str] = None,
    verified: bool = False,
    now_ts: Optional[float] = None,
    event_id: Optional[str] = None,
) -> Dict[str, Any]:
    slug = (term_slug or "").strip()
    if not slug:
        return {}
    ts = float(now_ts if now_ts is not None else time.time())
    with _lock:
        conn = _conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM student_term_progress WHERE user_id = ? AND term_slug = ?",
                (user_id, slug),
            ).fetchone()
            if event_id and conn.execute(
                "SELECT 1 FROM student_term_events WHERE user_id=? AND event_id=?",
                (user_id, event_id),
            ).fetchone():
                conn.commit()
                return {
                    "term_slug": slug, "viewed": bool(row and row["viewed_at"]),
                    "card_status": row["card_status"] if row else "none",
                    "repetitions": int(row["repetitions"]) if row else 0,
                    "last_reviewed_at": row["last_reviewed_at"] if row else None,
                    "next_review_at": row["next_review_at"] if row else None,
                    "verified": bool(row and row["verified_at"]),
                }
            viewed_at = row["viewed_at"] if row else None
            if viewed and viewed_at is None:
                viewed_at = ts
            verified_at = row["verified_at"] if row else None
            if verified and verified_at is None:
                verified_at = ts

            cur_status = row["card_status"] if row else "none"
            reps = int(row["repetitions"]) if row else 0
            last_rev = row["last_reviewed_at"] if row else None
            next_rev = row["next_review_at"] if row else None

            if card_status in ("repeat", "known") and (event_id or card_status != cur_status):
                cur_status = card_status
                reps = (reps + 1) if card_status == "known" else 0
                last_rev = ts
                next_rev = _compute_next_review(card_status, max(1, reps), ts)

            if row:
                conn.execute(
                    """
                    UPDATE student_term_progress
                    SET viewed_at = ?, card_status = ?, repetitions = ?,
                        last_reviewed_at = ?, next_review_at = ?, verified_at = ?, updated_at = ?
                    WHERE user_id = ? AND term_slug = ?
                    """,
                    (viewed_at, cur_status, reps, last_rev, next_rev, verified_at, ts, user_id, slug),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO student_term_progress
                    (user_id, term_slug, viewed_at, card_status, repetitions, last_reviewed_at, next_review_at, verified_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (user_id, slug, viewed_at, cur_status, reps, last_rev, next_rev, verified_at, ts),
                )
            if event_id:
                conn.execute("INSERT INTO student_term_events (user_id,event_id,term_slug,created_at) VALUES (?,?,?,?)", (
                    user_id, event_id, slug, ts,
                ))
            conn.commit()
            return {
                "term_slug": slug,
                "viewed": viewed_at is not None,
                "card_status": cur_status,
                "repetitions": reps,
                "last_reviewed_at": last_rev,
                "next_review_at": next_rev,
                "verified": verified_at is not None,
            }
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def sync_student_terms_batch(user_id: int, items: List[Dict[str, Any]]) -> Dict[str, Any]:
    synced = 0
    for item in (items or [])[:300]:
        slug = str(item.get("term_slug") or "").strip()
        if not slug or item.get("owner_id") != user_id:
            continue
        status = item.get("card_status")
        if status not in ("repeat", "known", "none", None):
            continue
        reviewed_at = item.get("last_reviewed_at")
        reps = item.get("repetitions", 0)
        if reviewed_at is not None:
            try:
                reviewed_at = float(reviewed_at)
                reps = max(0, min(int(reps), 10000))
            except (TypeError, ValueError):
                continue
            if reviewed_at <= 0 or reviewed_at > time.time() + 60:
                continue
        with _lock:
            conn = _conn()
            try:
                row = conn.execute("SELECT * FROM student_term_progress WHERE user_id=? AND term_slug=?", (user_id, slug)).fetchone()
                if row and (reviewed_at is None or reviewed_at <= (row["last_reviewed_at"] or 0)):
                    continue
                now = time.time()
                viewed_at = (row["viewed_at"] if row else None) or (now if item.get("viewed") else None)
                next_review = _compute_next_review(status, max(1, reps), reviewed_at) if reviewed_at and status in ("repeat", "known") else None
                if row:
                    conn.execute("""UPDATE student_term_progress SET viewed_at=?,card_status=?,repetitions=?,
                        last_reviewed_at=?,next_review_at=?,updated_at=? WHERE user_id=? AND term_slug=?""",
                        (viewed_at, status, reps, reviewed_at, next_review, now, user_id, slug))
                else:
                    conn.execute("""INSERT INTO student_term_progress
                        (user_id,term_slug,viewed_at,card_status,repetitions,last_reviewed_at,next_review_at,updated_at)
                        VALUES (?,?,?,?,?,?,?,?)""",
                        (user_id, slug, viewed_at, status or "none", reps, reviewed_at, next_review, now))
                conn.commit()
            finally:
                conn.close()
        synced += 1
    return {"synced": synced, **get_student_terms_progress(user_id)}


def get_student_terms_progress(user_id: int, now_ts: Optional[float] = None) -> Dict[str, Any]:
    now = float(now_ts if now_ts is not None else time.time())
    with _read_conn() as conn:
        rows = conn.execute(
            "SELECT term_slug, viewed_at, card_status, repetitions, last_reviewed_at, next_review_at, verified_at, updated_at "
            "FROM student_term_progress WHERE user_id = ? ORDER BY updated_at DESC",
            (user_id,),
        ).fetchall()

    items: Dict[str, Dict[str, Any]] = {}
    viewed_count = 0
    repeating_count = 0
    due_count = 0
    verified_count = 0

    for r in rows:
        viewed = r["viewed_at"] is not None
        verified = r["verified_at"] is not None
        status = r["card_status"] or "none"
        is_due = (status == "repeat") or (r["next_review_at"] is not None and float(r["next_review_at"]) <= now)
        if viewed:
            viewed_count += 1
        if status in ("repeat", "known"):
            repeating_count += 1
        if is_due and status != "none":
            due_count += 1
        if verified:
            verified_count += 1

        items[r["term_slug"]] = {
            "term_slug": r["term_slug"],
            "viewed": viewed,
            "card_status": status,
            "repetitions": int(r["repetitions"] or 0),
            "last_reviewed_at": r["last_reviewed_at"],
            "next_review_at": r["next_review_at"],
            "is_due": is_due,
            "verified": verified,
        }

    return {
        "viewed_count": viewed_count,
        "repeating_count": repeating_count,
        "due_count": due_count,
        "verified_count": verified_count,
        "items": items,
    }


def save_practice_attempt(attempt: Dict[str, Any]) -> Dict[str, Any]:
    sub_id = str(attempt.get("submission_id") or "").strip()
    if not sub_id:
        return {"status": "error", "detail": "submission_id required"}
    ts = float(attempt.get("created_at") or time.time())
    with _lock:
        conn = _conn()
        try:
            existing = conn.execute(
                "SELECT id, is_correct FROM practice_attempts WHERE submission_id = ?",
                (sub_id,),
            ).fetchone()
            if existing:
                return {"status": "ok", "deduplicated": True, "is_correct": bool(existing["is_correct"])}
            conn.execute(
                """
                INSERT INTO practice_attempts (
                    submission_id, user_id, task_id, task_type, region, difficulty,
                    target_object_id, target_object_name, user_answer, correct_answer,
                    is_correct, term_slug, source_info, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sub_id,
                    int(attempt["user_id"]),
                    str(attempt.get("task_id") or ""),
                    str(attempt.get("task_type") or ""),
                    str(attempt.get("region") or ""),
                    str(attempt.get("difficulty") or "basic"),
                    str(attempt.get("target_object_id") or ""),
                    str(attempt.get("target_object_name") or ""),
                    str(attempt.get("user_answer") or ""),
                    str(attempt.get("correct_answer") or ""),
                    1 if attempt.get("is_correct") else 0,
                    str(attempt.get("term_slug") or ""),
                    str(attempt.get("source_info") or ""),
                    ts,
                ),
            )
            conn.commit()
        finally:
            conn.close()

    if attempt.get("is_correct") and attempt.get("term_slug"):
        upsert_student_term_progress(
            user_id=int(attempt["user_id"]),
            term_slug=str(attempt["term_slug"]),
            verified=True,
            now_ts=ts,
        )
    return {"status": "ok", "deduplicated": False, "is_correct": bool(attempt.get("is_correct"))}


def get_student_practice_summary(user_id: int) -> Dict[str, Any]:
    with _read_conn() as conn:
        rows = conn.execute(
            "SELECT task_id, task_type, region, difficulty, target_object_id, target_object_name, "
            "user_answer, correct_answer, is_correct, term_slug, source_info, created_at "
            "FROM practice_attempts WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()

    total = len(rows)
    correct = sum(1 for r in rows if r["is_correct"])
    accuracy: Optional[int] = round((correct / total) * 100) if total > 0 else None
    by_type: Dict[str, Dict[str, Any]] = {}
    recent: List[Dict[str, Any]] = []

    for idx, r in enumerate(rows):
        tt = str(r["task_type"] or "unknown")
        if tt not in by_type:
            by_type[tt] = {"attempts": 0, "correct": 0}
        by_type[tt]["attempts"] += 1
        if r["is_correct"]:
            by_type[tt]["correct"] += 1
        if idx < 10:
            recent.append({
                "task_id": r["task_id"],
                "task_type": tt,
                "region": r["region"],
                "target_object_name": r["target_object_name"],
                "user_answer": r["user_answer"],
                "correct_answer": r["correct_answer"],
                "is_correct": bool(r["is_correct"]),
                "term_slug": r["term_slug"],
                "date": time.strftime("%d.%m.%Y %H:%M", time.localtime(float(r["created_at"]))),
            })

    return {
        "total_attempts": total,
        "correct_count": correct,
        "accuracy": accuracy,
        "by_type": by_type,
        "recent_attempts": recent,
    }


MAX_LAB_PROJECTS_PER_USER = 25
MAX_LAB_STATE_BYTES = 512 * 1024


def list_lab_projects(user_id: int) -> List[Dict[str, Any]]:
    with _read_conn() as conn:
        rows = conn.execute(
            "SELECT id, title, description, region, created_at, updated_at FROM lab_projects WHERE user_id = ? ORDER BY updated_at DESC",
            (int(user_id),),
        ).fetchall()
    return [dict(r) for r in rows]


def get_lab_project(user_id: int, project_id: int) -> Optional[Dict[str, Any]]:
    with _read_conn() as conn:
        row = conn.execute(
            "SELECT id, user_id, title, description, region, state_json, created_at, updated_at FROM lab_projects WHERE id = ? AND user_id = ?",
            (int(project_id), int(user_id)),
        ).fetchone()
    if not row:
        return None
    d = dict(row)
    d["state"] = json.loads(d.pop("state_json"))
    return d


def create_lab_project(user_id: int, title: str, description: str, region: str, state: Dict[str, Any]) -> Dict[str, Any]:
    state_json = json.dumps(state, ensure_ascii=False)
    if len(state_json.encode("utf-8")) > MAX_LAB_STATE_BYTES:
        raise ValueError("Размер состояния проекта превышает 512 КБ")
    now = time.time()
    with _lock:
        conn = _conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cnt = conn.execute("SELECT COUNT(*) FROM lab_projects WHERE user_id = ?", (int(user_id),)).fetchone()[0]
            if int(cnt) >= MAX_LAB_PROJECTS_PER_USER:
                raise ValueError(f"Достигнут лимит сохранённых исследований ({MAX_LAB_PROJECTS_PER_USER})")
            cur = conn.execute(
                "INSERT INTO lab_projects (user_id, title, description, region, state_json, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (int(user_id), title, description, region, state_json, now, now),
            )
            conn.commit()
            pid = int(cur.lastrowid)
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    return {"id": pid, "title": title, "description": description, "region": region, "created_at": now, "updated_at": now}


def update_lab_project(user_id: int, project_id: int, title: str, description: str, region: str, state: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    now = time.time()
    if state is not None:
        state_json = json.dumps(state, ensure_ascii=False)
        if len(state_json.encode("utf-8")) > MAX_LAB_STATE_BYTES:
            raise ValueError("Размер состояния проекта превышает 512 КБ")
    else:
        state_json = None
    with _lock:
        conn = _conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute("SELECT id FROM lab_projects WHERE id = ? AND user_id = ?", (int(project_id), int(user_id))).fetchone()
            if not existing:
                conn.commit()
                return None
            if state_json is not None:
                conn.execute(
                    "UPDATE lab_projects SET title = ?, description = ?, region = ?, state_json = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                    (title, description, region, state_json, now, int(project_id), int(user_id)),
                )
            else:
                conn.execute(
                    "UPDATE lab_projects SET title = ?, description = ?, region = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                    (title, description, region, now, int(project_id), int(user_id)),
                )
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
    return {"id": int(project_id), "title": title, "description": description, "region": region, "updated_at": now}


def delete_lab_project(user_id: int, project_id: int) -> bool:
    with _lock:
        conn = _conn()
        try:
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute("DELETE FROM lab_projects WHERE id = ? AND user_id = ?", (int(project_id), int(user_id)))
            conn.commit()
            return cur.rowcount > 0
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def get_lab_stats() -> Dict[str, Any]:
    cutoff_7d = time.time() - 7 * 86400
    with _read_conn() as conn:
        row = conn.execute(
            """
            SELECT COUNT(*) AS total_projects,
                   COALESCE(SUM(CASE WHEN created_at >= ? THEN 1 ELSE 0 END), 0) AS projects_7d,
                   COUNT(DISTINCT user_id) AS unique_users
            FROM lab_projects
            """,
            (cutoff_7d,),
        ).fetchone()
    return {
        "total_projects": int(row["total_projects"] or 0),
        "projects_7d": int(row["projects_7d"] or 0),
        "unique_users": int(row["unique_users"] or 0),
    }
