"""Validated, versioned user maps stored in GEOATLAS_DATA_DIR.

Only normalized GeoJSON is published. Uploaded archives and source attributes never
become public files or executable HTML.
"""
from __future__ import annotations

from contextlib import closing
import hashlib
import io
import json
import logging
import os
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid
import zipfile

import db

logger = logging.getLogger("geoatlas.map_manager")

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
    with closing(db._conn()) as conn:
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


def _inspect_staging(revision: dict, gdf=None) -> dict:
    """Return non-sensitive structure preview rows and warnings for UI hints."""
    geometry_types: list[str] = []
    sample_rows: list[dict[str, str]] = []
    if gdf is not None:
        geometry_types = sorted({str(t) for t in gdf.geometry.geom_type if t})
        cols = [str(c) for c in gdf.columns if c != gdf.geometry.name]
        for _, row in gdf.head(5).iterrows():
            sample_rows.append({
                col: ("" if row[col] is None else str(row[col]).replace("\x00", ""))[:80]
                for col in cols
            })
    elif revision.get("staging_name"):
        raw_path = root() / ".staging" / revision["staging_name"]
        if raw_path.is_file():
            try:
                raw = json.loads(raw_path.read_text(encoding="utf-8"))
                feats = raw.get("features") or []
                geometry_types = sorted({
                    str((f.get("geometry") or {}).get("type"))
                    for f in feats if (f.get("geometry") or {}).get("type")
                })
                for feat in feats[:5]:
                    props = feat.get("properties") or {}
                    sample_rows.append({
                        str(k): ("" if v is None else str(v).replace("\x00", ""))[:80]
                        for k, v in props.items()
                    })
            except Exception as exc:
                logger.warning("Failed to inspect staging %s: %s", revision.get("staging_name"), exc)

    warnings: list[str] = []
    if not revision.get("crs"):
        warnings.append(
            "Система координат не определена (отсутствует .prj). Укажите её вручную на шаге «Атрибуты», например EPSG:4326."
        )
    if int(revision.get("object_count") or 0) == 1:
        warnings.append(
            "Набор содержит 1 объект: интерактивная карта доступна, но режим «Найти объект» (практикум) требует минимум 2 объекта."
        )
    return {"geometry_types": geometry_types, "sample_rows": sample_rows, "warnings": warnings}


def _public(item: dict, revision: dict, *, include_fields: bool = False, inspection: dict | None = None) -> dict:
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
        info = inspection if inspection is not None else _inspect_staging(revision)
        result.update({"fields": json.loads(revision["fields_json"]), "name_field": revision["name_field"],
                       "id_field": revision["id_field"], "rights_confirmed": bool(revision["rights_confirmed"]),
                       "legal_reviewed": bool(revision["legal_reviewed"]),
                       "geometry_types": info["geometry_types"],
                       "sample_rows": info["sample_rows"],
                       "warnings": info["warnings"]})
    return result


def list_maps(*, published_only: bool = False) -> list[dict]:
    db.init_db()
    with closing(db._conn()) as conn:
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
    with closing(db._conn()) as conn:
        item, revision = _row(conn, map_id, version)
        return _public(item, revision, include_fields=fields)


def get_by_slug(slug: str) -> dict:
    if not re.fullmatch(r"map-[0-9a-f]{32}", slug):
        raise MapError("Карта не найдена", 404)
    with closing(db._conn()) as conn:
        item = conn.execute("SELECT id, current_version, status FROM user_maps WHERE slug=?", (slug,)).fetchone()
        if not item or item["status"] != "published" or not item["current_version"]:
            raise MapError("Карта не опубликована", 404)
        return get_map(item["id"], item["current_version"])


