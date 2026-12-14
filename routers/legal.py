"""FastAPI routes for legal documents, verifiable consents, personal privacy cabinet, and moderation."""
from __future__ import annotations

from pathlib import Path
import os
from typing import Any, Callable, Dict

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

import auth_service
import legal_store as store


class ConsentGrantRequest(BaseModel):
    doc_key: str = "consent"
    purpose: str = "personal_data_processing"
    doc_version: str = ""
    doc_sha256: str = ""


class ConsentRevokeRequest(BaseModel):
    reason: str = ""


class ProfileRectifyRequest(BaseModel):
    full_name: str
    grp: str = ""


class PrivacyPrefsRequest(BaseModel):
    optional_email_notifications: bool = False


class PrivacyTicketRequest(BaseModel):
    request_type: str
    note: str = ""


class ContentReportCreateRequest(BaseModel):
    target_type: str
    target_id: str
    reason: str
    details: str = ""


class AdminPrivacyResolveRequest(BaseModel):
    status: str
    resolution_note: str = ""


class AdminReportResolveRequest(BaseModel):
    action: str
    admin_note: str = ""


class TechnicalFeedbackCreateRequest(BaseModel):
    category: str
    summary: str
    details: str = ""
    module: str = ""
    app_version: str = ""
    region: str = ""


class AdminTechnicalFeedbackUpdateRequest(BaseModel):
    status: str
    admin_note: str = ""


def _call(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    try:
        return fn(*args, **kwargs)
    except store.LegalError as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc)) from exc


