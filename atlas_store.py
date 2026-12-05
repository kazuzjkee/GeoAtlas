"""Transactional storage and access control for GeoAtlas 3.0 Educational Atlases."""
from __future__ import annotations

from contextlib import contextmanager
import json
import re
import time
from typing import Any, Iterator
import uuid

from atlas_demos import DEMO_ATLASES
import db

VALID_REGIONS = ("rostov", "krasnodar", "both")
VALID_VISIBILITIES = ("private", "group", "published")
VALID_STATUSES = ("draft", "published", "archived")
VALID_CATEGORIES = ("regional", "physical", "economic", "environmental", "methodology", "custom")
VALID_BLOCK_TYPES = (
    "text",
    "geo_description",
    "interactive_map",
    "passport",
    "chart",
    "map3d",
    "elevation_profile",
    "time_atlas",
    "map_studio",
    "remote_sensing",
    "hydrology",
    "assignment",
    "quiz_questions",
)

MAX_ATLASES_PER_OWNER = 50
MAX_CHAPTERS = 30
MAX_BLOCKS_PER_CHAPTER = 40
MAX_ATLAS_JSON_BYTES = 512 * 1024

_UNSAFE_HTML_RE = re.compile(r"<\s*/?\s*(script|iframe|object|embed|svg|style|link|meta|form|img|a)\b|javascript:|vbscript:|data:text/html|on[a-z]+\s*=", re.I)


class AtlasError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


@contextmanager
def _read_conn() -> Iterator[Any]:
    conn = db._conn()
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        yield conn
    finally:
        conn.close()


@contextmanager
def _transaction() -> Iterator[Any]:
    conn = db._conn()
    try:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _one(conn: Any, sql: str, *args: Any) -> dict[str, Any] | None:
    row = conn.execute(sql, args).fetchone()
    return dict(row) if row else None


def _clean_text(value: Any, *, field: str, max_len: int, required: bool = False) -> str:
    text = str("" if value is None else value).strip()
    if _UNSAFE_HTML_RE.search(text):
        raise AtlasError(400, f"Недопустимая разметка или скрипт в поле «{field}»")
    if required and not text:
        raise AtlasError(400, f"Поле «{field}» не может быть пустым")
    if len(text) > max_len:
        raise AtlasError(400, f"Поле «{field}» превышает {max_len} символов")
    return text


def _validate_point(value: Any, field: str) -> list[float] | None:
    if value is None:
        return None
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise AtlasError(400, f"Координаты {field} должны содержать [lon, lat]")
    lon, lat = float(value[0]), float(value[1])
    if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
        raise AtlasError(400, f"Координаты {field} вне допустимого диапазона")
    return [round(lon, 6), round(lat, 6)]


def _validate_layers(layers: Any) -> list[str]:
    if layers is None:
        return []
    if not isinstance(layers, list) or len(layers) > 20:
        raise AtlasError(400, "Список слоёв не должен превышать 20 элементов")
    allowed = {
        "boundaries", "centers", "settlements", "rivers", "basins", "water", "stats",
        "hypsometric", "slope", "aspect", "tri", "relief", "worldcover", "contours",
        "spotHeights", "sentinel",
    }
    out = []
    for item in layers:
        s = _clean_text(item, field="layer", max_len=40, required=True)
        if s not in allowed:
            raise AtlasError(400, f"Неизвестный слой: {s}")
        if s not in out:
            out.append(s)
    return out


