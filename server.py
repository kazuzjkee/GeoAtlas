from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, HTTPException, Depends, status, UploadFile, File, Form, WebSocket, WebSocketDisconnect, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, RedirectResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager, closing
from functools import lru_cache
import html as html_lib
from xml.sax.saxutils import escape as xml_escape
import zipfile
import gzip
import tempfile
import asyncio
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel
from typing import Dict, List, Any, Optional, Tuple
from datetime import datetime
from pathlib import Path
import logging
import random
import time
import os
import json
import sqlite3
import secrets
import csv
import io
import re
import math
import collections
import hashlib
import base64
import threading
import urllib.request
import urllib.error
import urllib.parse
import db
import auth_service
import worldcover
import terrain
import backup_service
import map_manager
import geo_statistics
from studio_core import safe_csv_cell

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
db.init_db()
db.load_teachers_db()

# Centralized feature flag: set RUSSIA_MAP_ENABLED = True (or env RUSSIA_MAP_ENABLED=true)
# to re-enable the Russian Federation map and its UI/API surface.
RUSSIA_MAP_ENABLED = False
if os.environ.get("RUSSIA_MAP_ENABLED", "").strip().lower() in ("1", "true", "yes", "on"):
    RUSSIA_MAP_ENABLED = True
# Regional OSM pilots remain unavailable until their cartography is approved.
OSM_PILOT_TITLES = {"adygey": "Республика Адыгея", "volgograd": "Волгоградская область",
                    "astrakhan": "Астраханская область", "stavropol": "Ставропольский край"}

_RUSSIA_UNAVAILABLE_MSG = "Карта России временно находится в разработке. Скоро она станет доступна."
_RUSSIA_EXACT_TOKENS = {
    "russia",
    "russia_quiz_map",
    "russia_meta",
    "rf",
    "rus",
    "россия",
    "рф",
    "российская федерация",
}


def is_russia_map_target(value: Optional[str]) -> bool:
    """Returns True if a route, region id, filename, or query refers to the Russian Federation map."""
    if not value:
        return False
    decoded = urllib.parse.unquote(str(value)).strip().lower()
    path_only = decoded.split("?", 1)[0].replace("\\", "/").rstrip("/")
    basename = os.path.basename(path_only)
    if basename.startswith("russia_") and basename.endswith((".html", ".json", ".geojson", ".geojson.gz")):
        return True
    if basename in ("russia_quiz_map.html", "russia_meta.json"):
        return True
    stem = basename
    for suffix in ("_quiz_map.html", "_meta.json", ".html", ".json"):
        if stem.endswith(suffix):
            stem = stem[:-len(suffix)]
            break
    return stem in _RUSSIA_EXACT_TOKENS or path_only.strip("/") in _RUSSIA_EXACT_TOKENS


def osm_pilot_slug(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    path = urllib.parse.unquote(str(value)).split("?", 1)[0].replace("\\", "/").rstrip("/").lower()
    basename = os.path.basename(path)
    for slug, title in OSM_PILOT_TITLES.items():
        if (basename in {slug, title.lower(), f"{slug}_quiz_map.html"}
                or basename.startswith(f"{slug}_") and basename.endswith((".html", ".json", ".geojson", ".geojson.gz"))):
            return slug
    if basename == "адыгея":
        return "adygey"
    return None


def disabled_osm_pilot(value: Optional[str]) -> Optional[str]:
    return osm_pilot_slug(value)


def require_osm_pilot_enabled(value: Optional[str]) -> None:
    slug = disabled_osm_pilot(value)
    if slug:
        raise HTTPException(status_code=503, detail=f"Карта «{OSM_PILOT_TITLES[slug]}» ожидает подтверждения качества данных и лицензии")


def render_russia_unavailable_page(status_code: int = 503) -> HTMLResponse:
    """Renders a user-friendly status page when the Russia map is temporarily disabled."""
    html = f"""<!DOCTYPE html>
<html lang="ru">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>GeoAtlas — Карта России в разработке</title>
    <script src="/public/theme.js"></script>
    <style>
        :root {{
            --bg: #F8FAFC;
            --surface: #FFFFFF;
            --border: #E2E8F0;
            --text-main: #0F172A;
            --text-muted: #475569;
            --primary: #2563EB;
            --primary-hover: #1D4ED8;
        }}
        [data-theme="dark"] {{
            --bg: #0B1120;
            --surface: #111C33;
            --border: #1E293B;
            --text-main: #F8FAFC;
            --text-muted: #CBD5E1;
        }}
        * {{ box-sizing: border-box; }}
        body {{
            margin: 0;
            min-height: 100vh;
            display: flex;
            align-items: center;
            justify-content: center;
            padding: 24px;
            background: var(--bg);
            color: var(--text-main);
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
        }}
        .notice-card {{
            max-width: 560px;
            width: 100%;
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 22px;
            padding: 36px 32px;
            text-align: center;
            box-shadow: 0 20px 50px rgba(15, 23, 42, 0.14);
        }}
        .notice-badge {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 5px 12px;
            border-radius: 999px;
            background: rgba(245, 158, 11, 0.14);
            color: #D97706;
            border: 1px solid rgba(245, 158, 11, 0.35);
            font-size: 12px;
            font-weight: 700;
            margin-bottom: 16px;
        }}
        [data-theme="dark"] .notice-badge {{ color: #FBBF24; }}
        h1 {{
            margin: 0 0 12px 0;
            font-size: 23px;
            line-height: 1.3;
            font-weight: 800;
        }}
        p {{
            margin: 0 0 24px 0;
            font-size: 14.5px;
            line-height: 1.55;
            color: var(--text-muted);
        }}
        .notice-actions {{
            display: flex;
            gap: 12px;
            justify-content: center;
            flex-wrap: wrap;
        }}
        .btn-link {{
            display: inline-flex;
            align-items: center;
            justify-content: center;
            gap: 6px;
            padding: 11px 18px;
            border-radius: 12px;
            font-size: 14px;
            font-weight: 600;
            text-decoration: none;
            transition: background 0.15s ease;
        }}
        .btn-primary-link {{
            background: var(--primary);
            color: #FFFFFF;
        }}
        .btn-primary-link:hover {{ background: var(--primary-hover); }}
        .btn-secondary-link {{
            background: transparent;
            color: var(--text-main);
            border: 1px solid var(--border);
        }}
    </style>
</head>
<body>
    <main class="notice-card" role="main">
        <div class="notice-badge">🛠️ Временное ограничение доступа</div>
        <h1>{_RUSSIA_UNAVAILABLE_MSG}</h1>
        <p>Раздел общероссийской карты проходит академическую и картографическую доработку совместно с научным руководителем. Все карты субъектов РФ и режим дуэлей работают в штатном режиме.</p>
        <div class="notice-actions">
            <a href="/" class="btn-link btn-primary-link">← Вернуться на главную</a>
            <a href="/map/rostov" class="btn-link btn-secondary-link">🗺️ Открыть карту Ростовской области</a>
        </div>
    </main>
</body>
</html>"""
    return HTMLResponse(
        content=html,
        status_code=status_code,
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )


def apply_feature_flags_to_html(html: str, russia_enabled: bool) -> str:
    """Applies server feature flags cleanly into HTML responses and embeds runtime JS config."""
    if not russia_enabled:
        html = re.sub(
            r'<!--\s*RUSSIA_MAP_FEATURE_START\s*-->[\s\S]*?<!--\s*RUSSIA_MAP_FEATURE_END\s*-->',
            '',
            html,
        )
        html = re.sub(
            r'/\*\s*RUSSIA_MAP_FEATURE_START\s*\*/[\s\S]*?/\*\s*RUSSIA_MAP_FEATURE_END\s*\*/',
            '',
            html,
        )
    flags_json = json.dumps({"russia_map_enabled": bool(russia_enabled)})
    flags_tag = f'<script id="geoatlas-feature-flags">window.GEOATLAS_FEATURES = {flags_json};</script>'
    html = re.sub(r'<script id="geoatlas-feature-flags">[\s\S]*?</script>', '', html)
    if "</head>" in html:
        html = html.replace("</head>", f"{flags_tag}\n</head>", 1)
    else:
        html = f"{flags_tag}\n{html}"
    return html


def _should_count_page_visit(request: Optional[Request]) -> bool:
    """Counts genuine GET openings of the home page, excluding prefetch/SW background requests."""
    if request is None:
        return True
    if request.method != "GET":
        return False
    sec_purpose = (request.headers.get("sec-purpose") or "").lower()
    purpose = (request.headers.get("purpose") or "").lower()
    if "prefetch" in sec_purpose or purpose == "prefetch":
        return False
    if request.headers.get("x-sw-precache"):
        return False
    return True


_CACHE_LOCK = threading.Lock()
_TEACHERS_CACHE: Optional[List[Dict[str, Any]]] = None
_BRANDING_CACHE: Optional[Dict[str, Any]] = None
_BRANDING_REV: int = 0


def _safe_inline_json(obj: Any) -> str:
    """Serialize JSON safely for embedding inside HTML <script> tags."""
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("\u2028", "\\u2028")
        .replace("\u2029", "\\u2029")
    )


@lru_cache(maxsize=32)
def _read_text_file_cached(path: str, mtime_ns: int, size: int) -> str:
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def _read_cached_text_file(path: str) -> str:
    st = os.stat(path)
    return _read_text_file_cached(path, st.st_mtime_ns, st.st_size)


@lru_cache(maxsize=16)
def _load_json_file_cached(path: str, mtime_ns: int, size: int) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _load_cached_json_file(path: str) -> Any:
    st = os.stat(path)
    return _load_json_file_cached(path, st.st_mtime_ns, st.st_size)


def _get_cached_teachers() -> List[Dict[str, Any]]:
    # Keyed by DB path + mutation counter + 2s monotonic TTL (for cross-process updates).
    global _TEACHERS_CACHE
    cache_key = (str(db.DB_FILE), db.TEACHERS_CACHE_VERSION)
    now = time.monotonic()
    with _CACHE_LOCK:
        if _TEACHERS_CACHE is not None and _TEACHERS_CACHE[0] == cache_key and (now - _TEACHERS_CACHE[1]) < 2.0:
            return _TEACHERS_CACHE[2]
    rows = db.load_teachers_db()
    cache_key_after = (str(db.DB_FILE), db.TEACHERS_CACHE_VERSION)
    with _CACHE_LOCK:
        _TEACHERS_CACHE = (cache_key_after, now, rows)
    return rows


def _invalidate_teachers_cache() -> None:
    global _TEACHERS_CACHE
    with _CACHE_LOCK:
        _TEACHERS_CACHE = None


def _get_cached_branding() -> Tuple[Dict[str, Any], int]:
    global _BRANDING_CACHE, _BRANDING_REV
    cache_key = (str(db.DB_FILE), db.BRANDING_CACHE_VERSION)
    with _CACHE_LOCK:
        if _BRANDING_CACHE is not None and _BRANDING_CACHE[0] == cache_key:
            return _BRANDING_CACHE[1], _BRANDING_REV
    data = db.load_branding_db()
    cache_key_after = (str(db.DB_FILE), db.BRANDING_CACHE_VERSION)
    with _CACHE_LOCK:
        if _BRANDING_CACHE is None or _BRANDING_CACHE[0] != cache_key_after:
            _BRANDING_REV += 1
        _BRANDING_CACHE = (cache_key_after, data)
        return data, _BRANDING_REV


def _invalidate_branding_cache() -> None:
    global _BRANDING_CACHE, _BRANDING_REV
    with _CACHE_LOCK:
        _BRANDING_CACHE = None
        _BRANDING_REV += 1


def _rollback_failed_email_code(email: str, purpose: str, code_hash: str) -> None:
    clean_email = (email or "").strip().lower()
    try:
        with db._lock:
            with closing(db._conn()) as conn:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    "DELETE FROM email_verifications WHERE email = ? AND purpose = ? AND code_hash = ? AND used_at IS NULL",
                    (clean_email, purpose, code_hash),
                )
                conn.commit()
    except Exception:
        logger.warning("Не удалось очистить неотправленный код подтверждения для %s", clean_email)


@lru_cache(maxsize=4)
def _cached_index_html(path: str, mtime_ns: int, size: int, russia_enabled: bool) -> str:
    return apply_feature_flags_to_html(_read_text_file_cached(path, mtime_ns, size), russia_enabled)


def render_index_page(request: Optional[Request] = None, increment_visits: bool = True) -> Response:
    index_path = os.path.join(BASE_DIR, "index.html")
    if not os.path.exists(index_path):
        return render_dynamic_map_response("rostov")
    if increment_visits and _should_count_page_visit(request):
        try:
            db.increment_site_stat("site_visits")
        except Exception as e:
            logger.warning("Не удалось обновить счётчик посещений: %s", e)
    st = os.stat(index_path)
    html = _cached_index_html(index_path, st.st_mtime_ns, st.st_size, RUSSIA_MAP_ENABLED)
    return HTMLResponse(
        content=html,
        headers={"Cache-Control": "no-cache, no-store, must-revalidate"},
    )

RATE_LIMIT_WINDOW = 60
RATE_LIMIT_MAX = 3
_RATE_LIMIT_MAX_KEYS = 8192
_rate_limit_store = collections.defaultdict(lambda: collections.deque(maxlen=RATE_LIMIT_MAX))
_rate_limit_lock = threading.Lock()
_telemetry_limit_store = collections.defaultdict(lambda: collections.deque(maxlen=60))
_telemetry_limit_lock = threading.Lock()
_basic_failures = collections.defaultdict(collections.deque)
_basic_failure_lock = threading.Lock()


def _prune_rate_store(store: Dict[str, Any], window: float, now: float) -> None:
    if len(store) < _RATE_LIMIT_MAX_KEYS:
        return
    expired = [k for k, dq in store.items() if not dq or now - dq[-1] >= window]
    for k in expired:
        del store[k]
    while len(store) >= _RATE_LIMIT_MAX_KEYS:
        oldest_key = next(iter(store))
        del store[oldest_key]


def check_rate_limit(key: str) -> bool:
    now = time.time()
    with _rate_limit_lock:
        _prune_rate_store(_rate_limit_store, RATE_LIMIT_WINDOW, now)
        dq = _rate_limit_store[key]
        if len(dq) == RATE_LIMIT_MAX and now - dq[0] < RATE_LIMIT_WINDOW:
            return False
        dq.append(now)
        return True


def check_telemetry_rate_limit(key: str) -> bool:
    now = time.time()
    with _telemetry_limit_lock:
        _prune_rate_store(_telemetry_limit_store, 60, now)
        timestamps = _telemetry_limit_store[key]
        if len(timestamps) == 60 and now - timestamps[0] < 60:
            return False
        timestamps.append(now)
        return True

def _hash_pw(pw: str) -> str:
    return hashlib.sha256(pw.encode("utf-8")).hexdigest()

logger = logging.getLogger("geoatlas")
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")

@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    map_manager.cleanup_staging()
    db.migrate_legacy_json(BASE_DIR)
    load_duel_rooms_from_disk()
    _http_metrics["started_at"] = time.time()
    try:
        yield
    finally:
        # Cancel active duel timers and flush room snapshots cleanly on shutdown.
        for room in list(DUEL_ROOMS.values()):
            for attr in ("_countdown_task", "_round_timer_task", "_advance_task"):
                task = getattr(room, attr, None)
                if task is not None and not task.done():
                    task.cancel()
            for player in list(getattr(room, "players", {}).values()):
                if getattr(player, "ws", None) is not None:
                    try:
                        await player.ws.close(code=1001)
                    except Exception:
                        pass
        try:
            save_duel_rooms_to_disk()
        except Exception:
            logger.warning("Не удалось сохранить снимки дуэлей при завершении")

app = FastAPI(title="GeoAtlas — Учебно-картографический атлас ЮФУ (Ростов, Краснодар, Россия)", lifespan=lifespan)
security = HTTPBasic()
security_optional = HTTPBasic(auto_error=False)

MAPS_DIR = os.path.join(BASE_DIR, "public", "maps")
os.makedirs(MAPS_DIR, exist_ok=True)
app.mount("/public", StaticFiles(directory=os.path.join(BASE_DIR, "public")), name="public")


@app.middleware("http")
async def serve_versioned_map_geometry(request: Request, call_next):
    match = re.fullmatch(
        r"/public/maps/(rostov|krasnodar|russia)_(rivers|water_bodies)_([a-f0-9]{16})\.geojson",
        request.url.path,
    )
    if not match:
        return await call_next(request)
    archive = os.path.join(MAPS_DIR, request.url.path.rsplit("/", 1)[-1] + ".gz")
    if not os.path.isfile(archive):
        return JSONResponse(status_code=404, content={"detail": "Картографический слой не найден"})
    etag = '"' + match.group(3) + '"'
    headers = {"ETag": etag, "Cache-Control": "private, max-age=31536000, immutable",
               "Vary": "Accept-Encoding, Cookie"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    with open(archive, "rb") as source:
        compressed = source.read()
    if "gzip" in request.headers.get("accept-encoding", "").lower():
        headers["Content-Encoding"] = "gzip"
        content = compressed
    else:
        content = gzip.decompress(compressed)
    return Response(content=content, media_type="application/geo+json", headers=headers)


@app.get("/api/health/live")
def health_live() -> Dict[str, str]:
    """Process liveness probe without database I/O."""
    return {"status": "ok"}


@app.get("/api/health")
def health() -> Dict[str, str]:
    """Public readiness without exposing database details."""
    try:
        with closing(sqlite3.connect(f"{Path(db.DB_FILE).resolve().as_uri()}?mode=ro", uri=True, timeout=2)) as connection:
            if connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='results'").fetchone() is None:
                raise sqlite3.DatabaseError("Required schema is unavailable")
    except sqlite3.Error:
        raise HTTPException(status_code=503, detail="Application not ready")
    return {"status": "ok"}

_raw_cors_origins = os.environ.get("ALLOWED_ORIGINS", "").strip()
if not _raw_cors_origins:
    _raw_cors_origins = "https://geoatlas.sfedu.ru" if os.environ.get("ENVIRONMENT", "development").strip().lower() == "production" else "*"
ALLOWED_ORIGINS = [orig.strip() for orig in _raw_cors_origins.split(",") if orig.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=("*" not in ALLOWED_ORIGINS),
    allow_methods=["GET", "POST", "PUT", "DELETE", "PATCH", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization"],
)
try:
    _gzip_level = int(os.environ.get("GEOATLAS_GZIP_LEVEL", "4").strip())
except ValueError:
    _gzip_level = 4
_gzip_level = max(1, min(9, _gzip_level))
app.add_middleware(GZipMiddleware, minimum_size=1024, compresslevel=_gzip_level)

def _normalize_origin(raw_url: Optional[str]) -> Optional[str]:
    if not raw_url:
        return None
    val = raw_url.strip()
    if not val or val == "*":
        return None
    try:
        parsed = urllib.parse.urlsplit(val)
    except ValueError:
        return None
    scheme = (parsed.scheme or "").lower()
    if scheme not in ("http", "https"):
        return None
    hostname = (parsed.hostname or "").lower()
    if not hostname:
        return None
    try:
        port = parsed.port
    except ValueError:
        return None
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    host_part = f"[{hostname}]" if ":" in hostname else hostname
    if port is not None:
        return f"{scheme}://{host_part}:{port}"
    return f"{scheme}://{host_part}"


def get_csrf_trusted_origins() -> set[str]:
    raw = os.environ.get("CSRF_TRUSTED_ORIGINS", "").strip()
    if not raw and os.environ.get("ENVIRONMENT", "development").strip().lower() == "production":
        raw = "https://geoatlas.sfedu.ru"
    origins: set[str] = set()
    for item in raw.split(","):
        norm = _normalize_origin(item)
        if norm:
            origins.add(norm)
    return origins


_http_metrics = {
    "started_at": time.time(),
    "api_requests": 0,
    "api_latency_sum_ms": 0.0,
    "http_4xx": 0,
    "http_5xx": 0,
}
_route_metrics: Dict[str, Dict[str, Any]] = {}


def _should_track_route(path: str) -> bool:
    if not path:
        return False
    if path.startswith("/public/") or path.startswith("/tiles/") or path.startswith("/api/worldcover/"):
        return False
    if path in ("/api/health", "/favicon.ico"):
        return False
    return path.startswith("/api/") or path in ("/", "/admin", "/analytics", "/dictionary", "/practicum")


def _record_route_perf(path: str, status_code: int, elapsed_ms: float) -> None:
    if not _should_track_route(path):
        return
    clean_path = path.split("?", 1)[0][:120]
    if clean_path not in _route_metrics and len(_route_metrics) >= 200:
        return
    bucket = _route_metrics.setdefault(clean_path, {"count": 0, "errors_5xx": 0, "errors_4xx": 0, "latency_sum_ms": 0.0, "max_ms": 0.0})
    bucket["count"] += 1
    bucket["latency_sum_ms"] += elapsed_ms
    if elapsed_ms > bucket["max_ms"]:
        bucket["max_ms"] = elapsed_ms
    if 400 <= status_code < 500:
        bucket["errors_4xx"] += 1
    elif status_code >= 500:
        bucket["errors_5xx"] += 1


@app.middleware("http")
async def track_http_metrics(request: Request, call_next):
    t0 = time.perf_counter()
    clean_path = request.url.path.split("?", 1)[0]
    try:
        response = await call_next(request)
    except Exception as exc:
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        _http_metrics["http_5xx"] += 1
        _record_route_perf(clean_path, 500, elapsed_ms)
        if _should_track_route(clean_path):
            err_id = f"ERR-{secrets.token_hex(4).upper()}"
            try:
                db.record_app_error_event(err_id, clean_path, 500, elapsed_ms, category="unhandled_exception", error_type=type(exc).__name__)
                db.record_audit_event("app_error", actor_role="system", summary=f"Ошибка приложения ({type(exc).__name__}) на маршруте {clean_path}", meta={"event_id": err_id, "status": "error"})
            except Exception:
                pass
        raise
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    status_code = getattr(response, "status_code", 200)
    if 400 <= status_code < 500:
        _http_metrics["http_4xx"] += 1
    elif status_code >= 500:
        _http_metrics["http_5xx"] += 1
        if _should_track_route(clean_path):
            err_id = f"ERR-{secrets.token_hex(4).upper()}"
            try:
                db.record_app_error_event(err_id, clean_path, status_code, elapsed_ms, category="http_5xx")
                db.record_audit_event("app_error", actor_role="system", summary=f"HTTP {status_code} на маршруте {clean_path}", meta={"event_id": err_id, "status": "error"})
            except Exception:
                pass
    _record_route_perf(clean_path, status_code, elapsed_ms)
    if request.url.path.startswith("/api/"):
        _http_metrics["api_requests"] += 1
        _http_metrics["api_latency_sum_ms"] += elapsed_ms
    return response


@app.middleware("http")
async def csrf_guard(request: Request, call_next):
    if request.method in ["POST", "PUT", "DELETE", "PATCH"]:
        path = request.url.path
        if path == "/api/admin/statistics/import":
            size = request.headers.get("content-length", "")
            if not size.isdecimal() or len(size) > 9 or int(size) > 6 * 1024**2:
                return JSONResponse({"detail": "Требуется размер запроса до 6 МиБ"}, status_code=413)
        if path.startswith("/api/"):
            origin = request.headers.get("origin", "")
            referer = request.headers.get("referer", "")
            allowed_origins = get_csrf_trusted_origins()
            if os.environ.get("ENVIRONMENT", "development").strip().lower() != "production":
                req_origin = _normalize_origin(str(request.base_url))
                if req_origin:
                    allowed_origins.add(req_origin)

            if origin:
                norm_origin = _normalize_origin(origin)
                if not norm_origin or norm_origin not in allowed_origins:
                    return JSONResponse({"detail": "CSRF protection: origin mismatch"}, status_code=403)
            elif referer:
                norm_referer = _normalize_origin(referer)
                if not norm_referer or norm_referer not in allowed_origins:
                    return JSONResponse({"detail": "CSRF protection: referer mismatch"}, status_code=403)
            elif request.cookies.get(SESSION_COOKIE_NAME) and request.headers.get("sec-fetch-site") != "same-origin":
                return JSONResponse({"detail": "CSRF protection: origin required for cookie session"}, status_code=403)
    return await call_next(request)

@app.middleware("http")
async def auth_and_feature_static_guard(request: Request, call_next):
    path = urllib.parse.unquote(request.url.path).lower()
    if path.startswith("/public/maps/"):
        if disabled_osm_pilot(path):
            return JSONResponse({"detail": "Пилотная карта недоступна"}, status_code=503)
        if not RUSSIA_MAP_ENABLED and is_russia_map_target(path):
            if path.endswith(".json"):
                return JSONResponse({"detail": _RUSSIA_UNAVAILABLE_MSG}, status_code=503)
            return render_russia_unavailable_page(status_code=503)
        if get_optional_current_user(request) is None:
            if path.endswith(".json") or path.endswith(".geojson"):
                return JSONResponse({"detail": "Требуется авторизация"}, status_code=401)
            return _redirect_to_login(request)
    return await call_next(request)

@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "geolocation=(), microphone=(), camera=()"
    
    # CSP: запрещает загрузку скриптов с левых доменов, но разрешает тайловые подложки и CDN-ассеты карты
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' 'unsafe-eval' https://cdn.jsdelivr.net https://unpkg.com https://cdnjs.cloudflare.com https://code.jquery.com https://maxcdn.bootstrapcdn.com https://netdna.bootstrapcdn.com; "
        "worker-src 'self' blob:; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn.jsdelivr.net https://cdnjs.cloudflare.com https://maxcdn.bootstrapcdn.com https://netdna.bootstrapcdn.com; "
        "font-src 'self' data: https://fonts.gstatic.com https://cdn.jsdelivr.net https://cdnjs.cloudflare.com https://maxcdn.bootstrapcdn.com https://netdna.bootstrapcdn.com; "
        "img-src 'self' data: https://basemaps.cartocdn.com https://*.basemaps.cartocdn.com https://*.arcgisonline.com https://*.openstreetmap.org https://*.openstreetmap.fr https://*.opentopomap.org https://cdn.jsdelivr.net https://cdnjs.cloudflare.com https://maxcdn.bootstrapcdn.com https://netdna.bootstrapcdn.com; "
        "connect-src 'self' wss://geoatlas.sfedu.ru wss: ws: https://api.openrouteservice.org https://basemaps.cartocdn.com https://*.basemaps.cartocdn.com https://*.arcgisonline.com https://*.openstreetmap.org https://*.openstreetmap.fr https://*.opentopomap.org; "
        "base-uri 'self'; object-src 'none'; form-action 'self'; frame-ancestors 'self';"
    )

    path = request.url.path
    private_prefixes = ("/api/statistics/", "/api/analytics/historical", "/api/analytics/compare",
                        "/api/passports/", "/api/timeline/", "/api/laboratory/compare", "/api/auth/", "/api/student/", "/api/results/", "/api/admin/", "/api/user-maps/", "/api/exam/", "/api/duel/", "/public/maps/", "/map", "/region/")
    if path.startswith("/api/privacy/") or path.startswith("/account/"):
        response.headers["Cache-Control"] = "private, no-store, no-cache, must-revalidate"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    elif (response.status_code in (200, 304) and re.fullmatch(
        r"/public/maps/(rostov|krasnodar|russia)_(rivers|water_bodies)_[a-f0-9]{16}\.geojson", path
    )):
        response.headers["Cache-Control"] = "private, max-age=31536000, immutable"
    elif path.startswith(private_prefixes) or path in ("/admin", "/admin.html", "/api/practicum/submit"):
        response.headers["Cache-Control"] = "private, no-store"
    elif path in ("/", "/index.html", "/index", "/sw.js"):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    elif path.endswith(".html") or path in ("/quiz.js", "/public/map.css", "/public/admin.css", "/public/admin.js"):
        response.headers["Cache-Control"] = "no-cache, must-revalidate"
    return response

AUTH_SESSIONS_FILE = "auth_sessions.json"
RESULTS_FILE = "quiz_results.json"
GROUPS_FILE = "groups.json"
SESSIONS_HISTORY_FILE = "sessions_history.json"

DEFAULT_BRANDING = db.DEFAULT_BRANDING

def load_auth_sessions() -> Dict[str, Any]:
    return {}

def save_auth_sessions(sessions: Dict[str, Any]) -> None:
    pass

DEFAULT_TEACHERS = db.DEFAULT_TEACHERS

def is_dean_or_admin(teacher: Dict[str, Any]) -> bool:
    return teacher.get("role") in ("dean", "admin")

def load_sessions_history() -> List[Dict[str, Any]]:
    return db.load_sessions_history()

def record_session_history(session_data: Dict[str, Any]) -> None:
    db.record_session_history(session_data)

DEFAULT_GROUPS = [
    {
        "id": "grp-geofak-51",
        "name": "ИНоЗ-51 (ВКР)",
        "description": "5 курс, профиль: География и Экономика (ВКР)",
        "students": [
            {"name": "Литвинов Е. К.", "email": "elitvinov@sfedu.ru"},
            {"name": "Иванов И. И.", "email": "ivanov@sfedu.ru"},
            {"name": "Сидорова М. В.", "email": "sidorova@sfedu.ru"}
        ],
        "created_at": "26.10.2026 10:00"
    },
    {
        "id": "grp-econom-31",
        "name": "Эконом-31 (ЮФО)",
        "description": "3 курс, экономический анализ и ВРП",
        "students": [
            {"name": "Петров А. С.", "email": "petrov@sfedu.ru"}
        ],
        "created_at": "26.10.2026 10:00"
    },
    {
        "id": "grp-geofak-41",
        "name": "ИНоЗ-41 (Бакалавриат)",
        "description": "4 курс, картография и ГИС",
        "students": [
            {"name": "Ковалев Д. В.", "email": "kovalev@sfedu.ru"},
            {"name": "Смирнова А. А.", "email": "smirnova@sfedu.ru"}
        ],
        "created_at": "26.10.2026 10:00"
    }
]

class AuthRequest(BaseModel):
    email: str
    full_name: str = ""
    group_num: str = ""

class VerifyRequest(BaseModel):
    email: str
    code: str

class RegisterRequest(BaseModel):
    full_name: str
    email: str
    password: str
    password_confirm: str
    accept_terms: bool = False
    accept_pd_consent: bool = False
    terms_version: str = ""
    terms_sha256: str = ""
    consent_version: str = ""
    consent_sha256: str = ""
    notify_optional: bool = False
    group_num: str = ""

class LoginRequest(BaseModel):
    email: str
    password: str

class ForgotPasswordRequest(BaseModel):
    email: str

class ResetPasswordRequest(BaseModel):
    email: str
    code: str
    new_password: str
    new_password_confirm: str

class UniversityVerifyRequest(BaseModel):
    verified: bool = True

class ResultSubmit(BaseModel):
    email: str
    name: str
    group: str
    quiz_type: str
    region: Optional[str] = None
    mode: Optional[str] = None
    score: int
    max_score: int
    accuracy: int
    time_spent: str
    is_exam: bool = False
    is_adaptive: bool = False
    exam_token: str = ""
    violations: int = 0
    exam_status: str = "Сдано"
    session_id: str = ""
    mistakes_log: list = []
    teacher_id: str = "teacher-ivanov"
    submission_id: str = ""
    client_timestamp: Optional[int] = None
    owner_id: Optional[int] = None

class SyncBatchRequest(BaseModel):
    items: List[ResultSubmit]

class DuelCreateRequest(BaseModel):
    mode: str = "center"  # "center" or "puzzle"
    region: str = "rostov"  # "rostov", "krasnodar", "russia"
    host_name: str = "Студент"
    host_group: str = ""
    host_email: str = ""

class DuelJoinRequest(BaseModel):
    room_id: str
    player_name: str = "Соперник"
    player_group: str = ""
    player_email: str = ""
    player_id: Optional[str] = None

class DuelActionRequest(BaseModel):
    player_id: str
    action: str
    payload: Dict[str, Any] = {}

class StudentItem(BaseModel):
    name: str
    email: str

class GroupModel(BaseModel):
    id: str
    name: str
    description: str = ""
    students: list[StudentItem] = []
    created_at: str = ""
    teacher_id: str = "teacher-ivanov"

class LaunchSessionRequest(BaseModel):
    groupId: str
    groupName: str
    mapUrl: str
    regionName: str
    quizType: str
    quizTypeName: str
    questionCount: int = 15
    timeLimitMinutes: int = 10
    teacher_id: str = "teacher-ivanov"


class StopExamRequest(BaseModel):
    session_id: str

def load_results() -> List[Dict[str, Any]]:
    return db.load_results()

def save_result_to_file(result_data: Dict[str, Any]) -> Dict[str, Any]:
    return db.save_result(result_data)

def load_groups() -> List[Dict[str, Any]]:
    groups = db.load_groups()
    if not groups and os.environ.get("ENVIRONMENT", "development").strip().lower() != "production":
        for g in DEFAULT_GROUPS:
            db.save_group(g)
        groups = db.load_groups()
    return groups

def save_groups_to_file(groups_data: List[Dict[str, Any]]) -> None:
    for g in groups_data:
        db.save_group(g)

SESSION_COOKIE_NAME = "geoatlas_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600


def _is_safe_next_url(raw_next: Optional[str]) -> str:
    val = (raw_next or "").strip()
    if val.startswith("/") and not val.startswith("//") and "\n" not in val and "\r" not in val:
        return val
    return "/"


def _build_public_user_dict(user: Dict[str, Any]) -> Dict[str, Any]:
    uni_verified = bool(user.get("university_verified"))
    uni_email_verified = bool(user.get("university_email_verified"))
    badge = ""
    if uni_verified:
        badge = "Сообщество ЮФУ"
    elif uni_email_verified:
        badge = "Почта ЮФУ подтверждена"

    return {
        "id": user.get("id"),
        "email": user.get("email", ""),
        "name": user.get("full_name", "") or user.get("name", ""),
        "group": user.get("group", ""),
        "role": user.get("role", "student"),
        "email_verified": bool(user.get("email_verified")),
        "university_verified": uni_verified,
        "university_email_verified": uni_email_verified,
        "university_auth_provider": user.get("university_auth_provider", ""),
        "university_verified_at": user.get("university_verified_at"),
        "badge": badge,
    }


def _set_session_cookie(response: Response, raw_token: str) -> None:
    is_prod = os.environ.get("ENVIRONMENT", "").strip().lower() == "production"
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=is_prod,
        path="/",
    )