def register_legal_routes(
    app: FastAPI,
    *,
    base_dir: str | Path,
    require_authenticated_user: Callable[..., Dict[str, Any]],
    check_strict_admin: Callable[..., Dict[str, Any]],
    session_cookie_name: str,
    check_rate_limit: Callable[[str], bool],
) -> None:
    root = Path(base_dir)
    auth = Depends(require_authenticated_user)
    adm = Depends(check_strict_admin)

    def _html(name: str, fallback: str) -> HTMLResponse:
        p = root / name
        if not p.is_file():
            return HTMLResponse(f"<h1>{fallback}</h1>", status_code=200)
        return HTMLResponse(p.read_text(encoding="utf-8"), headers={"Cache-Control": "no-cache, must-revalidate"})

    def legal_page() -> HTMLResponse:
        return _html("legal.html", "Правовая информация GeoAtlas")

    def privacy_cabinet_page() -> HTMLResponse:
        return _html("privacy.html", "Кабинет конфиденциальности GeoAtlas")

    def api_legal_documents() -> dict[str, Any]:
        store.ensure_legal_documents()
        bundle = store.get_legal_documents_bundle()
        bundle["public_launch_ready"] = store.public_launch_readiness()["public_launch_ready"]
        return bundle

    def api_privacy_me(request: Request, user: dict[str, Any] = auth) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        raw_cookie = request.cookies.get(session_cookie_name)
        cur_hash = auth_service.hash_token(raw_cookie, "session") if raw_cookie else None
        return _call(store.get_privacy_overview, int(user["id"]), cur_hash)

    def api_privacy_export(user: dict[str, Any] = auth) -> JSONResponse:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        payload = _call(store.export_user_personal_data, int(user["id"]))
        return JSONResponse(
            content=payload,
            headers={
                "Cache-Control": "private, no-store, no-cache, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0",
                "X-Content-Type-Options": "nosniff",
            },
        )

    def api_privacy_profile(req: ProfileRectifyRequest, user: dict[str, Any] = auth) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        return {"profile": _call(store.rectify_user_profile, int(user["id"]), full_name=req.full_name, grp=req.grp)}

    def api_privacy_prefs(req: PrivacyPrefsRequest, user: dict[str, Any] = auth) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        return {"preferences": _call(store.update_privacy_prefs, int(user["id"]), req.optional_email_notifications)}

    def api_privacy_grant_consent(req: ConsentGrantRequest, request: Request, user: dict[str, Any] = auth) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        cip = request.client.host if request.client else "unknown"
        return {
            "consent": _call(
                store.record_consent,
                int(user["id"]),
                req.doc_key,
                req.purpose,
                doc_version=req.doc_version,
                doc_sha256=req.doc_sha256,
                ip_hash=auth_service.hash_token(cip, "consent-ip"),
                user_agent=request.headers.get("user-agent", ""),
            )
        }

    def api_privacy_revoke_consent(consent_id: int, req: ConsentRevokeRequest, user: dict[str, Any] = auth) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        return {"consent": _call(store.revoke_consent, int(user["id"]), consent_id, reason=req.reason)}

    def api_privacy_create_request(req: PrivacyTicketRequest, user: dict[str, Any] = auth) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        return {"request": _call(store.create_privacy_request, int(user["id"]), req.request_type, req.note)}

    def api_privacy_sessions(request: Request, user: dict[str, Any] = auth) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        raw_cookie = request.cookies.get(session_cookie_name)
        cur_hash = auth_service.hash_token(raw_cookie, "session") if raw_cookie else None
        return {"sessions": _call(store.list_active_sessions, int(user["id"]), cur_hash)}

    def api_privacy_delete_session(session_prefix: str, user: dict[str, Any] = auth) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        return _call(store.revoke_user_session, int(user["id"]), session_prefix)

    def api_privacy_revoke_others(request: Request, user: dict[str, Any] = auth) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        raw_cookie = request.cookies.get(session_cookie_name)
        cur_hash = auth_service.hash_token(raw_cookie, "session") if raw_cookie else None
        return _call(store.revoke_other_sessions, int(user["id"]), cur_hash)

    def api_legal_report(req: ContentReportCreateRequest, request: Request, user: dict[str, Any] = auth) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        cip = request.client.host if request.client else "unknown"
        if not check_rate_limit(f"report:{cip}:{user['id']}"):
            raise HTTPException(429, "Слишком много жалоб подряд. Подождите минуту.")
        return {
            "report": _call(
                store.create_content_report,
                int(user["id"]),
                target_type=req.target_type,
                target_id=req.target_id,
                reason=req.reason,
                details=req.details,
            )
        }

    def api_admin_privacy_requests(admin: dict[str, Any] = adm) -> dict[str, Any]:
        return {"requests": _call(store.list_privacy_requests_admin)}

    def api_admin_resolve_privacy_request(request_id: str, req: AdminPrivacyResolveRequest, admin: dict[str, Any] = adm) -> dict[str, Any]:
        return {"request": _call(store.resolve_privacy_request_admin, int(admin.get("id") or 0), request_id, status=req.status, resolution_note=req.resolution_note)}

    def api_admin_content_reports(admin: dict[str, Any] = adm) -> dict[str, Any]:
        return {"reports": _call(store.list_content_reports_admin)}

    def api_admin_resolve_content_report(report_id: str, req: AdminReportResolveRequest, admin: dict[str, Any] = adm) -> dict[str, Any]:
        return {"report": _call(store.resolve_content_report_admin, int(admin.get("id") or 0), report_id, action=req.action, admin_note=req.admin_note)}

    def api_feedback_meta() -> dict[str, Any]:
        return {
            "app_version": os.environ.get("GEOATLAS_APP_VERSION") or "4.0.0",
            "categories": [
                {"id": cid, "label": store.FEEDBACK_CATEGORY_LABELS[cid]}
                for cid in store.VALID_FEEDBACK_CATEGORIES
            ],
            "statuses": list(store.VALID_FEEDBACK_STATUSES),
        }

    def api_feedback_create(req: TechnicalFeedbackCreateRequest, request: Request, user: dict[str, Any] = auth) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        cip = request.client.host if request.client else "unknown"
        if not check_rate_limit(f"feedback:{cip}:{user['id']}"):
            raise HTTPException(429, "Слишком много обращений подряд. Подождите минуту.")
        return {
            "feedback": _call(
                store.create_technical_feedback,
                int(user["id"]),
                category=req.category,
                summary=req.summary,
                details=req.details,
                module=req.module,
                app_version=req.app_version,
                region=req.region,
            )
        }

    def api_feedback_my(user: dict[str, Any] = auth) -> dict[str, Any]:
        if user.get("id") is None:
            raise HTTPException(401, "Требуется личный аккаунт")
        return {"items": _call(store.list_user_technical_feedback, int(user["id"]))}

    def api_admin_technical_feedback(status: str = "", category: str = "", admin: dict[str, Any] = adm) -> dict[str, Any]:
        return _call(store.list_technical_feedback_admin, status=status, category=category)

    def api_admin_update_technical_feedback(
        feedback_id: str,
        req: AdminTechnicalFeedbackUpdateRequest,
        admin: dict[str, Any] = adm,
    ) -> dict[str, Any]:
        return {
            "feedback": _call(
                store.update_technical_feedback_admin,
                int(admin.get("id") or 0),
                feedback_id,
                status=req.status,
                admin_note=req.admin_note,
            )
        }

    for route in ("/privacy", "/terms", "/consent", "/cookies", "/licenses", "/legal"):
        app.add_api_route(route, legal_page, methods=["GET"], response_class=HTMLResponse, response_model=None)
    app.add_api_route("/account/privacy", privacy_cabinet_page, methods=["GET"], response_class=HTMLResponse, response_model=None)
    app.add_api_route("/api/legal/documents", api_legal_documents, methods=["GET"])
    app.add_api_route("/api/legal/reports", api_legal_report, methods=["POST"])
    app.add_api_route("/api/feedback/meta", api_feedback_meta, methods=["GET"])
    app.add_api_route("/api/feedback", api_feedback_create, methods=["POST"])
    app.add_api_route("/api/feedback/my", api_feedback_my, methods=["GET"])
    app.add_api_route("/api/privacy/me", api_privacy_me, methods=["GET"])
    app.add_api_route("/api/privacy/export", api_privacy_export, methods=["GET"])
    app.add_api_route("/api/privacy/profile", api_privacy_profile, methods=["PATCH"])
    app.add_api_route("/api/privacy/preferences", api_privacy_prefs, methods=["PATCH"])
    app.add_api_route("/api/privacy/consents", api_privacy_grant_consent, methods=["POST"])
    app.add_api_route("/api/privacy/consents/{consent_id}/revoke", api_privacy_revoke_consent, methods=["POST"])
    app.add_api_route("/api/privacy/requests", api_privacy_create_request, methods=["POST"])
    app.add_api_route("/api/privacy/sessions", api_privacy_sessions, methods=["GET"])
    app.add_api_route("/api/privacy/sessions/{session_prefix}", api_privacy_delete_session, methods=["DELETE"])
    app.add_api_route("/api/privacy/sessions/revoke-others", api_privacy_revoke_others, methods=["POST"])
    app.add_api_route("/api/admin/privacy-requests", api_admin_privacy_requests, methods=["GET"])
    app.add_api_route("/api/admin/privacy-requests/{request_id}", api_admin_resolve_privacy_request, methods=["PATCH"])
    app.add_api_route("/api/admin/content-reports", api_admin_content_reports, methods=["GET"])
    app.add_api_route("/api/admin/content-reports/{report_id}", api_admin_resolve_content_report, methods=["PATCH"])
    app.add_api_route("/api/admin/technical-feedback", api_admin_technical_feedback, methods=["GET"])
    app.add_api_route("/api/admin/technical-feedback/{feedback_id}", api_admin_update_technical_feedback, methods=["PATCH"])