def validate_atlas_payload(
    conn: Any,
    owner_id: int | None,
    payload: dict[str, Any],
    *,
    is_system: bool = False,
) -> dict[str, Any]:
    """Validate atlas metadata, chapters, blocks, and external references safely."""
    title = _clean_text(payload.get("title"), field="title", max_len=160, required=True)
    discipline = _clean_text(payload.get("discipline") or "География", field="discipline", max_len=120, required=True)
    region = str(payload.get("region") or "rostov").strip()
    if region not in VALID_REGIONS:
        raise AtlasError(400, "Поддерживаются регионы: rostov, krasnodar, both")
    category = str(payload.get("category") or "regional").strip()
    if category not in VALID_CATEGORIES:
        raise AtlasError(400, "Недопустимая категория атласа")
    description = _clean_text(payload.get("description") or "", field="description", max_len=2000)
    goals = _clean_text(payload.get("goals") or "", field="goals", max_len=2000)

    raw_chapters = payload.get("chapters")
    if not isinstance(raw_chapters, list):
        raise AtlasError(400, "Список глав должен быть массивом")
    if len(raw_chapters) > MAX_CHAPTERS:
        raise AtlasError(400, f"Максимум {MAX_CHAPTERS} глав в одном атласе")

    chapters: list[dict[str, Any]] = []
    seen_ch_ids: set[str] = set()
    for idx, ch in enumerate(raw_chapters):
        if not isinstance(ch, dict):
            raise AtlasError(400, "Глава должна быть объектом")
        cid = _clean_text(ch.get("id") or f"ch_{idx + 1}_{uuid.uuid4().hex[:6]}", field="chapter.id", max_len=64, required=True)
        if cid in seen_ch_ids:
            raise AtlasError(400, f"Повторяющийся идентификатор главы: {cid}")
        seen_ch_ids.add(cid)
        ch_title = _clean_text(ch.get("title"), field="chapter.title", max_len=160, required=True)
        ch_goal = _clean_text(ch.get("goal") or "", field="chapter.goal", max_len=1000)
        raw_sources = ch.get("sources") or []
        if not isinstance(raw_sources, list) or len(raw_sources) > 15:
            raise AtlasError(400, "Некорректный список источников главы")
        sources = [_clean_text(s, field="source", max_len=200, required=True) for s in raw_sources]

        raw_blocks = ch.get("blocks") or []
        if not isinstance(raw_blocks, list) or len(raw_blocks) > MAX_BLOCKS_PER_CHAPTER:
            raise AtlasError(400, f"В главе допускается не более {MAX_BLOCKS_PER_CHAPTER} блоков")

        blocks: list[dict[str, Any]] = []
        seen_blk_ids: set[str] = set()
        for bidx, blk in enumerate(raw_blocks):
            if not isinstance(blk, dict):
                raise AtlasError(400, "Блок должен быть объектом")
            btype = str(blk.get("type") or "").strip()
            if btype not in VALID_BLOCK_TYPES:
                raise AtlasError(400, f"Неподдерживаемый тип блока: {btype}")
            bid = _clean_text(blk.get("id") or f"blk_{bidx + 1}_{uuid.uuid4().hex[:6]}", field="block.id", max_len=64, required=True)
            if bid in seen_blk_ids:
                raise AtlasError(400, f"Повторяющийся идентификатор блока: {bid}")
            seen_blk_ids.add(bid)

            clean_blk: dict[str, Any] = {
                "id": bid,
                "type": btype,
                "title": _clean_text(blk.get("title") or "Блок", field="block.title", max_len=160, required=True),
            }
            if blk.get("region") is not None:
                breg = str(blk["region"]).strip()
                if breg not in VALID_REGIONS:
                    raise AtlasError(400, "Недопустимый регион в блоке")
                clean_blk["region"] = breg
            for txt_key, max_l in (
                ("body", 8000), ("note", 1000), ("instruction", 3000),
                ("indicator", 80), ("oktmo", 20), ("view", 40), ("style", 40),
                ("method", 40), ("period", 20), ("mode", 30), ("data_version", 80),
                ("assignment_id", 64), ("template_id", 64), ("legend", 300),
            ):
                if blk.get(txt_key) is not None and str(blk.get(txt_key)).strip() != "":
                    clean_blk[txt_key] = _clean_text(blk[txt_key], field=txt_key, max_len=max_l)
            if blk.get("layers") is not None:
                clean_blk["layers"] = _validate_layers(blk["layers"])
            if blk.get("zoom") is not None:
                z = float(blk["zoom"])
                if not (4.0 <= z <= 16.0):
                    raise AtlasError(400, "Масштаб должен быть от 4 до 16")
                clean_blk["zoom"] = round(z, 2)
            if blk.get("year") is not None:
                yr = int(blk["year"])
                if not (1990 <= yr <= 2100):
                    raise AtlasError(400, "Недопустимый год")
                clean_blk["year"] = yr
            for pt_key in ("center", "start", "end"):
                if blk.get(pt_key) is not None:
                    clean_blk[pt_key] = _validate_point(blk[pt_key], pt_key)
            if blk.get("questions") is not None:
                qs = blk["questions"]
                if not isinstance(qs, list) or len(qs) > 20:
                    raise AtlasError(400, "Некорректный список вопросов")
                clean_blk["questions"] = [_clean_text(q, field="question", max_len=500, required=True) for q in qs]
            if blk.get("project_id") is not None:
                pid = int(blk["project_id"])
                if not is_system:
                    proj = _one(conn, "SELECT id, user_id, title, region FROM lab_projects WHERE id=?", pid)
                    if not proj or int(proj["user_id"]) != int(owner_id or -1):
                        raise AtlasError(403, f"Нет доступа к проекту лаборатории №{pid}")
                    clean_blk["project_title"] = proj["title"]
                clean_blk["project_id"] = pid
            blocks.append(clean_blk)

        chapters.append({
            "id": cid,
            "title": ch_title,
            "goal": ch_goal,
            "sources": sources,
            "blocks": blocks,
        })

    doc = {
        "title": title,
        "discipline": discipline,
        "region": region,
        "category": category,
        "description": description,
        "goals": goals,
        "chapters": chapters,
        "data_versions": {
            "passports": "bdmo-2025 / osm-2026",
            "terrain": "dem-v1 (Copernicus GLO-30 DSM)",
            "worldcover": "v200 (2021) / v100 (2020)",
            "sentinel": "sentinel-v1 (pilot 104.86 km2)",
            "hydrology": "hydro-local-v1 (operator-local HydroSHEDS v1)",
        },
    }
    encoded = json.dumps(doc, ensure_ascii=False).encode("utf-8")
    if len(encoded) > MAX_ATLAS_JSON_BYTES:
        raise AtlasError(400, f"Размер атласа превышает лимит {MAX_ATLAS_JSON_BYTES // 1024} КБ")
    return doc


