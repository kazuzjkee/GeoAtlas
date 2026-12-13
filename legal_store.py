"""Legal document versioning, verifiable PD consents, privacy cabinet, and content moderation."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
import re
import time
from typing import Any, Iterator
import uuid

import db

_UNSAFE_RE = re.compile(r"<\s*/?\s*(script|iframe|object|embed|style|svg)\b|javascript:", re.I)

VALID_REQUEST_TYPES = ("access_info", "rectify", "revoke_consent", "delete_account")
VALID_CONSENT_PURPOSES = (
    "personal_data_processing",
    "terms_of_use",
    "optional_notifications",
)
VALID_REPORT_TARGETS = ("atlas", "lab_project", "comment", "other")
VALID_FEEDBACK_CATEGORIES = (
    "map_layer",
    "data_stats",
    "ui_a11y",
    "auth_access",
    "performance",
    "education",
    "other",
)
VALID_FEEDBACK_STATUSES = ("new", "in_review", "resolved", "closed")
FEEDBACK_CATEGORY_LABELS = {
    "map_layer": "Карта и слои",
    "data_stats": "Данные и статистика",
    "ui_a11y": "Интерфейс и доступность",
    "auth_access": "Вход и доступ",
    "performance": "Производительность",
    "education": "Обучение и задания",
    "other": "Другое",
}
CONSENT_PROOF_RETENTION_DAYS = 1095  # 3 years (ГК РФ ст. 196, ч. 3 ст. 9 152-ФЗ)


class LegalError(ValueError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _operator_config() -> dict[str, Any]:
    """Read operator metadata strictly from env without fabricating requisites or legal status."""
    op_name = os.environ.get("GEOATLAS_OPERATOR_NAME", "").strip()
    op_email = os.environ.get("GEOATLAS_OPERATOR_CONTACT_EMAIL", "").strip()
    op_addr = os.environ.get("GEOATLAS_OPERATOR_ADDRESS", "").strip()
    raw_status = os.environ.get("GEOATLAS_LEGAL_STATUS", "draft").strip().lower()
    approved_by = os.environ.get("GEOATLAS_LEGAL_APPROVED_BY", "").strip()
    requisites_filled = bool(op_name) and bool(op_email)
    is_approved = raw_status == "approved" and requisites_filled
    return {
        "status": "approved" if is_approved else "draft",
        "raw_status": raw_status,
        "requisites_filled": requisites_filled,
        "address_filled": bool(op_addr),
        "operator_name": op_name or "Не подтверждён (проект до согласования с ЮФУ)",
        "operator_email": op_email or "Не подтверждён (указывается оператором при развёртывании)",
        "operator_address": op_addr or "Уточняется у оператора информационной системы",
        "approved_by_label": approved_by if is_approved else "",
    }


def public_launch_readiness() -> dict[str, Any]:
    """Separate server-side check of legal readiness for open public operation with real PD."""
    op = _operator_config()
    raw_enabled = os.environ.get("GEOATLAS_REGISTRATION_ENABLED", "true").strip().lower()
    registration_enabled = raw_enabled not in ("0", "false", "no", "off")
    raw_basis = os.environ.get("GEOATLAS_PD_LEGAL_BASIS", "consent").strip().lower()
    pd_legal_basis = raw_basis if raw_basis in ("consent", "contract", "law") else "consent"
    legal_ready = op["status"] == "approved"
    blockers: list[str] = []
    if op["raw_status"] != "approved":
        blockers.append(
            "Юридические документы (/privacy, /terms, /consent) находятся в статусе ЧЕРНОВИК (GEOATLAS_LEGAL_STATUS != approved)."
        )
    if not op["requisites_filled"]:
        blockers.append(
            "Не указаны обязательные официальные реквизиты оператора (GEOATLAS_OPERATOR_NAME и GEOATLAS_OPERATOR_CONTACT_EMAIL)."
        )
    return {
        "legal_status": op["status"],
        "legal_ready": legal_ready,
        "public_launch_ready": legal_ready,
        "operator_requisites_filled": op["requisites_filled"],
        "operator_address_filled": op["address_filled"],
        "registration_enabled": registration_enabled,
        "pd_legal_basis": pd_legal_basis,
        "blockers": blockers,
    }


def registration_policy() -> dict[str, Any]:
    """Determine technical registration availability independently of operator legal readiness."""
    readiness = public_launch_readiness()
    registration_enabled = readiness["registration_enabled"]
    legal_ready = readiness["legal_ready"]
    pd_legal_basis = readiness["pd_legal_basis"]
    require_pd_consent = pd_legal_basis == "consent"

    if not registration_enabled:
        return {
            "allowed": False,
            "mode": "disabled",
            "registration_enabled": False,
            "legal_ready": legal_ready,
            "public_launch_ready": readiness["public_launch_ready"],
            "public_launch_blockers": readiness["blockers"],
            "legal_status": readiness["legal_status"],
            "pd_legal_basis": pd_legal_basis,
            "require_pd_consent": require_pd_consent,
            "notice": "Регистрация новых пользователей временно отключена администратором.",
        }
    return {
        "allowed": True,
        "mode": "approved" if legal_ready else "enabled_draft",
        "registration_enabled": True,
        "legal_ready": legal_ready,
        "public_launch_ready": readiness["public_launch_ready"],
        "public_launch_blockers": readiness["blockers"],
        "legal_status": readiness["legal_status"],
        "pd_legal_basis": pd_legal_basis,
        "require_pd_consent": require_pd_consent,
        "notice": "",
    }


def _minimize_user_agent(ua: str) -> str:
    """Minimize User-Agent for proportionality under 152-ФЗ (no raw IP or bloated strings)."""
    compact = re.sub(r"\s+", " ", (ua or "").strip())
    return compact[:100]


def _add_business_days(ts: float, business_days: int) -> float:
    dt = datetime.fromtimestamp(float(ts), tz=timezone.utc)
    remaining = int(business_days)
    while remaining > 0:
        dt = dt + timedelta(days=1)
        if dt.weekday() < 5:
            remaining -= 1
    return dt.timestamp()


def _request_deadline_info(
    request_type: str,
    created_at: float,
    status: str,
    now: float | None = None,
) -> dict[str, Any]:
    cur_now = float(now if now is not None else time.time())
    if request_type == "rectify":
        due_at = _add_business_days(created_at, 7)
        basis = "7 раб. дн. (ч. 3 ст. 20, ч. 1 ст. 21 152-ФЗ)"
    elif request_type in ("access_info", "delete_account"):
        due_at = _add_business_days(created_at, 10)
        basis = "10 раб. дн., продл. до +5 (ч. 1 ст. 20 152-ФЗ)"
    else:
        due_at = float(created_at) + 30 * 86400
        basis = "до 30 дн. (ч. 5 ст. 21 152-ФЗ)"
    is_open = status in ("open", "in_review")
    remaining_sec = due_at - cur_now
    days_remaining = int(remaining_sec // 86400)
    return {
        "due_at": due_at,
        "deadline_basis": basis,
        "days_remaining": days_remaining,
        "is_overdue": bool(is_open and remaining_sec < 0),
        "is_due_soon": bool(is_open and 0 <= remaining_sec <= 3 * 86400),
    }


def _build_raw_docs(op: dict[str, Any]) -> list[dict[str, Any]]:
    """Return structured legal documents for /privacy, /terms, /consent, /cookies, /licenses, /legal."""
    st_label = "УТВЕРЖДЕНО" if op["status"] == "approved" else "ЧЕРНОВИК / ПРОЕКТ (НЕ УТВЕРЖДЁН ОПЕРАТОРОМ)"
    return [
        {
            "doc_key": "privacy",
            "route": "/privacy",
            "version": "1.0-draft",
            "title": "Политика обработки персональных данных",
            "status_label": st_label,
            "summary": f"Статус документа: {st_label}. До утверждения реквизитов оператором носит информационный характер.",
            "sections": [
                {
                    "heading": "1. Общие положения и оператор",
                    "body": (
                        f"Оператор (предполагаемый): {op['operator_name']}. Адрес: {op['operator_address']}. "
                        f"Контакт для обращений субъектов ПДн: {op['operator_email']}. "
                        "Настоящий проект разработан в соответствии со ст. 18.1 Федерального закона № 152-ФЗ «О персональных данных»."
                    ),
                },
                {
                    "heading": "2. Цели и состав обрабатываемых данных",
                    "body": (
                        "Учётная запись и обучение: ФИО/имя пользователя, адрес e-mail, учебная группа, роль, хеш пароля (scrypt), "
                        "технические токены сессий (SHA-256 с перцем), учебные проекты, ответы на задания, прогресс по главам атласов. "
                        "Избыточные и специальные категории ПДн (ст. 10–11 152-ФЗ) не запрашиваются."
                    ),
                },
                {
                    "heading": "3. Сроки хранения, локализация и права субъектов",
                    "body": (
                        "База данных SQLite и пользовательские материалы размещаются на сервере развёртывания платформы. "
                        "Пользователь вправе просматривать историю согласий, исправлять профиль, запрашивать справку о данных, "
                        "отзывать согласие и инициировать удаление учётной записи через кабинет конфиденциальности (/account/privacy). "
                        "Образовательные результаты, подлежащие хранению по 273-ФЗ, не удаляются автоматически и рассматриваются ответственным сотрудником."
                    ),
                },
            ],
        },
        {
            "doc_key": "terms",
            "route": "/terms",
            "version": "1.0-draft",
            "title": "Пользовательское соглашение",
            "status_label": st_label,
            "summary": "Условия использования веб-ГИС и образовательной платформы GeoAtlas.",
            "sections": [
                {
                    "heading": "1. Назначение платформы",
                    "body": (
                        "GeoAtlas является учебно-методическим и исследовательским геоинформационным комплексом (в том числе по 273-ФЗ и ПП РФ № 1678). "
                        "Картографические материалы и статистика носят учебный и научно-информационный характер и не заменяют государственные топографические карты и данные ЕГРН."
                    ),
                },
                {
                    "heading": "2. Пользовательские материалы и ограничения",
                    "body": (
                        "Преподаватели и студенты несут ответственность за правомерность публикуемых описаний, проектов и загружаемых файлов. "
                        "Запрещена публикация недопустимого HTML/скриптов, чужих персональных данных без законного основания и материалов с нарушением авторских прав. "
                        "При поступлении жалобы администратор вправе временно ограничить доступ к материалу до рассмотрения."
                    ),
                },
                {
                    "heading": "3. Разграничение аттестации и академическая добросовестность",
                    "body": (
                        "Тренировочные тесты, практикум и отметки прохождения глав атласов предназначены для самоконтроля и обратной связи. "
                        "Оценка открытых исследований выполняется преподавателем вручную. Система не гарантирует 100% защиту от нарушений самостоятельности выполнения."
                    ),
                },
            ],
        },
        {
            "doc_key": "consent",
            "route": "/consent",
            "version": "1.0-draft",
            "title": "Согласие на обработку персональных данных",
            "status_label": st_label,
            "summary": "Отдельное согласие в соответствии с ч. 1 ст. 9 152-ФЗ (в редакции, действующей с 01.09.2025).",
            "sections": [
                {
                    "heading": "1. Отдельный характер согласия",
                    "body": (
                        "Настоящее согласие оформляется и подтверждается субъектом ПДн отдельно от Пользовательского соглашения и иных документов. "
                        "При регистрации требуется явный незаполненный по умолчанию выбор пользователя; необязательные уведомления выделены отдельным необязательным пунктом."
                    ),
                },
                {
                    "heading": "2. Перечень данных и действия",
                    "body": (
                        f"Оператор (предполагаемый): {op['operator_name']}. Действия: сбор, запись, систематизация, накопление, хранение, "
                        "уточнение (обновление, изменение), извлечение, использование, обезличивание, блокирование, удаление и уничтожение в среде SQLite платформы GeoAtlas."
                    ),
                },
                {
                    "heading": "3. Срок действия и порядок отзыва",
                    "body": (
                        "Согласие действует до достижения целей обработки или до отзыва субъектом в кабинете /account/privacy либо через обращение к оператору. "
                        "Отзыв согласия не затрагивает обязательное хранение результатов обучения при наличии иного законного основания по ст. 6 152-ФЗ и 273-ФЗ."
                    ),
                },
            ],
        },
        {
            "doc_key": "cookies",
            "route": "/cookies",
            "version": "1.0-draft",
            "title": "Информация об использовании файлов cookie и локального хранилища",
            "status_label": st_label,
            "summary": "Состав технических cookie-файлов и параметров браузера.",
            "sections": [
                {
                    "heading": "1. Строго необходимые технические cookie",
                    "body": (
                        "Для поддержания авторизованной сессии используется HttpOnly cookie сессии (SameSite=Lax, Secure в HTTPS-окружении), "
                        "содержащий криптографический идентификатор сессии без персональных данных в открытом виде. Рекламные и трекинговые cookie не применяются."
                    ),
                },
                {
                    "heading": "2. Локальное хранилище и Service Worker",
                    "body": (
                        "В localStorage сохраняются настройки интерфейса (светлая/тёмная тема, временное состояние черновиков без секретов). "
                        "Service Worker (sw.js) кэширует только публичные статические ресурсы и не кэширует персональные API (/api/auth/, /api/privacy/, /account/)."
                    ),
                },
            ],
        },
        {
            "doc_key": "licenses",
            "route": "/licenses",
            "version": "1.0-draft",
            "title": "Лицензии, источники геоданных и правообладатели",
            "status_label": st_label,
            "summary": "Обязательная атрибуция картографических и статистических наборов и сторонних библиотек.",
            "sections": [
                {
                    "heading": "1. Картографические и статистические источники",
                    "body": (
                        "© OpenStreetMap contributors (ODbL 1.0); Copernicus DEM GLO-30 Public (© DLR / Airbus / ESA); "
                        "Copernicus Sentinel data 2025 (Sentinel-2 L2A пилот); © ESA WorldCover project 2020/2021 (CC BY 4.0); "
                        "БДМО Росстата / «Если быть точным» (CC BY 4.0); фоновые подложки Esri и CARTO. "
                        "Полный реестр библиотек и уведомлений опубликован в файле THIRD_PARTY_NOTICES.md и на странице /methodology."
                    ),
                },
                {
                    "heading": "2. Ограниченные и отключённые наборы",
                    "body": (
                        "HydroSHEDS v1 (HydroBASINS / HydroRIVERS © WWF) исключён из публичного кода и Docker-образа по лицензионному ограничению редистрибуции; "
                        "активируется только локально оператором при наличии правовых оснований. Карта России (GADM/OSM) и экспериментальные пилотные регионы отключены (HTTP 503)."
                    ),
                },
            ],
        },
        {
            "doc_key": "legal",
            "route": "/legal",
            "version": "1.0-draft",
            "title": "Общая правовая информация и статус релиза",
            "status_label": st_label,
            "summary": "Единый указатель правовых документов GeoAtlas 3.0.0-rc2 и контактов оператора.",
            "sections": [
                {
                    "heading": "1. Статус правового комплекта",
                    "body": (
                        f"Текущий статус: {st_label}. До формального утверждения приказом/согласованием Отдела защиты персональных данных "
                        f"и юридической службы университета документы носят статус проектов. Реквизиты оператора: {op['operator_name']} ({op['operator_email']})."
                    ),
                },
                {
                    "heading": "2. Навигация по разделам",
                    "body": (
                        "Доступные документы: /privacy (Политика ПДн), /terms (Пользовательское соглашение), /consent (Отдельное согласие ПДн), "
                        "/cookies (Cookie и локальное хранилище), /licenses (Лицензии и правообладатели), а также /account/privacy (Кабинет конфиденциальности)."
                    ),
                },
            ],
        },
    ]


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


def _clean(value: Any, *, field: str, max_len: int, required: bool = False) -> str:
    txt = str("" if value is None else value).strip()
    if _UNSAFE_RE.search(txt):
        raise LegalError(400, f"Недопустимое содержимое в поле «{field}»")
    if required and not txt:
        raise LegalError(400, f"Поле «{field}» не может быть пустым")
    if len(txt) > max_len:
        raise LegalError(400, f"Поле «{field}» превышает {max_len} символов")
    return txt


def get_legal_documents_bundle() -> dict[str, Any]:
    op = _operator_config()
    docs = []
    for raw in _build_raw_docs(op):
        canonical = json.dumps(
            {"version": raw["version"], "title": raw["title"], "sections": raw["sections"]},
            ensure_ascii=False,
            sort_keys=True,
        )
        sha = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        docs.append({**raw, "status": op["status"], "sha256": sha})
    return {"status": op["status"], "operator": op, "documents": docs}


def ensure_legal_documents() -> None:
    bundle = get_legal_documents_bundle()
    status = bundle["status"]
    approved_by = bundle["operator"]["approved_by_label"]
    with _read_conn() as conn:
        rows = conn.execute(
            "SELECT doc_key, version, status, content_sha256 FROM legal_document_versions"
        ).fetchall()
    existing = {(r["doc_key"], r["version"]): (r["status"], r["content_sha256"]) for r in rows}
    needed = [
        d for d in bundle["documents"]
        if existing.get((d["doc_key"], d["version"])) != (status, d["sha256"])
    ]
    if not needed:
        return
    now = time.time()
    with _transaction() as conn:
        for d in needed:
            conn.execute(
                """INSERT INTO legal_document_versions
                   (doc_key, version, title, status, effective_at, content_sha256, approved_by_label, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(doc_key, version) DO UPDATE SET
                   title=excluded.title, status=excluded.status, effective_at=excluded.effective_at,
                   content_sha256=excluded.content_sha256, approved_by_label=excluded.approved_by_label,
                   updated_at=excluded.updated_at""",
                (
                    d["doc_key"],
                    d["version"],
                    d["title"],
                    status,
                    now if status == "approved" else None,
                    d["sha256"],
                    approved_by,
                    now,
                ),
            )


def get_doc_meta(doc_key: str) -> dict[str, Any]:
    ensure_legal_documents()
    bundle = get_legal_documents_bundle()
    for d in bundle["documents"]:
        if d["doc_key"] == doc_key:
            return d
    raise LegalError(404, "Юридический документ не найден")


def validate_doc_acceptance(
    doc_key: str,
    *,
    doc_version: str = "",
    doc_sha256: str = "",
) -> dict[str, Any]:
    meta = get_doc_meta(doc_key)
    ver_in = doc_version.strip()
    sha_in = doc_sha256.strip().lower()
    if ver_in and ver_in != meta["version"]:
        raise LegalError(
            409,
            f"Версия документа «{doc_key}» устарела ({ver_in} != {meta['version']}). Обновите страницу и ознакомьтесь с актуальной редакцией.",
        )
    if sha_in and sha_in != meta["sha256"].lower():
        raise LegalError(
            409,
            f"Контрольная сумма SHA-256 документа «{doc_key}» не совпадает с актуальным текстом. Обновите страницу и повторите подтверждение.",
        )
    return meta


def record_consent(
    user_id: int,
    doc_key: str,
    purpose: str,
    *,
    doc_version: str = "",
    doc_sha256: str = "",
    ip_hash: str = "",
    user_agent: str = "",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if purpose not in VALID_CONSENT_PURPOSES:
        raise LegalError(400, "Недопустимая цель согласия")
    meta = validate_doc_acceptance(doc_key, doc_version=doc_version, doc_sha256=doc_sha256)
    ver = meta["version"]
    now = time.time()
    evidence = {
        "route": meta["route"],
        "document_status": meta["status"],
        "ip_hash": ip_hash[:64] if ip_hash else "",
        "user_agent": _minimize_user_agent(user_agent),
        "proof_retention_days": CONSENT_PROOF_RETENTION_DAYS,
        "proof_expires_at": int(now + CONSENT_PROOF_RETENTION_DAYS * 86400),
        **(extra or {}),
    }
    with _transaction() as conn:
        cur = conn.execute(
            """INSERT INTO user_consents
               (user_id, doc_key, doc_version, purpose, status, granted_at, revoked_at, doc_sha256, evidence_json)
               VALUES (?, ?, ?, ?, 'granted', ?, NULL, ?, ?)""",
            (user_id, doc_key, ver, purpose, now, meta["sha256"], json.dumps(evidence, ensure_ascii=False)),
        )
        cid = int(cur.lastrowid)
        if purpose == "optional_notifications":
            conn.execute(
                """INSERT INTO user_privacy_prefs(user_id, optional_email_notifications, updated_at)
                   VALUES (?, 1, ?)
                   ON CONFLICT(user_id) DO UPDATE SET optional_email_notifications=1, updated_at=excluded.updated_at""",
                (user_id, now),
            )
    db.record_audit_event(
        "pd_consent_granted",
        actor_role="user",
        summary=f"Зафиксировано согласие {doc_key} ({ver}) по цели {purpose}",
        meta={"doc_key": doc_key, "version": ver, "purpose": purpose},
    )
    return {
        "id": cid,
        "doc_key": doc_key,
        "doc_version": ver,
        "purpose": purpose,
        "status": "granted",
        "granted_at": now,
        "revoked_at": None,
        "doc_sha256": meta["sha256"],
    }


def is_pd_processing_restricted(user_id: int) -> bool:
    """True when the user explicitly revoked personal_data_processing consent and has not re-granted it."""
    with _read_conn() as conn:
        row = conn.execute(
            """SELECT status FROM user_consents
               WHERE user_id=? AND purpose='personal_data_processing'
               ORDER BY id DESC LIMIT 1""",
            (user_id,),
        ).fetchone()
    return bool(row and row["status"] == "revoked")


def require_pd_processing_allowed(user_id: int) -> None:
    if is_pd_processing_restricted(user_id):
        raise LegalError(
            403,
            "Обработка персональных данных для новых операций приостановлена после отзыва согласия "
            "(ст. 9, 21 152-ФЗ). Возобновите согласие в кабинете /account/privacy или дождитесь решения оператора.",
        )


def can_send_optional_email(user_id: int) -> bool:
    """True only when user has active notification preference, active opt-in consent, and non-revoked PD consent."""
    if is_pd_processing_restricted(user_id):
        return False
    with _read_conn() as conn:
        pref = conn.execute(
            "SELECT optional_email_notifications FROM user_privacy_prefs WHERE user_id=?",
            (user_id,),
        ).fetchone()
        if not pref or not bool(pref["optional_email_notifications"]):
            return False
        consent = conn.execute(
            """SELECT status FROM user_consents
               WHERE user_id=? AND purpose='optional_notifications'
               ORDER BY id DESC LIMIT 1""",
            (user_id,),
        ).fetchone()
    return bool(consent and consent["status"] == "granted")


def list_user_consents(user_id: int) -> list[dict[str, Any]]:
    ensure_legal_documents()
    with _read_conn() as conn:
        rows = conn.execute(
            """SELECT id, doc_key, doc_version, purpose, status, granted_at, revoked_at, doc_sha256, evidence_json
               FROM user_consents WHERE user_id=? ORDER BY granted_at DESC, id DESC""",
            (user_id,),
        ).fetchall()
    return [
        {
            "id": r["id"],
            "doc_key": r["doc_key"],
            "doc_version": r["doc_version"],
            "purpose": r["purpose"],
            "status": r["status"],
            "granted_at": r["granted_at"],
            "revoked_at": r["revoked_at"],
            "doc_sha256": r["doc_sha256"],
            "evidence": json.loads(r["evidence_json"] or "{}"),
        }
        for r in rows
    ]


def revoke_consent(user_id: int, consent_id: int, *, reason: str = "") -> dict[str, Any]:
    clean_reason = _clean(reason, field="Причина отзыва", max_len=500)
    now = time.time()
    with _transaction() as conn:
        row = conn.execute("SELECT * FROM user_consents WHERE id=?", (consent_id,)).fetchone()
        if not row:
            raise LegalError(404, "Запись согласия не найдена")
        if int(row["user_id"]) != int(user_id):
            raise LegalError(403, "Нельзя отозвать чужое согласие")
        if row["status"] == "revoked":
            raise LegalError(409, "Согласие уже отозвано")
        conn.execute(
            "UPDATE user_consents SET status='revoked', revoked_at=? WHERE id=? AND user_id=?",
            (now, consent_id, user_id),
        )
        if row["purpose"] in ("optional_notifications", "personal_data_processing"):
            conn.execute(
                """INSERT INTO user_privacy_prefs(user_id, optional_email_notifications, updated_at)
                   VALUES (?, 0, ?)
                   ON CONFLICT(user_id) DO UPDATE SET optional_email_notifications=0, updated_at=excluded.updated_at""",
                (user_id, now),
            )
        if row["purpose"] == "personal_data_processing":
            conn.execute(
                """UPDATE user_consents SET status='revoked', revoked_at=?
                   WHERE user_id=? AND purpose='optional_notifications' AND status='granted'""",
                (now, user_id),
            )
        ticket_reason = clean_reason or (
            "Отзыв согласия на обработку ПДн в кабинете (ст. 9, ч. 5 ст. 21 152-ФЗ)"
            if row["purpose"] == "personal_data_processing"
            else ""
        )
        if ticket_reason:
            req_id = f"req_{uuid.uuid4().hex[:12]}"
            conn.execute(
                """INSERT INTO privacy_requests(id, user_id, request_type, status, payload_json, created_at, updated_at)
                   VALUES (?, ?, 'revoke_consent', 'open', ?, ?, ?)""",
                (
                    req_id,
                    user_id,
                    json.dumps(
                        {
                            "consent_id": consent_id,
                            "doc_key": row["doc_key"],
                            "purpose": row["purpose"],
                            "reason": ticket_reason,
                        },
                        ensure_ascii=False,
                    ),
                    now,
                    now,
                ),
            )
    db.record_audit_event(
        "pd_consent_revoked",
        actor_role="user",
        summary=f"Отозвано согласие #{consent_id} ({row['doc_key']}, {row['purpose']})",
    )
    return {
        "id": consent_id,
        "purpose": row["purpose"],
        "status": "revoked",
        "revoked_at": now,
        "pd_processing_restricted": is_pd_processing_restricted(user_id),
        "optional_email_notifications": can_send_optional_email(user_id),
    }


def list_active_sessions(user_id: int, current_session_hash: str | None = None) -> list[dict[str, Any]]:
    now = time.time()
    with _read_conn() as conn:
        rows = conn.execute(
            """SELECT session_id_hash, auth_method, created_at, expires_at
               FROM user_sessions
               WHERE user_id=? AND revoked=0 AND expires_at > ?
               ORDER BY created_at DESC""",
            (user_id, now),
        ).fetchall()
    return [
        {
            "session_id": r["session_id_hash"][:12],
            "auth_method": r["auth_method"],
            "created_at": r["created_at"],
            "expires_at": r["expires_at"],
            "is_current": bool(current_session_hash and r["session_id_hash"] == current_session_hash),
        }
        for r in rows
    ]


def revoke_user_session(user_id: int, session_prefix: str) -> dict[str, Any]:
    prefix = re.sub(r"[^a-fA-F0-9]", "", (session_prefix or "").strip())
    if len(prefix) < 8:
        raise LegalError(400, "Некорректный идентификатор сессии")
    with _transaction() as conn:
        rows = conn.execute(
            "SELECT session_id_hash FROM user_sessions WHERE user_id=? AND revoked=0 AND session_id_hash LIKE ?",
            (user_id, f"{prefix}%"),
        ).fetchall()
        if not rows:
            raise LegalError(404, "Активная сессия не найдена")
        conn.execute(
            "UPDATE user_sessions SET revoked=1 WHERE user_id=? AND session_id_hash LIKE ?",
            (user_id, f"{prefix}%"),
        )
    return {"revoked_count": len(rows)}


def revoke_other_sessions(user_id: int, current_session_hash: str | None) -> dict[str, Any]:
    with _transaction() as conn:
        if current_session_hash:
            cur = conn.execute(
                "UPDATE user_sessions SET revoked=1 WHERE user_id=? AND revoked=0 AND session_id_hash != ?",
                (user_id, current_session_hash),
            )
        else:
            cur = conn.execute(
                "UPDATE user_sessions SET revoked=1 WHERE user_id=? AND revoked=0",
                (user_id,),
            )
    return {"revoked_count": int(cur.rowcount or 0)}


def update_privacy_prefs(user_id: int, optional_email_notifications: bool) -> dict[str, Any]:
    enable = bool(optional_email_notifications)
    if enable and is_pd_processing_restricted(user_id):
        raise LegalError(
            403,
            "Невозможно включить необязательные уведомления при отозванном согласии на обработку ПДн.",
        )
    now = time.time()
    val = 1 if enable else 0
    needs_consent_grant = False
    with _transaction() as conn:
        conn.execute(
            """INSERT INTO user_privacy_prefs(user_id, optional_email_notifications, updated_at)
               VALUES (?, ?, ?)
               ON CONFLICT(user_id) DO UPDATE SET optional_email_notifications=excluded.optional_email_notifications, updated_at=excluded.updated_at""",
            (user_id, val, now),
        )
        if not enable:
            conn.execute(
                """UPDATE user_consents SET status='revoked', revoked_at=?
                   WHERE user_id=? AND purpose='optional_notifications' AND status='granted'""",
                (now, user_id),
            )
        else:
            latest_opt = conn.execute(
                """SELECT status FROM user_consents
                   WHERE user_id=? AND purpose='optional_notifications'
                   ORDER BY id DESC LIMIT 1""",
                (user_id,),
            ).fetchone()
            needs_consent_grant = not (latest_opt and latest_opt["status"] == "granted")
    if enable and needs_consent_grant:
        record_consent(
            user_id,
            "privacy",
            "optional_notifications",
            extra={"source": "privacy_prefs"},
        )
    return {
        "optional_email_notifications": bool(val),
        "can_send_optional_email": can_send_optional_email(user_id),
        "updated_at": now,
    }


def rectify_user_profile(user_id: int, *, full_name: str, grp: str = "") -> dict[str, Any]:
    clean_name = _clean(full_name, field="Имя / ФИО", max_len=120, required=True)
    clean_grp = _clean(grp, field="Учебная группа", max_len=60, required=False)
    now = time.time()
    with _transaction() as conn:
        conn.execute(
            "UPDATE users SET full_name=?, grp=?, updated_at=? WHERE id=?",
            (clean_name, clean_grp, now, user_id),
        )
    db.record_audit_event("pd_profile_rectified", actor_role="user", summary="Пользователь уточнил профиль")
    return {"full_name": clean_name, "grp": clean_grp, "updated_at": now}


def create_privacy_request(user_id: int, request_type: str, note: str = "") -> dict[str, Any]:
    if request_type not in VALID_REQUEST_TYPES:
        raise LegalError(400, "Недопустимый тип обращения по персональным данным")
    clean_note = _clean(note, field="Комментарий", max_len=1000)
    req_id = f"pr_{uuid.uuid4().hex[:12]}"
    now = time.time()
    payload = {"note": clean_note}
    with _transaction() as conn:
        conn.execute(
            """INSERT INTO privacy_requests(id, user_id, request_type, status, payload_json, created_at, updated_at)
               VALUES (?, ?, ?, 'open', ?, ?, ?)""",
            (req_id, user_id, request_type, json.dumps(payload, ensure_ascii=False), now, now),
        )
    db.record_audit_event(
        "pd_request_created",
        actor_role="user",
        summary=f"Обращение субъекта ПДн: {request_type}",
        meta={"request_type": request_type, "request_id": req_id},
    )
    return {
        "id": req_id,
        "request_type": request_type,
        "status": "open",
        "payload": payload,
        "resolution_note": "",
        "created_at": now,
        "updated_at": now,
        **_request_deadline_info(request_type, now, "open", now=now),
    }


def get_privacy_overview(user_id: int, current_session_hash: str | None = None) -> dict[str, Any]:
    ensure_legal_documents()
    bundle = get_legal_documents_bundle()
    consent_doc = next(d for d in bundle["documents"] if d["doc_key"] == "consent")
    privacy_doc = next(d for d in bundle["documents"] if d["doc_key"] == "privacy")
    with _read_conn() as conn:
        u = conn.execute(
            "SELECT id, email, full_name, grp, role, email_verified, university_verified, accepted_terms_at, created_at FROM users WHERE id=?",
            (user_id,),
        ).fetchone()
        if not u:
            raise LegalError(404, "Пользователь не найден")
        pref = conn.execute(
            "SELECT optional_email_notifications, updated_at FROM user_privacy_prefs WHERE user_id=?",
            (user_id,),
        ).fetchone()
        req_rows = conn.execute(
            "SELECT id, request_type, status, payload_json, resolution_note, created_at, updated_at FROM privacy_requests WHERE user_id=? ORDER BY created_at DESC",
            (user_id,),
        ).fetchall()
    consents = list_user_consents(user_id)
    has_active_consent = any(
        c["doc_key"] == "consent"
        and c["purpose"] == "personal_data_processing"
        and c["status"] == "granted"
        and c["doc_version"] == consent_doc["version"]
        for c in consents
    )
    now = time.time()
    restricted = is_pd_processing_restricted(user_id)
    return {
        "profile": dict(u),
        "legal_status": bundle["status"],
        "operator": bundle["operator"],
        "current_consent_version": consent_doc["version"],
        "current_consent_sha256": consent_doc["sha256"],
        "current_privacy_version": privacy_doc["version"],
        "current_privacy_sha256": privacy_doc["sha256"],
        "requires_consent_review": not has_active_consent,
        "pd_processing_restricted": restricted,
        "can_send_optional_email": can_send_optional_email(user_id),
        "preferences": {
            "optional_email_notifications": False if restricted else (bool(pref["optional_email_notifications"]) if pref else False),
            "updated_at": pref["updated_at"] if pref else None,
        },
        "consents": consents,
        "requests": [
            {
                "id": r["id"],
                "request_type": r["request_type"],
                "status": r["status"],
                "payload": json.loads(r["payload_json"] or "{}"),
                "resolution_note": r["resolution_note"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
                **_request_deadline_info(r["request_type"], r["created_at"], r["status"], now=now),
            }
            for r in req_rows
        ],
        "sessions": list_active_sessions(user_id, current_session_hash=current_session_hash),
    }


def export_user_personal_data(user_id: int) -> dict[str, Any]:
    overview = get_privacy_overview(user_id)
    with _read_conn() as conn:
        u = overview["profile"]
        email = u["email"]
        res_cnt = conn.execute("SELECT COUNT(*) FROM results WHERE lower(email)=?", (email.lower(),)).fetchone()[0]
        lab_rows = conn.execute(
            "SELECT id, title, region, created_at, updated_at FROM lab_projects WHERE user_id=? ORDER BY updated_at DESC",
            (user_id,),
        ).fetchall()
        grp_rows = conn.execute(
            "SELECT g.id, g.name, g.discipline FROM edu_members m JOIN edu_groups g ON g.id=m.group_id WHERE m.user_id=?",
            (user_id,),
        ).fetchall()
        sub_cnt = conn.execute("SELECT COUNT(*) FROM edu_submissions WHERE student_id=?", (user_id,)).fetchone()[0]
        atl_cnt = conn.execute("SELECT COUNT(*) FROM edu_atlases WHERE owner_id=?", (user_id,)).fetchone()[0]
        prog_cnt = conn.execute("SELECT COUNT(*) FROM edu_atlas_progress WHERE user_id=?", (user_id,)).fetchone()[0]
    return {
        "generated_at": time.time(),
        "legal_status": overview["legal_status"],
        "profile": u,
        "preferences": overview["preferences"],
        "consents": overview["consents"],
        "privacy_requests": overview["requests"],
        "active_sessions_count": len(overview["sessions"]),
        "educational_summary": {
            "quiz_results_count": int(res_cnt or 0),
            "lab_projects": [dict(r) for r in lab_rows],
            "education_groups": [dict(r) for r in grp_rows],
            "education_submissions_count": int(sub_cnt or 0),
            "authored_atlases_count": int(atl_cnt or 0),
            "atlas_chapter_progress_count": int(prog_cnt or 0),
        },
        "retention_note": (
            "Образовательные результаты, подлежащие учёту по 273-ФЗ, не удаляются автоматически и подлежат рассмотрению ответственным представителем оператора."
        ),
    }


def is_content_restricted(conn: Any, target_type: str, target_id: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM content_restrictions WHERE target_type=? AND target_id=?",
        (target_type, target_id),
    ).fetchone()
    return row is not None


def create_content_report(
    reporter_user_id: int,
    *,
    target_type: str,
    target_id: str,
    reason: str,
    details: str = "",
) -> dict[str, Any]:
    if target_type not in VALID_REPORT_TARGETS:
        raise LegalError(400, "Недопустимый тип объекта жалобы")
    tid = _clean(target_id, field="Идентификатор материала", max_len=120, required=True)
    clean_reason = _clean(reason, field="Причина обращения", max_len=200, required=True)
    clean_details = _clean(details, field="Пояснение", max_len=1500, required=False)
    rid = f"rep_{uuid.uuid4().hex[:12]}"
    now = time.time()
    with _transaction() as conn:
        conn.execute(
            """INSERT INTO content_reports
               (id, reporter_user_id, target_type, target_id, reason, details, status, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?)""",
            (rid, reporter_user_id, target_type, tid, clean_reason, clean_details, now, now),
        )
    db.record_audit_event(
        "content_report_created",
        actor_role="user",
        summary=f"Поступила жалоба на {target_type}:{tid}",
        meta={"report_id": rid, "target_type": target_type, "target_id": tid},
    )
    return {"id": rid, "target_type": target_type, "target_id": tid, "status": "open", "created_at": now}


def list_privacy_requests_admin() -> list[dict[str, Any]]:
    now = time.time()
    with _read_conn() as conn:
        rows = conn.execute(
            """SELECT r.*, u.email, u.full_name, u.role FROM privacy_requests r
               JOIN users u ON u.id=r.user_id ORDER BY r.created_at DESC"""
        ).fetchall()
    items: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        try:
            item["payload"] = json.loads(item.get("payload_json") or "{}")
        except Exception:
            item["payload"] = {}
        item.update(_request_deadline_info(item["request_type"], item["created_at"], item["status"], now=now))
        items.append(item)
    return items


def resolve_privacy_request_admin(admin_id: int, req_id: str, *, status: str, resolution_note: str = "") -> dict[str, Any]:
    if status not in ("in_review", "resolved", "rejected"):
        raise LegalError(400, "Недопустимый статус обращения")
    clean_note = _clean(resolution_note, field="Решение", max_len=1000)
    now = time.time()
    with _transaction() as conn:
        row = conn.execute("SELECT id FROM privacy_requests WHERE id=?", (req_id,)).fetchone()
        if not row:
            raise LegalError(404, "Обращение не найдено")
        conn.execute(
            "UPDATE privacy_requests SET status=?, resolution_note=?, reviewed_by=?, updated_at=? WHERE id=?",
            (status, clean_note, admin_id, now, req_id),
        )
    db.record_audit_event("pd_request_resolved", actor_role="admin", summary=f"Обращение {req_id} -> {status}")
    return {"id": req_id, "status": status, "resolution_note": clean_note, "updated_at": now}


def list_content_reports_admin() -> list[dict[str, Any]]:
    with _read_conn() as conn:
        rows = conn.execute(
            """SELECT r.*, u.email AS reporter_email FROM content_reports r
               LEFT JOIN users u ON u.id=r.reporter_user_id ORDER BY r.created_at DESC"""
        ).fetchall()
    return [dict(r) for r in rows]


def resolve_content_report_admin(admin_id: int, report_id: str, *, action: str, admin_note: str = "") -> dict[str, Any]:
    if action not in ("restrict", "unrestrict", "dismiss"):
        raise LegalError(400, "Допустимые действия: restrict, unrestrict, dismiss")
    note = _clean(admin_note, field="Комментарий администратора", max_len=1000)
    now = time.time()
    with _transaction() as conn:
        row = conn.execute("SELECT * FROM content_reports WHERE id=?", (report_id,)).fetchone()
        if not row:
            raise LegalError(404, "Обращение о материале не найдено")
        new_status = "resolved_restricted" if action == "restrict" else ("resolved_unrestricted" if action == "unrestrict" else "resolved_dismissed")
        if action == "restrict":
            conn.execute(
                """INSERT INTO content_restrictions(target_type, target_id, restricted_at, restricted_by, reason)
                   VALUES (?, ?, ?, ?, ?)
                   ON CONFLICT(target_type, target_id) DO UPDATE SET
                   restricted_at=excluded.restricted_at, restricted_by=excluded.restricted_by, reason=excluded.reason""",
                (row["target_type"], row["target_id"], now, admin_id, note or row["reason"]),
            )
        elif action == "unrestrict":
            conn.execute(
                "DELETE FROM content_restrictions WHERE target_type=? AND target_id=?",
                (row["target_type"], row["target_id"]),
            )
        conn.execute(
            "UPDATE content_reports SET status=?, admin_note=?, reviewed_by=?, updated_at=? WHERE id=?",
            (new_status, note, admin_id, now, report_id),
        )
    db.record_audit_event("content_report_resolved", actor_role="admin", summary=f"Жалоба {report_id}: {action}")
    return {"id": report_id, "status": new_status, "admin_note": note, "updated_at": now}


def _parse_feedback_history(raw: Any) -> list[dict[str, Any]]:
    if isinstance(raw, list):
        return [item for item in raw if isinstance(item, dict)]
    try:
        parsed = json.loads(raw or "[]")
        return [item for item in parsed if isinstance(item, dict)] if isinstance(parsed, list) else []
    except Exception:
        return []


def _sanitize_feedback_module(raw: Any) -> str:
    txt = _clean(raw, field="Модуль", max_len=120, required=False)
    # Strip query strings and fragments so tokens/params are never stored in metadata
    txt = txt.split("?", 1)[0].split("#", 1)[0].strip()
    return txt[:80]


def create_technical_feedback(
    user_id: int | None,
    *,
    category: str,
    summary: str,
    details: str = "",
    module: str = "",
    app_version: str = "",
    region: str = "",
) -> dict[str, Any]:
    cat = str(category or "").strip().lower()
    if cat not in VALID_FEEDBACK_CATEGORIES:
        raise LegalError(400, "Недопустимая категория технического обращения")
    clean_summary = _clean(summary, field="Краткое описание проблемы", max_len=200, required=True)
    clean_details = _clean(details, field="Подробности и шаги воспроизведения", max_len=2000, required=False)
    clean_module = _sanitize_feedback_module(module)
    clean_version = _clean(app_version, field="Версия приложения", max_len=40, required=False)
    clean_region = _clean(region, field="Регион", max_len=80, required=False)
    fb_id = f"fb_{uuid.uuid4().hex[:12]}"
    now = time.time()
    history = [
        {
            "ts": now,
            "actor_role": "user",
            "from_status": None,
            "to_status": "new",
            "note": "Обращение зарегистрировано",
        }
    ]
    with _transaction() as conn:
        conn.execute(
            """INSERT INTO technical_feedback
               (id, user_id, category, module, app_version, region, summary, details,
                status, admin_note, history_json, reviewed_by, created_at, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'new', '', ?, NULL, ?, ?)""",
            (
                fb_id,
                user_id,
                cat,
                clean_module,
                clean_version,
                clean_region,
                clean_summary,
                clean_details,
                json.dumps(history, ensure_ascii=False),
                now,
                now,
            ),
        )
    db.record_audit_event(
        "technical_feedback_created",
        actor_role="user",
        summary=f"Техническое обращение {fb_id} ({cat})",
        meta={"feedback_id": fb_id, "category": cat, "module": clean_module},
    )
    return {
        "id": fb_id,
        "category": cat,
        "category_label": FEEDBACK_CATEGORY_LABELS.get(cat, cat),
        "module": clean_module,
        "app_version": clean_version,
        "region": clean_region,
        "summary": clean_summary,
        "details": clean_details,
        "status": "new",
        "admin_note": "",
        "history": history,
        "created_at": now,
        "updated_at": now,
    }


def list_user_technical_feedback(user_id: int, limit: int = 50) -> list[dict[str, Any]]:
    lim = max(1, min(int(limit), 100))
    with _read_conn() as conn:
        rows = conn.execute(
            """SELECT id, category, module, app_version, region, summary, details,
                      status, admin_note, history_json, created_at, updated_at
               FROM technical_feedback
               WHERE user_id=?
               ORDER BY created_at DESC
               LIMIT ?""",
            (user_id, lim),
        ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["category_label"] = FEEDBACK_CATEGORY_LABELS.get(item["category"], item["category"])
        item["history"] = _parse_feedback_history(item.pop("history_json", "[]"))
        out.append(item)
    return out


def list_technical_feedback_admin(
    *,
    status: str = "",
    category: str = "",
    limit: int = 200,
) -> dict[str, Any]:
    st = str(status or "").strip().lower()
    cat = str(category or "").strip().lower()
    if st and st not in VALID_FEEDBACK_STATUSES:
        raise LegalError(400, "Недопустимый фильтр статуса")
    if cat and cat not in VALID_FEEDBACK_CATEGORIES:
        raise LegalError(400, "Недопустимый фильтр категории")
    lim = max(1, min(int(limit), 500))
    clauses: list[str] = []
    params: list[Any] = []
    if st:
        clauses.append("f.status = ?")
        params.append(st)
    if cat:
        clauses.append("f.category = ?")
        params.append(cat)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _read_conn() as conn:
        rows = conn.execute(
            f"""SELECT f.*, u.email AS reporter_email, u.full_name AS reporter_name
                FROM technical_feedback f
                LEFT JOIN users u ON u.id = f.user_id
                {where}
                ORDER BY f.created_at DESC
                LIMIT ?""",
            (*params, lim),
        ).fetchall()
        count_rows = conn.execute(
            "SELECT status, COUNT(*) AS cnt FROM technical_feedback GROUP BY status"
        ).fetchall()
    counts = {s: 0 for s in VALID_FEEDBACK_STATUSES}
    for cr in count_rows:
        if cr["status"] in counts:
            counts[cr["status"]] = int(cr["cnt"])
    counts["total"] = sum(counts.values())
    items: list[dict[str, Any]] = []
    for r in rows:
        item = dict(r)
        item["category_label"] = FEEDBACK_CATEGORY_LABELS.get(item["category"], item["category"])
        item["history"] = _parse_feedback_history(item.pop("history_json", "[]"))
        items.append(item)
    return {"items": items, "counts": counts}


def update_technical_feedback_admin(
    admin_id: int | None,
    feedback_id: str,
    *,
    status: str,
    admin_note: str = "",
) -> dict[str, Any]:
    st = str(status or "").strip().lower()
    if st not in VALID_FEEDBACK_STATUSES:
        raise LegalError(400, "Допустимые статусы: new, in_review, resolved, closed")
    clean_note = _clean(admin_note, field="Комментарий администратора", max_len=1500, required=False)
    reviewer_id = int(admin_id) if admin_id and int(admin_id) > 0 else None
    now = time.time()
    with _transaction() as conn:
        row = conn.execute("SELECT * FROM technical_feedback WHERE id=?", (feedback_id,)).fetchone()
        if not row:
            raise LegalError(404, "Техническое обращение не найдено")
        history = _parse_feedback_history(row["history_json"])
        history.append(
            {
                "ts": now,
                "actor_id": reviewer_id,
                "actor_role": "admin",
                "from_status": row["status"],
                "to_status": st,
                "note": clean_note,
            }
        )
        conn.execute(
            """UPDATE technical_feedback
               SET status=?, admin_note=?, history_json=?, reviewed_by=?, updated_at=?
               WHERE id=?""",
            (st, clean_note, json.dumps(history, ensure_ascii=False), reviewer_id, now, feedback_id),
        )
    db.record_audit_event(
        "technical_feedback_updated",
        actor_role="admin",
        summary=f"Техническое обращение {feedback_id}: {row['status']} -> {st}",
        meta={"feedback_id": feedback_id, "from_status": row["status"], "to_status": st},
    )
    return {
        "id": feedback_id,
        "status": st,
        "admin_note": clean_note,
        "history": history,
        "reviewed_by": reviewer_id,
        "updated_at": now,
    }