def _issue_user_session(response: Response, user: Dict[str, Any], auth_method: str = "password") -> None:
    raw_token = secrets.token_urlsafe(32)
    token_hash = auth_service.hash_token(raw_token, "session")
    db.create_user_session(token_hash, int(user["id"]), ttl_seconds=SESSION_TTL_SECONDS, auth_method=auth_method)
    db.record_auth_login_event(int(user["id"]), auth_method=auth_method)
    db.record_audit_event("login_success", actor_role=user.get("role", "student"), summary="Успешная авторизация пользователя", meta={"auth_method": auth_method})
    _set_session_cookie(response, raw_token)


def _verify_basic_teacher_header(auth_header: str, client_ip: str = "unknown") -> Optional[Dict[str, Any]]:
    if not auth_header or not auth_header.lower().startswith("basic "):
        return None
    try:
        decoded = base64.b64decode(auth_header.split(" ", 1)[1].strip()).decode("utf-8")
        username, password = decoded.split(":", 1)
    except Exception:
        return None

    failure_key = (client_ip, username.lower())
    with _basic_failure_lock:
        attempts = _basic_failures[failure_key]
        while attempts and time.time() - attempts[0] >= RATE_LIMIT_WINDOW:
            attempts.popleft()
        if len(attempts) >= RATE_LIMIT_MAX:
            return None

    for t in _get_cached_teachers():
        stored_hash = t.get("password_hash", "")
        if not secrets.compare_digest(username, t.get("username", "")):
            continue
        if stored_hash and auth_service.verify_password(password, stored_hash):
            if auth_service.needs_password_upgrade(stored_hash) and t.get("teacher_id"):
                db.update_teacher_password_hash(t["teacher_id"], auth_service.hash_password(password))
                _invalidate_teachers_cache()
            with _basic_failure_lock:
                _basic_failures.pop(failure_key, None)
            return t
    with _basic_failure_lock:
        _basic_failures[failure_key].append(time.time())
    return None


def get_optional_current_user(request: Request) -> Optional[Dict[str, Any]]:
    cookies = getattr(request, "cookies", None) or {}
    raw_cookie = cookies.get(SESSION_COOKIE_NAME)
    if raw_cookie:
        token_hash = auth_service.hash_token(raw_cookie, "session")
        user = db.get_active_user_by_session_hash(token_hash)
        if user:
            if user.get("role") in ("teacher", "dean", "admin"):
                username = str(user.get("email", "")).split("@", 1)[0]
                teacher = next((t for t in _get_cached_teachers() if t.get("username") == username), None)
                if teacher and user.get("email", "").endswith("@geoatlas.local"):
                    user["teacher_id"] = teacher["teacher_id"]
            return user

    headers = getattr(request, "headers", None) or {}
    auth_header = headers.get("authorization", "")
    client = getattr(request, "client", None)
    teacher = _verify_basic_teacher_header(auth_header, client.host if client else "unknown")
    if teacher:
        return {
            "id": None,
            "teacher_id": teacher.get("teacher_id"),
            "username": teacher.get("username"),
            "email": f"{teacher.get('username', 'teacher')}@geoatlas.local",
            "full_name": teacher.get("full_name", teacher.get("username", "Преподаватель")),
            "organization": teacher.get("organization", ""),
            "group": teacher.get("department", ""),
            "role": teacher.get("role", "teacher"),
            "email_verified": True,
            "university_verified": False,
            "university_email_verified": False,
        }
    return None


def require_authenticated_user(request: Request) -> Dict[str, Any]:
    user = get_optional_current_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="Требуется авторизация")
    return user


def _redirect_to_login(request: Request) -> RedirectResponse:
    target = request.url.path
    if request.url.query:
        target = f"{target}?{request.url.query}"
    safe_next = _is_safe_next_url(target)
    return RedirectResponse(
        url=f"/login?next={urllib.parse.quote(safe_next, safe='/?=&')}",
        status_code=302,
    )


def check_admin(
    request: Request,
    credentials: Optional[HTTPBasicCredentials] = Depends(security_optional),
) -> Dict[str, Any]:
    if credentials:
        teacher = _verify_basic_teacher_header(request.headers.get("authorization", ""),
                                               request.client.host if request.client else "unknown")
        if teacher:
            return teacher
        raise HTTPException(
            status_code=401,
            detail="Неверный логин или пароль",
            headers={"WWW-Authenticate": "Basic"},
        )

    user = get_optional_current_user(request)
    if user:
        if user.get("role") in ("teacher", "dean", "admin"):
            return user
        raise HTTPException(status_code=403, detail="Недостаточно прав для доступа к разделу преподавателя")

    raise HTTPException(
        status_code=401,
        detail="Неверный логин или пароль",
        headers={"WWW-Authenticate": "Basic"},
    )


def check_admin_optional(
    request: Request,
    credentials: Optional[HTTPBasicCredentials] = Depends(security_optional),
) -> Optional[Dict[str, Any]]:
    try:
        return check_admin(request, credentials)
    except HTTPException:
        return None


def check_strict_admin(
    request: Request,
    credentials: Optional[HTTPBasicCredentials] = Depends(security_optional),
) -> Dict[str, Any]:
    actor = check_admin(request, credentials)
    if actor.get("role") not in ("admin", "dean"):
        raise HTTPException(status_code=403, detail="Доступ разрешён только администратору платформы")
    return actor


def require_student_data_access(actor: Dict[str, Any], email: str) -> Optional[int]:
    """Resolve the target account and enforce the same boundary for personal APIs."""
    target = db.get_user_by_email(auth_service.normalize_email(email))
    target_id = int(target["id"]) if target else None
    if actor.get("role") == "student":
        if not target_id or target_id != actor.get("id"):
            raise HTTPException(status_code=403, detail="Доступ к чужому учебному прогрессу запрещён")
    elif actor.get("role") == "teacher":
        teacher_id = actor.get("teacher_id")
        if not teacher_id or not target:
            raise HTTPException(status_code=403, detail="Студент не назначен преподавателю")
        target_email = auth_service.normalize_email(target["email"])
        assigned = any(
            group.get("teacher_id") == teacher_id and
            any(auth_service.normalize_email(s.get("email", "")) == target_email for s in group.get("students", []))
            for group in db.load_groups()
        )
        if not assigned:
            raise HTTPException(status_code=403, detail="Студент не назначен преподавателю")
    elif actor.get("role") not in ("dean", "admin"):
        raise HTTPException(status_code=403, detail="Недостаточно прав")
    return target_id


def teacher_visible_groups(actor: Dict[str, Any]) -> List[Dict[str, Any]]:
    groups = load_groups()
    return groups if is_dean_or_admin(actor) else [
        group for group in groups if actor.get("teacher_id") and group.get("teacher_id") == actor["teacher_id"]
    ]


def teacher_visible_results(actor: Dict[str, Any], *, verification_status: Optional[str] = None,
                            limit: Optional[int] = None, offset: int = 0) -> List[Dict[str, Any]]:
    if is_dean_or_admin(actor):
        return db.load_results(verification_status=verification_status, limit=limit, offset=offset)
    groups = teacher_visible_groups(actor)
    roster_emails = {auth_service.normalize_email(student.get("email", ""))
                     for group in groups for student in group.get("students", [])}
    return db.load_results(emails=list(roster_emails), verification_status=verification_status,
                           limit=limit, offset=offset)


def _render_auth_page() -> HTMLResponse:
    auth_path = os.path.join(BASE_DIR, "auth.html")
    if os.path.exists(auth_path):
        return HTMLResponse(content=_read_cached_text_file(auth_path), headers={"Cache-Control": "no-cache, no-store, must-revalidate"})
    return HTMLResponse("<h1>Вход в GeoAtlas</h1>", status_code=200)


@app.get("/login", response_class=HTMLResponse, response_model=None)
@app.get("/register", response_class=HTMLResponse, response_model=None)
@app.get("/forgot-password", response_class=HTMLResponse, response_model=None)
@app.get("/reset-password", response_class=HTMLResponse, response_model=None)
def auth_pages():
    return _render_auth_page()


@app.get("/dictionary", response_class=HTMLResponse, response_model=None)
@app.get("/dictionary/{slug}", response_class=HTMLResponse, response_model=None)
def dictionary_pages(slug: Optional[str] = None):
    if slug is not None:
        dict_path = os.path.join(BASE_DIR, "public", "dictionary.json")
        if not os.path.isfile(dict_path):
            raise HTTPException(status_code=503, detail="База географического словаря недоступна")
        known_slugs = _dictionary_slugs()
        if slug not in known_slugs:
            status_code = 404
        else:
            status_code = 200
    else:
        status_code = 200
    dict_html = os.path.join(BASE_DIR, "dictionary.html")
    if os.path.exists(dict_html):
        return HTMLResponse(content=_read_cached_text_file(dict_html), status_code=status_code, headers={"Cache-Control": "no-cache, must-revalidate"})
    return HTMLResponse("<h1>Географический словарь</h1>", status_code=status_code)


@lru_cache(maxsize=1)
def _dictionary_slugs() -> frozenset[str]:
    with open(os.path.join(BASE_DIR, "public", "dictionary.json"), "r", encoding="utf-8") as source:
        return frozenset(term["slug"] for term in json.load(source).get("terms", []) if term.get("slug"))


@app.get("/api/dictionary")
def get_dictionary_api() -> Response:
    dict_path = os.path.join(BASE_DIR, "public", "dictionary.json")
    if not os.path.exists(dict_path):
        raise HTTPException(status_code=404, detail="База географического словаря не найдена")
    return FileResponse(dict_path, media_type="application/json; charset=utf-8")


@app.get("/api/dictionary/term-of-the-day")
def get_dictionary_term_of_the_day(date: Optional[str] = None) -> Dict[str, Any]:
    """Deterministic Term of the Day in Europe/Moscow from real public/dictionary.json."""
    dict_path = os.path.join(BASE_DIR, "public", "dictionary.json")
    if not os.path.exists(dict_path):
        raise HTTPException(status_code=404, detail="База географического словаря не найдена")

    with open(dict_path, "r", encoding="utf-8") as f:
        payload = json.load(f)

    valid_terms = sorted(
        [
            t for t in (payload.get("terms") or [])
            if t.get("slug") and t.get("title") and t.get("short_def") and t.get("academic_def") and t.get("category_name")
        ],
        key=lambda x: x["slug"],
    )
    if not valid_terms:
        raise HTTPException(status_code=404, detail="В словаре нет подходящих терминов")

    msk = db._moscow_tz()
    date_msk = datetime.now(msk).strftime("%Y-%m-%d")
    if date:
        try:
            date_msk = datetime.strptime(date.strip(), "%Y-%m-%d").strftime("%Y-%m-%d")
        except ValueError:
            pass

    digest = hashlib.sha256(date_msk.encode("utf-8")).hexdigest()
    idx = int(digest, 16) % len(valid_terms)
    chosen = valid_terms[idx]

    return {
        "timezone": "Europe/Moscow",
        "date_msk": date_msk,
        "total_terms": len(valid_terms),
        "categories": payload.get("categories") or [],
        "term": {
            "slug": chosen["slug"],
            "title": chosen["title"],
            "category": chosen["category"],
            "category_name": chosen["category_name"],
            "short_def": chosen["short_def"],
        },
    }


_ANALYTICS_REFORM_OKTMO_ALIASES: Dict[str, Dict[str, str]] = {
    "krasnodar": {
        "городской округ Анапа": "03501000",
    },
}


def _norm_territory_name(name: str) -> str:
    s = (name or "").lower().replace("ё", "е")
    for tok in ("муниципальный район", "муниципальный округ", "городской округ", "город-курорт", "г.о.", "м.р.", "район", "округ", "город", "г."):
        s = s.replace(tok, "")
    return re.sub(r"[^a-zа-я0-9]", "", s)


def _load_analytics_region_bundle(region_id: str) -> Dict[str, Any]:
    rk = (region_id or "rostov").strip().lower()
    if rk not in ("rostov", "krasnodar"):
        raise HTTPException(status_code=400, detail="Поддерживаются регионы: rostov, krasnodar")

    pass_path = os.path.join(BASE_DIR, "public", "maps", f"{rk}_passports.json")
    meta_path = os.path.join(BASE_DIR, "public", "maps", f"{rk}_meta.json")
    if not os.path.isfile(pass_path) or not os.path.isfile(meta_path):
        raise HTTPException(status_code=404, detail=f"Данные региона '{rk}' не найдены")

    return _build_analytics_region_bundle(
        rk, pass_path, meta_path, os.stat(pass_path).st_mtime_ns, os.stat(meta_path).st_mtime_ns
    )


@lru_cache(maxsize=8)
def _build_analytics_region_bundle(rk: str, pass_path: str, meta_path: str,
                                   pass_revision: int, meta_revision: int) -> Dict[str, Any]:
    """Reuse immutable public geometry and statistics until a source file changes."""

    with open(pass_path, "r", encoding="utf-8") as f:
        passports_data = json.load(f)
    with open(meta_path, "r", encoding="utf-8") as f:
        meta_data = json.load(f)

    territories = passports_data.get("territories") or {}
    raw_name_to_oktmo = {(t.get("name") or "").strip().lower(): ok for ok, t in territories.items()}
    norm_name_to_oktmo = {_norm_territory_name(t.get("name", "")): ok for ok, t in territories.items()}
    explicit_aliases = _ANALYTICS_REFORM_OKTMO_ALIASES.get(rk, {})

    features = []
    geometry_issues: List[Dict[str, Any]] = []
    seen_feature_oktmos: set[str] = set()

    for item in (meta_data.get("EMBEDDED_PUZZLE_DATA") or []):
        gj = item.get("geojson")
        if not gj:
            continue
        nm = (item.get("name") or "").strip()
        raw_ok = "".join(ch for ch in str(item.get("oktmo") or "") if ch.isdigit())[:8]

        ok = ""
        match_method = ""
        if raw_ok and raw_ok in territories:
            ok = raw_ok
            match_method = "oktmo"
        elif nm in explicit_aliases and explicit_aliases[nm] in territories:
            ok = explicit_aliases[nm]
            match_method = "explicit_reform_alias"
        elif nm.lower() in raw_name_to_oktmo:
            ok = raw_name_to_oktmo[nm.lower()]
            match_method = "exact_name"
        else:
            norm_key = _norm_territory_name(nm)
            if norm_key and norm_key in norm_name_to_oktmo:
                ok = norm_name_to_oktmo[norm_key]
                match_method = "normalized_name"

        geom_error = False
        if not ok or ok not in territories:
            geom_error = True
            geometry_issues.append({
                "id": item.get("id"),
                "name": nm or "Без названия",
                "reason": "Не найдено точное соответствие по ОКТМО или названию в паспорте территории",
            })
            ok = ""
        elif ok in seen_feature_oktmos:
            geom_error = True
            geometry_issues.append({
                "id": item.get("id"),
                "name": nm or "Без названия",
                "oktmo": ok,
                "reason": f"Дублирующее сопоставление геометрии для ОКТМО {ok}",
            })
        else:
            seen_feature_oktmos.add(ok)

        features.append({
            "oktmo": ok,
            "name": nm,
            "center": item.get("center"),
            "geojson": gj,
            "match_method": match_method or "unmatched",
            "geometry_error": geom_error,
        })

    for ok, t in territories.items():
        if ok not in seen_feature_oktmos:
            geometry_issues.append({
                "oktmo": ok,
                "name": t.get("name", ok),
                "reason": "Территория есть в паспортах, но отсутствует в сопоставленной геометрии",
            })

    # Compute exact available years per indicator
    ind_meta = (passports_data.get("metadata") or {}).get("indicators") or {}
    years_by_indicator: Dict[str, List[int]] = {}
    for ind_key in ind_meta.keys():
        yrs = sorted({
            int(y)
            for t in territories.values()
            for y, v in ((t.get("indicators") or {}).get(ind_key) or {}).get("series", {}).items()
            if v is not None
        })
        years_by_indicator[ind_key] = yrs

    return {
        "region": rk,
        "region_title": "Ростовская область" if rk == "rostov" else "Краснодарский край",
        "bounds": meta_data.get("REGION_BOUNDS"),
        "metadata": passports_data.get("metadata") or {},
        "years_by_indicator": years_by_indicator,
        "territories": territories,
        "features": features,
        "geometry_issues": geometry_issues,
    }


@app.get("/analytics", response_class=HTMLResponse, response_model=None)
def analytics_page():
    html_path = os.path.join(BASE_DIR, "analytics.html")
    if os.path.exists(html_path):
        return HTMLResponse(content=_read_cached_text_file(html_path), headers={"Cache-Control": "no-cache, must-revalidate"})
    return HTMLResponse("<h1>Аналитика территорий GeoAtlas</h1>", status_code=200)


@app.get("/maps3d", response_class=HTMLResponse, response_model=None)
def maps3d_page():
    html_path = os.path.join(BASE_DIR, "maps3d.html")
    if os.path.exists(html_path):
        return HTMLResponse(content=_read_cached_text_file(html_path), headers={"Cache-Control": "no-cache, must-revalidate"})
    return HTMLResponse("<h1>3D-карты муниципальной статистики GeoAtlas</h1>", status_code=200)


import help_center
help_center.register(app, get_optional_current_user)

from routers.methodology import api_methodology as _api_methodology, methodology_page as _methodology_page
app.add_api_route("/methodology", _methodology_page, methods=["GET"], response_class=HTMLResponse, response_model=None)
app.add_api_route("/api/methodology", _api_methodology, methods=["GET"])


@app.get("/practicum", response_class=HTMLResponse, response_model=None)
def practicum_page():
    html_path = os.path.join(BASE_DIR, "practicum.html")
    if os.path.exists(html_path):
        with open(html_path, "r", encoding="utf-8") as f:
            return HTMLResponse(content=f.read(), headers={"Cache-Control": "no-cache, must-revalidate"})
    return HTMLResponse("<h1>Практикум на карте GeoAtlas</h1>", status_code=200)


class PracticumSubmitRequest(BaseModel):
    task_id: str
    user_answer: str
    submission_id: Optional[str] = None


class TermProgressRequest(BaseModel):
    term_slug: str
    viewed: bool = False
    card_status: Optional[str] = None
    event_id: Optional[str] = None


class TermSyncItem(BaseModel):
    term_slug: str
    viewed: bool = False
    card_status: Optional[str] = None
    owner_id: Optional[int] = None
    repetitions: int = 0
    last_reviewed_at: Optional[float] = None


class TermSyncRequest(BaseModel):
    items: List[TermSyncItem] = []


@app.get("/api/practicum/tasks")
def api_practicum_tasks(
    region: str = "rostov",
    task_type: str = "all",
    difficulty: str = "all",
) -> Dict[str, Any]:
    import practicum_engine

    rk = (region or "rostov").strip().lower()
    if rk not in ("rostov", "krasnodar"):
        raise HTTPException(status_code=400, detail="Практикум поддерживается для регионов: rostov, krasnodar")
    tasks = practicum_engine.list_practicum_tasks(region=rk, task_type=task_type, difficulty=difficulty)
    return {"region": rk, "tasks": tasks}


@app.post("/api/practicum/submit")
def api_practicum_submit(
    req: PracticumSubmitRequest,
    request: Request,
) -> Dict[str, Any]:
    import practicum_engine

    user = get_optional_current_user(request)
    result = practicum_engine.evaluate_practicum_answer(req.task_id, req.user_answer)
    if not result:
        raise HTTPException(status_code=404, detail="Практическое задание не найдено")

    persisted = False
    deduplicated = False
    if user and user.get("id"):
        sub_id = (req.submission_id or "").strip() or f"prac_{user['id']}_{req.task_id}_{int(time.time() * 1000)}"
        save_res = db.save_practice_attempt({
            "submission_id": sub_id,
            "user_id": int(user["id"]),
            "task_id": result["task_id"],
            "task_type": result["task_type"],
            "region": result["region"],
            "difficulty": result["difficulty"],
            "target_object_id": result["target_object_id"],
            "target_object_name": result["target_object_name"],
            "user_answer": result["user_answer"],
            "correct_answer": result["correct_answer"],
            "is_correct": result["is_correct"],
            "term_slug": result["explanation"]["term_slug"],
            "source_info": result["explanation"]["source"],
        })
        persisted = True
        deduplicated = bool(save_res.get("deduplicated"))

    return {
        "status": "ok",
        "persisted": persisted,
        "deduplicated": deduplicated,
        **result,
    }