def ensure_demo_atlases() -> None:
    """Seed built-in verified Rostov & Krasnodar atlases idempotently."""
    with _read_conn() as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM edu_atlases WHERE is_system=1").fetchone()[0]
        if int(cnt or 0) >= len(DEMO_ATLASES):
            return
    with _transaction() as conn:
        now = time.time()
        for demo in DEMO_ATLASES:
            existing = _one(conn, "SELECT id, current_version FROM edu_atlases WHERE id=?", demo["id"])
            if existing:
                continue
            doc = validate_atlas_payload(conn, None, demo, is_system=True)
            doc["author_label"] = demo["author_label"]
            snapshot = json.dumps(doc, ensure_ascii=False)
            conn.execute(
                """INSERT INTO edu_atlases
                   (id, owner_id, is_system, title, discipline, region, category, description, goals,
                    visibility, status, current_version, draft_json, draft_rev, created_at, updated_at)
                   VALUES (?, NULL, 1, ?, ?, ?, ?, ?, ?, 'published', 'published', 1, ?, 1, ?, ?)""",
                (
                    demo["id"], doc["title"], doc["discipline"], doc["region"], doc["category"],
                    doc["description"], doc["goals"], snapshot, now, now,
                ),
            )
            conn.execute(
                """INSERT OR IGNORE INTO edu_atlas_versions
                   (atlas_id, version, title, discipline, region, category, description, goals,
                    snapshot_json, published_by, published_at)
                   VALUES (?, 1, ?, ?, ?, ?, ?, ?, ?, NULL, ?)""",
                (
                    demo["id"], doc["title"], doc["discipline"], doc["region"], doc["category"],
                    doc["description"], doc["goals"], snapshot, now,
                ),
            )