def _read_source(content: bytes, filename: str):
    import geopandas as gpd

    safe_filename = Path(filename or "").name or "upload"
    if len(content) > MAX_UPLOAD:
        raise MapError("Размер файла превышает ограничение 50 МБ. Упростите геометрию или уменьшите размер архива.", 413)
    if len(content) < 16:
        raise MapError("Загруженный файл пуст или повреждён. Выберите корректный ZIP-архив с Shapefile или файл GeoJSON.")
    if filename.lower().endswith(".geojson"):
        if not content.lstrip().startswith(b"{"):
            raise MapError("Файл GeoJSON должен начинаться с объекта JSON ({ ... }) типа FeatureCollection.")
        try:
            raw = json.loads(content)
            if not isinstance(raw, dict) or raw.get("type") != "FeatureCollection" or not isinstance(raw.get("features"), list):
                raise MapError("Ожидается GeoJSON типа FeatureCollection с массивом features. Проверьте структуру файла.")
            if len(raw["features"]) > MAX_FEATURES:
                raise MapError("Слишком много объектов: максимум 5 000 полигонов. Упростите или разделите слой.")
            # RFC 7946 defines WGS84 for GeoJSON without a legacy CRS member.
            gdf = gpd.GeoDataFrame.from_features(raw["features"], crs="EPSG:4326")
            if raw.get("crs"):
                crs_name = (raw["crs"].get("properties") or {}).get("name")
                if not crs_name:
                    raise MapError("Система координат в блоке crs файла GeoJSON не определена. Экспортируйте слой в WGS 84 (EPSG:4326).")
                gdf = gdf.set_crs(crs_name, allow_override=True)
            return gdf, [safe_filename]
        except MapError:
            raise
        except (ValueError, TypeError, KeyError, UnicodeError) as exc:
            logger.warning("GeoJSON parse error for %s: %s", safe_filename, exc)
            raise MapError("Не удалось прочитать GeoJSON: проверьте синтаксис JSON, тип FeatureCollection и координаты [долгота, широта].") from exc
    if not filename.lower().endswith(".zip") or not zipfile.is_zipfile(io.BytesIO(content)):
        raise MapError("Неподдерживаемый формат файла. Загрузите ZIP-архив (.zip) с одним Shapefile или файл GeoJSON (.geojson).")
    with tempfile.TemporaryDirectory(prefix="geoatlas-map-import-") as temp:
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archive:
                members = archive.infolist()
                if not members:
                    raise MapError("ZIP-архив пуст. Поместите файлы .shp, .shx, .dbf (и при наличии .prj, .cpg) в архив.")
                if len(members) > MAX_FILES:
                    raise MapError("В ZIP-архиве слишком много файлов (максимум 200). Удалите лишние файлы.")
                if sum(max(0, m.file_size) for m in members) > MAX_UNPACKED:
                    raise MapError("Распакованный объём архива превышает 200 МБ. Упростите геометрию слоя.")
                stems: set[str] = set()
                seen_names: set[str] = set()
                shp_files: list[str] = []
                suffix_by_stem: dict[str, set[str]] = {}
                for member in members:
                    name = member.filename
                    if ((member.external_attr >> 16) & 0o170000) == 0o120000:
                        raise MapError("Символические ссылки в ZIP-архиве запрещены из соображений безопасности.")
                    if name.startswith("/") or name.startswith("\\") or ".." in Path(name).parts:
                        raise MapError("Архив содержит недопустимые пути к файлам. Упакуйте файлы слоя напрямую в корень ZIP.")
                    if member.is_dir() or "/" in name or "\\" in name:
                        raise MapError("Вложенные папки в ZIP не поддерживаются. Поместите файлы Shapefile (.shp, .shx, .dbf, .prj, .cpg) напрямую в корень архива без подпапок.")
                    path = Path(name)
                    if name.startswith("."):
                        raise MapError(f"Скрытый файл «{path.name}» не допускается. Удалите служебные файлы и упакуйте только компоненты Shapefile.")
                    suffix = path.suffix.lower()
                    if suffix not in ALLOWED_SHP:
                        raise MapError(f"В архиве найден неподдерживаемый файл «{path.name}». Оставьте только файлы одного Shapefile: .shp, .shx, .dbf и при необходимости .prj, .cpg.")
                    low_name = path.name.lower()
                    if low_name in seen_names:
                        raise MapError(f"В архиве найдены повторяющиеся файлы «{path.name}». Удалите дубликаты.")
                    seen_names.add(low_name)
                    stem = path.stem
                    stems.add(stem)
                    suffix_by_stem.setdefault(stem, set()).add(suffix)
                    if suffix == ".shp":
                        shp_files.append(path.name)
                if len(shp_files) > 1:
                    raise MapError(f"Обнаружено несколько полигональных слоёв ({', '.join(sorted(shp_files))}). Оставьте один слой и его связанные файлы.")
                lower_stems = {s.lower(): s for s in stems}
                if len(lower_stems) > 1:
                    raise MapError(f"Связанные файлы имеют разные базовые имена ({', '.join(sorted(stems))}). У всех файлов одного слоя (.shp, .shx, .dbf, .prj, .cpg) должно быть одинаковое базовое имя.")
                stem_name = next(iter(stems))
                found_exts = suffix_by_stem.get(stem_name, set())
                missing = [ext for ext in (".shp", ".shx", ".dbf") if ext not in found_exts]
                if missing:
                    if missing == [".dbf"]:
                        raise MapError(f"В архиве отсутствует {stem_name}.dbf. Добавьте таблицу атрибутов с тем же базовым именем, что и {stem_name}.shp.")
                    if missing == [".shx"]:
                        raise MapError(f"В архиве отсутствует {stem_name}.shx. Добавьте индекс записей геометрии с тем же базовым именем, что и {stem_name}.shp.")
                    if missing == [".shp"]:
                        raise MapError(f"В архиве отсутствует {stem_name}.shp. Добавьте файл геометрии с тем же базовым именем.")
                    missing_str = ", ".join(f"{stem_name}{ext}" for ext in missing)
                    raise MapError(f"В архиве отсутствуют обязательные файлы: {missing_str}. Все связанные файлы (.shp, .shx, .dbf) должны иметь одно базовое имя.")
                if shutil.disk_usage(root()).free < max(MAX_UNPACKED, len(content) * 3):
                    raise MapError("Недостаточно свободного места на сервере для распаковки импорта.", 507)
                temp_root = Path(temp).resolve()
                total_unpacked = 0
                for member in members:
                    dest = (temp_root / member.filename).resolve()
                    if dest.parent != temp_root:
                        raise MapError("Архив содержит недопустимые пути к файлам. Упакуйте файлы слоя напрямую в корень ZIP.")
                    with archive.open(member, "r") as src, dest.open("wb") as dst:
                        while True:
                            chunk = src.read(65536)
                            if not chunk:
                                break
                            total_unpacked += len(chunk)
                            if total_unpacked > MAX_UNPACKED:
                                raise MapError("Распакованный объём архива превышает 200 МБ. Упростите геометрию слоя.")
                            dst.write(chunk)
                source_files = sorted(m.filename for m in members)
            shp = next(Path(temp).glob("*.shp"))
            return gpd.read_file(shp), source_files
        except MapError:
            raise
        except (zipfile.BadZipFile, OSError, ValueError) as exc:
            logger.warning("Shapefile ZIP read error for %s: %s", safe_filename, exc)
            raise MapError("Не удалось прочитать Shapefile. Проверьте целостность файлов .shp, .shx, .dbf и кодировку .cpg (рекомендуется UTF-8).") from exc


