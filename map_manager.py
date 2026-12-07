"""Validated, versioned user maps stored in GEOATLAS_DATA_DIR.

Only normalized GeoJSON is published. Uploaded archives and source attributes never
become public files or executable HTML.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid
import zipfile

import db

MAX_UPLOAD = 50 * 1024 * 1024
MAX_UNPACKED = 200 * 1024 * 1024
MAX_FILES = 200
MAX_FEATURES = 5000
MAX_VERTICES = 500_000
ALLOWED_SHP = {".shp", ".shx", ".dbf", ".prj", ".cpg"}
ID_RE = re.compile(r"^[0-9a-f]{32}$")


class MapError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def root() -> Path:
    path = Path(db.DATA_DIR) / "user_maps"
    path.mkdir(parents=True, exist_ok=True)
    (path / ".staging").mkdir(exist_ok=True)
    return path


def cleanup_staging(max_age: int = 86400) -> None:
    """Discard abandoned temporary writes, never published versions."""
    stage = root() / ".staging"
    cutoff = time.time() - max_age
    with db._conn() as conn:
        referenced = {row[0] for row in conn.execute(
            "SELECT staging_name FROM user_map_versions WHERE status IN ('draft','verified')"
        ).fetchall()}
        referenced.update(
            f"{row[0]}-v{row[1]}-ready.geojson" for row in conn.execute(
                "SELECT map_id,version FROM user_map_versions WHERE status='verified'"
            ).fetchall()
        )
    for path in stage.iterdir():
        if path.is_file() and path.name not in referenced and path.stat().st_mtime < cutoff:
            path.unlink(missing_ok=True)


def _safe_id(map_id: str) -> str:
    if not ID_RE.fullmatch(map_id):
        raise MapError("Некорректный идентификатор карты", 404)
    return map_id


def _row(conn, map_id: str, version: int | None = None):
    item = conn.execute("SELECT * FROM user_maps WHERE id=?", (_safe_id(map_id),)).fetchone()
    if not item:
        raise MapError("Карта не найдена", 404)
    if version is None:
        version = conn.execute("SELECT MAX(version) FROM user_map_versions WHERE map_id=?", (map_id,)).fetchone()[0]
    revision = conn.execute("SELECT * FROM user_map_versions WHERE map_id=? AND version=?", (map_id, version)).fetchone()
    if not revision:
        raise MapError("Версия карты не найдена", 404)
    return dict(item), dict(revision)


def _public(item: dict, revision: dict, *, include_fields: bool = False) -> dict:
    result = {"id": item["id"], "slug": item["slug"], "title": item["title"],
              "description": item["description"], "status": item["status"],
              "version_status": revision["status"], "version": revision["version"],
              "current_version": item["current_version"], "object_count": revision["object_count"],
              "size_bytes": revision["size_bytes"], "sha256": revision["sha256"],
              "source": revision["source"], "license": revision["license"],
              "source_date": revision["source_date"], "crs": revision["crs"],
              "geometry_crs": "EPSG:4326" if revision["status"] == "published" else None,
              "created_at": item["created_at"], "updated_at": item["updated_at"],
              "capabilities": {"map": item["status"] == "published", "practicum": item["status"] == "published" and revision["object_count"] >= 2,
                               "laboratory": False, "statistics": False, "terrain": False,
                               "satellite": False, "hydrology": False}}
    if include_fields:
        result.update({"fields": json.loads(revision["fields_json"]), "name_field": revision["name_field"],
                       "id_field": revision["id_field"], "rights_confirmed": bool(revision["rights_confirmed"]),
                       "legal_reviewed": bool(revision["legal_reviewed"])})
    return result


def list_maps(*, published_only: bool = False) -> list[dict]:
    db.init_db()
    with db._conn() as conn:
        where = "WHERE m.status='published' AND m.current_version>0" if published_only else ""
        rows = conn.execute(f"""SELECT m.id, m.current_version FROM user_maps m {where}
            ORDER BY m.updated_at DESC""").fetchall()
        output = []
        for row in rows:
            item, revision = _row(conn, row["id"], row["current_version"] or None)
            output.append(_public(item, revision))
        return output


def get_map(map_id: str, version: int | None = None, *, fields: bool = False) -> dict:
    db.init_db()
    with db._conn() as conn:
        item, revision = _row(conn, map_id, version)
        return _public(item, revision, include_fields=fields)


def get_by_slug(slug: str) -> dict:
    if not re.fullmatch(r"map-[0-9a-f]{32}", slug):
        raise MapError("Карта не найдена", 404)
    with db._conn() as conn:
        item = conn.execute("SELECT id, current_version, status FROM user_maps WHERE slug=?", (slug,)).fetchone()
        if not item or item["status"] != "published" or not item["current_version"]:
            raise MapError("Карта не опубликована", 404)
        return get_map(item["id"], item["current_version"])


def _read_source(content: bytes, filename: str):
    import geopandas as gpd

    if len(content) > MAX_UPLOAD:
        raise MapError("Размер файла превышает 50 МБ", 413)
    if len(content) < 16:
        raise MapError("Файл пуст или повреждён")
    if filename.lower().endswith(".geojson"):
        if not content.lstrip().startswith(b"{"):
            raise MapError("GeoJSON должен содержать объект JSON")
        try:
            raw = json.loads(content)
            if raw.get("type") != "FeatureCollection" or not isinstance(raw.get("features"), list):
                raise ValueError("ожидается FeatureCollection")
            if len(raw["features"]) > MAX_FEATURES:
                raise MapError("Слишком много объектов")
            # RFC 7946 defines WGS84 for GeoJSON without a legacy CRS member.
            gdf = gpd.GeoDataFrame.from_features(raw["features"], crs="EPSG:4326")
            if raw.get("crs"):
                crs_name = (raw["crs"].get("properties") or {}).get("name")
                if not crs_name:
                    raise MapError("Система координат GeoJSON не определена")
                gdf = gdf.set_crs(crs_name, allow_override=True)
            return gdf
        except MapError:
            raise
        except (ValueError, TypeError, KeyError, UnicodeError) as exc:
            raise MapError(f"Некорректный GeoJSON: {exc}") from exc
    if not filename.lower().endswith(".zip") or not zipfile.is_zipfile(io.BytesIO(content)):
        raise MapError("Ожидается GeoJSON или ZIP с Shapefile")
    with tempfile.TemporaryDirectory(prefix="geoatlas-map-import-") as temp:
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                members = archive.infolist()
                if not members or len(members) > MAX_FILES:
                    raise MapError("В ZIP должно быть не более 200 файлов")
                if sum(max(0, m.file_size) for m in members) > MAX_UNPACKED:
                    raise MapError("Распакованный размер превышает 200 МБ")
                stems = set()
                for member in members:
                    name = member.filename
                    path = Path(name)
                    if member.is_dir() or path.name != name or name.startswith(".") or path.suffix.lower() not in ALLOWED_SHP:
                        raise MapError("ZIP должен содержать только компоненты одного Shapefile без каталогов")
                    if ((member.external_attr >> 16) & 0o170000) == 0o120000:
                        raise MapError("Символические ссылки в ZIP запрещены")
                    stems.add(path.stem.lower())
                if len({m.filename.lower() for m in members}) != len(members):
                    raise MapError("Повторяющиеся имена файлов в ZIP запрещены")
                if len(stems) != 1 or not {".shp", ".shx", ".dbf"}.issubset({Path(m.filename).suffix.lower() for m in members}):
                    raise MapError("Нужен один Shapefile с .shp, .shx и .dbf")
                if shutil.disk_usage(root()).free < max(MAX_UNPACKED, len(content) * 3):
                    raise MapError("Недостаточно свободного места для импорта", 507)
                archive.extractall(temp)
            shp = next(Path(temp).glob("*.shp"))
            return gpd.read_file(shp)
        except MapError:
            raise
        except (zipfile.BadZipFile, OSError, ValueError) as exc:
            raise MapError(f"Не удалось прочитать Shapefile: {exc}") from exc


def _validate_source(gdf) -> tuple[list[str], int]:
    if gdf.empty or len(gdf) > MAX_FEATURES:
        raise MapError("Карта должна содержать от 1 до 5000 полигонов")
    if gdf.geometry.isna().any() or gdf.geometry.is_empty.any():
        raise MapError("Есть пустые геометрии")
    if not gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"]).all():
        raise MapError("Для региона нужны только полигоны и мультиполигоны")
    if not gdf.geometry.is_valid.all():
        raise MapError("Найдены невалидные полигоны; исправьте исходные данные")
    vertices = sum(len(geom.wkb) // 16 for geom in gdf.geometry)
    if vertices > MAX_VERTICES:
        raise MapError("Геометрия слишком сложна для веб-карты")
    fields = [str(column) for column in gdf.columns if column != gdf.geometry.name]
    if not fields or any(len(field) > 100 for field in fields):
        raise MapError("Отсутствуют допустимые атрибуты объектов")
    return fields, vertices


def create_draft(content: bytes, filename: str, title: str, *, map_id: str | None = None) -> dict:
    db.init_db()
    cleanup_staging()
    title = title.strip()[:160]
    if not title:
        raise MapError("Укажите название карты")
    gdf = _read_source(content, filename)
    fields, _ = _validate_source(gdf)
    new_id = uuid.uuid4().hex if map_id is None else _safe_id(map_id)
    now = time.time()
    with db._conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if map_id is not None:
            item = conn.execute("SELECT status FROM user_maps WHERE id=?", (map_id,)).fetchone()
            if not item:
                raise MapError("Карта не найдена", 404)
            version = conn.execute("SELECT COALESCE(MAX(version),0)+1 FROM user_map_versions WHERE map_id=?", (map_id,)).fetchone()[0]
        else:
            version = 1
        staging_name = f"{new_id}-v{version}-raw.geojson"
        staging_path = root() / ".staging" / staging_name
        payload = gdf.to_json(ensure_ascii=False).encode("utf-8")
        if len(payload) > MAX_UNPACKED:
            raise MapError("Нормализованный набор превышает 200 МБ")
        staging_path.write_bytes(payload)
        try:
            if map_id is None:
                conn.execute("INSERT INTO user_maps(id,slug,title,created_at,updated_at) VALUES(?,?,?,?,?)",
                             (new_id, f"map-{new_id}", title, now, now))
            conn.execute("""INSERT INTO user_map_versions(map_id,version,staging_name,object_count,crs,fields_json,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?)""", (new_id, version, staging_name, len(gdf), str(gdf.crs or ""),
                                               json.dumps(fields, ensure_ascii=False), now, now))
            conn.commit()
        except Exception:
            staging_path.unlink(missing_ok=True)
            raise
    return get_map(new_id, version, fields=True)


def configure(map_id: str, version: int, values: dict) -> dict:
    db.init_db()
    with db._conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        item, revision = _row(conn, map_id, version)
        if revision["status"] not in ("draft", "verified", "error"):
            raise MapError("Опубликованную версию изменять нельзя", 409)
        fields = json.loads(revision["fields_json"])
        name_field = str(values.get("name_field") or "")
        id_field = str(values.get("id_field") or "")
        if name_field not in fields or id_field not in fields or name_field == id_field:
            raise MapError("Выберите разные существующие поля названия и идентификатора")
        source_crs = str(values.get("source_crs") or revision["crs"] or "").strip()
        if source_crs:
            from pyproj import CRS
            try:
                CRS.from_user_input(source_crs)
            except Exception as exc:
                raise MapError("Указана неизвестная система координат") from exc
        title = str(values.get("title") or item["title"]).strip()[:160]
        description = str(values.get("description") or "").strip()[:1000]
        source = str(values.get("source") or "").strip()[:500]
        license_label = str(values.get("license") or "").strip()[:300]
        source_date = str(values.get("source_date") or "").strip()[:40]
        if not title:
            raise MapError("Укажите название карты")
        now = time.time()
        conn.execute("UPDATE user_maps SET title=?,description=?,updated_at=? WHERE id=?",
                     (title, description, now, map_id))
        conn.execute("""UPDATE user_map_versions SET status='draft', name_field=?,id_field=?,crs=?,source=?,license=?,
            source_date=?,rights_confirmed=?,legal_reviewed=?,updated_at=? WHERE map_id=? AND version=?""",
            (name_field, id_field, source_crs, source, license_label, source_date,
             int(values.get("rights_confirmed") is True), int(values.get("legal_reviewed") is True),
             now, map_id, version))
        if item["current_version"] == 0:
            conn.execute("UPDATE user_maps SET status='draft' WHERE id=?", (map_id,))
        conn.commit()
    return get_map(map_id, version, fields=True)


def _raw_frame(revision: dict):
    import geopandas as gpd
    raw_path = root() / ".staging" / revision["staging_name"]
    if not raw_path.is_file():
        raise MapError("Черновик геометрии утрачен; загрузите файл повторно", 409)
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    frame = gpd.GeoDataFrame.from_features(raw["features"], crs=revision["crs"] or None)
    return frame


def _mark_version_error(map_id: str, version: int) -> None:
    now = time.time()
    with db._conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        item = conn.execute("SELECT current_version FROM user_maps WHERE id=?", (map_id,)).fetchone()
        conn.execute(
            "UPDATE user_map_versions SET status='error', updated_at=? WHERE map_id=? AND version=? AND status IN ('draft','verified','error')",
            (now, map_id, version),
        )
        if item and int(item["current_version"] or 0) == 0:
            conn.execute("UPDATE user_maps SET status='error', updated_at=? WHERE id=?", (now, map_id))
        conn.commit()


def verify(map_id: str, version: int) -> dict:
    db.init_db()
    with db._conn() as conn:
        item, revision = _row(conn, map_id, version)
    if revision["status"] not in ("draft", "verified", "error"):
        raise MapError("Версия уже опубликована", 409)
    try:
        if not revision["crs"]:
            raise MapError("Система координат неизвестна. Укажите EPSG или WKT перед проверкой")
        if not revision["name_field"] or not revision["id_field"]:
            raise MapError("Выберите поля названия и идентификатора")
        if not revision["source"] or not revision["license"]:
            raise MapError("Укажите источник и условия использования")
        frame = _raw_frame(revision)
        _validate_source(frame)
        name_col, id_col = revision["name_field"], revision["id_field"]
        if name_col not in frame or id_col not in frame:
            raise MapError("Выбранные атрибуты отсутствуют в данных")
        ids = [str(value).strip() for value in frame[id_col]]
        names = [str(value).strip() for value in frame[name_col]]
        if any(not value or value.lower() in ("none", "nan", "null") or len(value) > 120 for value in ids + names):
            raise MapError("У каждого объекта должны быть непустые названия и идентификаторы длиной до 120 символов")
        if len(set(ids)) != len(ids):
            raise MapError("Идентификаторы объектов должны быть уникальны")
        if any("<" in value or ">" in value or "\x00" in value for value in ids + names):
            raise MapError("Названия и идентификаторы должны быть обычным текстом без разметки")
        try:
            frame = frame.to_crs("EPSG:4326")
        except Exception as exc:
            raise MapError("Не удалось преобразовать геометрию в WGS84") from exc
        _validate_source(frame)
        west, south, east, north = frame.total_bounds
        if not (-180 <= west <= east <= 180 and -90 <= south <= north <= 90):
            raise MapError("Координаты после преобразования выходят за пределы WGS84")
    except MapError:
        _mark_version_error(map_id, version)
        raise
    features = []
    from shapely.geometry import mapping
    for identifier, name, geom in zip(ids, names, frame.geometry):
        features.append({"type": "Feature", "properties": {"id": identifier, "name": name},
                         "geometry": mapping(geom)})
    payload = json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False,
                         separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(payload) > MAX_UNPACKED:
        raise MapError("Подготовленный ресурс превышает лимит")
    digest = hashlib.sha256(payload).hexdigest()
    ready = root() / ".staging" / f"{map_id}-v{version}-ready.geojson"
    temp = ready.with_suffix(".tmp")
    temp.write_bytes(payload)
    os.replace(temp, ready)
    now = time.time()
    with db._conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _, current = _row(conn, map_id, version)
        if current["status"] not in ("draft", "verified"):
            raise MapError("Версия изменилась во время проверки", 409)
        conn.execute("""UPDATE user_map_versions SET status='verified',sha256=?,size_bytes=?,object_count=?,
            updated_at=? WHERE map_id=? AND version=?""", (digest, len(payload), len(features), now, map_id, version))
        if item["current_version"] == 0:
            conn.execute("UPDATE user_maps SET status='verified',updated_at=? WHERE id=?", (now, map_id))
        conn.commit()
    return get_map(map_id, version, fields=True)


def publish(map_id: str, version: int) -> dict:
    db.init_db()
    with db._conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        item, revision = _row(conn, map_id, version)
        if revision["status"] != "verified":
            raise MapError("Сначала проверьте черновик", 409)
        if not (revision["rights_confirmed"] and revision["legal_reviewed"] and revision["source"] and revision["license"]):
            raise MapError("Публикация требует подтверждения прав, правовой проверки, источника и лицензии", 409)
        ready = root() / ".staging" / f"{map_id}-v{version}-ready.geojson"
        version_dir = root() / map_id / f"v{version}"
        target = version_dir / "geometry.geojson"
        source = ready if ready.is_file() else target
        if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != revision["sha256"]:
            raise MapError("Контрольная сумма подготовленного ресурса не совпала", 409)
        version_dir.mkdir(parents=True, exist_ok=True)
        if target.exists():
            if ready.exists():
                ready.unlink()
        else:
            os.replace(ready, target)
        manifest = {"map_id": map_id, "version": version, "sha256": revision["sha256"],
                    "size_bytes": revision["size_bytes"], "object_count": revision["object_count"],
                    "source": revision["source"], "license": revision["license"],
                    "source_date": revision["source_date"], "source_crs": revision["crs"],
                    "geometry_crs": "EPSG:4326", "transformation": "polygon reprojection; keep id and name only"}
        (version_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        now = time.time()
        conn.execute("UPDATE user_map_versions SET status='published',geometry_path=?,updated_at=? WHERE map_id=? AND version=?",
                     (f"{map_id}/v{version}/geometry.geojson", now, map_id, version))
        conn.execute("UPDATE user_maps SET status='published',current_version=?,updated_at=? WHERE id=?",
                     (version, now, map_id))
        conn.commit()
    (root() / ".staging" / revision["staging_name"]).unlink(missing_ok=True)
    return get_map(map_id, version)


def update_metadata(map_id: str, values: dict) -> dict:
    """Update display and attribution metadata without altering verified geometry or checksum."""
    db.init_db()
    with db._conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        item_row = conn.execute("SELECT * FROM user_maps WHERE id=?", (_safe_id(map_id),)).fetchone()
        if not item_row:
            raise MapError("Карта не найдена", 404)
        target_version = int(item_row["current_version"] or 0) or None
        item, revision = _row(conn, map_id, target_version)
        title = str(values.get("title") if "title" in values else item["title"]).strip()[:160]
        description = str(values.get("description") if "description" in values else item["description"]).strip()[:1000]
        source = str(values.get("source") if "source" in values else revision["source"]).strip()[:500]
        license_label = str(values.get("license") if "license" in values else revision["license"]).strip()[:300]
        source_date = str(values.get("source_date") if "source_date" in values else revision["source_date"]).strip()[:40]
        if not title:
            raise MapError("Укажите название карты")
        if any("<" in v or ">" in v or "\x00" in v for v in (title, description, source, license_label, source_date)):
            raise MapError("Метаданные должны содержать только обычный текст")
        if item["current_version"] > 0 and (not source or not license_label):
            raise MapError("Для опубликованной карты источник и лицензия обязательны")
        now = time.time()
        conn.execute("UPDATE user_maps SET title=?, description=?, updated_at=? WHERE id=?", (title, description, now, map_id))
        conn.execute(
            "UPDATE user_map_versions SET source=?, license=?, source_date=?, updated_at=? WHERE map_id=? AND version=?",
            (source, license_label, source_date, now, map_id, revision["version"]),
        )
        if item["current_version"] > 0:
            manifest_path = root() / map_id / f"v{revision['version']}" / "manifest.json"
            if manifest_path.is_file():
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                manifest.update({"source": source, "license": license_label, "source_date": source_date})
                tmp_manifest = manifest_path.with_suffix(".tmp")
                tmp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
                os.replace(tmp_manifest, manifest_path)
        conn.commit()
    return get_map(map_id, revision["version"], fields=True)


def set_visibility(map_id: str, status: str) -> dict:
    if status not in ("published", "hidden"):
        raise MapError("Недопустимый статус")
    with db._conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        item, revision = _row(conn, map_id, None)
        if not item["current_version"]:
            raise MapError("Карта ещё не опубликована", 409)
        conn.execute("UPDATE user_maps SET status=?,updated_at=? WHERE id=?", (status, time.time(), map_id))
        conn.commit()
    return get_map(map_id, item["current_version"])


def geometry_path(map_id: str, version: int | None = None) -> tuple[Path, dict]:
    with db._conn() as conn:
        item, revision = _row(conn, map_id, version)
    if item["status"] != "published" or revision["version"] != item["current_version"]:
        raise MapError("Карта не опубликована", 404)
    path = root() / map_id / f"v{revision['version']}" / "geometry.geojson"
    if not path.is_file():
        raise MapError("Ресурс карты временно недоступен", 503)
    return path, _public(item, revision)


def preview(map_id: str, version: int) -> dict:
    with db._conn() as conn:
        _, revision = _row(conn, map_id, version)
    if revision["status"] == "verified":
        path = root() / ".staging" / f"{map_id}-v{version}-ready.geojson"
        if path.is_file():
            return json.loads(path.read_text(encoding="utf-8"))
    frame = _raw_frame(revision)
    if revision["crs"]:
        frame = frame.to_crs("EPSG:4326")
    else:
        raise MapError("Укажите систему координат для предпросмотра")
    _validate_source(frame)
    from shapely.geometry import mapping
    names = frame[revision["name_field"]] if revision["name_field"] in frame else ["Объект"] * len(frame)
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {"name": str(name)[:120]}, "geometry": mapping(geom)}
        for name, geom in zip(names, frame.geometry)
    ]}


def delete(map_id: str) -> None:
    """Delete drafts, or hidden maps without references in platform materials."""
    _safe_id(map_id)
    with db._conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        item, _ = _row(conn, map_id)
        if item["status"] == "published":
            raise MapError("Сначала скройте опубликованную карту", 409)
        if item["current_version"]:
            # Explicit list: never scan user tables for deletion candidates.
            tables = ("lab_projects", "edu_assignments", "edu_assignment_versions",
                      "edu_submissions", "edu_work", "edu_atlases", "edu_atlas_versions")
            for table in tables:
                columns = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")
                           if str(row[2]).upper().startswith("TEXT")]
                for column in columns:
                    if conn.execute(f'SELECT 1 FROM "{table}" WHERE "{column}" LIKE ? LIMIT 1',
                                    (f"%{item['slug']}%",)).fetchone():
                        raise MapError("Карта используется в учебных материалах; удаление запрещено", 409)
        names = [row[0] for row in conn.execute("SELECT staging_name FROM user_map_versions WHERE map_id=?", (map_id,))]
        conn.execute("DELETE FROM user_map_versions WHERE map_id=?", (map_id,))
        conn.execute("DELETE FROM user_maps WHERE id=?", (map_id,))
        conn.commit()
    for name in names:
        (root() / ".staging" / name).unlink(missing_ok=True)
    for version in range(1, len(names) + 1):
        (root() / ".staging" / f"{map_id}-v{version}-ready.geojson").unlink(missing_ok=True)
    version_root = root() / map_id
    if version_root.is_dir():
        shutil.rmtree(version_root)