def _format_atlas_summary(row: dict[str, Any], content: dict[str, Any] | None = None) -> dict[str, Any]:
    parsed = content or json.loads(row.get("draft_json") or row.get("snapshot_json") or "{}")
    chapters = parsed.get("chapters") or []
    return {
        "id": row["id"],
        "is_system": bool(row.get("is_system")),
        "owner_id": row.get("owner_id"),
        "author_name": row.get("author_name") or parsed.get("author_label") or "ЮФУ · GeoAtlas",
        "title": row["title"],
        "discipline": row["discipline"],
        "region": row["region"],
        "category": row["category"],
        "description": row["description"],
        "goals": row["goals"],
        "visibility": row["visibility"],
        "status": row["status"],
        "current_version": int(row["current_version"] or 0),
        "draft_rev": int(row.get("draft_rev") or 1),
        "chapter_count": len(chapters),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_library(
    user: dict[str, Any] | None,
    *,
    q: str = "",
    discipline: str = "",
    region: str = "",
    category: str = "",
    scope: str = "all",
) -> list[dict[str, Any]]:
    ensure_demo_atlases()
    uid = int(user["id"]) if user and user.get("id") is not None else None
    is_teacher = bool(user and user.get("role") in ("teacher", "dean", "admin"))
    with _read_conn() as conn:
        rows = conn.execute(
            """SELECT a.*, COALESCE(u.full_name, '') AS author_name
               FROM edu_atlases a LEFT JOIN users u ON u.id=a.owner_id
               ORDER BY a.is_system DESC, a.updated_at DESC"""
        ).fetchall()
        assigned_ids: set[str] = set()
        if uid is not None:
            arows = conn.execute(
                """SELECT aa.atlas_id FROM edu_atlas_assignments aa
                   JOIN edu_members m ON m.group_id=aa.group_id
                   WHERE m.user_id=?""",
                (uid,),
            ).fetchall()
            assigned_ids = {r["atlas_id"] for r in arows}

        q_low = q.strip().lower()
        disc_low = discipline.strip().lower()
        restricted_ids = {
            r["target_id"]
            for r in conn.execute("SELECT target_id FROM content_restrictions WHERE target_type='atlas'").fetchall()
        }
        is_admin = bool(user and user.get("role") == "admin")
        out: list[dict[str, Any]] = []
        for raw in rows:
            row = dict(raw)
            aid = row["id"]
            is_owner = uid is not None and row["owner_id"] == uid
            if aid in restricted_ids and not (is_owner or is_admin):
                continue
            is_pub = row["visibility"] == "published" and row["status"] == "published"
            is_assigned = aid in assigned_ids and row["status"] != "archived"

            if scope == "mine":
                if not (is_owner and is_teacher):
                    continue
            elif scope == "assigned":
                if not is_assigned:
                    continue
            elif scope == "published":
                if not is_pub:
                    continue
            else:
                if not (is_pub or is_owner or is_assigned):
                    continue

            if region and row["region"] != region and row["region"] != "both":
                continue
            if category and row["category"] != category:
                continue
            if disc_low and disc_low not in row["discipline"].lower():
                continue
            if q_low and q_low not in row["title"].lower() and q_low not in row["description"].lower():
                continue

            item = _format_atlas_summary(row)
            item["assigned_to_me"] = is_assigned
            item["can_edit"] = is_owner and is_teacher and not bool(row["is_system"])
            out.append(item)
        return out


def create_atlas(owner_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    with _transaction() as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM edu_atlases WHERE owner_id=?", (owner_id,)).fetchone()[0]
        if cnt >= MAX_ATLASES_PER_OWNER:
            raise AtlasError(400, f"Достигнут предел {MAX_ATLASES_PER_OWNER} атласов на преподавателя")
        doc = validate_atlas_payload(conn, owner_id, payload)
        aid = f"atlas_{uuid.uuid4().hex[:16]}"
        now = time.time()
        conn.execute(
            """INSERT INTO edu_atlases
               (id, owner_id, is_system, title, discipline, region, category, description, goals,
                visibility, status, current_version, draft_json, draft_rev, created_at, updated_at)
               VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?, 'private', 'draft', 0, ?, 1, ?, ?)""",
            (
                aid, owner_id, doc["title"], doc["discipline"], doc["region"], doc["category"],
                doc["description"], doc["goals"], json.dumps(doc, ensure_ascii=False), now, now,
            ),
        )
        row = _one(conn, "SELECT a.*, u.full_name AS author_name FROM edu_atlases a JOIN users u ON u.id=a.owner_id WHERE a.id=?", aid)
        out = _format_atlas_summary(row, doc)
        out["draft"] = doc
        out["can_edit"] = True
        return out


def update_atlas_draft(owner_id: int, atlas_id: str, payload: dict[str, Any], *, expected_rev: int | None = None) -> dict[str, Any]:
    with _transaction() as conn:
        row = _one(conn, "SELECT * FROM edu_atlases WHERE id=?", atlas_id)
        if not row or row["is_system"] or row["owner_id"] != owner_id:
            raise AtlasError(404 if not row or row["is_system"] else 403, "Атлас недоступен для редактирования")
        if expected_rev is not None and int(row["draft_rev"]) != int(expected_rev):
            raise AtlasError(409, "Конфликт версий черновика: обновите страницу и повторите сохранение")
        doc = validate_atlas_payload(conn, owner_id, payload)
        new_rev = int(row["draft_rev"]) + 1
        now = time.time()
        conn.execute(
            """UPDATE edu_atlases
               SET title=?, discipline=?, region=?, category=?, description=?, goals=?,
                   draft_json=?, draft_rev=?, updated_at=?
               WHERE id=?""",
            (
                doc["title"], doc["discipline"], doc["region"], doc["category"],
                doc["description"], doc["goals"], json.dumps(doc, ensure_ascii=False),
                new_rev, now, atlas_id,
            ),
        )
        updated = _one(conn, "SELECT a.*, u.full_name AS author_name FROM edu_atlases a JOIN users u ON u.id=a.owner_id WHERE a.id=?", atlas_id)
        out = _format_atlas_summary(updated, doc)
        out["draft"] = doc
        out["can_edit"] = True
        return out


def publish_atlas(owner_id: int, atlas_id: str, *, visibility: str = "published") -> dict[str, Any]:
    if visibility not in ("group", "published"):
        raise AtlasError(400, "Допустимая видимость при публикации: group или published")
    with _transaction() as conn:
        row = _one(conn, "SELECT * FROM edu_atlases WHERE id=?", atlas_id)
        if not row or row["is_system"] or row["owner_id"] != owner_id:
            raise AtlasError(404 if not row or row["is_system"] else 403, "Нет прав на публикацию атласа")
        doc = validate_atlas_payload(conn, owner_id, json.loads(row["draft_json"]))
        if not doc["chapters"]:
            raise AtlasError(400, "Добавьте хотя бы одну главу перед публикацией")
        next_ver = int(row["current_version"] or 0) + 1
        now = time.time()
        snapshot = json.dumps(doc, ensure_ascii=False)
        conn.execute(
            """INSERT INTO edu_atlas_versions
               (atlas_id, version, title, discipline, region, category, description, goals,
                snapshot_json, published_by, published_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                atlas_id, next_ver, doc["title"], doc["discipline"], doc["region"],
                doc["category"], doc["description"], doc["goals"], snapshot, owner_id, now,
            ),
        )
        conn.execute(
            """UPDATE edu_atlases SET current_version=?, status='published', visibility=?, updated_at=?
               WHERE id=?""",
            (next_ver, visibility, now, atlas_id),
        )
        updated = _one(conn, "SELECT a.*, u.full_name AS author_name FROM edu_atlases a JOIN users u ON u.id=a.owner_id WHERE a.id=?", atlas_id)
        out = _format_atlas_summary(updated, doc)
        out["version"] = next_ver
        return out


def archive_atlas(owner_id: int, atlas_id: str, *, archived: bool = True) -> dict[str, Any]:
    with _transaction() as conn:
        row = _one(conn, "SELECT * FROM edu_atlases WHERE id=?", atlas_id)
        if not row or row["is_system"] or row["owner_id"] != owner_id:
            raise AtlasError(404 if not row or row["is_system"] else 403, "Нет прав на архивирование атласа")
        new_status = "archived" if archived else ("published" if int(row["current_version"] or 0) > 0 else "draft")
        conn.execute("UPDATE edu_atlases SET status=?, updated_at=? WHERE id=?", (new_status, time.time(), atlas_id))
        updated = _one(conn, "SELECT a.*, u.full_name AS author_name FROM edu_atlases a JOIN users u ON u.id=a.owner_id WHERE a.id=?", atlas_id)
        return _format_atlas_summary(updated)


def clone_atlas(owner_id: int, source_atlas_id: str) -> dict[str, Any]:
    ensure_demo_atlases()
    with _transaction() as conn:
        cnt = conn.execute("SELECT COUNT(*) FROM edu_atlases WHERE owner_id=?", (owner_id,)).fetchone()[0]
        if cnt >= MAX_ATLASES_PER_OWNER:
            raise AtlasError(400, f"Достигнут предел {MAX_ATLASES_PER_OWNER} атласов на преподавателя")
        src = _one(conn, "SELECT * FROM edu_atlases WHERE id=?", source_atlas_id)
        if not src:
            raise AtlasError(404, "Исходный атлас не найден")
        if src["owner_id"] != owner_id and not (src["visibility"] == "published" and src["status"] == "published"):
            raise AtlasError(403, "Нельзя копировать приватный атлас другого автора")
        raw_doc = json.loads(src["draft_json"])
        raw_doc["title"] = f"{raw_doc['title']} (копия)"[:160]
        # Strip user-specific project references when cloning across authors
        if src["owner_id"] != owner_id:
            for ch in raw_doc.get("chapters") or []:
                for blk in ch.get("blocks") or []:
                    blk.pop("project_id", None)
                    blk.pop("project_title", None)
        doc = validate_atlas_payload(conn, owner_id, raw_doc)
        aid = f"atlas_{uuid.uuid4().hex[:16]}"
        now = time.time()
        conn.execute(
            """INSERT INTO edu_atlases
               (id, owner_id, is_system, title, discipline, region, category, description, goals,
                visibility, status, current_version, draft_json, draft_rev, created_at, updated_at)
               VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?, 'private', 'draft', 0, ?, 1, ?, ?)""",
            (
                aid, owner_id, doc["title"], doc["discipline"], doc["region"], doc["category"],
                doc["description"], doc["goals"], json.dumps(doc, ensure_ascii=False), now, now,
            ),
        )
        row = _one(conn, "SELECT a.*, u.full_name AS author_name FROM edu_atlases a JOIN users u ON u.id=a.owner_id WHERE a.id=?", aid)
        out = _format_atlas_summary(row, doc)
        out["draft"] = doc
        out["can_edit"] = True
        return out


def _user_can_read_atlas(conn: Any, atlas: dict[str, Any], uid: int | None, is_teacher: bool) -> bool:
    if atlas["visibility"] == "published" and atlas["status"] == "published":
        return True
    if uid is None:
        return False
    if atlas["owner_id"] == uid:
        return True
    assigned = _one(
        conn,
        """SELECT 1 FROM edu_atlas_assignments aa
           JOIN edu_members m ON m.group_id=aa.group_id
           WHERE aa.atlas_id=? AND m.user_id=?""",
        atlas["id"], uid,
    )
    return bool(assigned)


def get_atlas_detail(user: dict[str, Any] | None, atlas_id: str) -> dict[str, Any]:
    ensure_demo_atlases()
    uid = int(user["id"]) if user and user.get("id") is not None else None
    is_teacher = bool(user and user.get("role") in ("teacher", "dean", "admin"))
    with _read_conn() as conn:
        row = _one(
            conn,
            "SELECT a.*, COALESCE(u.full_name, '') AS author_name FROM edu_atlases a LEFT JOIN users u ON u.id=a.owner_id WHERE a.id=?",
            atlas_id,
        )
        if not row:
            raise AtlasError(404, "Атлас не найден")
        restricted = conn.execute(
            "SELECT 1 FROM content_restrictions WHERE target_type='atlas' AND target_id=?", (atlas_id,)
        ).fetchone()
        if restricted and not ((uid is not None and row["owner_id"] == uid) or (user and user.get("role") == "admin")):
            raise AtlasError(451, "Доступ к материалу временно ограничен администратором по обращению")
        if not _user_can_read_atlas(conn, row, uid, is_teacher):
            raise AtlasError(403, "Доступ к атласу запрещён")
        versions = [
            dict(r) for r in conn.execute(
                "SELECT version, title, published_at FROM edu_atlas_versions WHERE atlas_id=? ORDER BY version DESC",
                (atlas_id,),
            ).fetchall()
        ]
        summary = _format_atlas_summary(row)
        summary["versions"] = versions
        summary["can_edit"] = uid is not None and row["owner_id"] == uid and is_teacher and not bool(row["is_system"])
        if summary["can_edit"]:
            summary["draft"] = json.loads(row["draft_json"])
        elif int(row["current_version"] or 0) > 0:
            vrow = _one(conn, "SELECT snapshot_json FROM edu_atlas_versions WHERE atlas_id=? AND version=?", atlas_id, row["current_version"])
            if vrow:
                summary["published"] = json.loads(vrow["snapshot_json"])
        return summary


def get_atlas_version(user: dict[str, Any] | None, atlas_id: str, version: int) -> dict[str, Any]:
    ensure_demo_atlases()
    uid = int(user["id"]) if user and user.get("id") is not None else None
    is_teacher = bool(user and user.get("role") in ("teacher", "dean", "admin"))
    with _read_conn() as conn:
        atlas = _one(
            conn,
            "SELECT a.*, COALESCE(u.full_name, '') AS author_name FROM edu_atlases a LEFT JOIN users u ON u.id=a.owner_id WHERE a.id=?",
            atlas_id,
        )
        if not atlas:
            raise AtlasError(404, "Атлас не найден")
        restricted = conn.execute(
            "SELECT 1 FROM content_restrictions WHERE target_type='atlas' AND target_id=?", (atlas_id,)
        ).fetchone()
        if restricted and not ((uid is not None and atlas["owner_id"] == uid) or (user and user.get("role") == "admin")):
            raise AtlasError(451, "Доступ к материалу временно ограничен администратором по обращению")
        if not _user_can_read_atlas(conn, atlas, uid, is_teacher):
            raise AtlasError(403, "Нет доступа к этой версии атласа")
        if version == 0:
            if uid is None or atlas["owner_id"] != uid or not is_teacher:
                raise AtlasError(403, "Черновик доступен только автору")
            content = json.loads(atlas["draft_json"])
            published_at = atlas["updated_at"]
        else:
            vrow = _one(conn, "SELECT * FROM edu_atlas_versions WHERE atlas_id=? AND version=?", atlas_id, version)
            if not vrow:
                raise AtlasError(404, "Версия атласа не найдена")
            content = json.loads(vrow["snapshot_json"])
            published_at = vrow["published_at"]

        progress_map: dict[str, dict[str, Any]] = {}
        if uid is not None:
            for pr in conn.execute(
                """SELECT chapter_id, viewed_at, self_completed_at FROM edu_atlas_progress
                   WHERE user_id=? AND atlas_id=? AND atlas_version=?""",
                (uid, atlas_id, version),
            ).fetchall():
                progress_map[pr["chapter_id"]] = {
                    "viewed_at": pr["viewed_at"],
                    "self_completed_at": pr["self_completed_at"],
                }

        # Include assigned filter/linked assignments if user is in an assigned group
        assigned_chapters: list[str] = []
        linked_assignments: list[dict[str, Any]] = []
        if uid is not None:
            arows = conn.execute(
                """SELECT aa.chapter_ids_json, aa.linked_assignment_ids_json, aa.due_at, g.name AS group_name
                   FROM edu_atlas_assignments aa
                   JOIN edu_members m ON m.group_id=aa.group_id
                   JOIN edu_groups g ON g.id=aa.group_id
                   WHERE aa.atlas_id=? AND m.user_id=?""",
                (atlas_id, uid),
            ).fetchall()
            linked_ids: list[str] = []
            for ar in arows:
                cids = json.loads(ar["chapter_ids_json"] or "[]")
                if cids:
                    assigned_chapters.extend(cids)
                linked_ids.extend(json.loads(ar["linked_assignment_ids_json"] or "[]"))
            if linked_ids:
                placeholders = ",".join("?" for _ in set(linked_ids))
                asg_rows = conn.execute(
                    f"""SELECT a.id, a.status, v.specification_json
                        FROM edu_assignments a
                        JOIN edu_assignment_versions v ON v.assignment_id=a.id AND v.version=a.current_version
                        WHERE a.id IN ({placeholders})""",
                    tuple(set(linked_ids)),
                ).fetchall()
                for ar in asg_rows:
                    spec = json.loads(ar["specification_json"])
                    sub = _one(
                        conn,
                        """SELECT s.id, s.status, r.score, r.comment
                           FROM edu_submissions s
                           LEFT JOIN edu_reviews r ON r.submission_id=s.id
                           WHERE s.assignment_id=? AND s.student_id=?
                           ORDER BY s.attempt DESC, r.id DESC LIMIT 1""",
                        ar["id"], uid,
                    )
                    linked_assignments.append({
                        "id": ar["id"],
                        "title": spec.get("title"),
                        "region": spec.get("region"),
                        "submission": sub,
                    })

        return {
            "atlas_id": atlas_id,
            "version": version,
            "is_system": bool(atlas["is_system"]),
            "author_name": atlas.get("author_name") or content.get("author_label") or "ЮФУ · GeoAtlas",
            "published_at": published_at,
            "content": content,
            "progress": progress_map,
            "assigned_chapters": sorted(set(assigned_chapters)),
            "linked_assignments": linked_assignments,
        }


def assign_atlas_to_group(
    teacher_id: int,
    atlas_id: str,
    group_id: str,
    *,
    atlas_version: int | None = None,
    chapter_ids: list[str] | None = None,
    linked_assignment_ids: list[str] | None = None,
    due_at: float | None = None,
) -> dict[str, Any]:
    with _transaction() as conn:
        atlas = _one(conn, "SELECT * FROM edu_atlases WHERE id=?", atlas_id)
        if not atlas:
            raise AtlasError(404, "Атлас не найден")
        if not (atlas["owner_id"] == teacher_id or (atlas["visibility"] == "published" and atlas["status"] == "published")):
            raise AtlasError(403, "Нельзя назначить приватный атлас другого преподавателя")
        group = _one(conn, "SELECT * FROM edu_groups WHERE id=? AND owner_id=?", group_id, teacher_id)
        if not group:
            raise AtlasError(404, "Учебная группа не найдена")

        ver = int(atlas_version or atlas["current_version"] or 0)
        if ver <= 0:
            raise AtlasError(400, "Сначала опубликуйте версию атласа")
        vrow = _one(conn, "SELECT snapshot_json FROM edu_atlas_versions WHERE atlas_id=? AND version=?", atlas_id, ver)
        if not vrow:
            raise AtlasError(404, "Указанная версия атласа не найдена")
        snap = json.loads(vrow["snapshot_json"])
        valid_cids = {c["id"] for c in snap.get("chapters") or []}
        clean_cids = [c for c in (chapter_ids or []) if c in valid_cids]

        clean_asg_ids: list[str] = []
        for aid in (linked_assignment_ids or []):
            asg = _one(conn, "SELECT id FROM edu_assignments WHERE id=? AND group_id=?", aid, group_id)
            if not asg:
                raise AtlasError(400, f"Задание {aid} не принадлежит выбранной группе")
            if aid not in clean_asg_ids:
                clean_asg_ids.append(aid)

        now = time.time()
        existing = _one(conn, "SELECT id FROM edu_atlas_assignments WHERE atlas_id=? AND group_id=?", atlas_id, group_id)
        rec_id = existing["id"] if existing else f"at_asg_{uuid.uuid4().hex[:14]}"
        if existing:
            conn.execute(
                """UPDATE edu_atlas_assignments
                   SET atlas_version=?, chapter_ids_json=?, linked_assignment_ids_json=?, due_at=?, assigned_by=?
                   WHERE id=?""",
                (ver, json.dumps(clean_cids), json.dumps(clean_asg_ids), due_at, teacher_id, rec_id),
            )
        else:
            conn.execute(
                """INSERT INTO edu_atlas_assignments
                   (id, atlas_id, atlas_version, group_id, chapter_ids_json, linked_assignment_ids_json, due_at, assigned_by, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (rec_id, atlas_id, ver, group_id, json.dumps(clean_cids), json.dumps(clean_asg_ids), due_at, teacher_id, now),
            )
        return {
            "id": rec_id,
            "atlas_id": atlas_id,
            "atlas_version": ver,
            "group_id": group_id,
            "chapter_ids": clean_cids,
            "linked_assignment_ids": clean_asg_ids,
            "due_at": due_at,
        }


def list_student_assigned_atlases(user_id: int) -> list[dict[str, Any]]:
    ensure_demo_atlases()
    with _read_conn() as conn:
        rows = conn.execute(
            """SELECT aa.*, a.title, a.discipline, a.region, a.status AS atlas_status,
                      g.name AS group_name, v.snapshot_json
               FROM edu_atlas_assignments aa
               JOIN edu_members m ON m.group_id=aa.group_id
               JOIN edu_groups g ON g.id=aa.group_id
               JOIN edu_atlases a ON a.id=aa.atlas_id
               JOIN edu_atlas_versions v ON v.atlas_id=aa.atlas_id AND v.version=aa.atlas_version
               WHERE m.user_id=? AND a.status != 'archived'
               ORDER BY aa.created_at DESC""",
            (user_id,),
        ).fetchall()
        out: list[dict[str, Any]] = []
        for raw in rows:
            r = dict(raw)
            snap = json.loads(r["snapshot_json"])
            total_ch = len(snap.get("chapters") or [])
            prog = conn.execute(
                """SELECT SUM(CASE WHEN viewed_at IS NOT NULL THEN 1 ELSE 0 END) AS viewed_cnt,
                          SUM(CASE WHEN self_completed_at IS NOT NULL THEN 1 ELSE 0 END) AS self_cnt
                   FROM edu_atlas_progress
                   WHERE user_id=? AND atlas_id=? AND atlas_version=?""",
                (user_id, r["atlas_id"], r["atlas_version"]),
            ).fetchone()
            out.append({
                "atlas_id": r["atlas_id"],
                "version": r["atlas_version"],
                "title": r["title"],
                "discipline": r["discipline"],
                "region": r["region"],
                "group_id": r["group_id"],
                "group_name": r["group_name"],
                "due_at": r["due_at"],
                "total_chapters": total_ch,
                "viewed_chapters": int((prog["viewed_cnt"] or 0) if prog else 0),
                "self_completed_chapters": int((prog["self_cnt"] or 0) if prog else 0),
                "chapter_ids": json.loads(r["chapter_ids_json"] or "[]"),
                "linked_assignment_ids": json.loads(r["linked_assignment_ids_json"] or "[]"),
            })
        return out


def record_chapter_progress(
    user_id: int,
    atlas_id: str,
    version: int,
    chapter_id: str,
    *,
    viewed: bool = True,
    self_completed: bool | None = None,
) -> dict[str, Any]:
    ensure_demo_atlases()
    with _transaction() as conn:
        atlas = _one(conn, "SELECT * FROM edu_atlases WHERE id=?", atlas_id)
        if not atlas:
            raise AtlasError(404, "Атлас не найден")
        if not _user_can_read_atlas(conn, atlas, user_id, False) and atlas["owner_id"] != user_id:
            raise AtlasError(403, "Доступ к атласу запрещён")
        vrow = _one(conn, "SELECT snapshot_json FROM edu_atlas_versions WHERE atlas_id=? AND version=?", atlas_id, version)
        if not vrow:
            raise AtlasError(404, "Версия атласа не найдена")
        snap = json.loads(vrow["snapshot_json"])
        if chapter_id not in {c["id"] for c in snap.get("chapters") or []}:
            raise AtlasError(404, "Глава не найдена в указанной версии")

        now = time.time()
        cur = _one(
            conn,
            "SELECT * FROM edu_atlas_progress WHERE user_id=? AND atlas_id=? AND atlas_version=? AND chapter_id=?",
            user_id, atlas_id, version, chapter_id,
        )
        v_at = (cur["viewed_at"] if cur and cur["viewed_at"] else (now if viewed else None))
        s_at = cur["self_completed_at"] if cur else None
        if self_completed is True:
            s_at = s_at or now
            v_at = v_at or now
        elif self_completed is False:
            s_at = None

        if cur:
            conn.execute(
                """UPDATE edu_atlas_progress SET viewed_at=?, self_completed_at=?, updated_at=?
                   WHERE user_id=? AND atlas_id=? AND atlas_version=? AND chapter_id=?""",
                (v_at, s_at, now, user_id, atlas_id, version, chapter_id),
            )
        else:
            conn.execute(
                """INSERT INTO edu_atlas_progress
                   (user_id, atlas_id, atlas_version, chapter_id, viewed_at, self_completed_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (user_id, atlas_id, version, chapter_id, v_at, s_at, now),
            )
        return {"chapter_id": chapter_id, "viewed_at": v_at, "self_completed_at": s_at}


def get_atlas_group_progress(teacher_id: int, atlas_id: str) -> list[dict[str, Any]]:
    with _read_conn() as conn:
        atlas = _one(conn, "SELECT * FROM edu_atlases WHERE id=?", atlas_id)
        if not atlas:
            raise AtlasError(404, "Атлас не найден")
        assigns = conn.execute(
            """SELECT aa.*, g.name AS group_name, g.owner_id, v.snapshot_json
               FROM edu_atlas_assignments aa
               JOIN edu_groups g ON g.id=aa.group_id
               JOIN edu_atlas_versions v ON v.atlas_id=aa.atlas_id AND v.version=aa.atlas_version
               WHERE aa.atlas_id=? AND g.owner_id=?""",
            (atlas_id, teacher_id),
        ).fetchall()
        results: list[dict[str, Any]] = []
        for arow in assigns:
            a = dict(arow)
            snap = json.loads(a["snapshot_json"])
            total_ch = len(snap.get("chapters") or [])
            linked_ids = json.loads(a["linked_assignment_ids_json"] or "[]")
            members = conn.execute(
                """SELECT u.id AS user_id, u.full_name, u.email
                   FROM edu_members m JOIN users u ON u.id=m.user_id
                   WHERE m.group_id=? ORDER BY u.full_name""",
                (a["group_id"],),
            ).fetchall()
            students: list[dict[str, Any]] = []
            for mem in members:
                uid = int(mem["user_id"])
                pr = conn.execute(
                    """SELECT SUM(CASE WHEN viewed_at IS NOT NULL THEN 1 ELSE 0 END) AS viewed_cnt,
                              SUM(CASE WHEN self_completed_at IS NOT NULL THEN 1 ELSE 0 END) AS self_cnt
                       FROM edu_atlas_progress WHERE user_id=? AND atlas_id=? AND atlas_version=?""",
                    (uid, atlas_id, a["atlas_version"]),
                ).fetchone()
                subs_summary = []
                for asg_id in linked_ids:
                    sub = _one(
                        conn,
                        """SELECT s.status, r.score FROM edu_submissions s
                           LEFT JOIN edu_reviews r ON r.submission_id=s.id
                           WHERE s.assignment_id=? AND s.student_id=?
                           ORDER BY s.attempt DESC, r.id DESC LIMIT 1""",
                        asg_id, uid,
                    )
                    subs_summary.append({"assignment_id": asg_id, "submission": sub})
                students.append({
                    "user_id": uid,
                    "full_name": mem["full_name"],
                    "viewed_chapters": int((pr["viewed_cnt"] or 0) if pr else 0),
                    "self_completed_chapters": int((pr["self_cnt"] or 0) if pr else 0),
                    "total_chapters": total_ch,
                    "assignments": subs_summary,
                })
            results.append({
                "group_id": a["group_id"],
                "group_name": a["group_name"],
                "atlas_version": a["atlas_version"],
                "due_at": a["due_at"],
                "students": students,
            })
        return results