@app.get("/api/student/terms/progress")
def api_get_student_terms_progress(
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    return {"status": "ok", **db.get_student_terms_progress(int(user["id"]))}


@app.post("/api/student/terms/progress")
def api_post_student_terms_progress(
    req: TermProgressRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    if req.card_status is not None and req.card_status not in ("repeat", "known"):
        raise HTTPException(status_code=400, detail="Допустимые статусы карточки: repeat, known")
    item = db.upsert_student_term_progress(
        user_id=int(user["id"]),
        term_slug=req.term_slug,
        viewed=req.viewed,
        card_status=req.card_status,
        event_id=req.event_id,
    )
    summary = db.get_student_terms_progress(int(user["id"]))
    return {"status": "ok", "item": item, "summary": {k: v for k, v in summary.items() if k != "items"}}


@app.post("/api/student/terms/sync")
def api_sync_student_terms(
    req: TermSyncRequest,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    res = db.sync_student_terms_batch(int(user["id"]), [it.model_dump() for it in req.items])
    return {"status": "ok", **res}


@app.get("/api/analytics/catalog")
def api_analytics_catalog() -> Dict[str, Any]:
    import geodata_catalog
    return {"datasets": geodata_catalog.get_geodata_catalog()}


@lru_cache(maxsize=8)
def _cached_geometry_payload(region: str, bundle_id: int) -> Tuple[bytes, str]:
    bundle = _load_analytics_region_bundle(region)
    payload = {
        "region": bundle["region"], "bounds": bundle["bounds"],
        "features": bundle["features"], "geometry_issues": bundle["geometry_issues"],
    }
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    etag = '"' + hashlib.sha256(body).hexdigest() + '"'
    return body, etag


@app.get("/api/analytics/geometry")
def api_analytics_geometry(request: Request, region: str = "rostov") -> Response:
    bundle = _load_analytics_region_bundle(region)
    body, etag = _cached_geometry_payload(bundle["region"], id(bundle))
    headers = {"ETag": etag, "Cache-Control": "public, max-age=3600"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)


@app.get("/api/passports/{region}/{oktmo}/profile")
def api_passport_profile(region: str, oktmo: str) -> Dict[str, Any]:
    """Small, municipality-scoped geography and indicator contract for passports."""
    bundle = _load_analytics_region_bundle(region)
    if not re.fullmatch(r"\d{8}", oktmo) or oktmo not in bundle["territories"]:
        raise HTTPException(status_code=404, detail="Муниципалитет не найден")
    territory = bundle["territories"][oktmo]
    feature = next((f for f in bundle["features"] if f["oktmo"] == oktmo and not f["geometry_error"]), None)
    by_name = {_norm_territory_name(f["name"]): f for f in bundle["features"] if f["oktmo"] and not f["geometry_error"]}
    meta_path = os.path.join(BASE_DIR, "public", "maps", f"{bundle['region']}_meta.json")
    map_meta = _load_cached_json_file(meta_path)
    neighbor_entry = next((n for n in map_meta.get("EMBEDDED_NEIGHBORS", [])
                           if _norm_territory_name(n.get("name", "")) == _norm_territory_name(territory["name"])), {})
    neighbors = []
    for name in neighbor_entry.get("neighbors", []):
        candidate = by_name.get(_norm_territory_name(name))
        if candidate and candidate["oktmo"] != oktmo and candidate["oktmo"] not in {n["oktmo"] for n in neighbors}:
            neighbors.append({"oktmo": candidate["oktmo"], "name": bundle["territories"][candidate["oktmo"]]["name"],
                              "geojson": candidate["geojson"]})
    centers = map_meta.get("EMBEDDED_CENTERS", [])
    center = next((c for c in centers if str(c.get("municipality_oktmo", "")) == oktmo
                   or str(c.get("municipality_oktmo", "")) == territory.get("legacy_oktmo")), None)
    if center is None and feature and feature.get("center") and feature["center"] != "Административный центр":
        center_name = _norm_territory_name(re.sub(r"\s*\([^)]*\)", "", feature["center"]))
        matches = [c for c in centers if _norm_territory_name(c.get("name", "")) == center_name]
        if len(matches) == 1:
            center = matches[0]
    land_path = os.path.join(BASE_DIR, "public", "maps", "land_cover_summary.json")
    land = _load_cached_json_file(land_path)
    land_territory = ((land.get("regions") or {}).get(bundle["region"]) or {}).get("territories", {}).get(oktmo)
    import hydrology_runtime
    hydrology_profile = hydrology_runtime.municipality_hydrology(bundle["region"], feature, land_territory)
    indicators = []
    for key, value in (territory.get("indicators") or {}).items():
        metadata = (bundle["metadata"].get("indicators") or {}).get(key, {})
        indicators.append({"region": bundle["region"], "oktmo": oktmo, "indicator_id": key,
                           "name": metadata.get("name"), "value": value.get("latest_value"),
                           "year": value.get("latest_year"), "unit": metadata.get("unit"),
                           "source": metadata.get("source_url") or bundle["metadata"].get("catalog_url"),
                           "status": "available" if value.get("latest_value") is not None else "nodata",
                           "comparison_method": "same_year_municipal_mean" if key in ("average_wage", "investments_per_capita") else "not_applicable"})
    hydro_urls = {}
    for kind in ("rivers", "water_bodies"):
        prefix = f"{bundle['region']}_{kind}_"
        resource = next((name for name in sorted(os.listdir(MAPS_DIR))
                         if name.startswith(prefix) and name.endswith(".geojson.gz")), None)
        if resource:
            hydro_urls[kind] = f"/public/maps/{resource[:-3]}"
    terrain_all = _load_terrain_municipal_stats()
    t_reg = (terrain_all.get("regions") or {}).get(bundle["region"]) or {}
    t_muni = (t_reg.get("municipalities") or {}).get(oktmo)
    t_reg_sum = t_reg.get("region_summary")
    t_summary = []
    if t_muni:
        import terrain_metrics
        t_summary = terrain_metrics.build_deterministic_summary(territory["name"], t_muni, t_reg_sum)
    catalog, local = geo_statistics.published(region, territory=oktmo)
    return {"statistics": {k: {**catalog[k], **v} for k, v in local.get(oktmo, {}).items()},
            "region": bundle["region"], "oktmo": oktmo, "territory": territory,
            "metadata": bundle["metadata"], "feature": feature, "neighbors": neighbors,
            "center": {"name": center.get("name"), "lat": center.get("lat"), "lon": center.get("lon")} if center else None,
            "land_cover": land_territory, "land_cover_metadata": land.get("metadata", {}),
            "hydrology": hydrology_profile,
            "indicators": indicators, "hydro_urls": hydro_urls,
            "terrain_morphometry": t_muni, "terrain_region_summary": t_reg_sum,
            "terrain_methodology": terrain_all.get("methodology") or {},
            "terrain_summary": t_summary}


@app.get("/api/analytics/historical")
def api_analytics_historical(region: str = "rostov", include_geometry: bool = True) -> Dict[str, Any]:
    bundle = geo_statistics.overlay(_load_analytics_region_bundle(region))
    hydro_urls = {}
    for kind in ("rivers", "water_bodies"):
        prefix = f"{bundle['region']}_{kind}_"
        resource = next((name for name in sorted(os.listdir(MAPS_DIR))
                         if name.startswith(prefix) and name.endswith(".geojson.gz")), None)
        if resource:
            hydro_urls[kind] = f"/public/maps/{resource[:-3]}"
    return {**bundle, "features": bundle["features"] if include_geometry else [],
            "hydro_urls": hydro_urls,
            "geometry_issues": bundle["geometry_issues"] if include_geometry else [],
            "methodology_note": (
        "Исторические статистические ряды отображаются на современных муниципальных границах. "
        "Отсутствующие значения (null) не заменяются нулями и не интерполируются."
    )}


@lru_cache(maxsize=1)
def _load_terrain_municipal_stats() -> Dict[str, Any]:
    path = os.path.join(BASE_DIR, "public", "maps", "terrain_municipal_stats.json")
    if not os.path.isfile(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _terrain_metadata(region: str) -> Dict[str, Any]:
    if region not in terrain.REGIONS:
        raise HTTPException(status_code=400, detail="Поддерживаются регионы: rostov, krasnodar")
    data = terrain.metadata(region)
    if data is None:
        raise HTTPException(status_code=503, detail="Рельеф региона ещё не подготовлен")
    derived: Dict[str, Any] = {}
    for lyr in ("slope", "aspect", "tri", "relief", "contours"):
        lmeta = terrain.metadata(region, layer=lyr)
        if lmeta is not None:
            derived[lyr] = {
                "minzoom": lmeta["minzoom"],
                "maxzoom": lmeta["maxzoom"],
                "version": lmeta["version"],
            }
    data["derived_layers"] = derived
    return data


@lru_cache(maxsize=1)
def _load_terrain_spot_heights() -> Dict[str, Any]:
    path = Path(BASE_DIR) / "public" / "maps" / "terrain_spot_heights.json"
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


@app.get("/api/terrain/{region}/contours/{z}/{x}/{y}.pbf")
def api_terrain_contour_tile(region: str, z: int, x: int, y: int) -> Response:
    if region not in terrain.REGIONS:
        raise HTTPException(status_code=400, detail="Поддерживаются регионы: rostov, krasnodar")
    cmeta = terrain.metadata(region, layer="contours")
    if cmeta is None:
        raise HTTPException(status_code=503, detail="Векторные горизонтали для региона ещё не установлены")
    if not cmeta["minzoom"] <= z <= cmeta["maxzoom"] or not (0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(status_code=400, detail="Недопустимые координаты тайла горизонталей")
    pbf = terrain.tile(region, z, x, y, layer="contours")
    if not pbf:
        return Response(status_code=204, headers={"Cache-Control": "public, max-age=3600"})
    return Response(
        content=pbf,
        media_type="application/vnd.mapbox-vector-tile",
        headers={"Content-Encoding": "gzip", "Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/terrain/{region}/spot-heights")
def api_terrain_spot_heights(region: str) -> Dict[str, Any]:
    if region not in terrain.REGIONS:
        raise HTTPException(status_code=400, detail="Поддерживаются регионы: rostov, krasnodar")
    payload = _load_terrain_spot_heights()
    reg_data = (payload.get("regions") or {}).get(region)
    if reg_data is None:
        raise HTTPException(status_code=503, detail="Отметки высот для региона недоступны")
    return {
        "region": region,
        "source": payload.get("source"),
        "notice": payload.get("notice"),
        "methodology": payload.get("methodology"),
        **reg_data,
    }


from routers.laboratory import register_laboratory_routes as _register_laboratory_routes
_register_laboratory_routes(
    app,
    base_dir=BASE_DIR,
    require_authenticated_user=require_authenticated_user,
    load_analytics_region_bundle=_load_analytics_region_bundle,
    load_terrain_municipal_stats=_load_terrain_municipal_stats,
)

from routers.education import register_education_routes as _register_education_routes
_register_education_routes(app, base_dir=BASE_DIR, require_authenticated_user=require_authenticated_user)

from routers.statistics import register as register_statistics
register_statistics(app, check_strict_admin, require_authenticated_user, _load_analytics_region_bundle)

from routers.timeline import register_timeline_routes as _register_timeline_routes
_register_timeline_routes(app, base_dir=BASE_DIR, load_bundle=_load_analytics_region_bundle)

from routers.studio import register_studio_routes as _register_studio_routes
_register_studio_routes(app, base_dir=BASE_DIR, load_bundle=_load_analytics_region_bundle,
                        load_terrain_stats=_load_terrain_municipal_stats)

from routers.remote_sensing import register_remote_sensing_routes as _register_remote_sensing_routes
_register_remote_sensing_routes(app, base_dir=BASE_DIR, load_bundle=_load_analytics_region_bundle)
from routers.hydrology import register_hydrology_routes as _register_hydrology_routes
_register_hydrology_routes(app, base_dir=BASE_DIR, load_bundle=_load_analytics_region_bundle)

from routers.atlases import register_atlas_routes as _register_atlas_routes
_register_atlas_routes(
    app,
    base_dir=BASE_DIR,
    require_authenticated_user=require_authenticated_user,
    get_optional_user=get_optional_current_user,
)

from routers.legal import register_legal_routes as _register_legal_routes
_register_legal_routes(
    app,
    base_dir=BASE_DIR,
    require_authenticated_user=require_authenticated_user,
    check_strict_admin=check_strict_admin,
    session_cookie_name=SESSION_COOKIE_NAME,
    check_rate_limit=check_rate_limit,
)


@app.get("/api/terrain/{region}/metadata")
def api_terrain_metadata(region: str) -> Dict[str, Any]:
    return _terrain_metadata(region)


@app.get("/api/terrain/{region}/tiles/{z}/{x}/{y}.png")
def api_terrain_tile(region: str, z: int, x: int, y: int) -> Response:
    meta = _terrain_metadata(region)
    if not meta["minzoom"] <= z <= meta["maxzoom"] or not (0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(status_code=400, detail="Недопустимые координаты тайла рельефа")
    png = terrain.tile(region, z, x, y)
    if png is None:
        raise HTTPException(status_code=404, detail="Тайл рельефа отсутствует")
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/terrain/{region}/hypsometric/{z}/{x}/{y}.png")
def api_terrain_hypsometric_tile(region: str, z: int, x: int, y: int) -> Response:
    original = api_terrain_tile(region, z, x, y)
    return Response(content=terrain.hypsometric_png(original.body), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/terrain/{region}/layers/{layer}/{z}/{x}/{y}.png")
def api_terrain_derived_tile(region: str, layer: str, z: int, x: int, y: int) -> Response:
    if region not in terrain.REGIONS:
        raise HTTPException(status_code=400, detail="Поддерживаются регионы: rostov, krasnodar")
    if layer not in ("slope", "aspect", "tri", "relief"):
        raise HTTPException(status_code=400, detail="Недопустимый морфометрический слой")
    lmeta = terrain.metadata(region, layer=layer)
    if lmeta is None:
        raise HTTPException(status_code=503, detail=f"Морфометрический слой '{layer}' не установлен")
    if not lmeta["minzoom"] <= z <= lmeta["maxzoom"] or not (0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(status_code=400, detail="Недопустимые координаты тайла")
    png = terrain.tile(region, z, x, y, layer=layer)
    if png is None:
        return Response(content=worldcover.TRANSPARENT_PNG, media_type="image/png",
                        headers={"Cache-Control": "public, max-age=86400"})
    return Response(content=terrain.colorize_morphometry_png(layer, png), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400"})


@app.get("/api/terrain/{region}/municipalities/{oktmo}")
def api_terrain_municipality(region: str, oktmo: str) -> Dict[str, Any]:
    if region not in terrain.REGIONS:
        raise HTTPException(status_code=400, detail="Поддерживаются регионы: rostov, krasnodar")
    if not re.fullmatch(r"\d{8}", oktmo):
        raise HTTPException(status_code=400, detail="Некорректный ОКТМО")
    stats_all = _load_terrain_municipal_stats()
    reg_block = (stats_all.get("regions") or {}).get(region) or {}
    muni = (reg_block.get("municipalities") or {}).get(oktmo)
    if not muni:
        raise HTTPException(status_code=404, detail="Морфометрические данные по муниципалитету не найдены")
    reg_sum = reg_block.get("region_summary")
    import terrain_metrics
    return {
        "region": region,
        "oktmo": oktmo,
        "municipality": muni,
        "region_summary": reg_sum,
        "methodology": stats_all.get("methodology") or {},
        "summary": terrain_metrics.build_deterministic_summary(muni.get("name", oktmo), muni, reg_sum),
    }


@app.get("/api/terrain/{region}/point")
def api_terrain_point(region: str, lat: float, lon: float) -> Dict[str, Any]:
    meta = _terrain_metadata(region)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(status_code=400, detail="Недопустимые координаты точки")
    zoom = meta["maxzoom"]
    elevation = terrain.point(region, lat, lon, zoom)
    municipality = None
    municipality_oktmo = None
    if elevation is not None:
        from shapely.geometry import Point, shape
        for feature in _load_analytics_region_bundle(region)["features"]:
            if shape(feature["geojson"]).covers(Point(lon, lat)):
                municipality = feature.get("name")
                municipality_oktmo = feature.get("oktmo")
                break
    slope_deg = terrain.morphometry_point(region, lat, lon, "slope")
    aspect_deg = terrain.morphometry_point(region, lat, lon, "aspect")
    tri_m = terrain.morphometry_point(region, lat, lon, "tri")
    relief_m = terrain.morphometry_point(region, lat, lon, "relief")
    aspect_label = None
    if aspect_deg is not None:
        import terrain_metrics
        code = terrain_metrics.classify_aspect(aspect_deg)
        aspect_label = terrain_metrics.ASPECT_NAMES_RU.get(code, code)
    return {"region": region, "lat": lat, "lon": lon, "elevation_m": elevation,
            "slope_deg": slope_deg, "aspect_deg": aspect_deg, "aspect_label": aspect_label,
            "tri_m": tri_m, "relief_m": relief_m,
            "municipality": municipality,
            "municipality_oktmo": municipality_oktmo,
            "source": meta["source"], "source_resolution": meta["source_resolution"],
            "sample_zoom": zoom, "sample_resolution_m": round(terrain.ground_resolution(lat, zoom), 1),
            "vertical_datum": "EGM2008", "nodata": elevation is None}


@app.get("/api/terrain/{region}/profile")
def api_terrain_profile(region: str, start_lat: float, start_lon: float,
                        end_lat: float, end_lon: float) -> Dict[str, Any]:
    meta = _terrain_metadata(region)
    if not all((-90 <= lat <= 90 and -180 <= lon <= 180)
               for lat, lon in ((start_lat, start_lon), (end_lat, end_lon))):
        raise HTTPException(status_code=400, detail="Недопустимые координаты профиля")
    if terrain.distance_m(start_lat, start_lon, end_lat, end_lon) > 500000:
        raise HTTPException(status_code=400, detail="Длина профиля не должна превышать 500 км")
    data = terrain.profile(region, (start_lat, start_lon), (end_lat, end_lon), meta["maxzoom"])
    return {"region": region, "source": meta["source"], "sample_zoom": meta["maxzoom"],
            "vertical_datum": "EGM2008", **data}


@app.get("/api/analytics/land-cover")
def api_analytics_land_cover(region: str = "rostov", include_geometry: bool = True) -> Dict[str, Any]:
    rk = (region or "rostov").strip().lower()
    if rk not in ("rostov", "krasnodar"):
        raise HTTPException(status_code=400, detail="Поддерживаются регионы: rostov, krasnodar")
    lc_path = os.path.join(BASE_DIR, "public", "maps", "land_cover_summary.json")
    if not os.path.isfile(lc_path):
        raise HTTPException(status_code=503, detail="Набор данных земного покрова ещё не сформирован (ETL)")

    lc_data = _load_cached_json_file(lc_path)
    bundle = _load_analytics_region_bundle(rk)
    reg_lc = (lc_data.get("regions") or {}).get(rk)
    if not reg_lc:
        raise HTTPException(status_code=404, detail=f"Данные земного покрова для региона '{rk}' не найдены")

    return {
        "region": rk,
        "region_title": bundle["region_title"],
        "bounds": bundle["bounds"],
        "metadata": lc_data.get("metadata") or {},
        "raster": worldcover.raster_metadata(bundle["bounds"]),
        "territories": reg_lc.get("territories") or {},
        "features": bundle["features"] if include_geometry else [],
        "geometry_issues": bundle["geometry_issues"] if include_geometry else [],
    }


def _validate_worldcover_selection(region: str, year: str, class_id: Optional[int]) -> str:
    region = region.strip().lower()
    if region not in worldcover.REGIONS:
        raise HTTPException(status_code=400, detail="Поддерживаются регионы: rostov, krasnodar")
    if year not in worldcover.PRODUCTS:
        raise HTTPException(status_code=400, detail="Поддерживаются версии 2020 (v100) и 2021 (v200)")
    if class_id is not None and class_id not in worldcover.CLASSES:
        raise HTTPException(status_code=400, detail="Неизвестный класс WorldCover")
    if not worldcover.TILE_DB.is_file() or not worldcover.BOUNDARIES_FILE.is_file():
        raise HTTPException(status_code=503, detail="Растровый слой WorldCover ещё не подготовлен")
    return region


@app.get("/api/analytics/land-cover/tiles/{region}/{year}/{z}/{x}/{y}.png")
def api_analytics_land_cover_tile(
    region: str,
    year: str,
    z: int,
    x: int,
    y: int,
    class_id: Optional[int] = None,
) -> Response:
    region = _validate_worldcover_selection(region, year, class_id)
    if not 0 <= z <= worldcover.MAX_ZOOM or not (0 <= x < 2 ** z and 0 <= y < 2 ** z):
        raise HTTPException(status_code=400, detail="Недопустимые координаты тайла WorldCover")
    png = worldcover.region_tile(region, year, z, x, y, class_id) if z >= worldcover.MIN_ZOOM else None
    return Response(
        content=png or worldcover.TRANSPARENT_PNG,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.get("/api/analytics/land-cover/point")
def api_analytics_land_cover_point(
    region: str,
    lat: float,
    lon: float,
    year: str = "2021",
    class_id: Optional[int] = None,
) -> Dict[str, Any]:
    region = _validate_worldcover_selection(region, year, class_id)
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise HTTPException(status_code=400, detail="Недопустимые координаты точки WorldCover")

    code = worldcover.sample_point(region, year, lat, lon)
    matches_class = class_id is None or code == class_id
    has_data = code is not None and matches_class
    if has_data:
        class_name, color = worldcover.CLASSES[code]
    else:
        class_name = "Скрыто фильтром класса" if code is not None else "Нет данных (NoData)"
        color = "#94a3b8"

    version = worldcover.PRODUCTS[year]
    return {
        "region": region,
        "lat": round(lat, 5),
        "lon": round(lon, 5),
        "year": year,
        "product": f"ESA WorldCover {year} {version}",
        "version": version,
        "source_resolution_m": worldcover.SOURCE_RESOLUTION_M,
        "sample_zoom": worldcover.MAX_ZOOM,
        "sample_resolution_m": round(worldcover.ground_resolution(lat, worldcover.MAX_ZOOM), 1),
        "resampling": "nearest",
        "source": "ESA WorldCover (CC BY 4.0)",
        "has_data": has_data,
        "class_id": code if has_data else None,
        "class_name": class_name,
        "color": color,
    }


@app.get("/api/analytics/export/csv")
def api_analytics_export_csv(
    mode: str = "historical",
    region: str = "rostov",
    indicator: str = "population_avg",
    year: str = "2024",
    year_b: Optional[str] = None,
    class_id: str = "40",
    items: str = "",
) -> Response:
    import csv
    import io

    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    columns = [
        "Регион", "Муниципальная территория", "ОКТМО",
        "Показатель / Класс земного покрова", "Значение",
        "Единица измерения", "Год", "Источник",
        "Версия набора данных", "Дата обработки",
    ]
    if mode == "land_cover":
        columns.extend(["Тип данных", "Площадь класса, км²", "Доля от валидного покрытия, %",
                        "Знаменатель доли, км²", "Валидное покрытие, км²", "NoData, км²",
                        "Площадь территории, км²"])
    elif mode == "historical" and year_b is not None:
        columns.extend(["Базовый год", "Значение базового года", "Абсолютная разница", "Относительная разница, %"])
    writer.writerow(columns)

    if mode == "historical":
        bundle = geo_statistics.overlay(_load_analytics_region_bundle(region), indicator)
        meta = bundle["metadata"]
        ind_meta = (meta.get("indicators") or {}).get(indicator)
        if not ind_meta:
            raise HTTPException(status_code=400, detail="Неизвестный исторический показатель")
        valid_years = set(bundle.get("years_by_indicator", {}).get(indicator, []))
        if not year.isdigit() or int(year) not in valid_years or (year_b is not None and (not year_b.isdigit() or int(year_b) not in valid_years)):
            raise HTTPException(status_code=400, detail="Год не относится к доступным данным показателя")
        ind_label = ind_meta.get("name") or _INDICATOR_FALLBACK_NAMES.get(indicator, indicator)
        unit = ind_meta.get("unit", "")
        if ind_meta.get("imported"):
            if year_b and not ind_meta["comparable"]:
                raise HTTPException(422, "Периоды несопоставимы")
            meta = ind_meta
            ind_label, unit = safe_csv_cell(ind_label), safe_csv_cell(unit)
        src = safe_csv_cell(meta.get("attribution", "Росстат / БД ПМО"))
        ver = meta.get("dataset_version", "v20260928")
        upd = meta.get("updated_at", "")
        for ok, t in sorted(bundle["territories"].items(), key=lambda kv: kv[1].get("name", "")):
            series = ((t.get("indicators") or {}).get(indicator) or {}).get("series", {})
            val = series.get(str(year))
            row = [
                bundle["region_title"], t.get("name", ""), ok,
                ind_label, "" if val is None else val, unit,
                year, src, ver, upd,
            ]
            if year_b is not None:
                baseline = series.get(str(year_b))
                difference = float(val) - float(baseline) if val is not None and baseline is not None else None
                relative = (difference / float(baseline) * 100) if (
                    difference is not None and not ind_meta.get("signed") and indicator != "natural_growth" and float(baseline) > 0
                ) else None
                row.extend([year_b, "" if baseline is None else baseline,
                            "" if difference is None else round(difference, 6),
                            "" if relative is None else round(relative, 4)])
            writer.writerow(row)
    elif mode == "land_cover":
        lc_data = api_analytics_land_cover(region)
        region = lc_data["region"]
        meta = lc_data["metadata"]
        classes = [str(code) for code in worldcover.CLASSES] if class_id == "all" else [class_id]
        names = meta.get("classes") or {}
        if year not in worldcover.PRODUCTS or any(cid not in names for cid in classes):
            raise HTTPException(status_code=400, detail="Неизвестный год или класс WorldCover")
        ver = worldcover.PRODUCTS[year]
        src = meta.get("attribution", "ESA WorldCover (CC BY 4.0)")
        for ok, t in sorted(lc_data["territories"].items(), key=lambda kv: kv[1].get("name", "")):
            year_data = (t.get("years") or {}).get(year) or {}
            entries = year_data.get("classes") or {}
            valid_area = year_data.get("valid_area_km2")
            for cid in classes:
                cobj = entries.get(cid) or {}
                share, area = cobj.get("share_pct"), cobj.get("area_km2")
                writer.writerow([
                    lc_data["region_title"], t.get("name", ""), ok,
                    f"{cid} — {names[cid]['name']}", "" if share is None else share, "%",
                    year, src, ver, meta.get("processed_at", ""), "Агрегированная муниципальная статистика",
                    "" if area is None else area, "" if share is None else share,
                    "" if valid_area is None or float(valid_area) <= 0 else valid_area,
                    "" if valid_area is None else valid_area,
                    year_data.get("nodata_km2", ""), t.get("area_km2", ""),
                ])
    elif mode == "compare":
        cmp_data = api_analytics_compare(items=items, indicator=indicator, year=year)
        for t in cmp_data["territories"]:
            writer.writerow([
                t["region_title"], t["name"], t["oktmo"],
                safe_csv_cell(cmp_data["indicator_label"]),
                "" if t["selected_year_value"] is None else t["selected_year_value"],
                safe_csv_cell(cmp_data["unit"]), cmp_data["selected_year"] or year,
                safe_csv_cell(cmp_data["source"]), cmp_data["version"], cmp_data["updated"],
            ])
    else:
        raise HTTPException(status_code=400, detail="Неизвестный режим экспорта (historical, land_cover, compare)")

    csv_bytes = ("\ufeff" + buf.getvalue()).encode("utf-8")
    export_type = "land_cover_municipal" if mode == "land_cover" else mode
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="geoatlas_{export_type}_{region}.csv"'},
    )


_INDICATOR_FALLBACK_NAMES: Dict[str, str] = {
    "population_avg": "Среднегодовая численность населения",
    "births": "Число родившихся",
    "deaths": "Число умерших",
    "investments_per_capita": "Инвестиции в основной капитал на душу населения",
    "agriculture_output": "Продукция сельского хозяйства",
    "housing_commissioned": "Ввод жилья",
    "population_density": "Плотность населения (расчётная)",
    "natural_growth": "Естественный прирост (убыль) населения (расчётный)",
}


@app.get("/api/analytics/compare")
def api_analytics_compare(
    items: str,
    indicator: str = "population_avg",
    year: Optional[str] = None,
) -> Dict[str, Any]:
    """Compares 2 or 3 territories (intra-regional or cross-regional) with strict comparability checks."""
    raw_items = [x.strip() for x in (items or "").split(",")]
    if len(raw_items) < 2 or len(raw_items) > 3 or any(x.count(":") != 1 for x in raw_items):
        raise HTTPException(status_code=400, detail="Выберите 2 или 3 территории в формате region:oktmo")

    bundles: Dict[str, Dict[str, Any]] = {}
    selected: List[Dict[str, Any]] = []
    regions_used = set()
    seen_territories = set()

    for spec in raw_items:
        rk, ok = spec.split(":", 1)
        rk = rk.strip().lower()
        ok = ok.strip()
        if not ok or (rk, ok) in seen_territories:
            raise HTTPException(status_code=400, detail="Выберите разные существующие территории")
        seen_territories.add((rk, ok))
        if rk not in bundles:
            bundles[rk] = geo_statistics.overlay(_load_analytics_region_bundle(rk), indicator)
        b = bundles[rk]
        ind_meta = (b["metadata"].get("indicators") or {}).get(indicator)
        if not ind_meta:
            raise HTTPException(status_code=400, detail=f"Показатель '{indicator}' недоступен для региона {rk}")
        t_obj = b["territories"].get(ok)
        if not t_obj:
            raise HTTPException(status_code=404, detail=f"Территория {rk}:{ok} не найдена")
        regions_used.add(rk)
        series = ((t_obj.get("indicators") or {}).get(indicator) or {}).get("series") or {}
        if not any(value is not None for value in series.values()):
            raise HTTPException(status_code=422, detail=f"Для территории {rk}:{ok} нет данных по показателю")
        selected.append({
            "region": rk,
            "region_title": b["region_title"],
            "oktmo": ok,
            "name": t_obj["name"],
            "type": t_obj.get("type", ""),
            "area_km2": t_obj.get("area_km2"),
            "unit": ind_meta.get("unit", ""),
            "label": ind_meta.get("name") or ind_meta.get("label") or _INDICATOR_FALLBACK_NAMES.get(indicator, indicator),
            "is_nominal": bool(ind_meta.get("is_nominal") or indicator in ("investments_per_capita", "agriculture_output")),
            "series": series,
        })

    # Comparability checks & warnings
    warnings: List[str] = []
    units = {s["unit"] for s in selected}
    if len(units) != 1 or not next(iter(units)):
        raise HTTPException(status_code=422, detail="Единицы измерения выбранных территорий несовместимы или не указаны")
    if len(regions_used) > 1:
        warnings.append("Межрегиональное сравнение: учитывайте различия муниципальных границ (в Краснодарском крае проведена реформа 5 округов).")
    if indicator in ("population_avg", "births", "deaths", "agriculture_output", "housing_commissioned"):
        warnings.append("Сравниваются абсолютные объёмные показатели. Для корректного сопоставления разномасштабных территорий дополнительно используйте относительные показатели (плотность населения, инвестиции на душу).")
    is_nominal = any(s.get("is_nominal") for s in selected)
    if is_nominal:
        warnings.append("Денежный показатель представлен в номинальных ценах без учёта инфляции. Рост номинальных значений нельзя интерпретировать как реальный экономический рост без дефлятора.")

    all_years = sorted({int(y) for s in selected for y, v in s["series"].items() if v is not None})
    common_years = sorted(
        set.intersection(*[{int(y) for y, v in s["series"].items() if v is not None} for s in selected])
    ) if selected else []
    if not common_years:
        raise HTTPException(status_code=422, detail="Нет общего года с данными для выбранных территорий")

    if year is not None and (not year.isdigit() or int(year) not in common_years):
        raise HTTPException(status_code=400, detail="Выбранный год отсутствует в общих годах с данными")
    chosen_year = str(year) if year is not None else str(common_years[-1])

    # Compute pairwise diff relative to first territory for chosen_year
    base_val = selected[0]["series"].get(chosen_year) if chosen_year else None
    allow_pct = not ind_meta.get("signed") and indicator != "natural_growth"  # signed series should not compute misleading % change

    for idx, s in enumerate(selected):
        v = s["series"].get(chosen_year) if chosen_year else None
        s["is_base"] = idx == 0
        s["selected_year_value"] = v
        if idx == 0 or v is None or base_val is None:
            s["abs_diff_vs_first"] = 0 if idx == 0 and v is not None else None
            s["pct_diff_vs_first"] = 0.0 if idx == 0 and v is not None else None
        else:
            diff = round(float(v) - float(base_val), 2)
            s["abs_diff_vs_first"] = diff
            if allow_pct and float(base_val) > 0:
                s["pct_diff_vs_first"] = round((diff / float(base_val)) * 100.0, 1)
            else:
                s["pct_diff_vs_first"] = None

    return {
        "indicator": indicator,
        "indicator_label": selected[0]["label"],
        "source": ind_meta.get("attribution", "Росстат / БД ПМО"),
        "version": ind_meta.get("dataset_version", "v20260928"),
        "updated": ind_meta.get("updated_at", "2026-11-28"),
        "is_nominal": is_nominal,
        "unit": selected[0]["unit"],
        "selected_year": chosen_year,
        "available_years": all_years,
        "common_years": common_years,
        "cross_regional": len(regions_used) > 1,
        "warnings": warnings,
        "territories": selected,
    }


@app.get("/api/auth/config")
def get_auth_public_config() -> Dict[str, Any]:
    import legal_store
    oidc = auth_service.get_oidc_config()
    reg_policy = legal_store.registration_policy()
    return {
        "status": "ok",
        "oidc_enabled": oidc["enabled"],
        "oidc_provider_label": "Войти через аккаунт ЮФУ",
        "trusted_university_domains": auth_service.get_trusted_university_domains(),
        "min_password_length": 8,
        "legal_status": reg_policy["legal_status"],
        "legal_ready": reg_policy["legal_ready"],
        "public_launch_ready": reg_policy["public_launch_ready"],
        "public_launch_blockers": reg_policy["public_launch_blockers"],
        "registration_enabled": reg_policy["registration_enabled"],
        "registration_allowed": reg_policy["allowed"],
        "registration_mode": reg_policy["mode"],
        "pd_legal_basis": reg_policy["pd_legal_basis"],
        "require_pd_consent": reg_policy["require_pd_consent"],
        "registration_notice": reg_policy["notice"],
    }


@app.get("/api/auth/me")
def get_current_user_me(user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
    return {"status": "ok", "authenticated": True, "user": _build_public_user_dict(user)}


@app.post("/api/auth/register")
def register_account(req: RegisterRequest, request: Request) -> Dict[str, Any]:
    import legal_store
    client_ip = request.client.host if request.client else "unknown"
    email = auth_service.normalize_email(req.email)
    if not check_rate_limit(f"reg:{client_ip}") or not check_rate_limit(f"reg:{email}"):
        raise HTTPException(status_code=429, detail="Слишком много запросов. Подождите минуту.")

    reg_policy = legal_store.registration_policy()
    if not reg_policy["allowed"]:
        raise HTTPException(status_code=503, detail=reg_policy["notice"])

    if not auth_service.is_valid_email(email):
        raise HTTPException(status_code=400, detail="Введите корректный адрес электронной почты.")
    if not req.full_name.strip():
        raise HTTPException(status_code=400, detail="Укажите имя пользователя.")
    pw_err = auth_service.validate_password_strength(req.password)
    if pw_err:
        raise HTTPException(status_code=400, detail=pw_err)
    if req.password != req.password_confirm:
        raise HTTPException(status_code=400, detail="Пароли не совпадают.")
    if not req.accept_terms:
        raise HTTPException(status_code=400, detail="Необходимо подтвердить ознакомление с Пользовательским соглашением и Политикой обработки данных.")
    if reg_policy["require_pd_consent"] and not req.accept_pd_consent:
        raise HTTPException(status_code=400, detail="Необходимо оформить отдельное согласие на обработку персональных данных (ст. 9 152-ФЗ).")

    try:
        legal_store.validate_doc_acceptance("terms", doc_version=req.terms_version, doc_sha256=req.terms_sha256)
        if reg_policy["require_pd_consent"] or req.accept_pd_consent:
            legal_store.validate_doc_acceptance("consent", doc_version=req.consent_version, doc_sha256=req.consent_sha256)
    except legal_store.LegalError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc

    pw_hash = auth_service.hash_password(req.password)
    pending_user, already_verified = db.upsert_pending_registration_user(
        email=email,
        full_name=req.full_name.strip(),
        password_hash=pw_hash,
        grp=req.group_num.strip(),
    )

    generic_msg = "Если указанный адрес доступен для регистрации, мы отправили на него 6-значный код подтверждения."
    if already_verified:
        return {"status": "ok", "message": generic_msg}

    ip_hash = auth_service.hash_token(client_ip, "consent-ip")
    ua = request.headers.get("user-agent", "")
    uid = int(pending_user["id"])
    reg_extra = {"source": "register", "registration_mode": reg_policy["mode"], "pd_legal_basis": reg_policy["pd_legal_basis"]}
    try:
        legal_store.record_consent(
            uid, "terms", "terms_of_use",
            doc_version=req.terms_version, doc_sha256=req.terms_sha256,
            ip_hash=ip_hash, user_agent=ua, extra=reg_extra,
        )
        if req.accept_pd_consent:
            legal_store.record_consent(
                uid, "consent", "personal_data_processing",
                doc_version=req.consent_version, doc_sha256=req.consent_sha256,
                ip_hash=ip_hash, user_agent=ua, extra=reg_extra,
            )
        if req.notify_optional:
            legal_store.record_consent(
                uid, "privacy", "optional_notifications",
                ip_hash=ip_hash, user_agent=ua, extra=reg_extra,
            )
    except legal_store.LegalError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
    legal_store.update_privacy_prefs(uid, bool(req.notify_optional))

    code = f"{secrets.randbelow(900000) + 100000}"
    code_hash = auth_service.hash_token(code, f"register:{email}")
    created, retry_after = db.create_email_verification_code(email, "register", code_hash, ttl_seconds=600, resend_cooldown=60)
    if not created:
        raise HTTPException(status_code=429, detail=f"Повторная отправка доступна через {retry_after} сек.")

    try:
        auth_service.send_auth_email(email, code, "register", full_name=req.full_name.strip())
    except auth_service.EmailNotConfiguredError as exc:
        _rollback_failed_email_code(email, "register", code_hash)
        raise HTTPException(status_code=503, detail=str(exc))
    except auth_service.EmailDeliveryError as exc:
        _rollback_failed_email_code(email, "register", code_hash)
        raise HTTPException(status_code=502, detail=str(exc))

    db.record_audit_event("user_register", actor_role="student", summary="Регистрация нового пользователя")
    return {"status": "ok", "message": generic_msg}


@app.post("/api/auth/send-code")
def send_code(req: AuthRequest, request: Request) -> Dict[str, Any]:
    import legal_store
    client_ip = request.client.host if request.client else "unknown"
    email = auth_service.normalize_email(req.email)
    if not check_rate_limit(f"send:{client_ip}") or not check_rate_limit(f"send:{email}"):
        raise HTTPException(status_code=429, detail="Слишком много запросов. Подождите минуту.")
    reg_policy = legal_store.registration_policy()
    if not reg_policy["allowed"]:
        raise HTTPException(status_code=503, detail=reg_policy["notice"])
    if not auth_service.is_valid_email(email):
        raise HTTPException(status_code=400, detail="Введите корректный адрес электронной почты.")

    existing = db.get_user_by_email(email)
    if not existing or existing.get("email_verified"):
        return {"status": "ok", "message": "Если адрес ожидает подтверждения регистрации, код отправлен на указанную почту."}

    code = f"{secrets.randbelow(900000) + 100000}"
    code_hash = auth_service.hash_token(code, f"register:{email}")
    created, retry_after = db.create_email_verification_code(email, "register", code_hash, ttl_seconds=600, resend_cooldown=60)
    if not created:
        raise HTTPException(status_code=429, detail=f"Повторная отправка кода возможна через {retry_after} сек.")

    try:
        auth_service.send_auth_email(email, code, "register", full_name=existing.get("full_name") or req.full_name.strip())
    except auth_service.EmailNotConfiguredError as exc:
        _rollback_failed_email_code(email, "register", code_hash)
        raise HTTPException(status_code=503, detail=str(exc))
    except auth_service.EmailDeliveryError as exc:
        _rollback_failed_email_code(email, "register", code_hash)
        raise HTTPException(status_code=502, detail=str(exc))

    return {"status": "ok", "message": "Код подтверждения отправлен на указанную почту."}


@app.post("/api/auth/verify-code")
def verify_code(req: VerifyRequest, request: Request, response: Response) -> Dict[str, Any]:
    client_ip = request.client.host if request.client else "unknown"
    if not check_rate_limit(f"verify:{client_ip}"):
        raise HTTPException(status_code=429, detail="Слишком много попыток ввода кода. Подождите минуту.")

    email = auth_service.normalize_email(req.email)
    candidate_hash = auth_service.hash_token(req.code.strip(), f"register:{email}")
    ok, msg = db.verify_email_code_atomic(email, "register", candidate_hash)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)

    is_uni_email = auth_service.is_trusted_university_email(email)
    user = db.mark_user_email_verified(email, university_email_verified=is_uni_email)
    if not user:
        user, _ = db.upsert_pending_registration_user(email=email, full_name=email.split("@", 1)[0], password_hash="")
        user = db.mark_user_email_verified(email, university_email_verified=is_uni_email)

    _issue_user_session(response, user, auth_method="email_code")
    db.record_audit_event("email_verified", actor_role=user.get("role", "student"), summary="Подтверждение электронной почты")
    return {"status": "ok", "user": _build_public_user_dict(user)}


@app.post("/api/auth/login")
def login_account(req: LoginRequest, request: Request, response: Response) -> Dict[str, Any]:
    client_ip = request.client.host if request.client else "unknown"
    identifier = auth_service.normalize_email(req.email)
    if not check_rate_limit(f"login:{client_ip}") or not check_rate_limit(f"login:{client_ip}:{identifier}"):
        raise HTTPException(status_code=429, detail="Слишком много попыток входа. Подождите минуту.")

    user = db.get_user_by_email(identifier)
    if user and user.get("password_hash") and auth_service.verify_password(req.password, user["password_hash"]):
        if not user.get("email_verified"):
            return JSONResponse(
                status_code=403,
                content={"detail": "Электронная почта ещё не подтверждена. Введите код из письма.", "needs_verification": True},
            )
        if auth_service.needs_password_upgrade(user["password_hash"]):
            db.update_user_password(int(user["id"]), auth_service.hash_password(req.password))
        _issue_user_session(response, user, auth_method="password")
        return {"status": "ok", "user": _build_public_user_dict(user)}

    # Teacher / admin fallback login via username
    for t in _get_cached_teachers():
        stored_hash = t.get("password_hash", "")
        if secrets.compare_digest(req.email.strip(), t.get("username", "")) and stored_hash and auth_service.verify_password(req.password, stored_hash):
            if auth_service.needs_password_upgrade(stored_hash) and t.get("teacher_id"):
                db.update_teacher_password_hash(t["teacher_id"], auth_service.hash_password(req.password))
                _invalidate_teachers_cache()
            teacher_email = f"{t['username'].lower()}@geoatlas.local"
            existing_u = db.get_user_by_email(teacher_email)
            if not existing_u:
                existing_u, _ = db.upsert_pending_registration_user(
                    email=teacher_email,
                    full_name=t.get("full_name", t["username"]),
                    password_hash=auth_service.hash_password(req.password),
                    grp=t.get("department", ""),
                )
                existing_u = db.mark_user_email_verified(teacher_email, university_email_verified=False)
                # Preserve explicit role from teachers table
                with db._lock:
                    conn = db._conn()
                    try:
                        conn.execute("UPDATE users SET role = ? WHERE id = ?", (t.get("role", "teacher"), existing_u["id"]))
                        conn.commit()
                    finally:
                        conn.close()
                existing_u = db.get_user_by_id(int(existing_u["id"]))
            elif existing_u.get("role") == "student":
                raise HTTPException(status_code=409, detail="Учётная запись требует проверки администратором")
            _issue_user_session(response, existing_u, auth_method="password")
            return {"status": "ok", "user": _build_public_user_dict(existing_u)}

    raise HTTPException(status_code=401, detail="Неверный email или пароль.")


@app.post("/api/auth/logout")
def logout_account(request: Request, response: Response) -> Dict[str, str]:
    raw_cookie = request.cookies.get(SESSION_COOKIE_NAME)
    if raw_cookie:
        token_hash = auth_service.hash_token(raw_cookie, "session")
        db.revoke_session_by_hash(token_hash)
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"status": "ok"}


@app.post("/api/auth/forgot-password")
def forgot_password(req: ForgotPasswordRequest, request: Request) -> Dict[str, str]:
    client_ip = request.client.host if request.client else "unknown"
    email = auth_service.normalize_email(req.email)
    if not check_rate_limit(f"forgot:{client_ip}") or not check_rate_limit(f"forgot:{email}"):
        raise HTTPException(status_code=429, detail="Слишком много запросов. Подождите минуту.")
    if not auth_service.is_valid_email(email):
        raise HTTPException(status_code=400, detail="Введите корректный адрес электронной почты.")

    generic_msg = "Если аккаунт с таким адресом существует, мы отправили одноразовый код для сброса пароля."
    user = db.get_user_by_email(email)
    if not user or not user.get("email_verified"):
        return {"status": "ok", "message": generic_msg}

    code = f"{secrets.randbelow(900000) + 100000}"
    code_hash = auth_service.hash_token(code, f"password_reset:{email}")
    created, retry_after = db.create_email_verification_code(email, "password_reset", code_hash, ttl_seconds=600, resend_cooldown=60)
    if not created:
        raise HTTPException(status_code=429, detail=f"Повторная отправка доступна через {retry_after} сек.")

    try:
        auth_service.send_auth_email(email, code, "password_reset", full_name=user.get("full_name", ""))
    except auth_service.EmailNotConfiguredError as exc:
        _rollback_failed_email_code(email, "password_reset", code_hash)
        raise HTTPException(status_code=503, detail=str(exc))
    except auth_service.EmailDeliveryError as exc:
        _rollback_failed_email_code(email, "password_reset", code_hash)
        raise HTTPException(status_code=502, detail=str(exc))

    db.record_audit_event("password_reset_request", actor_role="student", summary="Запрос сброса пароля")
    return {"status": "ok", "message": generic_msg}


@app.post("/api/auth/reset-password")
def reset_password(req: ResetPasswordRequest, request: Request) -> Dict[str, str]:
    client_ip = request.client.host if request.client else "unknown"
    if not check_rate_limit(f"reset:{client_ip}"):
        raise HTTPException(status_code=429, detail="Слишком много попыток. Подождите минуту.")

    pw_err = auth_service.validate_password_strength(req.new_password)
    if pw_err:
        raise HTTPException(status_code=400, detail=pw_err)
    if req.new_password != req.new_password_confirm:
        raise HTTPException(status_code=400, detail="Пароли не совпадают.")

    email = auth_service.normalize_email(req.email)
    candidate_hash = auth_service.hash_token(req.code.strip(), f"password_reset:{email}")
    ok, msg = db.verify_email_code_atomic(email, "password_reset", candidate_hash)
    if not ok:
        raise HTTPException(status_code=400, detail=msg)

    user = db.get_user_by_email(email)
    if not user:
        raise HTTPException(status_code=400, detail="Не удалось обновить пароль.")

    db.update_user_password(int(user["id"]), auth_service.hash_password(req.new_password))
    db.revoke_all_user_sessions(int(user["id"]))
    return {"status": "ok", "message": "Пароль успешно изменён. Все прежние сессии завершены."}


@app.get("/api/auth/oidc/login")
def oidc_login(next: str = "/"):
    cfg = auth_service.get_oidc_config()
    if not cfg["enabled"]:
        raise HTTPException(status_code=503, detail="Университетская авторизация ЮФУ (OIDC) пока не настроена.")

    disc = auth_service.fetch_oidc_discovery(cfg["issuer"])
    auth_endpoint = disc.get("authorization_endpoint")
    if not auth_endpoint:
        raise HTTPException(status_code=502, detail="Не удалось получить authorization_endpoint провайдера OIDC.")

    raw_state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    code_verifier, code_challenge = auth_service.build_oidc_pkce_pair()
    db.save_oidc_state(auth_service.hash_token(raw_state, "oidc_state"), nonce, code_verifier, _is_safe_next_url(next))

    params = urllib.parse.urlencode({
        "client_id": cfg["client_id"],
        "response_type": "code",
        "redirect_uri": cfg["redirect_uri"],
        "scope": "openid profile email",
        "state": raw_state,
        "nonce": nonce,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
    })
    sep = "&" if "?" in auth_endpoint else "?"
    return RedirectResponse(url=f"{auth_endpoint}{sep}{params}", status_code=302)


@app.get("/api/auth/oidc/callback")
def oidc_callback(
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
):
    cfg = auth_service.get_oidc_config()
    if not cfg["enabled"]:
        raise HTTPException(status_code=503, detail="Университетская авторизация ЮФУ (OIDC) отключена.")
    if error:
        return RedirectResponse(url=f"/login?error={urllib.parse.quote('Ошибка университетской авторизации')}", status_code=302)
    if not code or not state:
        raise HTTPException(status_code=400, detail="Отсутствуют обязательные параметры OIDC callback.")

    saved_state = db.pop_oidc_state(auth_service.hash_token(state, "oidc_state"))
    if not saved_state:
        raise HTTPException(status_code=400, detail="Недействительный или просроченный OIDC state.")

    disc = auth_service.fetch_oidc_discovery(cfg["issuer"])
    token_endpoint = disc.get("token_endpoint")
    if not token_endpoint:
        raise HTTPException(status_code=502, detail="Не найден token_endpoint провайдера OIDC.")

    token_resp = auth_service._http_post_form_json(
        token_endpoint,
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": cfg["redirect_uri"],
            "client_id": cfg["client_id"],
            "client_secret": cfg["client_secret"],
            "code_verifier": saved_state["code_verifier"],
        },
    )
    id_token = token_resp.get("id_token")
    if not id_token:
        raise HTTPException(status_code=400, detail="Провайдер OIDC не вернул ID token.")

    try:
        claims = auth_service.verify_oidc_id_token(
            id_token=id_token,
            expected_nonce=saved_state["nonce"],
            cfg=cfg,
            jwks_uri=disc.get("jwks_uri"),
        )
    except auth_service.OIDCVerificationError as exc:
        raise HTTPException(status_code=401, detail=str(exc))

    email = auth_service.normalize_email(claims.get("email") or claims.get("preferred_username"))
    full_name = str(claims.get("name") or email.split("@", 1)[0]).strip()
    user = db.upsert_oidc_user(
        email=email,
        full_name=full_name,
        issuer=cfg["issuer"],
        subject=str(claims["sub"]),
        university_verified=True,
    )
    resp = RedirectResponse(url=_is_safe_next_url(saved_state.get("next_url")), status_code=302)
    _issue_user_session(resp, user, auth_method="oidc")
    return resp


@app.post("/api/admin/users/{user_id}/university-verify")
def admin_verify_university_user(
    user_id: int,
    req: UniversityVerifyRequest,
    teacher: Dict[str, Any] = Depends(check_strict_admin),
) -> Dict[str, Any]:
    updated = db.set_user_university_verified(user_id, req.verified, provider="admin")
    if not updated:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    db.record_audit_event(
        "role_changed",
        actor_role=teacher.get("role", "admin"),
        summary=f"Обновлена верификация ЮФУ для пользователя #{user_id}",
        meta={"entity": "user", "verified": bool(req.verified), "status": "success"},
    )
    return {"status": "ok", "user": _build_public_user_dict(updated)}

def process_quiz_result(res: ResultSubmit, user: Dict[str, Any]) -> Dict[str, Any]:
    if user.get("role") != "student" or not isinstance(user.get("id"), int):
        raise HTTPException(status_code=403, detail="Результаты учащегося принимает только его личная сессия")
    if res.max_score <= 0 or res.score < 0 or res.score > res.max_score or not 0 <= res.accuracy <= 100:
        raise HTTPException(status_code=400, detail="Некорректная сводка результата")
    if res.region is not None and res.region not in {"rostov", "krasnodar", "russia"}:
        raise HTTPException(status_code=400, detail="Неизвестный регион результата")
    email = user.get("email", "")
    name = user.get("full_name") or "Студент"
    group_name = user.get("group") or ""

    assigned_teacher_id = ""
    for group in load_groups():
        if group.get("id") == group_name or group.get("name") == group_name or any(
            auth_service.normalize_email(s.get("email", "")) == auth_service.normalize_email(email)
            for s in group.get("students", [])
        ):
            assigned_teacher_id = group.get("teacher_id", "")
            break

    data = {
        "date": time.strftime("%d.%m.%Y %H:%M"),
        "email": email,
        "name": name,
        "group": group_name,
        "quiz_type": f"Тренировка (не аттестация): {res.quiz_type}" if res.is_exam else res.quiz_type,
        "region": res.region,
        "mode": res.mode,
        "score": res.score,
        "max_score": res.max_score,
        "accuracy": res.accuracy,
        "time_spent": res.time_spent,
        "is_exam": False,
        "is_adaptive": bool(res.is_adaptive),
        "exam_token": "",
        "violations": 0,
        "exam_status": "Непроверенный тренировочный результат",
        "session_id": "",
        "mistakes_log": res.mistakes_log,
        "teacher_id": assigned_teacher_id,
        "submission_id": res.submission_id or f"sub_{int(time.time()*1000)}_{secrets.token_hex(4)}",
        "client_timestamp": res.client_timestamp or int(time.time()*1000)
    }
    data["user_id"] = user.get("id")
    data["verification_status"] = "practice_unverified"
    return save_result_to_file(data)

@app.post("/api/results/save")
def save_quiz_result(res: ResultSubmit, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
    outcome = process_quiz_result(res, user)
    if outcome.get("status") == "conflict":
        raise HTTPException(status_code=409, detail="Идентификатор результата принадлежит другой попытке")
    if not outcome.get("deduplicated", False):
        db.record_audit_event(
            "test_completed",
            actor_role=user.get("role", "student"),
            summary=f"Завершён тест ({res.quiz_type or 'map'})",
            meta={"quiz_type": res.quiz_type, "accuracy": res.accuracy},
        )
    return {"status": "ok", "deduplicated": outcome.get("deduplicated", False),
            "verification_status": outcome.get("verification_status"), "score": outcome.get("score")}

@app.post("/api/results/sync-batch")
def sync_batch_results(req: SyncBatchRequest, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
    if user.get("role") != "student" or not isinstance(user.get("id"), int):
        raise HTTPException(status_code=403, detail="Синхронизация доступна только учащемуся")
    synced = 0
    duplicates = 0
    accepted_ids = []
    rejected_ids = []
    for item in req.items:
        if user.get("id") is None or item.owner_id != user.get("id") or not item.submission_id:
            rejected_ids.append(item.submission_id)
            continue
        if user.get("role") == "student" and user.get("email"):
            item.email = user["email"]
        try:
            outcome = process_quiz_result(item, user)
        except Exception:
            rejected_ids.append(item.submission_id)
            continue
        if outcome.get("status") != "ok":
            rejected_ids.append(item.submission_id)
            continue
        accepted_ids.append(item.submission_id)
        if outcome.get("deduplicated"):
            duplicates += 1
        else:
            synced += 1
    return {
        "status": "ok",
        "synced_count": synced,
        "duplicates_count": duplicates,
        "total": len(req.items),
        "accepted_ids": accepted_ids,
        "rejected_ids": rejected_ids,
    }

@app.get("/api/results/leaderboard")
def get_leaderboard(user: Dict[str, Any] = Depends(require_authenticated_user)) -> List[Dict[str, Any]]:
    return db.load_public_leaderboard()

@app.get("/api/admin/groups")
def get_admin_groups(teacher: Dict[str, Any] = Depends(check_admin)) -> List[Dict[str, Any]]:
    return teacher_visible_groups(teacher)

@app.post("/api/admin/groups")
def save_or_update_group(group: GroupModel, teacher: Dict[str, Any] = Depends(check_admin)) -> Dict[str, Any]:
    groups = load_groups()
    group_dict = group.model_dump()
    group_dict["teacher_id"] = teacher.get("teacher_id", "teacher-ivanov")
    if not group_dict.get("created_at"):
        group_dict["created_at"] = time.strftime("%d.%m.%Y %H:%M")
    idx = next((i for i, g in enumerate(groups) if g.get("id") == group.id), -1)
    if idx >= 0:
        if not is_dean_or_admin(teacher) and groups[idx].get("teacher_id", "teacher-ivanov") != teacher.get("teacher_id"):
            raise HTTPException(status_code=403, detail="У вас нет прав на редактирование группы другого преподавателя")
    db.save_group(group_dict)
    db.record_audit_event(
        "group_updated",
        actor_role=teacher.get("role", "teacher"),
        summary=f"Сохранена учебная группа «{group_dict.get('name', group.id)}»",
        meta={"entity": "group", "group_id": group.id, "status": "success"},
    )
    all_groups = load_groups()
    if is_dean_or_admin(teacher):
        return {"status": "ok", "groups": all_groups}
    return {"status": "ok", "groups": [g for g in all_groups if g.get("teacher_id", "teacher-ivanov") == teacher.get("teacher_id")]}

@app.delete("/api/admin/groups/{group_id}")
def delete_group(group_id: str, teacher: Dict[str, Any] = Depends(check_admin)) -> Dict[str, Any]:
    groups = load_groups()
    target = next((g for g in groups if g.get("id") == group_id), None)
    if not target:
        raise HTTPException(status_code=404, detail="Группа не найдена")
    if not is_dean_or_admin(teacher) and target.get("teacher_id", "teacher-ivanov") != teacher.get("teacher_id"):
        raise HTTPException(status_code=403, detail="У вас нет прав на удаление группы другого преподавателя")
    db.delete_group(group_id)
    db.record_audit_event(
        "group_deleted",
        actor_role=teacher.get("role", "teacher"),
        summary=f"Удалена учебная группа «{target.get('name', group_id)}»",
        meta={"entity": "group", "group_id": group_id, "status": "success"},
    )
    all_groups = load_groups()
    if is_dean_or_admin(teacher):
        return {"status": "ok", "groups": all_groups}
    return {"status": "ok", "groups": [g for g in all_groups if g.get("teacher_id", "teacher-ivanov") == teacher.get("teacher_id")]}

@app.get("/api/admin/students")
def get_all_students(teacher: Dict[str, Any] = Depends(check_admin)) -> List[Dict[str, Any]]:
    is_super = is_dean_or_admin(teacher)
    t_id = teacher.get("teacher_id")
    groups = teacher_visible_groups(teacher)
    results = teacher_visible_results(teacher)
    students_map = {}
    for g in groups:
        for s in g.get("students", []):
            key = (s.get("email") or s.get("name") or "").strip().lower()
            if key and key not in students_map:
                students_map[key] = {"name": s.get("name"), "email": s.get("email", ""), "group": g.get("name"), "teacher_id": g.get("teacher_id", "teacher-ivanov")}
    for r in results:
        email = (r.get("email") or "").strip().lower()
        name = r.get("name")
        if email and email != "-" and email not in students_map:
            students_map[email] = {"name": name, "email": email, "group": r.get("group", ""), "teacher_id": r.get("teacher_id", "teacher-ivanov")}
    return list(students_map.values())


def _load_cached_quality_report() -> Optional[Dict[str, Any]]:
    """Loads a pre-generated Data Monitor JSON report if available on disk."""
    candidates = [
        os.path.join(os.environ.get("GEOATLAS_DATA_DIR") or os.path.join(BASE_DIR, "data"), "quality_report.json"),
        os.path.join(BASE_DIR, "quality_report.json"),
    ]
    for path in candidates:
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                if isinstance(data, dict) and "datasets" in data and "summary" in data:
                    data.setdefault("monitor_available", True)
                    data["from_cached_report"] = True
                    return data
            except Exception:
                continue
    return None


def _import_geodata_monitor():
    """Lazy import of geodata_monitor so main app startup never fails on geo/numpy errors."""
    import importlib
    return importlib.import_module("geodata_monitor")


@app.get("/api/admin/user-analytics")
def get_admin_user_analytics(
    days: int = 30,
    teacher: Dict[str, Any] = Depends(check_strict_admin),
) -> Dict[str, Any]:
    data = db.get_user_analytics_stats(days=days)
    duel_rooms = list(active_duel_rooms.values())
    finished_duels = sum(1 for r in duel_rooms if getattr(r, "status", "") == "finished")
    data["platform"]["duels_total"] = len(duel_rooms)
    data["platform"]["duels_finished"] = finished_duels
    data["platform"]["duels_note"] = "Активные и сохранённые комнаты дуэлей (duel_rooms.json)"
    return data


class TelemetryEventRequest(BaseModel):
    event_type: str
    target: str = ""


_ALLOWED_TELEMETRY_TYPES = {
    "map_open", "passport_open", "layer_toggle", "quiz_start", "analytics_mode", "dictionary_view",
}


@app.post("/api/telemetry/event")
def post_telemetry_event(req: TelemetryEventRequest, request: Request) -> Dict[str, str]:
    client_ip = request.client.host if request.client else "unknown"
    user = get_optional_current_user(request)
    rate_key = f"user:{user['id']}" if user and user.get("id") else f"ip:{client_ip}"
    if not check_telemetry_rate_limit(rate_key):
        return {"status": "rate_limited"}
    et = (req.event_type or "").strip()
    if et not in _ALLOWED_TELEMETRY_TYPES:
        raise HTTPException(status_code=400, detail="Недопустимый тип события телеметрии")
    actor_hash = ""
    if user and user.get("id"):
        import legal_store
        if not legal_store.is_pd_processing_restricted(int(user["id"])):
            actor_hash = hashlib.sha256(f"u:{user['id']}".encode("utf-8")).hexdigest()[:16]
    db.record_telemetry_event(et, target=(req.target or "").strip(), actor_hash=actor_hash)
    return {"status": "ok"}


def _build_duel_analytics(days: str = "30") -> Dict[str, Any]:
    from datetime import datetime, timedelta
    msk = db._moscow_tz()
    today_msk = datetime.now(msk).date()
    raw_days = str(days or "30").strip().lower()
    if raw_days == "all":
        start_ts = None
    else:
        num = int(raw_days) if raw_days in ("7", "30", "90") else 30
        start_d = today_msk - timedelta(days=num - 1)
        start_ts = datetime(start_d.year, start_d.month, start_d.day, 0, 0, 0, tzinfo=msk).timestamp()

    rooms = list(active_duel_rooms.values())
    if start_ts is not None:
        rooms = [r for r in rooms if getattr(r, "created_at", 0) >= start_ts]

    created_count = len(rooms)
    finished_rooms = [r for r in rooms if getattr(r, "status", "") == "finished"]
    finished_count = len(finished_rooms)
    unfinished_count = max(0, created_count - finished_count)
    center_count = sum(1 for r in rooms if getattr(r, "mode", "") == "center")
    puzzle_count = sum(1 for r in rooms if getattr(r, "mode", "") == "puzzle")
    participants = set()
    durations = []
    daily_map: Dict[str, Dict[str, int]] = {}

    for r in rooms:
        for pid in (getattr(r, "players", None) or {}).keys():
            participants.add(pid)
        c_ts = getattr(r, "created_at", None)
        if c_ts:
            d_str = datetime.fromtimestamp(float(c_ts), tz=msk).strftime("%Y-%m-%d")
            bucket = daily_map.setdefault(d_str, {"created": 0, "finished": 0})
            bucket["created"] += 1
            if getattr(r, "status", "") == "finished":
                bucket["finished"] += 1
        st = getattr(r, "start_time", None)
        et = getattr(r, "end_time", None)
        if st and et and et >= st:
            durations.append(float(et - st))

    avg_duration_sec = round(sum(durations) / len(durations), 1) if durations else None
    daily_series = [
        {"date": d, "created": v["created"], "finished": v["finished"]}
        for d, v in sorted(daily_map.items())
    ]
    return {
        "duels_created": created_count,
        "duels_finished": finished_count,
        "duels_unfinished": unfinished_count,
        "center_count": center_count,
        "puzzle_count": puzzle_count,
        "unique_participants": len(participants),
        "avg_duration_sec": avg_duration_sec,
        "daily": daily_series,
        "note": "Данные сформированы по активным и сохранённым комнатам дуэлей (duel_rooms.json).",
    }


@app.get("/api/admin/usage-analytics")
def get_admin_usage_analytics(
    days: str = "30",
    teacher: Dict[str, Any] = Depends(check_strict_admin),
) -> Dict[str, Any]:
    data = db.get_geoatlas_usage_analytics(days=days)
    data["duels"] = _build_duel_analytics(days=days)
    return data


def _read_container_memory_metrics() -> Dict[str, Any]:
    """Reads container/cgroup or Linux /proc/meminfo metrics if available; never fabricates host metrics."""
    mem_total_mb = None
    mem_avail_mb = None
    try:
        if os.path.isfile("/proc/meminfo"):
            info = {}
            with open("/proc/meminfo", "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if ":" in line:
                        k, v = line.split(":", 1)
                        parts = v.strip().split()
                        if parts and parts[0].isdigit():
                            info[k.strip()] = int(parts[0])
            if "MemTotal" in info:
                mem_total_mb = round(info["MemTotal"] / 1024.0, 1)
            if "MemAvailable" in info:
                mem_avail_mb = round(info["MemAvailable"] / 1024.0, 1)
    except Exception:
        pass
    return {
        "container_mem_total_mb": mem_total_mb,
        "container_mem_available_mb": mem_avail_mb,
        "host_metrics_status": "Недоступно в текущей конфигурации",
        "host_metrics_note": "Метрики CPU и RAM физического хоста недоступны из изолированного контейнера и не имитируются.",
    }


def _collect_geodata_health_summary() -> Dict[str, Any]:
    archive = worldcover.archive_health()
    rostov_ok = os.path.isfile(os.path.join(BASE_DIR, "public", "maps", "rostov_passports.json"))
    krasnodar_ok = os.path.isfile(os.path.join(BASE_DIR, "public", "maps", "krasnodar_passports.json"))

    quality_status = "unknown"
    last_checked = None
    datasets_passed = 0
    datasets_total = 0
    try:
        cached = _load_cached_quality_report()
        if cached:
            s = cached.get("summary") or {}
            quality_status = str(s.get("overall_status") or "unknown")
            last_checked = cached.get("generated_at")
            datasets_passed = int(s.get("passed") or 0)
            datasets_total = int(s.get("total_datasets") or 0)
    except Exception:
        pass

    return {
        "geodata_available": rostov_ok and krasnodar_ok,
        "rostov_passports_ok": rostov_ok,
        "krasnodar_passports_ok": krasnodar_ok,
        "worldcover_mbtiles_ok": archive["ok"],
        "worldcover_mbtiles_size_mb": archive["size_mb"],
        "worldcover_mbtiles_reason": archive["reason"],
        "worldcover_regions": archive["regions"],
        "worldcover_years": archive["years"],
        "worldcover_archive_path": os.path.relpath(worldcover.TILE_DB, BASE_DIR),
        "quality_status": quality_status,
        "quality_report_delivery_status": "local_report" if last_checked else "not_available",
        "quality_report_note": "CI загружает отчёт как artifact; доставка в production не настроена и здесь не предполагается.",
        "last_quality_check": last_checked,
        "datasets_passed": datasets_passed,
        "datasets_total": datasets_total,
    }


@app.get("/api/admin/system-health")
def get_admin_system_health(
    run_quick_check: bool = False,
    teacher: Dict[str, Any] = Depends(check_strict_admin),
) -> Dict[str, Any]:
    from datetime import datetime
    msk = db._moscow_tz()
    checked_at_msk = datetime.now(msk).strftime("%Y-%m-%d %H:%M:%S")

    sqlite_info = db.get_sqlite_health_details(run_quick_check=run_quick_check)
    db_ok = sqlite_info["sqlite_ok"]
    geo_info = _collect_geodata_health_summary()

    try:
        backup = backup_service.backup_status(db.DB_FILE, run_check=run_quick_check)
    except (ValueError, OSError) as exc:
        logger.warning("Ошибка конфигурации каталога резервных копий: %s", exc)
        backup = {
            "verified": False,
            "count": 0,
            "latest_at": None,
            "integrity": "config_error",
            "restore_at": None,
            "items": [],
            "sha256": None,
            "maps_archive": None,
            "maps_verified": False,
            "error": "Некорректная конфигурация каталога резервных копий",
        }
    backups_configured = os.environ.get("GEOATLAS_BACKUP_SCHEDULE", "").strip().lower() == "daily"

    api_reqs = _http_metrics["api_requests"]
    avg_latency = round(_http_metrics["api_latency_sum_ms"] / api_reqs, 2) if api_reqs > 0 else 0.0
    error_summary = db.get_app_error_summary(hours=24, limit=15)
    route_perf = sorted(
        [
            {
                "route": r_path,
                "requests": m["count"],
                "avg_ms": round(m["latency_sum_ms"] / m["count"], 1) if m["count"] > 0 else 0.0,
                "max_ms": round(m["max_ms"], 1),
                "errors_4xx": m["errors_4xx"],
                "errors_5xx": m["errors_5xx"],
            }
            for r_path, m in _route_metrics.items()
        ],
        key=lambda x: -x["requests"],
    )[:15]
    import legal_store
    sys_res = _read_container_memory_metrics()
    started_at = _http_metrics["started_at"]
    git_commit = os.environ.get("GEOATLAS_GIT_COMMIT", "").strip()

    return {
        "checked_at_msk": checked_at_msk,
        "app_status": "ok" if db_ok else "degraded",
        "app_version": os.environ.get("GEOATLAS_APP_VERSION") or "3.9.0",
        "git_commit": git_commit if git_commit and git_commit != "unknown" else None,
        "image_build_date": os.environ.get("GEOATLAS_BUILD_DATE") or None,
        "app_started_at_msk": datetime.fromtimestamp(started_at, msk).strftime("%Y-%m-%d %H:%M:%S"),
        "uptime_seconds": max(0, int(time.time() - started_at)),
        "terrain_layers": {reg: terrain.available_layers(reg) for reg in terrain.REGIONS},
        "worldcover_available": (Path(BASE_DIR) / "public" / "maps" / "worldcover_tiles.mbtiles").is_file(),
        "lab_projects_count": db.get_lab_stats()["total_projects"],
        "smtp_configured": bool(os.environ.get("SMTP_HOST", "").strip()),
        "avg_api_response_ms": avg_latency,
        "api_requests_count": api_reqs,
        "http_4xx": _http_metrics["http_4xx"],
        "http_5xx": _http_metrics["http_5xx"],
        "sqlite_size_bytes": sqlite_info["sqlite_size_bytes"],
        "wal_size_bytes": sqlite_info["wal_size_bytes"],
        "sqlite_ok": db_ok,
        "sqlite_integrity": sqlite_info["sqlite_integrity"],
        "quick_check_executed": sqlite_info["quick_check_executed"],
        "sqlite_tables_count": sqlite_info["tables_count"],
        "sqlite_indexes_count": sqlite_info["indexes_count"],
        "sqlite_missing_tables": sqlite_info["missing_tables"],
        "geodata_available": geo_info["geodata_available"],
        "geodata": geo_info,
        "backups_configured": backups_configured,
        "backup_mechanism_status": "verified_copy" if backup["verified"] else "not_verified",
        "backups_detected": backup["count"],
        "latest_backup_at": backup["latest_at"],
        "backup_integrity_status": backup["integrity"],
        "last_restore_verified_at": backup["restore_at"],
        "backup_files": [b["name"] for b in backup["items"]],
        "backup_items": backup["items"],
        "backup_sha256": backup.get("sha256"),
        "backup_maps_archive": backup.get("maps_archive"),
        "backup_maps_verified": backup.get("maps_verified", False),
        "backup_status": "verified_copy" if backup["verified"] else ("found_unverified" if backup["count"] else "not_found"),
        "backup_note": (
            f"Проверена локальная копия ({backup['latest_at']}); расписание на хосте не подтверждено."
            if backup["verified"] else ("Копия обнаружена, но целостность или восстановление не подтверждены."
            if backup["count"] else "Резервное копирование не настроено или копии недоступны (файлы в каталоге backups не обнаружены).")
        ),
        "backup_plan": [
            "Настроить ежедневный запуск scripts/backup_sqlite.py через планировщик хоста; подробности в docs/operations.md.",
            "Хранить копии вне публичных ресурсов, вывозить их на отдельное хранилище и проверять восстановление.",
        ],
        "host_metrics_status": sys_res["host_metrics_status"],
        "host_metrics_note": sys_res["host_metrics_note"],
        "container_mem_total_mb": sys_res["container_mem_total_mb"],
        "container_mem_available_mb": sys_res["container_mem_available_mb"],
        "legal_readiness": legal_store.public_launch_readiness(),
        "errors_24h": error_summary,
        "route_perf": route_perf,
    }


@app.post("/api/admin/backups")
def create_admin_backup(teacher: Dict[str, Any] = Depends(check_strict_admin)) -> Dict[str, Any]:
    """Create a verified bundle; never restore over the live database."""
    try:
        days = int(os.environ.get("GEOATLAS_BACKUP_RETENTION_DAYS", "30"))
        result = backup_service.create_backup(db.DB_FILE, retention_days=days)
        status = backup_service.backup_status(db.DB_FILE, run_check=True)
        if not status["verified"]:
            raise RuntimeError("Backup verification failed")
    except (OSError, ValueError, RuntimeError) as exc:
        logger.exception("Administrative backup failed")
        raise HTTPException(status_code=500, detail="Не удалось создать проверенную резервную копию") from exc
    db.record_audit_event("backup_created", actor_role="admin", summary="Проверенная резервная копия создана")
    return {"status": "ok", "name": result.name, "created_at": status["latest_at"],
            "sha256": status["sha256"], "maps_archive": status["maps_archive"],
            "maps_verified": status["maps_verified"]}


@app.get("/api/admin/overview")
def get_admin_overview(
    teacher: Dict[str, Any] = Depends(check_strict_admin),
) -> Dict[str, Any]:
    """Consolidated Admin 2.0 overview reusing existing analytics, health, geodata, and audit sources."""
    from datetime import datetime
    msk = db._moscow_tz()
    now_msk = datetime.now(msk).strftime("%Y-%m-%d %H:%M:%S")

    u_stats = db.get_user_analytics_stats(days=30)
    l_stats = db.get_auth_login_analytics(days="30")
    usage = db.get_geoatlas_usage_analytics(days="all")
    duels = _build_duel_analytics(days="all")
    health = get_admin_system_health(run_quick_check=False, teacher=teacher)
    audit = db.get_audit_log(days="30", limit=8)

    ls = l_stats["summary"]
    lr = usage["learning"]
    mp = usage["maps"]
    prac = lr.get("practicum") or {}
    lab_stats = db.get_lab_stats()

    return {
        "generated_at_msk": now_msk,
        "users": {
            "total": u_stats["users"]["total"],
            "verified": u_stats["users"]["verified"],
            "unverified": u_stats["users"]["unverified"],
            "registrations_7d": u_stats["users"]["registrations_7d"],
            "registrations_30d": u_stats["users"]["registrations_30d"],
            "active_7d": u_stats["users"]["active_7d"],
            "active_30d": u_stats["users"]["active_30d"],
        },
        "activity": {
            "logins_today": next(
                (d["logins"] for d in (l_stats.get("daily") or []) if d["date"] == datetime.now(msk).strftime("%Y-%m-%d")),
                0,
            ),
            "unique_users_today": ls["today_unique_users"],
            "map_opens": mp["total_map_opens"],
            "passport_opens": mp["total_passport_opens"],
            "completed_tests": lr["completed_tests"],
            "practicum_attempts": prac.get("attempts", 0),
            "duels_finished": duels["duels_finished"],
            "duels_created": duels["duels_created"],
            "lab_projects_count": lab_stats.get("total_projects", 0),
            "lab_projects_7d": lab_stats.get("projects_7d", 0),
            "lab_users_count": lab_stats.get("unique_users", 0),
        },
        "system": {
            "checked_at_msk": health["checked_at_msk"],
            "app_status": health["app_status"],
            "app_version": health.get("app_version", "3.9.0"),
            "sqlite_ok": health["sqlite_ok"],
            "geodata_available": health["geodata_available"],
            "worldcover_mbtiles_ok": health["geodata"]["worldcover_mbtiles_ok"],
            "worldcover_available": health.get("worldcover_available", False),
            "terrain_layers": health.get("terrain_layers", {}),
            "quality_status": health["geodata"]["quality_status"],
            "last_quality_check": health["geodata"]["last_quality_check"],
            "errors_24h": health["errors_24h"]["total_errors"],
            "http_4xx": health.get("http_4xx", 0),
            "http_5xx": health["http_5xx"],
            "avg_api_response_ms": health.get("avg_api_response_ms", 0),
            "backups_configured": health["backups_configured"],
            "backup_status": health.get("backup_status"),
            "latest_backup_at": health.get("latest_backup_at"),
            "backup_integrity_status": health.get("backup_integrity_status"),
        },
        "recent_events": audit.get("events", []),
    }


@app.get("/api/admin/audit-log")
def get_admin_audit_log(
    event_type: str = "all",
    days: str = "30",
    limit: int = 100,
    category: str = "all",
    status: str = "all",
    search_id: str = "",
    page: int = 0,
    teacher: Dict[str, Any] = Depends(check_strict_admin),
) -> Dict[str, Any]:
    return db.get_audit_log(
        event_type=event_type,
        days=days,
        limit=limit,
        category=category,
        status=status,
        search_id=search_id,
        page=page,
    )


def _build_minimal_xlsx(rows: List[List[Any]]) -> bytes:
    """Builds a valid minimal .xlsx workbook in memory using stdlib zipfile + XML."""
    import xml.sax.saxutils as saxutils

    def _col_letter(idx: int) -> str:
        res = ""
        n = idx + 1
        while n > 0:
            n, rem = divmod(n - 1, 26)
            res = chr(65 + rem) + res
        return res

    sheet_rows_xml = []
    for r_idx, row in enumerate(rows, start=1):
        cells_xml = []
        for c_idx, val in enumerate(row):
            ref = f"{_col_letter(c_idx)}{r_idx}"
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                cells_xml.append(f'<c r="{ref}"><v>{val}</v></c>')
            else:
                esc = saxutils.escape("" if val is None else str(val))
                cells_xml.append(f'<c r="{ref}" t="inlineStr"><is><t>{esc}</t></is></c>')
        sheet_rows_xml.append(f'<row r="{r_idx}">{"".join(cells_xml)}</row>')

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(sheet_rows_xml)}</sheetData>'
        '</worksheet>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-officedocument.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '</Types>'
    )
    rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        '</Relationships>'
    )
    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        '<sheets><sheet name="GeoAtlas Analytics" sheetId="1" r:id="rId1"/></sheets>'
        '</workbook>'
    )
    wb_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '</Relationships>'
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels)
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels)
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return buf.getvalue()


@app.get("/api/admin/analytics-export")
def export_admin_analytics(
    format: str = "csv",
    days: str = "30",
    teacher: Dict[str, Any] = Depends(check_strict_admin),
) -> Response:
    from datetime import datetime
    msk = db._moscow_tz()
    generated_msk = datetime.now(msk).strftime("%Y-%m-%d %H:%M:%S МСК")
    period_label = "За всё время" if str(days).lower() == "all" else f"Последние {days} дн."

    u_stats = db.get_user_analytics_stats(days=30 if days == "all" else int(days) if days in ("7", "30", "90") else 30)
    l_stats = db.get_auth_login_analytics(days=days)
    usage = db.get_geoatlas_usage_analytics(days=days)
    duels = _build_duel_analytics(days=days)
    geo = _collect_geodata_health_summary()

    u = u_stats["users"]
    ls = l_stats["summary"]
    lr = usage["learning"]
    mp = usage["maps"]
    prac = lr.get("practicum") or {}
    d_stat = lr.get("dictionary") or {}

    def _val(v):
        return "Нет данных" if v is None else v

    rows: List[List[Any]] = [
        ["Метаданные", "Период отчёта", period_label, ""],
        ["Метаданные", "Дата формирования", generated_msk, "Europe/Moscow"],
        ["Категория", "Показатель", "Значение", "Единица измерения"],
        ["Пользователи", "Всего зарегистрировано", u["total"], "чел."],
        ["Пользователи", "Подтверждённые email", u["verified"], "чел."],
        ["Пользователи", "Неподтверждённые email", u["unverified"], "чел."],
        ["Пользователи", "Регистрации сегодня", u["registrations_today"], "чел."],
        ["Пользователи", "Регистрации за 7 дней", u["registrations_7d"], "чел."],
        ["Пользователи", "Регистрации за 30 дней", u["registrations_30d"], "чел."],
        ["Пользователи", "Активные за 7 / 30 дней", f"{u['active_7d']} / {u['active_30d']}", "чел."],
        ["Авторизации", "Всего успешных входов", ls["total_logins"], "входов"],
        ["Авторизации", "Уникальных пользователей", ls["unique_users"], "чел."],
        ["Авторизации", "Повторных входов", ls["repeat_logins"], "входов"],
        ["Авторизации", "DAU / WAU / MAU", f"{ls['dau']} / {ls['wau']} / {ls['mau']}", "чел."],
        ["Авторизации", "Возвращаемость", ls["returning_rate_pct"], "%"],
        ["Карты", "Открытий карт (телеметрия)", mp["total_map_opens"], "событий"],
        ["Карты", "Уникальных пользователей карт", mp.get("unique_map_users", 0), "чел."],
        ["Карты", "Открытий паспортов (телеметрия)", mp["total_passport_opens"], "событий"],
        ["Карты", "Переключений слоёв", mp["total_layer_toggles"], "событий"],
        ["Обучение", "Завершённых тестов", lr["completed_tests"], "тестов"],
        ["Обучение", "Средний балл тестов", _val(lr["avg_score"]), "баллы"],
        ["Обучение", "Процент правильных ответов в тестах", _val(lr["correct_answers_pct"]), "%"],
        ["Обучение", "Попыток практикума на карте", prac.get("attempts", 0), "попыток"],
        ["Обучение", "Верных ответов практикума", prac.get("correct", 0), "ответов"],
        ["Обучение", "Точность в практикуме", _val(prac.get("accuracy_pct")), "%"],
        ["Обучение", "Терминов в прогрессе словаря", d_stat.get("terms_tracked", 0), "терминов"],
        ["Обучение", "Карточек отмечено «Знаю» / «Повторить»", f"{d_stat.get('terms_known', 0)} / {d_stat.get('terms_repeat', 0)}", "карточек"],
        ["Дуэли", "Создано дуэлей", duels["duels_created"], "игр"],
        ["Дуэли", "Завершено дуэлей", duels["duels_finished"], "игр"],
        ["Дуэли", "Незавершённых дуэлей", duels.get("duels_unfinished", 0), "игр"],
        ["Дуэли", "Режим Center / Puzzle", f"{duels['center_count']} / {duels['puzzle_count']}", "игр"],
        ["Геоданные", "Статус качества геоданных", geo["quality_status"], "статус"],
        ["Геоданные", "Наборов прошло проверку", f"{geo['datasets_passed']} / {geo['datasets_total']}", "наборов"],
        ["Геоданные", "WorldCover MBTiles", "Доступен" if geo["worldcover_mbtiles_ok"] else "Отсутствует", "файл"],
    ]

    fmt = (format or "csv").strip().lower()
    if fmt == "xlsx":
        xlsx_bytes = _build_minimal_xlsx(rows)
        return Response(
            content=xlsx_bytes,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="geoatlas_analytics.xlsx"'},
        )

    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    for r in rows:
        writer.writerow(r)
    csv_bytes = ("\ufeff" + out.getvalue()).encode("utf-8")
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="geoatlas_analytics.csv"'},
    )


@app.get("/api/admin/login-analytics")
def get_admin_login_analytics(
    days: str = "30",
    date: Optional[str] = None,
    teacher: Dict[str, Any] = Depends(check_strict_admin),
) -> Dict[str, Any]:
    return db.get_auth_login_analytics(days=days, target_date=date)


@app.get("/api/admin/data-quality")
def get_admin_data_quality(
    check_remote: bool = False,
    teacher: Dict[str, Any] = Depends(check_strict_admin),
) -> Dict[str, Any]:
    try:
        gm = _import_geodata_monitor()
        report = gm.build_quality_report(check_remote=check_remote)
        report.setdefault("monitor_available", True)
        return report
    except Exception as exc:
        try:
            db.record_audit_event(
                "geodata_error",
                actor_role="system",
                summary=f"Ошибка проверки геоданных: {type(exc).__name__}",
                meta={"status": "error"},
            )
        except Exception:
            pass
        cached = _load_cached_quality_report()
        if cached is not None:
            cached["monitor_warning"] = f"Живая проверка недоступна ({type(exc).__name__}), показан сохранённый отчёт."
            return cached
        return {
            "generated_at": datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "check_remote": bool(check_remote),
            "monitor_available": False,
            "message": f"Модуль мониторинга геоданных (Data Monitor) недоступен ({type(exc).__name__}).",
            "summary": {
                "total_datasets": 0,
                "passed": 0,
                "warned": 0,
                "failed": 0,
                "stale": 0,
                "unknown": 0,
                "overall_status": "unavailable",
            },
            "datasets": [],
        }


@app.get("/api/data-sources")
def get_public_data_sources() -> Dict[str, Any]:
    try:
        gm = _import_geodata_monitor()
        return gm.get_public_sources_summary()
    except Exception as exc:
        cached = _load_cached_quality_report()
        if cached is not None:
            sources = [
                {
                    "name": ds.get("name"),
                    "region": ds.get("region"),
                    "source": ds.get("source"),
                    "license": ds.get("license"),
                    "updated_at": ds.get("generated_at") or ds.get("published_at") or ds.get("last_downloaded_at"),
                }
                for ds in cached.get("datasets", [])
                if ds.get("kind") in ("passport_json", "shapefile")
            ]
            return {"sources": sources}
        return {"sources": [], "monitor_available": False, "message": f"Data Monitor недоступен: {type(exc).__name__}"}


@app.get("/api/passports/demo")
def get_passport_demo_district() -> Dict[str, Any]:
    """Public demo slice (Azovsky district 60601000) from real rostov_passports.json for the homepage showcase."""
    passports_file = os.path.join(BASE_DIR, "public", "maps", "rostov_passports.json")
    if not os.path.exists(passports_file):
        raise HTTPException(status_code=404, detail="Демонстрационный набор паспортов не найден")
    try:
        payload = _load_cached_json_file(passports_file)
    except Exception as exc:
        logger.warning("Ошибка чтения демонстрационного набора паспортов: %s", exc)
        raise HTTPException(status_code=500, detail="Ошибка чтения демонстрационного набора паспортов")

    territories = payload.get("territories") or {}
    territory = territories.get("60601000") or next(iter(territories.values()), None)
    if not territory:
        raise HTTPException(status_code=404, detail="Территория для демонстрации не найдена")

    meta = payload.get("metadata") or {}
    return {
        "territory": territory,
        "metadata": {
            "dataset_version": meta.get("dataset_version"),
            "updated_at": meta.get("updated_at"),
            "license": meta.get("license"),
            "attribution": meta.get("attribution"),
            "indicators": meta.get("indicators"),
        },
    }

@app.get("/api/server-time")
def get_server_time() -> Dict[str, int]:
    return {"server_time": int(time.time() * 1000)}

@app.post("/api/exam/launch")
def launch_exam_session(req: LaunchSessionRequest, teacher: Dict[str, Any] = Depends(check_admin)) -> Dict[str, Any]:
    require_osm_pilot_enabled(req.mapUrl)
    require_osm_pilot_enabled(req.regionName)
    if not RUSSIA_MAP_ENABLED and (is_russia_map_target(req.mapUrl) or is_russia_map_target(req.regionName)):
        raise HTTPException(status_code=503, detail=_RUSSIA_UNAVAILABLE_MSG)
    region_for_map = {
        "rostov_quiz_map.html": "Ростовская область", "/map/rostov": "Ростовская область",
        "krasnodar_quiz_map.html": "Краснодарский край", "/map/krasnodar": "Краснодарский край",
        "russia_quiz_map.html": "Российская Федерация", "/map/russia": "Российская Федерация",
    }
    if req.mapUrl not in region_for_map or req.quizType not in ("exam_mixed", "districts", "river", "puzzle", "center", "neighbor"):
        raise HTTPException(status_code=400, detail="Недопустимая карта или режим")
    group = next((g for g in load_groups() if g.get("id") == req.groupId), None)
    if not group:
        raise HTTPException(status_code=404, detail="Учебная группа не найдена")
    teacher_id = teacher.get("teacher_id")
    if not is_dean_or_admin(teacher) and (not teacher_id or group.get("teacher_id") != teacher_id):
        raise HTTPException(status_code=403, detail="Группа не назначена преподавателю")
    if req.questionCount < 1 or req.questionCount > 100 or req.timeLimitMinutes < 1 or req.timeLimitMinutes > 180:
        raise HTTPException(status_code=400, detail="Недопустимое количество заданий или время")
    now_ms = int(time.time() * 1000)
    duration_ms = req.timeLimitMinutes * 60 * 1000
    sess_id = f"SES-SFEDU-{secrets.token_hex(12)}"
    session_data = {
        "sessionId": sess_id,
        "session_id": sess_id,
        "groupId": req.groupId,
        "group_id": req.groupId,
        "groupName": group["name"],
        "group_name": group["name"],
        "mapUrl": req.mapUrl,
        "map_url": req.mapUrl,
        "regionName": region_for_map[req.mapUrl],
        "region_name": region_for_map[req.mapUrl],
        "quizType": req.quizType,
        "quiz_type": req.quizType,
        "mode": req.quizType,
        "quizTypeName": req.quizTypeName,
        "quiz_type_name": req.quizTypeName,
        "questionCount": req.questionCount,
        "questions_count": req.questionCount,
        "timeLimitMinutes": req.timeLimitMinutes,
        "time_limit_minutes": req.timeLimitMinutes,
        "sessionStartedAt": now_ms,
        "started_at": now_ms,
        "durationMs": duration_ms,
        "duration_ms": duration_ms,
        "endTime": now_ms + duration_ms,
        "end_time": now_ms + duration_ms,
        "status": "active",
        "created_date": time.strftime("%d.%m.%Y %H:%M:%S"),
        "teacher_id": teacher_id,
        "teacher_name": teacher.get("full_name", teacher.get("username", "Преподаватель")),
        "organization": teacher.get("organization", "")
    }
    session_data["assessment_enabled"] = False
    try:
        db.create_exam_session(session_data)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"status": "ok", "session": session_data, "server_time": now_ms}

@app.get("/api/exam/active-session")
def get_active_exam_session(
    request: Request,
    session_id: Optional[str] = None,
    user: Dict[str, Any] = Depends(require_authenticated_user),
    teacher: Optional[Dict[str, Any]] = Depends(check_admin_optional),
) -> Dict[str, Any]:
    now_ms = int(time.time() * 1000)
    session = None
    if teacher:
        session = db.load_exam_session(session_id=session_id,
            teacher_id=None if is_dean_or_admin(teacher) else teacher.get("teacher_id"))
    else:
        student_email = auth_service.normalize_email(user.get("email", ""))
        for group in load_groups():
            assigned = any(
                auth_service.normalize_email(s.get("email", "")) == student_email for s in group.get("students", [])
            )
            if assigned:
                session = db.load_exam_session(session_id=session_id, group_id=group["id"])
                if session:
                    break
    if not session or (not RUSSIA_MAP_ENABLED and (is_russia_map_target(session.get("map_url")) or is_russia_map_target(session.get("region_name")))) or disabled_osm_pilot(session.get("map_url")) or disabled_osm_pilot(session.get("region_name")):
        return {"session": None, "current_server_time": now_ms, "remaining_seconds": 0}

    started = session.get("sessionStartedAt", 0) or session.get("started_at", 0)
    duration = session.get("durationMs", 0) or session.get("duration_ms", 0)
    remaining_sec = max(0, int((started + duration - now_ms) / 1000))

    session_copy = dict(session)
    session_copy["server_time"] = now_ms
    session_copy["remaining_seconds"] = remaining_sec
    return {"session": session_copy, "current_server_time": now_ms, "remaining_seconds": remaining_sec}

@app.post("/api/exam/stop")
def stop_exam_session(req: StopExamRequest, teacher: Dict[str, Any] = Depends(check_admin)) -> Dict[str, str]:
    if not db.stop_exam_session(req.session_id, None if is_dean_or_admin(teacher) else teacher.get("teacher_id")):
        raise HTTPException(status_code=403, detail="Сессия не активна или не принадлежит преподавателю")
    return {"status": "ok"}

@app.get("/admin", response_class=HTMLResponse, response_model=None)
@app.get("/admin.html", response_class=HTMLResponse, response_model=None)
def admin_panel(request: Request, credentials: Optional[HTTPBasicCredentials] = Depends(security_optional)):
    try:
        teacher = check_admin(request, credentials)
    except HTTPException as exc:
        if exc.status_code == 401 and not credentials:
            return _redirect_to_login(request)
        raise
    t_id = teacher.get("teacher_id")
    is_super = is_dean_or_admin(teacher)
    all_groups = load_groups()
    active_session = db.load_exam_session(teacher_id=None if is_super else t_id)
    all_teachers = [
        {key: value for key, value in record.items() if key != "password_hash"}
        for record in _get_cached_teachers()
        if is_super or record.get("teacher_id") == t_id
    ]

    results = teacher_visible_results(teacher)
    groups = teacher_visible_groups(teacher)
    
    teacher_session = None
    if active_session and (is_super or active_session.get("teacher_id") == t_id):
        teacher_session = active_session

    admin_path = os.path.join(os.path.dirname(__file__), "admin.html")
    if os.path.exists(admin_path):
        template = _read_cached_text_file(admin_path)
        results_json = _safe_inline_json(results)
        groups_json = _safe_inline_json(groups)
        session_json = _safe_inline_json(teacher_session)
        teacher_json = _safe_inline_json({key: value for key, value in teacher.items() if key != "password_hash"})
        all_teachers_json = _safe_inline_json(all_teachers)
        branding_data, _ = _get_cached_branding()
        branding_json = _safe_inline_json(branding_data)

        rendered = template.replace("__SERVER_RESULTS_JSON__", results_json)
        rendered = rendered.replace("__SERVER_GROUPS_JSON__", groups_json)
        rendered = rendered.replace("__SERVER_SESSION_JSON__", session_json)
        rendered = rendered.replace("__SERVER_TEACHER_JSON__", teacher_json)
        rendered = rendered.replace("__SERVER_ALL_TEACHERS_JSON__", all_teachers_json)
        rendered = rendered.replace("__SERVER_BRANDING_JSON__", branding_json)
        rendered = apply_feature_flags_to_html(rendered, RUSSIA_MAP_ENABLED)
        return HTMLResponse(content=rendered)

    total_tests = len(results)
    avg_accuracy = round(sum(r.get("accuracy", 0) for r in results) / total_tests, 1) if total_tests else 0
    return HTMLResponse(
        f"<h2>{html_lib.escape(str(teacher.get('organization', 'Институт наук о Земле ЮФУ')))}</h2>"
        f"<p>Преподаватель: {html_lib.escape(str(teacher.get('full_name', '')))}</p>"
        f"<p>Всего сдано тестов: {total_tests}, средняя точность: {avg_accuracy}%</p>"
    )

@app.get("/api/branding")
def get_branding_endpoint() -> Dict[str, Any]:
    branding, _ = _get_cached_branding()
    return branding

@app.post("/api/branding")
def update_branding_endpoint(payload: Dict[str, Any], teacher: Dict[str, Any] = Depends(check_admin)) -> Dict[str, Any]:
    if not is_dean_or_admin(teacher):
        raise HTTPException(status_code=403, detail="Недостаточно прав для изменения настроек платформы")
    db.save_branding_db(payload)
    _invalidate_branding_cache()
    db.record_audit_event(
        "branding_updated",
        actor_role=teacher.get("role", "admin"),
        summary="Обновлены настройки брендирования платформы",
        meta={"entity": "branding", "status": "success"},
    )
    branding, _ = _get_cached_branding()
    return {"status": "ok", "branding": branding}

@app.get("/api/student/dashboard")
def get_student_dashboard(
    email: Optional[str] = None,
    name: Optional[str] = None,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    # Security: students may only view their own progress (never trust client-supplied email/name)
    if user.get("role") == "student":
        if email and auth_service.normalize_email(email) != auth_service.normalize_email(user.get("email")):
            raise HTTPException(status_code=403, detail="Доступ к чужому учебному прогрессу запрещён")
        email = user.get("email")
        name = user.get("full_name") or name
    elif not email and user.get("email"):
        email = user.get("email")
        name = user.get("full_name") or name

    if email:
        require_student_data_access(user, email)

    clean_email = (email or "").strip().lower()
    uid = user.get("id")
    student_records = db.load_results(email=clean_email, user_id=uid if user.get("role") == "student" else None) if clean_email else []

    total_tests = len(student_records)
    avg_accuracy: Optional[int] = round(sum(int(r.get("accuracy", 0)) for r in student_records) / total_tests) if total_tests else None
    total_score = sum(int(r.get("score", 0)) for r in student_records)
    violations = sum(int(r.get("violations", 0)) for r in student_records)
    integrity = max(70, min(100, 100 - violations * 5)) if total_tests else 100
    result_categories = {
        "verified_exam": sum(r.get("verification_status") == "verified_exam" for r in student_records),
        "practice_unverified": sum(r.get("verification_status") == "practice_unverified" for r in student_records),
        "legacy_unverified": sum(r.get("verification_status") not in {"verified_exam", "practice_unverified"} for r in student_records),
    }

    mastery_threshold = 80

    def calc_region_mastery(region_key: str):
        matched = [
            r for r in student_records
            if r.get("region") == region_key
        ]
        cnt = len(matched)
        if cnt > 0:
            acc: Optional[int] = round(sum(int(m.get("accuracy", 0)) for m in matched) / cnt)
            best: Optional[int] = max(int(m.get("accuracy", 0)) for m in matched)
            r_status = "Освоено" if acc >= mastery_threshold else ("В процессе изучения" if acc >= 50 else "Требуется повторение")
            mastered = acc >= mastery_threshold
        else:
            acc = None
            best = None
            r_status = "Нет завершённых тестов"
            mastered = False
        return {
            "tests_count": cnt,
            "avg_accuracy": acc,
            "best_accuracy": best,
            "status": r_status,
            "mastered": mastered,
        }

    rostov_stats = calc_region_mastery("rostov")
    krasnodar_stats = calc_region_mastery("krasnodar")
    russia_stats = calc_region_mastery("russia")

    recent_history = list(reversed(student_records))[:8]
    practicum_summary = db.get_student_practice_summary(int(uid)) if uid else {
        "total_attempts": 0, "correct_count": 0, "accuracy": None, "by_type": {}, "recent_attempts": []
    }
    terms_summary = db.get_student_terms_progress(int(uid)) if uid else {
        "viewed_count": 0, "repeating_count": 0, "due_count": 0, "verified_count": 0, "items": {}
    }
    heatmap_data = db.get_student_mistakes_heatmap(
        clean_email,
        user_id=int(uid) if (uid and user.get("role") == "student") else None,
    )
    by_object = heatmap_data.get("by_object") or {}
    weak_spots = [
        {
            "name": obj_name,
            "errors": info["errors"],
            "total_attempts": info["total_attempts"],
            "accuracy": info["accuracy"],
            "has_valid_accuracy": info["has_valid_accuracy"],
            "last_date": info["last_date"],
            "type": info["type"],
            "term_slug": info.get("term_slug") or "",
        }
        for obj_name, info in sorted(by_object.items(), key=lambda x: (-x[1]["errors"], x[0]))[:6]
    ]

    recommendations: List[Dict[str, str]] = []
    if terms_summary.get("due_count", 0) > 0:
        recommendations.append({
            "kind": "flashcards",
            "title": f"Повторите карточки терминов ({terms_summary['due_count']} к повторению)",
            "reason": "На основании вашего расписания повторения в словаре.",
            "url": "/dictionary?mode=flashcards",
        })
    for ws in weak_spots[:2]:
        recommendations.append({
            "kind": "weak_spot",
            "title": f"Повторите объект «{ws['name']}» ({ws['errors']} ош.)",
            "reason": f"Зафиксированы ошибки в категории «{ws['type']}».",
            "url": f"/dictionary/{ws['term_slug']}" if ws.get("term_slug") else "/practicum",
        })
    if practicum_summary.get("total_attempts", 0) == 0:
        recommendations.append({
            "kind": "practicum",
            "title": "Выполните первое задание в «Практикуме на карте»",
            "reason": "Практические задания помогают закрепить понятия на реальных данных.",
            "url": "/practicum",
        })

    dashboard_regions: Dict[str, Any] = {
        "rostov": {"name": "Ростовская область", "tag": "Пилотный полигон ЮФО • 55 районов", "icon": "🌻", **rostov_stats},
        "krasnodar": {"name": "Краснодарский край", "tag": "Кубань и Черноморье • 44 округа", "icon": "🍇", **krasnodar_stats},
    }
    if RUSSIA_MAP_ENABLED:
        dashboard_regions["russia"] = {"name": "Российская Федерация", "tag": "Общероссийский срез • 89 субъектов", "icon": "🇷🇺", **russia_stats}

    return {
        "status": "ok",
        "student": {
            "name": name or (student_records[0].get("name") if student_records else "Студент"),
            "email": email or (student_records[0].get("email") if student_records else ""),
            "group": (student_records[0].get("group") if student_records else "Учебная группа"),
        },
        "stats": {
            "total_tests": total_tests,
            "avg_accuracy": avg_accuracy,
            "total_score": total_score,
            "violations": violations,
            "integrity": integrity,
            "result_categories": result_categories,
            "mastery_threshold_pct": mastery_threshold,
        },
        "practicum": practicum_summary,
        "terms": {k: v for k, v in terms_summary.items() if k != "items"},
        "weak_spots": weak_spots,
        "recommendations": recommendations,
        "regions": dashboard_regions,
        "recent_history": recent_history,
    }


@app.get("/api/student/heatmap")
def get_student_heatmap(
    email: Optional[str] = None,
    region: Optional[str] = None,
    user: Dict[str, Any] = Depends(require_authenticated_user),
) -> Dict[str, Any]:
    if user.get("role") == "student":
        if email and auth_service.normalize_email(email) != auth_service.normalize_email(user.get("email")):
            raise HTTPException(status_code=403, detail="Доступ к чужой статистике запрещён")
        email = user.get("email") or email
    if not email:
        raise HTTPException(status_code=400, detail="Параметр email обязателен")

    clean_email = email.strip().lower()
    if "@" not in clean_email:
        raise HTTPException(status_code=400, detail="Некорректный email")

    target_id = require_student_data_access(user, clean_email)

    try:
        heatmap_data = db.get_student_mistakes_heatmap(clean_email, region, user_id=target_id)

        by_object = heatmap_data.get("by_object", {})
        sorted_objects = sorted(by_object.items(), key=lambda x: (-x[1]["errors"], x[0]))
        top_problematic = [
            {
                "name": name,
                "errors": data["errors"],
                "accuracy": data["accuracy"],
                "has_valid_accuracy": data.get("has_valid_accuracy", False),
                "type": data["type"],
                "last_date": data["last_date"],
                "term_slug": data.get("term_slug", ""),
            }
            for name, data in sorted_objects[:5]
        ]

        mastered = [
            name for name, data in by_object.items()
            if data.get("has_valid_accuracy") and data.get("accuracy") is not None and data["accuracy"] >= 85 and (data.get("total_attempts") or 0) >= 2
        ]

        heatmap_data["top_problematic"] = top_problematic
        heatmap_data["mastered_count"] = len(mastered)
        heatmap_data["problematic_count"] = sum(
            1 for d in by_object.values()
            if (d.get("has_valid_accuracy") and d.get("accuracy") is not None and d["accuracy"] < 50)
            or (not d.get("has_valid_accuracy") and d["errors"] > 0)
        )

        return {"status": "ok", **heatmap_data}
    except Exception as e:
        logger.error("Ошибка /api/student/heatmap: %s", e)
        raise HTTPException(status_code=500, detail="Ошибка агрегации данных")

@app.get("/api/admin/results")
def get_admin_results(limit: int = 100, offset: int = 0,
                      teacher: Dict[str, Any] = Depends(check_admin)) -> List[Dict[str, Any]]:
    return teacher_visible_results(teacher, limit=limit, offset=offset)

@app.get("/admin/export-csv", response_class=PlainTextResponse, response_model=None)
def export_csv(teacher: Dict[str, Any] = Depends(check_admin)):
    t_id = teacher.get("teacher_id")
    is_super = is_dean_or_admin(teacher)
    results = teacher_visible_results(teacher)
    output = io.StringIO()
    output.write('\ufeff')
    writer = csv.writer(output, delimiter=';')
    writer.writerow([
        'Дата', 'ФИО студента', 'Email', 'Группа', 'Категория/Тема', 'Режим',
        'Статус сдачи', 'Статус проверки', 'Нарушений фокуса', 'Цифровой токен сдачи',
        'Баллы', 'Макс баллов', 'Успешность (%)', 'Затраченное время', 'ID Преподавателя'
    ])
    
    for r in results:
        is_exam = bool(r.get('is_exam', False))
        verification = r.get('verification_status') or 'legacy_unverified'
        status_text = 'Проверено сервером' if verification == 'verified_exam' else 'Непроверенный результат'
        writer.writerow([
            safe_csv_cell(r.get('date', '')),
            safe_csv_cell(r.get('name', 'Анонимно')),
            safe_csv_cell(r.get('email', '-')),
            safe_csv_cell(r.get('group', '-')),
            safe_csv_cell(r.get('quiz_type', 'Общий')),
            'Исторический контрольный срез' if is_exam else 'Практика',
            status_text,
            safe_csv_cell(verification),
            r.get('violations', 0),
            safe_csv_cell(r.get('exam_token', '-')),
            r.get('score', 0),
            r.get('max_score', 0),
            f"{r.get('accuracy', 0)}%",
            safe_csv_cell(r.get('time_spent', '-')),
            safe_csv_cell(r.get('teacher_id', t_id))
        ])
    response = PlainTextResponse(output.getvalue(), media_type="text/csv; charset=utf-8")
    safe_user = re.sub(r'[^A-Za-z0-9_.-]+', '_', str(teacher.get('username', 'export')))
    response.headers["Content-Disposition"] = f"attachment; filename=vedomost_{safe_user}.csv"
    return response

@app.get("/api/admin/export-moodle")
def export_moodle(
    format: str = "xml",
    teacher: Dict[str, Any] = Depends(check_admin)
) -> Response:
    is_super = is_dean_or_admin(teacher)
    t_id = teacher.get("teacher_id")
    results = teacher_visible_results(teacher, verification_status="verified_exam")
    if not results:
        raise HTTPException(status_code=409, detail="Нет результатов экзамена, проверенных сервером; экспорт оценок недоступен")

    if format.lower() == "json":
        lti_payload = {
            "https://purl.imsglobal.org/spec/lti-ags/scope/score": {
                "context": {
                    "id": "sfedu-geoatlas-2026",
                    "label": "Институт наук о Земле ЮФУ — Географический атлас",
                    "exported_by": teacher.get("full_name", "Преподаватель"),
                    "organization": teacher.get("organization", "ЮФУ"),
                    "department": teacher.get("department", "ИНоЗ ЮФУ"),
                    "is_executive_summary": is_super
                },
                "lineItem": {
                    "id": "https://moodle.sfedu.ru/mod/lti/service/lineitem/geoatlas-exam",
                    "label": "Контрольные срезы и практические работы GeoAtlas",
                    "scoreMaximum": 100
                },
                "scores": [
                    {
                        "userId": r.get("email", ""),
                        "userName": r.get("name", "Анонимный студент"),
                        "userGroup": r.get("group", ""),
                        "scoreGiven": int(r.get("accuracy", 0)),
                        "scoreMaximum": 100,
                        "pointsScored": int(r.get("score", 0)),
                        "pointsTotal": int(r.get("max_score", 0)),
                        "activityProgress": "Completed",
                        "gradingProgress": "FullyGraded",
                        "comment": f"GeoAtlas: {r.get('quiz_type', 'Тест')}, статус: {r.get('exam_status', 'Сдано')}, нарушений: {r.get('violations', 0)}",
                        "timestamp": r.get("date", "")
                    }
                    for r in results
                ]
            }
        }
        content = json.dumps(lti_payload, ensure_ascii=False, indent=2)
        response = PlainTextResponse(content, media_type="application/json; charset=utf-8")
        response.headers["Content-Disposition"] = "attachment; filename=moodle_lti_grades_sfedu.json"
        return response

    xml_lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<results xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">',
        '  <gradebook>',
        '    <generator>GeoAtlas B2B SaaS LMS Exporter</generator>',
        '    <institution>Южный федеральный университет (ЮФУ)</institution>',
        f'    <faculty>{xml_escape(str(teacher.get("organization", "Институт наук о Земле ЮФУ")))}</faculty>',
        f'    <teacher>{xml_escape(str(teacher.get("full_name", "Преподаватель")))}</teacher>',
        f'    <exported_at>{datetime.now().strftime("%d.%m.%Y %H:%M:%S")}</exported_at>',
        f'    <is_dean_summary>{str(is_super).lower()}</is_dean_summary>',
        '    <items>'
    ]

    for idx, r in enumerate(results, start=1):
        clean_email = xml_escape(str(r.get("email") or "student@sfedu.ru"))
        clean_name = xml_escape(str(r.get("name") or "Студент"))
        clean_group = xml_escape(str(r.get("group") or "-"))
        clean_type = xml_escape(str(r.get("quiz_type") or "Общий"))
        id_num = xml_escape(str((r.get("email") or "student@sfedu.ru").split("@")[0]))
        clean_status = xml_escape(str(r.get("exam_status", "Сдано")))
        clean_token = xml_escape(str(r.get("exam_token", "")))
        clean_date = xml_escape(str(r.get("date", "")))

        xml_lines.extend([
            f'      <result id="{idx}">',
            f'        <assignment id="geoatlas_exam_{idx}">{clean_type}</assignment>',
            '        <student>',
            f'          <email>{clean_email}</email>',
            f'          <idnumber>{id_num}</idnumber>',
            f'          <fullname>{clean_name}</fullname>',
            f'          <group>{clean_group}</group>',
            '        </student>',
            f'        <score>{r.get("score", 0)}</score>',
            f'        <maxscore>{r.get("max_score", 0)}</maxscore>',
            f'        <percentage>{r.get("accuracy", 0)}</percentage>',
            f'        <status>{clean_status}</status>',
            f'        <violations>{r.get("violations", 0)}</violations>',
            f'        <token>{clean_token}</token>',
            '        <feedback>Сдано в системе интерактивного геоатласа GeoAtlas ЮФУ</feedback>',
            f'        <timestamp>{clean_date}</timestamp>',
            '      </result>'
        ])

    xml_lines.extend([
        '    </items>',
        '  </gradebook>',
        '</results>'
    ])
    xml_content = "\n".join(xml_lines)
    response = PlainTextResponse(xml_content, media_type="application/xml; charset=utf-8")
    response.headers["Content-Disposition"] = "attachment; filename=moodle_grades_sfedu.xml"
    return response

REGION_DATA_CACHE: "collections.OrderedDict[str, Dict[str, Any]]" = collections.OrderedDict()
_REGION_DATA_CACHE_LOCK = threading.Lock()
_REGION_DATA_CACHE_MAX = 16

def find_map_file(filename_or_slug: str) -> Optional[str]:
    clean = str(filename_or_slug).strip().replace('/', os.sep).replace('\\', os.sep)
    basename = os.path.basename(clean)
    stem = basename.replace('_quiz_map.html', '').replace('.html', '')

    candidates = [
        clean,
        os.path.join("public", "maps", basename),
        os.path.join("public", "maps", f"{stem}_quiz_map.html"),
        f"{stem}_quiz_map.html",
        os.path.join("public", "maps", f"{stem}.html"),
        f"{stem}.html"
    ]
    for c in candidates:
        if c and os.path.exists(c) and os.path.isfile(c):
            return c
    return None

def get_region_data(region_key: str) -> Optional[Dict[str, Any]]:
    clean = region_key.lower().strip()
    clean = clean.replace('_meta.json', '').replace('_quiz_map.html', '').replace('.html', '').replace('.json', '').strip()
    with _REGION_DATA_CACHE_LOCK:
        cached = REGION_DATA_CACHE.get(clean)
        if cached is not None:
            REGION_DATA_CACHE.move_to_end(clean)
            return cached

    target_meta_file = None
    if os.path.exists(MAPS_DIR):
        meta_files = [f for f in os.listdir(MAPS_DIR) if f.lower().endswith('_meta.json')]
        for fname in meta_files:
            stem = fname[:-10].lower()
            if stem == clean:
                target_meta_file = os.path.join(MAPS_DIR, fname)
                clean = stem
                break
        if not target_meta_file:
            for fname in meta_files:
                stem = fname[:-10].lower()
                if clean in stem or stem in clean:
                    target_meta_file = os.path.join(MAPS_DIR, fname)
                    clean = stem
                    break

    if not target_meta_file or not os.path.exists(target_meta_file):
        direct_cand = os.path.join(MAPS_DIR, f"{clean}_meta.json")
        if os.path.exists(direct_cand):
            target_meta_file = direct_cand

    if not target_meta_file or not os.path.exists(target_meta_file):
        return None

    try:
        with open(target_meta_file, 'r', encoding='utf-8') as f:
            meta = json.load(f)

        data = {
            "status": "ok",
            "region": clean,
            "map_url": f"public/maps/{clean}_quiz_map.html",
            "bounds": meta.get("REGION_BOUNDS"),
            "districts": meta.get("EMBEDDED_DISTRICTS"),
            "centers": meta.get("EMBEDDED_CENTERS"),
            "neighbors": meta.get("EMBEDDED_NEIGHBORS"),
            "rivers": meta.get("EMBEDDED_RIVERS"),
            "puzzle_data": meta.get("EMBEDDED_PUZZLE_DATA"),
            "outline_geojson": meta.get("REGION_OUTLINE_GEOJSON"),
            "source_info": meta.get("SOURCE_INFO"),
            "REGION_BOUNDS": meta.get("REGION_BOUNDS"),
            "EMBEDDED_DISTRICTS": meta.get("EMBEDDED_DISTRICTS"),
            "EMBEDDED_CENTERS": meta.get("EMBEDDED_CENTERS"),
            "EMBEDDED_NEIGHBORS": meta.get("EMBEDDED_NEIGHBORS"),
            "EMBEDDED_RIVERS": meta.get("EMBEDDED_RIVERS"),
            "EMBEDDED_PUZZLE_DATA": meta.get("EMBEDDED_PUZZLE_DATA"),
            "REGION_OUTLINE_GEOJSON": meta.get("REGION_OUTLINE_GEOJSON")
        }
        with _REGION_DATA_CACHE_LOCK:
            REGION_DATA_CACHE[clean] = data
            REGION_DATA_CACHE.move_to_end(clean)
            while len(REGION_DATA_CACHE) > _REGION_DATA_CACHE_MAX:
                REGION_DATA_CACHE.popitem(last=False)
        return data
    except Exception as e:
        logger.warning("Ошибка чтения метаданных региона %s: %s", region_key, e)
        return None

@app.get("/api/region/{region_id}/data")
def api_region_data(region_id: str, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
    require_osm_pilot_enabled(region_id)
    if not RUSSIA_MAP_ENABLED and is_russia_map_target(region_id):
        raise HTTPException(status_code=503, detail=_RUSSIA_UNAVAILABLE_MSG)
    data = get_region_data(region_id)
    if data:
        return data
    raise HTTPException(status_code=404, detail=f"Регион '{region_id}' не найден")


@app.get("/api/region/{region_id}/puzzle")
def api_region_puzzle(region_id: str, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Response:
    """Return puzzle geometry only when a learner enters the puzzle mode."""
    require_osm_pilot_enabled(region_id)
    if not RUSSIA_MAP_ENABLED and is_russia_map_target(region_id):
        raise HTTPException(status_code=503, detail=_RUSSIA_UNAVAILABLE_MSG)
    data = get_region_data(region_id)
    if not data or data.get("region") != region_id.strip().lower():
        raise HTTPException(status_code=404, detail=f"Регион '{region_id}' не найден")
    return JSONResponse(
        content={"region": data["region"], "puzzle_data": data.get("puzzle_data") or [],
                 "outline_geojson": data.get("outline_geojson")},
        headers={"Cache-Control": "private, no-store"},
    )

REGIONS_INFO: Dict[str, Dict[str, Any]] = {
    "rostov": {
        "id": "rostov",
        "title": "Ростовская область",
        "center": [47.5, 40.5],
        "zoom": 8,
        "map_file": os.path.join("public", "maps", "rostov_quiz_map.html"),
        "geojson_file": "raion.shp",
        "is_rf": False,
        "aliases": ["rostov", "ростов", "ростовская", "ростовская область", "rnd", "ростов-на-дону"]
    },
    "krasnodar": {
        "id": "krasnodar",
        "title": "Краснодарский край",
        "center": [45.2, 39.0],
        "zoom": 8,
        "map_file": os.path.join("public", "maps", "krasnodar_quiz_map.html"),
        "geojson_file": "boundary-3857.shp",
        "is_rf": False,
        "aliases": ["krasnodar", "краснодар", "краснодарский", "краснодарский край", "кубань", "kuban"]
    },
    "russia": {
        "id": "russia",
        "title": "Российская Федерация",
        "center": [63.0, 95.0],
        "zoom": 3,
        "map_file": os.path.join("public", "maps", "russia_quiz_map.html"),
        "geojson_file": "gadm41_RUS_1.shp",
        "is_rf": True,
        "aliases": ["russia", "россия", "рф", "rf", "российская федерация", "rus"]
    }
}

def resolve_region_info(region_query: Optional[str] = None) -> Dict[str, Any]:
    if not region_query:
        return REGIONS_INFO["rostov"]
    require_osm_pilot_enabled(region_query)
    
    clean = str(region_query).lower().strip()
    clean = clean.replace("_quiz_map.html", "").replace(".html", "").replace("/", "").replace("\\", "").strip()

    for key, info in REGIONS_INFO.items():
        if clean == key or clean in info.get("aliases", []):
            return info

    candidate_file = find_map_file(f"{clean}_quiz_map.html") or find_map_file(clean)
    if candidate_file:
        title = clean.replace("_", " ").title()
        return {
            "id": clean,
            "title": title,
            "center": [55.75, 37.61],
            "zoom": 7,
            "map_file": candidate_file,
            "geojson_file": f"{clean}.geojson",
            "is_rf": False,
            "aliases": [clean]
        }

    raise HTTPException(status_code=404, detail=f"Регион '{region_query}' не найден")

@lru_cache(maxsize=8)
def _render_cached_dynamic_map_html(
    map_file: str,
    mtime_ns: int,
    size: int,
    region_id: str,
    title: str,
    center_lat: float,
    center_lng: float,
    zoom: int,
    web_map_url: str,
    geojson_file: str,
    is_rf: bool,
    css_ver: int,
    quiz_ver: int,
    branding_rev: int,
    russia_enabled: bool,
) -> str:
    html = _read_text_file_cached(map_file, mtime_ns, size)
    context_obj = {
        "region": region_id,
        "title": title,
        "center": [center_lat, center_lng],
        "zoom": zoom,
        "map_url": web_map_url,
        "geojson_file": geojson_file,
        "is_rf": is_rf,
    }
    context_json = _safe_inline_json(context_obj)

    esc_id = html_lib.escape(str(region_id), quote=True)
    esc_title = html_lib.escape(str(title), quote=True)
    esc_url = html_lib.escape(str(web_map_url), quote=True)
    body_attrs = (
        f'data-region="{esc_id}" '
        f'data-region-title="{esc_title}" '
        f'data-center-lat="{center_lat}" '
        f'data-center-lng="{center_lng}" '
        f'data-zoom="{zoom}" '
        f'data-map-url="{esc_url}"'
    )
    if "<body" in html:
        if 'data-region="' in html:
            html = re.sub(r'data-region="[^"]*"', lambda m: f'data-region="{esc_id}"', html, count=1)
            html = re.sub(r'data-region-title="[^"]*"', lambda m: f'data-region-title="{esc_title}"', html, count=1)
            html = re.sub(r'data-center-lat="[^"]*"', lambda m: f'data-center-lat="{center_lat}"', html, count=1)
            html = re.sub(r'data-center-lng="[^"]*"', lambda m: f'data-center-lng="{center_lng}"', html, count=1)
            html = re.sub(r'data-zoom="[^"]*"', lambda m: f'data-zoom="{zoom}"', html, count=1)
            html = re.sub(r'data-map-url="[^"]*"', lambda m: f'data-map-url="{esc_url}"', html, count=1)
        else:
            html = re.sub(r'<body([^>]*)>', lambda m: f'<body{m.group(1)} {body_attrs}>', html, count=1)

    context_script = f"""<script id="server-region-context" type="application/json">
{context_json}
</script>
<script>
window.SERVER_REGION_CONTEXT = {context_json};
window.currentRegionKey = {_safe_inline_json(region_id)};
window.currentRegionTitle = {_safe_inline_json(title)};
window.serverMapCenter = {_safe_inline_json([center_lat, center_lng])};
window.serverMapZoom = {int(zoom)};
</script>"""

    branding, _ = _get_cached_branding()
    safe_css = lambda val, default: val if isinstance(val, str) and re.fullmatch(r"#[0-9A-Fa-f]{3,8}", val.strip()) else default
    brand_primary = safe_css(branding.get("primary_color"), "#2563EB")
    brand_hover = safe_css(branding.get("primary_hover"), "#1D4ED8")
    brand_accent = safe_css(branding.get("accent_color"), "#7C3AED")
    brand_script = f"""<style id="server-branding-style">
:root {{
    --primary: {brand_primary};
    --primary-hover: {brand_hover};
    --accent: {brand_accent};
}}
.nav-top-btn,
#top-nav-panel a,
#top-nav-panel a:hover,
#top-nav-panel a:visited,
#top-nav-panel a:active {{
    text-decoration: none !important;
}}
</style>
<script id="server-branding-context">
window.GEOATLAS_BRANDING = {_safe_inline_json(branding)};
</script>"""

    html = re.sub(r'<script id="server-region-context"[^>]*>[\s\S]*?</script>\s*<script>[\s\S]*?window\.SERVER_REGION_CONTEXT[\s\S]*?</script>', '', html)
    html = re.sub(r'<style id="server-branding-style">[\s\S]*?</style>\s*<script id="server-branding-context">[\s\S]*?</script>', '', html)

    # Переписываем устаревшие прямые ссылки Carto с ключом на серверный прокси (без утечки CARTO_KEY в HTML)
    html = re.sub(
        r'https://(?:[a-d]\.|[a-z]+\.)?basemaps\.cartocdn\.com/rastertiles/(voyager|dark_all|light_all)/\{z\}/\{x\}/\{y\}\.png(?:\?key=[^"\'\s]+)?',
        r'/tiles/carto/\1/{z}/{x}/{y}.png',
        html
    )
    # Обеспечиваем стартовое раскрытое состояние для ПК (адаптивность регулируется JS)
    html = re.sub(
        r'("position"\s*:\s*"bottomleft"\s*,\s*)"collapsed"\s*:\s*true',
        r'\1"collapsed": false',
        html
    )
    html = re.sub(
        r'href=["\']/public/map\.css(?:\?v=[^"\']*)?["\']',
        f'href="/public/map.css?v={css_ver}"',
        html
    )

    inline_quiz_marker = "var _root = typeof window !== 'undefined'"
    marker_idx = html.find(inline_quiz_marker)
    if marker_idx != -1:
        end_script_idx = html.find("</script>", marker_idx)
        if end_script_idx != -1:
            html = (
                html[:marker_idx]
                + f'</script>\n<script src="/quiz.js?v={quiz_ver}"></script>'
                + html[end_script_idx + len("</script>"):]
            )

    full_injected = f"{brand_script}\n{context_script}"

    if "<body" in html:
        html = re.sub(r'(<body[^>]*>)', lambda m: f'{m.group(1)}\n{full_injected}', html, count=1)
    elif "</head>" in html:
        html = html.replace("</head>", f"{full_injected}\n</head>", 1)
    else:
        html = f"{full_injected}\n{html}"

    return apply_feature_flags_to_html(html, russia_enabled)


def render_dynamic_map_response(region_query: Optional[str] = None) -> HTMLResponse:
    require_osm_pilot_enabled(region_query)
    if not RUSSIA_MAP_ENABLED and is_russia_map_target(region_query):
        return render_russia_unavailable_page(status_code=503)
    if region_query and re.fullmatch(r"map-[0-9a-f]{32}", str(region_query)):
        try:
            map_manager.get_by_slug(str(region_query))
        except map_manager.MapError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
        page = os.path.join(BASE_DIR, "user_map.html")
        return HTMLResponse(_read_cached_text_file(page), headers={"Cache-Control": "private, no-store"})
    info = resolve_region_info(region_query)
    if not RUSSIA_MAP_ENABLED and (info.get("is_rf") or info.get("id") == "russia"):
        return render_russia_unavailable_page(status_code=503)
    map_file = find_map_file(info.get("map_file", ""))
    if not map_file or not os.path.exists(map_file):
        return HTMLResponse(
            "<h2>Карта еще не сгенерирована. Запустите 'python main.py' локально.</h2>",
            status_code=503
        )

    web_map_url = info.get("map_file", "").replace("\\", "/")
    if "public/maps/" in web_map_url:
        web_map_url = "/public/maps/" + web_map_url.split("public/maps/")[-1]
    elif not web_map_url.startswith("/") and web_map_url:
        web_map_url = "/" + web_map_url

    map_css_path = os.path.join(BASE_DIR, "public", "map.css")
    css_ver = int(os.path.getmtime(map_css_path)) if os.path.exists(map_css_path) else 1
    quiz_js_path = os.path.join(BASE_DIR, "quiz.js")
    quiz_ver = int(os.path.getmtime(quiz_js_path)) if os.path.exists(quiz_js_path) else 1
    _, branding_rev = _get_cached_branding()

    try:
        st = os.stat(map_file)
        center = info["center"]
        html = _render_cached_dynamic_map_html(
            map_file,
            st.st_mtime_ns,
            st.st_size,
            str(info["id"]),
            str(info["title"]),
            float(center[0]),
            float(center[1]),
            int(info["zoom"]),
            web_map_url,
            str(info.get("geojson_file", "")),
            bool(info.get("is_rf", False)),
            css_ver,
            quiz_ver,
            branding_rev,
            bool(RUSSIA_MAP_ENABLED),
        )
    except Exception as e:
        logger.error("Ошибка чтения карты %s: %s", map_file, e)
        raise HTTPException(status_code=500, detail="Ошибка чтения файла карты")

    return HTMLResponse(content=html, media_type="text/html")

@app.post("/api/upload-map")
async def upload_map(
    file: UploadFile = File(...),
    region_name: str = Form(...),
    map_id: Optional[str] = Form(None),
    admin: Dict[str, Any] = Depends(check_strict_admin),
) -> Dict[str, Any]:
    """Start a private draft; upload alone never publishes a region."""
    try:
        content = await file.read(map_manager.MAX_UPLOAD + 1)
        return await run_in_threadpool(map_manager.create_draft, content, file.filename or "", region_name, map_id=map_id)
    except map_manager.MapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.get("/api/admin/user-maps")
def admin_user_maps(admin: Dict[str, Any] = Depends(check_strict_admin)) -> Dict[str, Any]:
    import hydrology_runtime
    import sentinel_runtime
    try:
        hydro_regions = hydrology_runtime.catalog().get("regions", {})
    except (OSError, ValueError, KeyError):
        hydro_regions = {}
    def bundled_capabilities(key: str) -> Dict[str, bool]:
        try:
            terrain_ready = terrain.metadata(key) is not None
        except (OSError, ValueError, KeyError):
            terrain_ready = False
        satellite_ready = False
        for period in sentinel_runtime.MANIFEST["regions"].get(key, {}):
            try:
                satellite_ready |= sentinel_runtime.available(key, period)
            except (OSError, ValueError, KeyError):
                continue
        return {"map": True, "practicum": True, "laboratory": True, "statistics": True,
                "terrain": terrain_ready, "satellite": satellite_ready,
                "hydrology": bool(hydro_regions.get(key, {}).get("available"))}
    return {"builtin": [
        {"id": key, "title": REGIONS_INFO[key]["title"], "status": "published", "kind": "builtin",
         "capabilities": bundled_capabilities(key)}
        for key in ("rostov", "krasnodar")],
        "imported": map_manager.list_maps()}


@app.get("/api/admin/user-maps/{map_id}")
def admin_user_map(map_id: str, admin: Dict[str, Any] = Depends(check_strict_admin)) -> Dict[str, Any]:
    try:
        return map_manager.get_map(map_id, fields=True)
    except map_manager.MapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.patch("/api/admin/user-maps/{map_id}/versions/{version}/configure")
def admin_configure_user_map(map_id: str, version: int, values: Dict[str, Any],
                             admin: Dict[str, Any] = Depends(check_strict_admin)) -> Dict[str, Any]:
    try:
        return map_manager.configure(map_id, version, values)
    except map_manager.MapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.get("/api/admin/user-maps/{map_id}/versions/{version}/preview")
def admin_preview_user_map(map_id: str, version: int,
                           admin: Dict[str, Any] = Depends(check_strict_admin)) -> Dict[str, Any]:
    try:
        return map_manager.preview(map_id, version)
    except map_manager.MapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.post("/api/admin/user-maps/{map_id}/versions/{version}/verify")
def admin_verify_user_map(map_id: str, version: int,
                          admin: Dict[str, Any] = Depends(check_strict_admin)) -> Dict[str, Any]:
    try:
        return map_manager.verify(map_id, version)
    except map_manager.MapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.post("/api/admin/user-maps/{map_id}/versions/{version}/publish")
def admin_publish_user_map(map_id: str, version: int,
                           admin: Dict[str, Any] = Depends(check_strict_admin)) -> Dict[str, Any]:
    try:
        return map_manager.publish(map_id, version)
    except map_manager.MapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.post("/api/admin/user-maps/{map_id}/visibility")
def admin_user_map_visibility(map_id: str, values: Dict[str, Any],
                              admin: Dict[str, Any] = Depends(check_strict_admin)) -> Dict[str, Any]:
    try:
        return map_manager.set_visibility(map_id, str(values.get("status") or ""))
    except map_manager.MapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.patch("/api/admin/user-maps/{map_id}/metadata")
def admin_user_map_metadata(map_id: str, values: Dict[str, Any],
                            admin: Dict[str, Any] = Depends(check_strict_admin)) -> Dict[str, Any]:
    try:
        return map_manager.update_metadata(map_id, values)
    except map_manager.MapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.delete("/api/admin/user-maps/{map_id}")
def admin_delete_user_map(map_id: str, admin: Dict[str, Any] = Depends(check_strict_admin)) -> Dict[str, str]:
    try:
        map_manager.delete(map_id)
        return {"status": "ok"}
    except map_manager.MapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.get("/api/user-maps")
def public_user_maps() -> Dict[str, Any]:
    return {"regions": map_manager.list_maps(published_only=True)}


@app.get("/api/user-maps/{slug}")
def public_user_map(slug: str, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
    try:
        return map_manager.get_by_slug(slug)
    except map_manager.MapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


@app.get("/api/user-maps/{slug}/geometry")
def public_user_map_geometry(slug: str, v: Optional[int] = None,
                             user: Dict[str, Any] = Depends(require_authenticated_user)) -> FileResponse:
    try:
        item = map_manager.get_by_slug(slug)
        if v is not None and v != item["current_version"]:
            raise map_manager.MapError("Версия карты не опубликована", 404)
        path, details = map_manager.geometry_path(item["id"], item["current_version"])
        return FileResponse(path, media_type="application/geo+json", headers={
            "ETag": f'"{details["sha256"]}"', "Cache-Control": "private, max-age=3600"})
    except map_manager.MapError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


def _norm_ws_search(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower().replace("ё", "е"))


def _geom_centroid_and_bbox(geom_dict: Dict[str, Any]) -> Tuple[Optional[float], Optional[float], Optional[List[float]]]:
    try:
        from shapely.geometry import shape
        shp = shape(geom_dict)
        if shp.is_empty:
            return None, None, None
        w, s, e, n = [round(float(x), 5) for x in shp.bounds]
        c = shp.centroid
        return round(float(c.y), 5), round(float(c.x), 5), [w, s, e, n]
    except Exception:
        return None, None, None


@lru_cache(maxsize=4)
def _build_builtin_search_index(region: str, pass_mtime: int, meta_mtime: int) -> List[Dict[str, Any]]:
    import lab_engine
    bundle = _load_analytics_region_bundle(region)
    meta_path = os.path.join(BASE_DIR, "public", "maps", f"{region}_meta.json")
    with open(meta_path, "r", encoding="utf-8") as f:
        meta_data = json.load(f)
    region_title = REGIONS_INFO.get(region, {}).get("title", region)
    territories = bundle["territories"]
    caps = {
        "passport": True, "analytics": True, "laboratory": True,
        "terrain3d": True, "studio": True, "timeline": True,
    }
    items: List[Dict[str, Any]] = []
    center_name_to_oktmo: Dict[str, str] = {}

    for feat in bundle["features"]:
        if feat.get("geometry_error") or not feat.get("oktmo"):
            continue
        ok = feat["oktmo"]
        t = territories.get(ok) or {}
        lat, lon, bbox = _geom_centroid_and_bbox(feat["geojson"])
        if lat is None or lon is None:
            continue
        cname = str(feat.get("center") or "").strip()
        if cname:
            c_base = _norm_ws_search(cname.split("(")[0])
            if c_base:
                center_name_to_oktmo[c_base] = ok
        pop = (t.get("indicators") or {}).get("population_avg") or {}
        metrics: Dict[str, Any] = {}
        if t.get("area_km2") is not None:
            metrics["area_km2"] = t["area_km2"]
        if pop.get("latest_value") is not None:
            metrics["population"] = pop["latest_value"]
            metrics["population_year"] = pop.get("latest_year")
        if cname:
            metrics["admin_center"] = cname
        name = str(t.get("name") or feat.get("name") or "").strip()
        items.append({
            "id": ok,
            "oktmo": ok,
            "name": name,
            "region": region,
            "region_title": region_title,
            "type": "municipality",
            "type_label": str(t.get("type") or "Муниципальное образование"),
            "lat": lat,
            "lon": lon,
            "bbox": bbox,
            "metrics": metrics,
            "source": "БДМО Росстата · OpenStreetMap (ODbL 1.0)",
            "capabilities": caps,
            "_norm": _norm_ws_search(name),
            "_prio": 0,
        })

    for idx, c in enumerate(meta_data.get("EMBEDDED_CENTERS") or []):
        cname = str(c.get("name") or "").strip()
        lat, lon = c.get("lat"), c.get("lon")
        if not cname or lat is None or lon is None:
            continue
        cnorm = _norm_ws_search(cname)
        ok = center_name_to_oktmo.get(cnorm, "")
        items.append({
            "id": f"center:{region}:{idx}",
            "oktmo": ok,
            "name": cname,
            "region": region,
            "region_title": region_title,
            "type": "admin_center",
            "type_label": str(c.get("status") or "Административный центр"),
            "lat": round(float(lat), 5),
            "lon": round(float(lon), 5),
            "bbox": None,
            "metrics": {"status": str(c.get("status") or "Административный центр")},
            "source": "OpenStreetMap (ODbL 1.0)",
            "capabilities": {**caps, "passport": bool(ok), "analytics": bool(ok), "terrain3d": bool(ok)},
            "_norm": cnorm,
            "_prio": 1,
        })

    try:
        settlements = lab_engine.load_settlements(region)
    except Exception:
        settlements = []
    for idx, s in enumerate(settlements):
        sname = str(s.get("name") or "").strip()
        lat, lon = s.get("lat"), s.get("lon")
        if not sname or lat is None or lon is None:
            continue
        raw_ok = "".join(ch for ch in str(s.get("oktmo") or "") if ch.isdigit())[:8]
        ok = raw_ok if raw_ok in territories else ""
        items.append({
            "id": f"stl:{region}:{idx}",
            "oktmo": ok,
            "name": sname,
            "region": region,
            "region_title": region_title,
            "type": "settlement",
            "type_label": "Населённый пункт",
            "lat": round(float(lat), 5),
            "lon": round(float(lon), 5),
            "bbox": None,
            "metrics": {"place": str(s.get("place") or "")},
            "source": "OpenStreetMap (ODbL 1.0)",
            "capabilities": {**caps, "passport": bool(ok), "analytics": bool(ok), "terrain3d": bool(ok)},
            "_norm": _norm_ws_search(sname),
            "_prio": 3,
        })
    return items


@app.get("/api/map-workspace/search")
def search_map_workspace(request: Request, region: str = "rostov", q: str = "", limit: int = 12) -> Dict[str, Any]:
    reg = (region or "rostov").strip().lower()
    nq = _norm_ws_search(q)
    max_items = max(1, min(int(limit or 12), 25))

    if reg in ("rostov", "krasnodar"):
        pass_path = os.path.join(BASE_DIR, "public", "maps", f"{reg}_passports.json")
        meta_path = os.path.join(BASE_DIR, "public", "maps", f"{reg}_meta.json")
        if not os.path.isfile(pass_path) or not os.path.isfile(meta_path):
            raise HTTPException(status_code=404, detail="Данные региона не найдены")
        candidates = _build_builtin_search_index(
            reg, os.stat(pass_path).st_mtime_ns, os.stat(meta_path).st_mtime_ns
        )
    elif reg.startswith("map-"):
        require_authenticated_user(request)
        try:
            item = map_manager.get_by_slug(reg)
            gpath, details = map_manager.geometry_path(item["id"], item["current_version"])
            gj = json.loads(gpath.read_text(encoding="utf-8"))
        except map_manager.MapError as exc:
            raise HTTPException(status_code=exc.status, detail=str(exc)) from exc
        um_caps = {
            "passport": False, "analytics": False, "laboratory": False,
            "terrain3d": False, "studio": False, "timeline": False,
        }
        candidates = []
        for idx, feat in enumerate(gj.get("features") or []):
            props = feat.get("properties") or {}
            fname = str(props.get("name") or f"Объект {idx + 1}").strip()
            fid = str(props.get("id") or "").strip()
            lat, lon, bbox = _geom_centroid_and_bbox(feat.get("geometry") or {})
            if lat is None or lon is None:
                continue
            candidates.append({
                "id": fid or str(idx),
                "oktmo": "",
                "name": fname,
                "region": reg,
                "region_title": details["title"],
                "type": "imported_object",
                "type_label": "Объект импортированной карты",
                "lat": lat,
                "lon": lon,
                "bbox": bbox,
                "metrics": {
                    "object_id": fid,
                    "source": details["source"],
                    "license": details["license"],
                },
                "source": details["source"],
                "capabilities": um_caps,
                "_norm": _norm_ws_search(f"{fname} {fid}"),
                "_prio": 2,
            })
    else:
        raise HTTPException(status_code=400, detail="Неизвестный регион для поиска")

    matches: List[Tuple[int, int, str, Dict[str, Any]]] = []
    for entry in candidates:
        en = entry["_norm"]
        if not nq:
            if entry["type"] in ("municipality", "imported_object"):
                matches.append((1, entry["_prio"], en, entry))
            continue
        if en == nq or _norm_ws_search(entry["name"]) == nq:
            rank = 0
        elif _norm_ws_search(entry["name"]).startswith(nq):
            rank = 1
        elif nq in en or (entry.get("oktmo") and nq in entry["oktmo"]):
            rank = 2
        else:
            continue
        matches.append((rank, entry["_prio"], en, entry))

    matches.sort(key=lambda r: (r[0], r[1], r[2]))
    results = [{k: v for k, v in item.items() if not k.startswith("_")} for _, _, _, item in matches[:max_items]]
    return {"region": reg, "query": q.strip(), "results": results}


@app.get("/api/maps")
def get_maps_list(user: Dict[str, Any] = Depends(require_authenticated_user)) -> List[Dict[str, Any]]:
    if not os.path.exists(MAPS_DIR):
        return []

    maps_list = []
    for fname in os.listdir(MAPS_DIR):
        if not fname.lower().endswith(".html"):
            continue
        if not RUSSIA_MAP_ENABLED and is_russia_map_target(fname):
            continue
        if disabled_osm_pilot(fname):
            continue
        filepath = os.path.join(MAPS_DIR, fname)
        if not os.path.isfile(filepath):
            continue

        try:
            stat = os.stat(filepath)
            size_bytes = stat.st_size
            ts = stat.st_mtime if stat.st_mtime > 0 else stat.st_ctime

            if size_bytes >= 1024 * 1024:
                size_str = f"{size_bytes / (1024 * 1024):.2f} МБ"
            elif size_bytes >= 1024:
                size_str = f"{size_bytes / 1024:.1f} КБ"
            else:
                size_str = f"{size_bytes} Б"

            created_str = datetime.fromtimestamp(ts).strftime("%d.%m.%Y %H:%M")

            maps_list.append({
                "name": fname,
                "filename": fname,
                "size": size_bytes,
                "size_formatted": size_str,
                "created_at": created_str,
                "date": created_str,
                "timestamp": ts,
                "url": f"/public/maps/{fname}"
            })
        except Exception:
            continue

    maps_list.sort(key=lambda x: x["timestamp"], reverse=True)
    return maps_list

@app.delete("/api/maps/{filename}")
def delete_map(
    filename: str,
    admin: Dict[str, Any] = Depends(check_strict_admin)
) -> Dict[str, Any]:
    raise HTTPException(status_code=410, detail="Удаление файлов карт отключено. Используйте Map Manager для черновиков и скрытия опубликованных карт")

@app.get("/", response_model=None)
def get_index(request: Request, region: Optional[str] = None):
    if region:
        if get_optional_current_user(request) is None:
            return _redirect_to_login(request)
        return render_dynamic_map_response(region)
    return render_index_page(request, increment_visits=True)

@app.get("/api/stats/visits")
def api_get_site_visits() -> JSONResponse:
    """Returns total site home-page opening count without storing user-identifying data."""
    visits = db.get_site_stat("site_visits")
    return JSONResponse(
        content={
            "status": "ok",
            "visits": visits,
            "label": "Посещений сайта",
            "metric": "home_page_loads",
        },
        headers={"Cache-Control": "no-store, no-cache, must-revalidate"},
    )


@app.get("/api/stats/overview")
def api_get_public_overview() -> Dict[str, int]:
    """Counts public material that is actually present and enabled."""
    regions = ["rostov", "krasnodar"] + (["russia"] if RUSSIA_MAP_ENABLED else [])
    map_count = sum(os.path.isfile(os.path.join(MAPS_DIR, f"{region}_quiz_map.html")) for region in regions)
    passport_count = 0
    for region in ("rostov", "krasnodar"):
        path = os.path.join(MAPS_DIR, f"{region}_passports.json")
        if os.path.isfile(path):
            with open(path, "r", encoding="utf-8") as file:
                passport_count += len((json.load(file).get("territories") or {}))
    dictionary_path = os.path.join(BASE_DIR, "public", "dictionary.json")
    with open(dictionary_path, "r", encoding="utf-8") as file:
        term_count = len(json.load(file).get("terms") or [])
    return {"available_maps": map_count, "municipal_passports": passport_count, "dictionary_terms": term_count}

@app.get("/map", response_model=None)
def get_map_query(request: Request, region: Optional[str] = "rostov"):
    if get_optional_current_user(request) is None:
        return _redirect_to_login(request)
    return render_dynamic_map_response(region)

@app.get("/map/{region}", response_model=None)
@app.get("/region/{region}", response_model=None)
def get_region_path(region: str, request: Request):
    if get_optional_current_user(request) is None:
        return _redirect_to_login(request)
    return render_dynamic_map_response(region)

@app.get("/api/region/context", response_model=None)
def api_get_region_context(region: Optional[str] = "rostov", user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
    require_osm_pilot_enabled(region)
    if not RUSSIA_MAP_ENABLED and is_russia_map_target(region):
        raise HTTPException(status_code=503, detail=_RUSSIA_UNAVAILABLE_MSG)
    info = resolve_region_info(region)
    if not RUSSIA_MAP_ENABLED and (info.get("is_rf") or info.get("id") == "russia"):
        raise HTTPException(status_code=503, detail=_RUSSIA_UNAVAILABLE_MSG)
    return {"status": "ok", "context": info}

@app.get("/api/region/{region_id}/context", response_model=None)
def api_get_region_context_by_id(region_id: str, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
    return api_get_region_context(region_id, user)

@app.get("/quiz.js", response_model=None)
def get_quiz_js():
    if os.path.exists("quiz.js"):
        return FileResponse("quiz.js", media_type="application/javascript")
    raise HTTPException(status_code=404, detail="quiz.js не найден")

@app.get("/sw.js", response_model=None)
def get_service_worker():
    sw_file = os.path.join(BASE_DIR, "sw.js")
    if os.path.exists(sw_file):
        return FileResponse(
            sw_file,
            media_type="application/javascript",
            headers={
                "Service-Worker-Allowed": "/",
                "Cache-Control": "no-cache"
            }
        )
    raise HTTPException(status_code=404, detail="sw.js не найден")

# Duel multiplayer (WebSockets & REST polling)

_DUEL_MODE_ALIASES = {
    "center": "center",
    "centers": "center",
    "райцентры": "center",
    "puzzle": "puzzle",
    "пазл": "puzzle",
}


def normalize_duel_mode(raw_mode: Optional[str]) -> str:
    """Normalizes and validates a duel mode name without silently overwriting invalid modes."""
    key = str(raw_mode or "center").strip().lower()
    if key in _DUEL_MODE_ALIASES:
        return _DUEL_MODE_ALIASES[key]
    raise HTTPException(status_code=400, detail=f"Неподдерживаемый режим дуэли: '{raw_mode}'")


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_r = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon / 2) ** 2
    )
    return earth_r * 2 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))


def _score_center_distance(distance_km: float) -> int:
    if distance_km <= 15.0:
        return 3
    if distance_km <= 40.0:
        return 2
    if distance_km <= 100.0:
        return 1
    return 0


def require_duel_identity(user: Dict[str, Any]) -> int:
    if not isinstance(user.get("id"), int):
        raise HTTPException(status_code=403, detail="Для дуэли требуется вход через личную учётную запись")
    return int(user["id"])


def require_duel_player(room: "DuelRoom", user: Dict[str, Any], player_id: Optional[str] = None) -> "DuelPlayer":
    owner_id = require_duel_identity(user)
    player = room.players.get(player_id) if player_id else next(
        (p for p in room.players.values() if p.owner_user_id == owner_id), None
    )
    if not player or player.owner_user_id != owner_id:
        raise HTTPException(status_code=403, detail="Вы не участник этой дуэли")
    return player


class DuelPlayer:
    def __init__(self, player_id: str, name: str, group: str = "", email: str = "", is_host: bool = False,
                 owner_user_id: Optional[int] = None):
        self.player_id = player_id
        self.name = name or "Игрок"
        self.group = group or "-"
        self.email = email or ""
        self.is_host = is_host
        self.owner_user_id = owner_user_id
        self.ready = False
        self.score = 0
        self.progress = 0
        self.total = 7
        self.correct_answers = 0
        self.mistakes = 0
        self.placed_ids: List[str] = []
        self.finished = False
        self.finish_time: Optional[float] = None
        self.ws: Optional[WebSocket] = None
        self.last_ping = time.time()

    def to_dict(self) -> Dict[str, Any]:
        return {
            "player_id": self.player_id,
            "name": self.name,
            "group": self.group,
            "email": self.email,
            "owner_user_id": self.owner_user_id,
            "is_host": self.is_host,
            "ready": self.ready,
            "score": self.score,
            "progress": self.progress,
            "total": self.total,
            "correct_answers": self.correct_answers,
            "mistakes": self.mistakes,
            "placed_ids": list(self.placed_ids),
            "finished": self.finished,
            "finish_time": self.finish_time,
            "online": (self.ws is not None) or (time.time() - self.last_ping < 15),
        }

    def public_dict(self) -> Dict[str, Any]:
        return {key: value for key, value in self.to_dict().items()
                if key not in ("email", "group", "owner_user_id", "placed_ids", "finish_time")}

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DuelPlayer":
        p = cls(
            player_id=data.get("player_id", ""),
            name=data.get("name", "Игрок"),
            group=data.get("group", "-"),
            email=data.get("email", ""),
            is_host=bool(data.get("is_host", False)),
            owner_user_id=data.get("owner_user_id"),
        )
        p.ready = bool(data.get("ready", False))
        p.score = int(data.get("score", 0))
        p.progress = int(data.get("progress", 0))
        p.total = int(data.get("total", 7))
        p.correct_answers = int(data.get("correct_answers", 0))
        p.mistakes = int(data.get("mistakes", 0))
        p.placed_ids = [str(x) for x in data.get("placed_ids", []) if x]
        p.finished = bool(data.get("finished", False))
        p.finish_time = data.get("finish_time")
        p.last_ping = data.get("last_ping", time.time())
        return p


class DuelRoom:
    def __init__(self, room_id: str, mode: str, region: str, host: DuelPlayer):
        self.room_id = room_id.upper()
        self.mode = normalize_duel_mode(mode)
        self.region = resolve_region_info(region)["id"] if region else "rostov"
        self.created_at = time.time()
        self.status = "waiting"  # waiting, ready, countdown, playing, finished, cancelled
        self.players: Dict[str, DuelPlayer] = {host.player_id: host}
        self.questions: List[Dict[str, Any]] = []
        self.puzzle_anchor_id: Optional[str] = None
        self.puzzle_piece_ids: List[str] = []
        self.puzzle_total: int = 25
        self.current_round: int = 0
        self.round_duration: int = 20
        self.round_started_at: Optional[float] = None
        self.round_answers: Dict[str, Dict[str, Dict[str, Any]]] = {}
        self.processed_action_ids: Dict[str, List[str]] = {}
        self.winner: Optional[str] = None
        self.winner_reason: str = ""
        self.winner_name: str = ""
        self.finish_reason: str = ""  # completed | surrender | cancelled
        self.start_time: Optional[float] = None
        self.end_time: Optional[float] = None
        self.countdown: int = 3
        self._countdown_task: Optional[asyncio.Task] = None
        self._round_timer_task: Optional[asyncio.Task] = None
        self._advance_task: Optional[asyncio.Task] = None

        if self.mode == "center":
            self.generate_center_questions()
        else:
            self.init_puzzle_config()

    def get_target_total(self) -> int:
        if self.mode == "puzzle":
            return max(1, self.puzzle_total)
        return max(1, len(self.questions) or 7)

    def generate_center_questions(self):
        reg_data = get_region_data(self.region) or {}
        centers = reg_data.get("EMBEDDED_CENTERS", [])
        if not centers:
            centers = [
                {"name": "Ростов-на-Дону", "lat": 47.222, "lon": 39.718},
                {"name": "Таганрог", "lat": 47.217, "lon": 38.917},
                {"name": "Шахты", "lat": 47.708, "lon": 40.216},
                {"name": "Новочеркасск", "lat": 47.422, "lon": 40.093},
                {"name": "Батайск", "lat": 47.139, "lon": 39.751},
                {"name": "Волгодонск", "lat": 47.514, "lon": 42.153},
                {"name": "Азов", "lat": 47.112, "lon": 39.424},
            ]
        sample_size = min(7, len(centers))
        selected = random.sample(centers, sample_size)
        self.questions = [
            {
                "index": i,
                "name": c.get("name", ""),
                "lat": float(c.get("lat", 0.0)),
                "lon": float(c.get("lon", 0.0)),
                "status": c.get("status", "райцентр"),
            }
            for i, c in enumerate(selected)
        ]
        total = self.get_target_total()
        for p in self.players.values():
            p.total = total

    def init_puzzle_config(self):
        reg_data = get_region_data(self.region) or {}
        puz = reg_data.get("EMBEDDED_PUZZLE_DATA", [])
        valid_ids = [str(item.get("id")) for item in puz if isinstance(item, dict) and item.get("id") is not None]
        if len(valid_ids) >= 2:
            anchor_idx = random.randrange(len(valid_ids))
            self.puzzle_anchor_id = valid_ids[anchor_idx]
            remaining = [pid for idx, pid in enumerate(valid_ids) if idx != anchor_idx]
            random.shuffle(remaining)
            self.puzzle_piece_ids = remaining
            self.puzzle_total = len(remaining)
        else:
            self.puzzle_anchor_id = None
            self.puzzle_piece_ids = []
            self.puzzle_total = max(1, len(puz) if puz else 25)
        for p in self.players.values():
            p.total = self.puzzle_total

    def cancel_timers(self):
        for attr in ("_round_timer_task", "_advance_task"):
            task = getattr(self, attr, None)
            if task and not task.done():
                task.cancel()
            setattr(self, attr, None)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "room_id": self.room_id,
            "mode": self.mode,
            "region": self.region,
            "status": self.status,
            "created_at": self.created_at,
            "start_time": self.start_time,
            "end_time": self.end_time,
            "server_now": time.time(),
            "current_round": self.current_round,
            "round_duration": self.round_duration,
            "round_started_at": self.round_started_at,
            "round_answers": self.round_answers,
            "processed_action_ids": self.processed_action_ids,
            "total_items": self.get_target_total(),
            "questions": self.questions if self.mode == "center" else [],
            "puzzle_anchor_id": self.puzzle_anchor_id if self.mode == "puzzle" else None,
            "puzzle_piece_ids": self.puzzle_piece_ids if self.mode == "puzzle" else [],
            "players": [p.to_dict() for p in self.players.values()],
            "winner": self.winner,
            "winner_name": self.winner_name,
            "winner_reason": self.winner_reason,
            "finish_reason": self.finish_reason,
            "countdown": self.countdown,
        }

    def public_state(self) -> Dict[str, Any]:
        state = self.to_dict()
        state["players"] = [player.public_dict() for player in self.players.values()]
        state["questions"] = [
            {"index": question["index"], "name": question["name"], "status": question.get("status", "")}
            for question in self.questions
        ] if self.mode == "center" else []
        state["round_answers"] = {
            key: {pid: {"points": answer.get("points"), "distance": answer.get("distance"),
                        "timed_out": answer.get("timed_out", False)} for pid, answer in answers.items()}
            for key, answers in self.round_answers.items()
        }
        state.pop("processed_action_ids", None)
        return state

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "DuelRoom":
        room = cls.__new__(cls)
        room.room_id = str(data.get("room_id", "")).upper()
        raw_mode = str(data.get("mode", "center")).strip().lower()
        room.mode = _DUEL_MODE_ALIASES.get(raw_mode, "center")
        room.region = data.get("region", "rostov")
        room.created_at = float(data.get("created_at", time.time()))
        room.status = data.get("status", "waiting")
        room.questions = data.get("questions", [])
        room.puzzle_anchor_id = data.get("puzzle_anchor_id")
        room.puzzle_piece_ids = [str(x) for x in data.get("puzzle_piece_ids", []) if x is not None]
        room.puzzle_total = int(data.get("puzzle_total", len(room.puzzle_piece_ids) or 25))
        room.current_round = int(data.get("current_round", 0))
        room.round_duration = int(data.get("round_duration", 20))
        room.round_started_at = data.get("round_started_at")
        room.round_answers = data.get("round_answers", {}) if isinstance(data.get("round_answers"), dict) else {}
        room.processed_action_ids = data.get("processed_action_ids", {}) if isinstance(data.get("processed_action_ids"), dict) else {}
        room.winner = data.get("winner")
        room.winner_reason = data.get("winner_reason", "")
        room.winner_name = data.get("winner_name", "")
        room.finish_reason = data.get("finish_reason", "")
        room.start_time = data.get("start_time")
        room.end_time = data.get("end_time")
        room.countdown = int(data.get("countdown", 3))
        room._round_timer_task = None
        room._advance_task = None
        room.players = {}
        for p_data in data.get("players", []):
            if isinstance(p_data, dict):
                p = DuelPlayer.from_dict(p_data)
                room.players[p.player_id] = p
        return room

    async def broadcast(self, message: Dict[str, Any]):
        for p in list(self.players.values()):
            if p.ws:
                try:
                    await p.ws.send_json(message)
                except Exception:
                    p.ws = None

    def check_finished(self):
        if self.status in ("finished", "cancelled"):
            return

        players_list = list(self.players.values())
        if len(players_list) < 2:
            return

        p1, p2 = players_list[0], players_list[1]

        if self.mode == "center":
            if p1.finished and p2.finished:
                self.status = "finished"
                self.finish_reason = self.finish_reason or "completed"
                self.end_time = time.time()
                db.record_audit_event("duel_finished", actor_role="system", summary="Дуэль завершена (режим Center)", meta={"mode": "center"})
                self.cancel_timers()
                if p1.score > p2.score:
                    self.winner = p1.player_id
                    self.winner_name = p1.name
                    self.winner_reason = f"Обычное завершение: {p1.name} победил(а) по баллам ({p1.score} : {p2.score})."
                elif p2.score > p1.score:
                    self.winner = p2.player_id
                    self.winner_name = p2.name
                    self.winner_reason = f"Обычное завершение: {p2.name} победил(а) по баллам ({p2.score} : {p1.score})."
                elif p1.correct_answers != p2.correct_answers:
                    top = p1 if p1.correct_answers > p2.correct_answers else p2
                    self.winner = top.player_id
                    self.winner_name = top.name
                    self.winner_reason = f"При равных баллах ({p1.score}) {top.name} дал(а) больше точных ответов!"
                else:
                    t1 = (p1.finish_time or 999999) - (self.start_time or 0)
                    t2 = (p2.finish_time or 999999) - (self.start_time or 0)
                    if t1 < t2:
                        self.winner = p1.player_id
                        self.winner_name = p1.name
                        self.winner_reason = f"При равных баллах ({p1.score}) {p1.name} ответил(а) быстрее!"
                    elif t2 < t1:
                        self.winner = p2.player_id
                        self.winner_name = p2.name
                        self.winner_reason = f"При равных баллах ({p2.score}) {p2.name} ответил(а) быстрее!"
                    else:
                        self.winner = "draw"
                        self.winner_name = "Ничья"
                        self.winner_reason = f"Боевая ничья по итогам 7 раундов ({p1.score} : {p2.score})."

        elif self.mode == "puzzle":
            if p1.finished or p2.finished or (p1.progress >= p1.total) or (p2.progress >= p2.total):
                self.status = "finished"
                self.finish_reason = self.finish_reason or "completed"
                self.end_time = time.time()
                db.record_audit_event("duel_finished", actor_role="system", summary="Дуэль завершена (режим Puzzle)", meta={"mode": "puzzle"})
                self.cancel_timers()
                if p1.progress > p2.progress:
                    self.winner = p1.player_id
                    self.winner_name = p1.name
                    self.winner_reason = f"Обычное завершение: {p1.name} собрал(а) регион первым(ой) ({p1.progress}/{p1.total})!"
                elif p2.progress > p1.progress:
                    self.winner = p2.player_id
                    self.winner_name = p2.name
                    self.winner_reason = f"Обычное завершение: {p2.name} собрал(а) регион первым(ой) ({p2.progress}/{p2.total})!"
                elif p1.score != p2.score:
                    top = p1 if p1.score > p2.score else p2
                    self.winner = top.player_id
                    self.winner_name = top.name
                    self.winner_reason = f"{top.name} победил(а) по баллам ({top.score})!"
                elif p1.mistakes < p2.mistakes:
                    self.winner = p1.player_id
                    self.winner_name = p1.name
                    self.winner_reason = f"{p1.name} допустил(а) меньше ошибок ({p1.mistakes} vs {p2.mistakes})!"
                elif p2.mistakes < p1.mistakes:
                    self.winner = p2.player_id
                    self.winner_name = p2.name
                    self.winner_reason = f"{p2.name} допустил(а) меньше ошибок ({p2.mistakes} vs {p1.mistakes})!"
                else:
                    self.winner = "draw"
                    self.winner_name = "Ничья"
                    self.winner_reason = "Боевая ничья в сборке пазла!"


DUEL_DATA_DIR = os.environ.get("DUEL_DATA_DIR", tempfile.gettempdir())
os.makedirs(DUEL_DATA_DIR, exist_ok=True)
DUEL_ROOMS_FILE = os.path.join(DUEL_DATA_DIR, "duel_rooms.json")
active_duel_rooms: Dict[str, DuelRoom] = {}
_duel_file_lock = threading.RLock()


def save_duel_rooms_to_disk() -> None:
    with _duel_file_lock:
        now = time.time()
        active_data = {
            rid: r.to_dict()
            for rid, r in active_duel_rooms.items()
            if (now - r.created_at) < 86400
        }
        fd, temp_path = tempfile.mkstemp(prefix="duel_rooms-", suffix=".tmp", dir=os.path.dirname(DUEL_ROOMS_FILE))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(active_data, f, ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, DUEL_ROOMS_FILE)
        finally:
            if os.path.exists(temp_path):
                os.unlink(temp_path)


def load_duel_rooms_from_disk() -> None:
    global active_duel_rooms
    if not os.path.exists(DUEL_ROOMS_FILE):
        return
    try:
        now = time.time()
        with open(DUEL_ROOMS_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
            if isinstance(raw, dict):
                count = 0
                for rid, r_data in raw.items():
                    if isinstance(r_data, dict):
                        room = DuelRoom.from_dict(r_data)
                        if (now - room.created_at) < 86400:
                            active_duel_rooms[room.room_id] = room
                            count += 1
                logger.info("Загружено %d комнат дуэлей из duel_rooms.json", count)
    except Exception as e:
        logger.error("Ошибка загрузки duel_rooms.json: %s", e)


def load_room_fresh(room_id: str) -> Optional["DuelRoom"]:
    """Возвращает комнату из памяти или с диска (для multi-worker / cold start)."""
    code = room_id.strip().upper()
    if code in active_duel_rooms:
        return active_duel_rooms[code]
    if not os.path.exists(DUEL_ROOMS_FILE):
        return None
    try:
        with open(DUEL_ROOMS_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
        if code in raw and isinstance(raw[code], dict):
            room = DuelRoom.from_dict(raw[code])
            active_duel_rooms[room.room_id] = room
            logger.info("Duel room %s lazy-loaded from disk", code)
            return room
    except Exception as e:
        logger.error("Ошибка lazy-load комнаты %s: %s", code, e)
    return None


# Первичная загрузка с диска при старте приложения
load_duel_rooms_from_disk()


def clean_stale_duel_rooms():
    now = time.time()
    stale = [rid for rid, r in active_duel_rooms.items() if now - r.created_at > 7200]
    if stale:
        for rid in stale:
            r = active_duel_rooms.pop(rid, None)
            if r:
                r.cancel_timers()
        save_duel_rooms_to_disk()


def _record_center_answer(
    room: DuelRoom,
    player: DuelPlayer,
    q_idx: int,
    raw_points: Any,
    raw_distance: Any,
    lat: Optional[float] = None,
    lon: Optional[float] = None,
) -> tuple[bool, int, float, bool]:
    """Records one player's answer for the active round and returns (accepted, pts, dist, round_complete)."""
    if room.status != "playing" or room.mode != "center":
        return False, 0, 0.0, False
    total_q = len(room.questions)
    if total_q <= 0 or q_idx != room.current_round or q_idx < 0 or q_idx >= total_q:
        return False, 0, 0.0, False

    round_key = str(q_idx)
    answers_for_round = room.round_answers.setdefault(round_key, {})
    if player.player_id in answers_for_round:
        return False, 0, 0.0, False

    try:
        latitude, longitude = float(lat), float(lon)
    except (TypeError, ValueError):
        return False, 0, 0.0, False
    if not math.isfinite(latitude) or not math.isfinite(longitude) or not -90 <= latitude <= 90 or not -180 <= longitude <= 180:
        return False, 0, 0.0, False
    q = room.questions[q_idx]
    dist = _haversine_km(latitude, longitude, float(q["lat"]), float(q["lon"]))
    pts = _score_center_distance(dist)

    is_correct = pts > 0
    answers_for_round[player.player_id] = {
        "points": pts,
        "distance": round(dist, 2),
        "correct": is_correct,
        "timed_out": False,
    }
    player.score += pts
    if is_correct:
        player.correct_answers += 1
    else:
        player.mistakes += 1
    player.progress = sum(1 for r_map in room.round_answers.values() if player.player_id in r_map)
    if q_idx >= total_q - 1:
        player.finished = True
        player.finish_time = time.time()

    all_answered = len(room.players) >= 2 and all(pid in answers_for_round for pid in room.players)
    return True, pts, dist, all_answered


def _record_puzzle_piece(
    room: DuelRoom,
    player: DuelPlayer,
    district_id: Optional[str],
    placed_count: Any,
    mistakes: Any,
) -> bool:
    """Records a placed puzzle piece, updates score/progress/mistakes and checks victory."""
    if room.status != "playing" or room.mode != "puzzle":
        return False

    clean_did = str(district_id or "").strip()
    if not clean_did or clean_did not in room.puzzle_piece_ids or clean_did in player.placed_ids:
        return False
    player.placed_ids.append(clean_did)
    new_progress = min(player.total, len(player.placed_ids))

    delta = max(0, new_progress - player.progress)
    player.progress = new_progress
    player.correct_answers += delta
    player.score += delta * 10

    if player.progress >= player.total:
        player.finished = True
        player.finish_time = time.time()
    room.check_finished()
    return True


def _accept_duel_action_id(room: DuelRoom, player: DuelPlayer, raw_id: Any) -> bool:
    action_id = str(raw_id or "").strip()
    if not action_id or len(action_id) > 128:
        return False
    used = room.processed_action_ids.setdefault(player.player_id, [])
    if action_id in used:
        return False
    used.append(action_id)
    if len(used) > 512:
        del used[:-512]
    return True


def _apply_surrender(room: DuelRoom, player: DuelPlayer) -> None:
    room.cancel_timers()
    player.finished = True
    player.finish_time = time.time()
    opp = next((p for pid, p in room.players.items() if pid != player.player_id), None)
    room.status = "finished"
    room.finish_reason = "surrender"
    room.end_time = time.time()
    db.record_audit_event("duel_finished", actor_role="system", summary="Дуэль завершена (сдача)", meta={"mode": getattr(room, "mode", "center")})
    if opp:
        room.winner = opp.player_id
        room.winner_name = opp.name
        room.winner_reason = f"Сдача игрока: {player.name} сдался(лась). Победа присуждена {opp.name}."
    else:
        room.winner = "draw"
        room.winner_name = "Ничья"
        room.winner_reason = f"{player.name} отказался от дуэли до подключения соперника."


def _advance_center_round_sync(room: DuelRoom, timed_out: bool = False) -> bool:
    """Advances synchronized center round or completes the match. Returns True if finished."""
    if room.status != "playing" or room.mode != "center":
        return room.status == "finished"

    round_key = str(room.current_round)
    answers_for_round = room.round_answers.setdefault(round_key, {})
    for pid, p in room.players.items():
        if pid not in answers_for_round:
            answers_for_round[pid] = {"points": 0, "distance": 9999.0, "correct": False, "timed_out": timed_out}
            p.mistakes += 1
        p.progress = sum(1 for r_map in room.round_answers.values() if pid in r_map)

    if room.current_round + 1 >= len(room.questions):
        for p in room.players.values():
            p.finished = True
            p.finish_time = p.finish_time or time.time()
        room.check_finished()
        return True

    room.current_round += 1
    room.round_started_at = time.time()
    return False


async def _schedule_round_timeout(room: DuelRoom, round_idx: int) -> None:
    try:
        await asyncio.sleep(room.round_duration)
        if room.status != "playing" or room.mode != "center" or room.current_round != round_idx:
            return
        finished = _advance_center_round_sync(room, timed_out=True)
        save_duel_rooms_to_disk()
        if finished:
            await room.broadcast({"type": "game_over", "room": room.public_state()})
        else:
            room._round_timer_task = asyncio.create_task(_schedule_round_timeout(room, room.current_round))
            await room.broadcast({
                "type": "round_next",
                "round": room.current_round,
                "timed_out_round": round_idx,
                "round_started_at": room.round_started_at,
                "round_duration": room.round_duration,
                "room": room.public_state(),
            })
    except asyncio.CancelledError:
        return


async def _delayed_advance_center_round(room: DuelRoom, round_idx: int) -> None:
    try:
        await asyncio.sleep(1.0)
        if room.status != "playing" or room.mode != "center" or room.current_round != round_idx:
            return
        finished = _advance_center_round_sync(room, timed_out=False)
        save_duel_rooms_to_disk()
        if finished:
            await room.broadcast({"type": "game_over", "room": room.public_state()})
        else:
            room._round_timer_task = asyncio.create_task(_schedule_round_timeout(room, room.current_round))
            await room.broadcast({
                "type": "round_next",
                "round": room.current_round,
                "round_started_at": room.round_started_at,
                "round_duration": room.round_duration,
                "room": room.public_state(),
            })
    except asyncio.CancelledError:
        return


@app.post("/api/duel/create")
def create_duel_room(req: DuelCreateRequest, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
    owner_id = require_duel_identity(user)
    clean_stale_duel_rooms()
    require_osm_pilot_enabled(req.region)
    if not RUSSIA_MAP_ENABLED and is_russia_map_target(req.region):
        raise HTTPException(status_code=503, detail=_RUSSIA_UNAVAILABLE_MSG)
    mode = normalize_duel_mode(req.mode)
    region_id = resolve_region_info(req.region)["id"] if req.region else "rostov"

    room_code = f"DUEL-{random.randint(1000, 9999)}"
    while room_code in active_duel_rooms:
        room_code = f"DUEL-{random.randint(1000, 9999)}"

    player_id = f"p_{secrets.token_hex(4)}"
    host = DuelPlayer(
        player_id=player_id,
        name=user.get("full_name") or req.host_name,
        group=user.get("group", ""),
        email=user.get("email", ""),
        is_host=True,
        owner_user_id=owner_id,
    )
    room = DuelRoom(room_code, mode, region_id, host)
    active_duel_rooms[room_code] = room
    logger.info("Duel room created: %s (mode=%s, region=%s)", room_code, room.mode, room.region)
    save_duel_rooms_to_disk()

    map_url = f"/map/{room.region}?duel={room_code}&player={player_id}&role=host&mode={room.mode}"
    return {
        "status": "ok",
        "room_id": room_code,
        "player_id": player_id,
        "role": "host",
        "mode": room.mode,
        "region": room.region,
        "map_url": map_url,
        "room": room.public_state(),
    }


@app.post("/api/duel/join")
def join_duel_room(req: DuelJoinRequest, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
    owner_id = require_duel_identity(user)
    clean_stale_duel_rooms()
    code = (req.room_id or "").strip().upper()
    if not code:
        raise HTTPException(status_code=400, detail="Введите корректный код комнаты")

    room = load_room_fresh(code)
    if not room:
        raise HTTPException(status_code=404, detail=f"Комната дуэли '{code}' не найдена. Проверьте код.")

    if room.status in ("cancelled", "finished") and not any(
        p.owner_user_id == owner_id for p in room.players.values()
    ):
        raise HTTPException(status_code=400, detail="Эта дуэль уже завершена")

    req_pid = (req.player_id or "").strip()
    if req_pid and (req_pid not in room.players or room.players[req_pid].owner_user_id != owner_id):
        raise HTTPException(status_code=403, detail="Нельзя возобновить участие другого игрока")
    existing_player = room.players.get(req_pid) if req_pid else next(
        (p for p in room.players.values() if p.owner_user_id == owner_id), None
    )
    if existing_player:
        player_id = existing_player.player_id
        role = "host" if existing_player.is_host else "join"
    else:
        if len(room.players) >= 2:
            raise HTTPException(status_code=400, detail="Комната заполнена: в ней уже участвуют два игрока")
        player_id = f"p_{secrets.token_hex(4)}"
        join_player = DuelPlayer(
            player_id=player_id,
            name=user.get("full_name") or req.player_name or "Соперник",
            group=user.get("group", ""),
            email=user.get("email", ""),
            is_host=False,
            owner_user_id=owner_id,
        )
        join_player.total = room.get_target_total()
        room.players[player_id] = join_player
        role = "join"
        if len(room.players) == 2 and room.status == "waiting":
            room.status = "ready"
        save_duel_rooms_to_disk()

    map_url = f"/map/{room.region}?duel={code}&player={player_id}&role={role}&mode={room.mode}"
    return {
        "status": "ok",
        "room_id": code,
        "player_id": player_id,
        "role": role,
        "mode": room.mode,
        "region": room.region,
        "map_url": map_url,
        "room": room.public_state(),
    }


def _sync_center_round_timeout_if_elapsed(room: DuelRoom) -> bool:
    """Advances expired center rounds even when clients operate purely via HTTP polling."""
    if (
        room.status == "playing"
        and room.mode == "center"
        and room.round_started_at is not None
        and (time.time() - room.round_started_at) >= room.round_duration
    ):
        _advance_center_round_sync(room, timed_out=True)
        save_duel_rooms_to_disk()
        return True
    return False


@app.get("/api/duel/state/{room_id}")
def get_duel_room_state(room_id: str, player_id: Optional[str] = None, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
    code = room_id.strip().upper()
    room = load_room_fresh(code)
    if not room:
        raise HTTPException(status_code=404, detail=f"Комната '{code}' не найдена")

    player = require_duel_player(room, user, player_id)
    player.last_ping = time.time()

    _sync_center_round_timeout_if_elapsed(room)
    return {"status": "ok", "room": room.public_state()}


@app.post("/api/duel/action/{room_id}")
def handle_duel_action(room_id: str, req: DuelActionRequest, user: Dict[str, Any] = Depends(require_authenticated_user)) -> Dict[str, Any]:
    code = room_id.strip().upper()
    room = load_room_fresh(code)
    if not room:
        raise HTTPException(status_code=404, detail=f"Комната '{code}' не найдена")

    _sync_center_round_timeout_if_elapsed(room)
    player = require_duel_player(room, user, req.player_id)

    player.last_ping = time.time()
    action = req.action
    payload = req.payload or {}

    if action == "ready":
        player.ready = bool(payload.get("ready", True))
        if room.status in ("waiting", "ready", "countdown") and len(room.players) == 2 and all(p.ready for p in room.players.values()):
            room.status = "playing"
            room.start_time = time.time()
            room.current_round = 0
            room.round_started_at = time.time()

    elif action == "cancel":
        if room.status in ("waiting", "ready") and player.is_host:
            room.cancel_timers()
            room.status = "cancelled"
            room.finish_reason = "cancelled"
            room.end_time = time.time()
            room.winner_reason = "Комната отменена создателем до начала матча."
        else:
            _apply_surrender(room, player)

    elif action == "start":
        if room.status in ("ready", "countdown") and len(room.players) == 2:
            room.status = "playing"
            room.start_time = time.time()
            room.current_round = 0
            room.round_started_at = time.time()

    elif action == "answer_center":
        q_idx = int(payload.get("question_index", room.current_round))
        accepted, _, _, round_done = _record_center_answer(
            room,
            player,
            q_idx,
            payload.get("points"),
            payload.get("distance"),
            lat=payload.get("lat"),
            lon=payload.get("lon"),
        )
        if accepted and round_done:
            _advance_center_round_sync(room, timed_out=False)

    elif action == "place_piece":
        _record_puzzle_piece(
            room,
            player,
            payload.get("district_id"),
            payload.get("placed_count"),
            payload.get("mistakes"),
        )

    elif action == "puzzle_mistake":
        if room.status == "playing" and room.mode == "puzzle" and _accept_duel_action_id(room, player, payload.get("action_id")):
            player.mistakes += 1

    elif action == "surrender":
        if room.status != "finished":
            _apply_surrender(room, player)

    elif action == "finish":
        if room.status == "playing" and (
            (room.mode == "puzzle" and player.progress >= player.total) or
            (room.mode == "center" and player.progress >= len(room.questions))
        ):
            player.finished = True
            player.finish_time = time.time()
            room.check_finished()

    save_duel_rooms_to_disk()
    return {"status": "ok", "room": room.public_state()}


@app.websocket("/ws/duel/{room_id}/{player_id}")
async def websocket_duel_endpoint(websocket: WebSocket, room_id: str, player_id: str):
    origin = websocket.headers.get("origin", "")
    if origin:
        allowed_origins = get_csrf_trusted_origins()
        if os.environ.get("ENVIRONMENT", "development").strip().lower() != "production":
            req_origin = _normalize_origin(str(websocket.base_url))
            if req_origin:
                allowed_origins.add(req_origin)
        norm_origin = _normalize_origin(origin)
        if not norm_origin or norm_origin not in allowed_origins:
            await websocket.close(code=4403)
            return
    user = get_optional_current_user(websocket)
    if user is None:
        await websocket.close(code=4401)
        return
    code = room_id.strip().upper()
    room = load_room_fresh(code)

    try:
        if not room:
            raise HTTPException(status_code=404)
        player = require_duel_player(room, user, player_id)
    except HTTPException:
        await websocket.close(code=4403)
        return
    await websocket.accept()

    if room.status == "cancelled":
        await websocket.send_json({"type": "room_cancelled", "message": "Комната отменена создателем", "room": room.public_state()})
        await websocket.close()
        return

    old_ws = player.ws
    player.ws = websocket
    player.last_ping = time.time()
    if old_ws is not None and old_ws is not websocket:
        try:
            await old_ws.close(code=1000)
        except Exception:
            pass

    await room.broadcast({
        "type": "player_connected",
        "player_id": player_id,
        "player_name": player.name,
        "room": room.public_state(),
    })

    if room.status == "finished":
        await websocket.send_json({"type": "game_over", "room": room.public_state()})

    try:
        while True:
            raw_text = await websocket.receive_text()
            try:
                data = json.loads(raw_text)
                if not isinstance(data, dict):
                    raise ValueError("Payload must be a JSON object")
            except Exception:
                await websocket.send_json({"type": "error", "message": "Некорректный формат WebSocket-сообщения"})
                continue

            msg_type = data.get("type", "")
            player.last_ping = time.time()

            if msg_type == "ping":
                await websocket.send_json({"type": "pong", "time": time.time(), "server_now": time.time()})

            elif msg_type == "ready":
                if room.status in ("finished", "cancelled"):
                    continue
                player.ready = bool(data.get("ready", True))
                await room.broadcast({
                    "type": "player_ready_changed",
                    "player_id": player_id,
                    "ready": player.ready,
                    "room": room.public_state(),
                })

                if room.status in ("waiting", "ready") and len(room.players) == 2 and all(p.ready for p in room.players.values()):
                    room.status = "countdown"

                    async def _run_countdown():
                        try:
                            for sec in (3, 2, 1):
                                if room.status != "countdown":
                                    return
                                await room.broadcast({"type": "countdown", "seconds": sec, "room": room.public_state()})
                                await asyncio.sleep(1)
                            if room.status != "countdown":
                                return
                            room.status = "playing"
                            room.start_time = time.time()
                            room.current_round = 0
                            room.round_started_at = time.time()
                            save_duel_rooms_to_disk()
                            if room.mode == "center":
                                room._round_timer_task = asyncio.create_task(_schedule_round_timeout(room, 0))
                            await room.broadcast({"type": "game_start", "room": room.public_state()})
                        except asyncio.CancelledError:
                            return

                    if getattr(room, "_countdown_task", None) is not None and not room._countdown_task.done():
                        room._countdown_task.cancel()
                    room._countdown_task = asyncio.create_task(_run_countdown())

            elif msg_type == "answer_center":
                q_idx = int(data.get("question_index", room.current_round))
                accepted, pts, dist, round_done = _record_center_answer(
                    room,
                    player,
                    q_idx,
                    data.get("points"),
                    data.get("distance"),
                    lat=data.get("lat"),
                    lon=data.get("lon"),
                )
                if not accepted:
                    continue

                save_duel_rooms_to_disk()
                await room.broadcast({
                    "type": "opponent_action",
                    "player_id": player_id,
                    "action": "answer_center",
                    "question_index": q_idx,
                    "points": pts,
                    "distance": round(dist, 2),
                    "score": player.score,
                    "progress": player.progress,
                    "correct_answers": player.correct_answers,
                    "mistakes": player.mistakes,
                    "target_name": data.get("target_name", ""),
                    "room": room.public_state(),
                })

                if round_done:
                    room.cancel_timers()
                    room._advance_task = asyncio.create_task(_delayed_advance_center_round(room, q_idx))

            elif msg_type == "place_piece":
                accepted = _record_puzzle_piece(
                    room,
                    player,
                    data.get("district_id"),
                    data.get("placed_count"),
                    data.get("mistakes"),
                )
                if not accepted:
                    continue

                save_duel_rooms_to_disk()
                await room.broadcast({
                    "type": "opponent_action",
                    "player_id": player_id,
                    "action": "place_piece",
                    "district_id": data.get("district_id", ""),
                    "district_name": data.get("district_name", ""),
                    "placed_count": player.progress,
                    "score": player.score,
                    "mistakes": player.mistakes,
                    "room": room.public_state(),
                })

                if room.status == "finished":
                    await room.broadcast({"type": "game_over", "room": room.public_state()})

            elif msg_type == "puzzle_mistake":
                if room.status == "playing" and room.mode == "puzzle" and _accept_duel_action_id(room, player, data.get("action_id")):
                    player.mistakes += 1
                    save_duel_rooms_to_disk()
                    await room.broadcast({
                        "type": "opponent_action",
                        "player_id": player_id,
                        "action": "puzzle_mistake",
                        "district_name": data.get("district_name", ""),
                        "mistakes": player.mistakes,
                        "score": player.score,
                        "placed_count": player.progress,
                        "room": room.public_state(),
                    })

            elif msg_type == "finish":
                if room.status == "playing" and (
                    (room.mode == "puzzle" and player.progress >= player.total) or
                    (room.mode == "center" and player.progress >= len(room.questions))
                ):
                    player.finished = True
                    player.finish_time = time.time()
                    room.check_finished()
                    save_duel_rooms_to_disk()
                    await room.broadcast({"type": "player_finished", "player_id": player_id, "room": room.public_state()})
                    if room.status == "finished":
                        await room.broadcast({"type": "game_over", "room": room.public_state()})

            elif msg_type == "cancel":
                if room.status in ("waiting", "ready") and player.is_host:
                    room.cancel_timers()
                    room.status = "cancelled"
                    room.finish_reason = "cancelled"
                    room.end_time = time.time()
                    save_duel_rooms_to_disk()
                    await room.broadcast({"type": "room_cancelled", "room": room.public_state()})

            elif msg_type == "surrender":
                if room.status != "finished":
                    _apply_surrender(room, player)
                    save_duel_rooms_to_disk()
                await room.broadcast({"type": "game_over", "room": room.public_state()})

    except WebSocketDisconnect:
        if player.ws is websocket:
            player.ws = None
        if room.status not in ("finished", "cancelled"):
            await room.broadcast({
                "type": "player_disconnected",
                "player_id": player_id,
                "player_name": player.name,
                "room": room.public_state(),
            })
    except Exception:
        if player.ws is websocket:
            player.ws = None

_CARTO_ALLOWED_STYLES = {"voyager", "dark_all", "light_all"}
_CARTO_SUBDOMAINS = ("a", "b", "c", "d")
_CARTO_INVALID_KEY_SHA256 = {
    "69be4aecf9f814ba45d585801a5aa41e79b16fc88eafec5b1954a9f06a69e6be",
    "cc3f31364a735d9a8179af36b3db7617cdff8bdb0248654ebcc3df91607abedc",
}
_TILE_CACHE: "collections.OrderedDict[tuple, bytes]" = collections.OrderedDict()
_TILE_CACHE_LOCK = threading.Lock()
_TILE_CACHE_MAX = 512

@app.get("/tiles/carto/{style}/{z}/{x}/{y}.png", response_model=None)
def proxy_carto_tile(style: str, z: int, x: int, y: int):
    if style not in _CARTO_ALLOWED_STYLES:
        raise HTTPException(status_code=400, detail="Unsupported tile style")
    if z < 0 or z > 20:
        raise HTTPException(status_code=400, detail="Invalid zoom")
    max_coord = 1 << z
    if x < 0 or x >= max_coord or y < 0 or y >= max_coord:
        raise HTTPException(status_code=400, detail="Invalid tile coordinates")

    carto_key = os.environ.get("CARTO_KEY", "").strip()
    if not carto_key:
        raise HTTPException(status_code=503, detail="CARTO_KEY is not configured")

    cache_key = (style, z, x, y)
    with _TILE_CACHE_LOCK:
        cached = _TILE_CACHE.get(cache_key)
        if cached is not None:
            _TILE_CACHE.move_to_end(cache_key)
            return Response(
                content=cached,
                media_type="image/png",
                headers={"Cache-Control": "public, max-age=86400"}
            )

    start_idx = (x + y) % len(_CARTO_SUBDOMAINS)
    last_err = None
    data = None
    for attempt in range(2):
        sub = _CARTO_SUBDOMAINS[(start_idx + attempt) % len(_CARTO_SUBDOMAINS)]
        upstream_url = (
            f"https://{sub}.basemaps.cartocdn.com/rastertiles/{style}/{z}/{x}/{y}.png"
            f"?key={urllib.parse.quote(carto_key, safe='')}"
        )
        try:
            req = urllib.request.Request(
                upstream_url,
                headers={"User-Agent": "GeoAtlas/1.0"}
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                candidate = resp.read()
                if resp.status != 200 or not candidate or ("image/" not in ctype and not candidate.startswith(b"\x89PNG")):
                    raise HTTPException(status_code=502, detail="Invalid upstream tile response")
                if hashlib.sha256(candidate).hexdigest() in _CARTO_INVALID_KEY_SHA256:
                    raise HTTPException(status_code=502, detail="CARTO API key rejected")
                data = candidate
                break
        except HTTPException:
            raise
        except Exception as e:
            last_err = e

    if data is None:
        logger.warning("Upstream tile proxy error (%s/%s/%s/%s): %s", style, z, x, y, last_err)
        raise HTTPException(status_code=502, detail="Ошибка загрузки внешнего картографического тайла")

    with _TILE_CACHE_LOCK:
        _TILE_CACHE[cache_key] = data
        if len(_TILE_CACHE) > _TILE_CACHE_MAX:
            _TILE_CACHE.popitem(last=False)

    return Response(
        content=data,
        media_type="image/png",
        headers={"Cache-Control": "public, max-age=86400"}
    )

@app.get("/{slug}", response_model=None)
def get_slug_route(slug: str, request: Request):
    clean = slug.lower().strip()
    require_osm_pilot_enabled(clean)

    if not RUSSIA_MAP_ENABLED and is_russia_map_target(clean):
        if clean.endswith(".json"):
            raise HTTPException(status_code=503, detail=_RUSSIA_UNAVAILABLE_MSG)
        return render_russia_unavailable_page(status_code=503)

    if clean in ["admin", "admin.html"]:
        return RedirectResponse("/admin")
    if clean in ["index", "index.html"]:
        return render_index_page(request, increment_visits=True)
    if clean == "quiz.js":
        return get_quiz_js()

    if get_optional_current_user(request) is None:
        return _redirect_to_login(request)

    if clean in REGIONS_INFO or any(clean in info.get("aliases", []) for info in REGIONS_INFO.values()):
        return render_dynamic_map_response(clean)

    matched_html = find_map_file(clean)
    if matched_html:
        if "_quiz_map" in clean or "_quiz_map" in matched_html:
            return render_dynamic_map_response(clean)
        return FileResponse(matched_html)

    candidate_map = find_map_file(f"{clean}_quiz_map.html")
    if candidate_map:
        return render_dynamic_map_response(clean)

    raise HTTPException(status_code=404, detail=f"Страница или регион '{slug}' не найден")

if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", 8000))
    uvicorn.run("server:app", host="0.0.0.0", port=port)