def _validate_source(gdf) -> tuple[list[str], int]:
    if gdf.empty or len(gdf) > MAX_FEATURES:
        raise MapError("Карта должна содержать от 1 до 5 000 полигонов.")
    if gdf.geometry.isna().any() or gdf.geometry.is_empty.any():
        raise MapError("Обнаружены объекты с пустой геометрией. Удалите или восстановите пустые объекты в QGIS и повторите загрузку.")
    if not gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"]).all():
        bad_types = sorted({str(t) for t in gdf.geometry.geom_type if t not in ("Polygon", "MultiPolygon")})
        raise MapError(f"Обнаружены неподдерживаемые типы геометрии ({', '.join(bad_types) or 'неизвестно'}). Для региона поддерживаются только Polygon и MultiPolygon.")
    if not gdf.geometry.is_valid.all():
        raise MapError("Найдены невалидные полигоны (например, самопересечения). Исправьте геометрию в QGIS (инструмент «Исправить геометрии») и загрузите файл повторно.")
    vertices = sum(len(geom.wkb) // 16 for geom in gdf.geometry)
    if vertices > MAX_VERTICES:
        raise MapError("Геометрия слишком сложна для веб-карты (превышен лимит 500 000 вершин). Упростите полигоны.")
    fields = [str(column) for column in gdf.columns if column != gdf.geometry.name]
    if not fields or any(len(field) > 100 for field in fields):
        raise MapError("В таблице атрибутов отсутствуют допустимые поля (или имя поля длиннее 100 символов).")
    return fields, vertices


def create_draft(content: bytes, filename: str, title: str, *, map_id: str | None = None) -> dict:
    db.init_db()
    cleanup_staging()
    title = title.strip()[:160]
    if not title:
        raise MapError("Укажите название карты или региона перед загрузкой.")
    gdf, source_files = _read_source(content, filename)
    fields, _ = _validate_source(gdf)
    new_id = uuid.uuid4().hex if map_id is None else _safe_id(map_id)
    now = time.time()
    with closing(db._conn()) as conn:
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
            raise MapError("Нормализованный набор превышает ограничение 200 МБ.")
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
    draft = get_map(new_id, version, fields=True)
    draft["source_files"] = source_files
    draft["upload_size_bytes"] = len(content)
    return draft


def configure(map_id: str, version: int, values: dict) -> dict:
    db.init_db()
    with closing(db._conn()) as conn:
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
        if any("<" in v or ">" in v or "\x00" in v for v in (title, description, source, license_label, source_date)):
            raise MapError("Метаданные должны содержать только обычный текст")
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
    with closing(db._conn()) as conn:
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
    with closing(db._conn()) as conn:
        item, revision = _row(conn, map_id, version)
    if revision["status"] not in ("draft", "verified", "error"):
        raise MapError("Версия уже опубликована", 409)
    try:
        if not revision["crs"]:
            raise MapError("Система координат не определена. Добавьте PRJ-файл или укажите известную систему координат (например, EPSG:4326) на шаге «Атрибуты».")
        if not revision["name_field"] or not revision["id_field"]:
            raise MapError("Выберите поля названия и уникального идентификатора на шаге «Атрибуты».")
        if not revision["source"] or not revision["license"]:
            raise MapError("Укажите источник данных и условия использования (лицензию).")
        frame = _raw_frame(revision)
        _validate_source(frame)
        name_col, id_col = revision["name_field"], revision["id_field"]
        if name_col not in frame or id_col not in frame:
            raise MapError("Выбранные поля атрибутов отсутствуют в загруженном наборе.")
        ids = [str(value).strip() for value in frame[id_col]]
        names = [str(value).strip() for value in frame[name_col]]
        if any(not value or value.lower() in ("none", "nan", "null") or len(value) > 120 for value in ids + names):
            raise MapError(f"Поля «{name_col}» или «{id_col}» содержат пустые значения (или строки длиннее 120 символов). Выберите другие поля или исправьте таблицу атрибутов.")
        if len(set(ids)) != len(ids):
            raise MapError(f"Поле идентификатора «{id_col}» содержит повторяющиеся значения. Выберите другое поле либо исправьте таблицу атрибутов.")
        if any("<" in value or ">" in value or "\x00" in value for value in ids + names):
            raise MapError("Названия и идентификаторы должны содержать только обычный текст без HTML-разметки.")
        try:
            frame = frame.to_crs("EPSG:4326")
        except Exception as exc:
            logger.warning("CRS transform failed for %s v%s (%s): %s", map_id, version, revision.get("crs"), exc)
            raise MapError("Не удалось преобразовать координаты в WGS 84 (EPSG:4326). Проверьте код системы координат на шаге «Атрибуты».") from exc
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
    with closing(db._conn()) as conn:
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
    with closing(db._conn()) as conn:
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
        manifest_path = version_dir / "manifest.json"
        created_target = False
        moved_from_ready = False
        try:
            if target.exists():
                if ready.exists():
                    ready.unlink()
            else:
                os.replace(ready, target)
                created_target = True
                moved_from_ready = True
            manifest = {"map_id": map_id, "version": version, "sha256": revision["sha256"],
                        "size_bytes": revision["size_bytes"], "object_count": revision["object_count"],
                        "source": revision["source"], "license": revision["license"],
                        "source_date": revision["source_date"], "source_crs": revision["crs"],
                        "geometry_crs": "EPSG:4326", "transformation": "polygon reprojection; keep id and name only"}
            manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
            now = time.time()
            conn.execute("UPDATE user_map_versions SET status='published',geometry_path=?,updated_at=? WHERE map_id=? AND version=?",
                         (f"{map_id}/v{version}/geometry.geojson", now, map_id, version))
            conn.execute("UPDATE user_maps SET status='published',current_version=?,updated_at=? WHERE id=?",
                         (version, now, map_id))
            conn.commit()
        except Exception:
            if moved_from_ready and target.exists() and not ready.exists():
                try:
                    os.replace(target, ready)
                except OSError:
                    target.unlink(missing_ok=True)
            elif created_target:
                target.unlink(missing_ok=True)
            if created_target:
                manifest_path.unlink(missing_ok=True)
            raise
    (root() / ".staging" / revision["staging_name"]).unlink(missing_ok=True)
    return get_map(map_id, version)


def update_metadata(map_id: str, values: dict) -> dict:
    """Update display and attribution metadata without altering verified geometry or checksum."""
    db.init_db()
    with closing(db._conn()) as conn:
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
    with closing(db._conn()) as conn:
        conn.execute("BEGIN IMMEDIATE")
        item, revision = _row(conn, map_id, None)
        if not item["current_version"]:
            raise MapError("Карта ещё не опубликована", 409)
        conn.execute("UPDATE user_maps SET status=?,updated_at=? WHERE id=?", (status, time.time(), map_id))
        conn.commit()
    return get_map(map_id, item["current_version"])


def geometry_path(map_id: str, version: int | None = None) -> tuple[Path, dict]:
    with closing(db._conn()) as conn:
        item, revision = _row(conn, map_id, version)
    if item["status"] != "published" or revision["version"] != item["current_version"]:
        raise MapError("Карта не опубликована", 404)
    path = root() / map_id / f"v{revision['version']}" / "geometry.geojson"
    if not path.is_file():
        raise MapError("Ресурс карты временно недоступен", 503)
    return path, _public(item, revision)


def preview(map_id: str, version: int) -> dict:
    with closing(db._conn()) as conn:
        _, revision = _row(conn, map_id, version)
    if revision["status"] == "verified":
        path = root() / ".staging" / f"{map_id}-v{version}-ready.geojson"
        if path.is_file():
            data = json.loads(path.read_text(encoding="utf-8"))
            if "bbox" not in data and data.get("features"):
                try:
                    import geopandas as gpd
                    g = gpd.GeoDataFrame.from_features(data["features"], crs="EPSG:4326")
                    data["bbox"] = [round(float(x), 5) for x in g.total_bounds]
                    data["geometry_types"] = sorted({str(t) for t in g.geometry.geom_type if t})
                except Exception:
                    pass
            return data
    frame = _raw_frame(revision)
    if revision["crs"]:
        try:
            frame = frame.to_crs("EPSG:4326")
        except Exception as exc:
            logger.warning("Preview CRS transform failed for %s v%s: %s", map_id, version, exc)
            raise MapError("Не удалось преобразовать указанную систему координат в WGS 84. Проверьте значение CRS на шаге «Атрибуты».") from exc
    else:
        raise MapError("Система координат не определена. Добавьте PRJ-файл или укажите известную систему координат (например, EPSG:4326) на шаге «Атрибуты».")
    _validate_source(frame)
    from shapely.geometry import mapping
    names = frame[revision["name_field"]] if revision["name_field"] in frame else ["Объект"] * len(frame)
    ids = frame[revision["id_field"]] if revision["id_field"] in frame else list(range(1, len(frame) + 1))
    bbox = [round(float(x), 5) for x in frame.total_bounds]
    geom_types = sorted({str(t) for t in frame.geometry.geom_type if t})
    return {
        "type": "FeatureCollection",
        "bbox": bbox,
        "geometry_types": geom_types,
        "features": [
            {"type": "Feature", "properties": {"id": str(identifier)[:120], "name": str(name)[:120]}, "geometry": mapping(geom)}
            for identifier, name, geom in zip(ids, names, frame.geometry)
        ],
    }


def delete(map_id: str) -> None:
    """Delete drafts, or hidden maps without references in platform materials."""
    _safe_id(map_id)
    with closing(db._conn()) as conn:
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
