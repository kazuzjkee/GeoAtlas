"""GeoAtlas 3.8.0 P2 tests: Technical User Feedback, Help Center deep-links, and A11y contracts."""
from pathlib import Path

import legal_store


def test_feedback_meta_public_and_safe(anon_client):
    res = anon_client.get("/api/feedback/meta")
    assert res.status_code == 200
    data = res.json()
    assert data["app_version"]
    assert len(data["categories"]) == 7
    assert {c["id"] for c in data["categories"]} == set(legal_store.VALID_FEEDBACK_CATEGORIES)
    assert data["statuses"] == ["new", "in_review", "resolved", "closed"]


def test_technical_feedback_requires_auth(anon_client):
    res = anon_client.post(
        "/api/feedback",
        json={"category": "map_layer", "summary": "Слой не отображается"},
    )
    assert res.status_code == 401
    assert anon_client.get("/api/feedback/my").status_code == 401


def test_technical_feedback_lifecycle_and_history(student_client, client):
    import server

    # All 7 categories accepted; query strings stripped from module metadata
    created_ids = []
    for idx, cat in enumerate(legal_store.VALID_FEEDBACK_CATEGORIES):
        server._rate_limit_store.clear()
        res = student_client.post(
            "/api/feedback",
            json={
                "category": cat,
                "module": "/map/rostov?token=should_not_persist#frag",
                "region": "rostov",
                "app_version": "3.8.0",
                "summary": f"Тестовое обращение #{idx} ({cat})",
                "details": "Шаги воспроизведения без ПДн.",
            },
        )
        assert res.status_code == 200, res.text
        fb = res.json()["feedback"]
        assert fb["id"].startswith("fb_")
        assert fb["category"] == cat
        assert fb["status"] == "new"
        assert fb["module"] == "/map/rostov"
        assert "should_not_persist" not in fb["module"]
        assert len(fb["history"]) == 1
        assert fb["history"][0]["to_status"] == "new"
        created_ids.append(fb["id"])

    # Rate limit triggers 429 on rapid repeated submissions
    server._rate_limit_store.clear()
    statuses = [
        student_client.post(
            "/api/feedback",
            json={"category": "other", "summary": f"Rate check {n}"},
        ).status_code
        for n in range(5)
    ]
    assert 429 in statuses
    server._rate_limit_store.clear()

    # Validation checks: invalid category, empty summary, unsafe HTML/script
    assert student_client.post(
        "/api/feedback",
        json={"category": "invalid_cat", "summary": "Bad category"},
    ).status_code == 400
    assert student_client.post(
        "/api/feedback",
        json={"category": "other", "summary": "   "},
    ).status_code == 400
    assert student_client.post(
        "/api/feedback",
        json={"category": "ui_a11y", "summary": "<script>alert(1)</script>"},
    ).status_code == 400

    # Student lists own feedback
    my_res = student_client.get("/api/feedback/my")
    assert my_res.status_code == 200
    my_ids = {item["id"] for item in my_res.json()["items"]}
    assert set(created_ids) <= my_ids

    # Student cannot access admin endpoints
    assert student_client.get("/api/admin/technical-feedback").status_code in (401, 403)
    assert student_client.patch(
        f"/api/admin/technical-feedback/{created_ids[0]}",
        json={"status": "in_review", "admin_note": "try"},
    ).status_code in (401, 403)

    # Admin lists and filters feedback
    adm_list = client.get("/api/admin/technical-feedback?status=new&category=ui_a11y")
    assert adm_list.status_code == 200
    payload = adm_list.json()
    assert payload["counts"]["new"] >= 7
    assert payload["items"]
    assert all(i["status"] == "new" and i["category"] == "ui_a11y" for i in payload["items"])

    # Admin transitions through all 4 statuses with audit history
    target_id = created_ids[0]
    for st, note in (
        ("in_review", "Взято в разбор"),
        ("resolved", "Исправлено в 3.8.0"),
        ("closed", "Проверено и закрыто"),
    ):
        upd = client.patch(
            f"/api/admin/technical-feedback/{target_id}",
            json={"status": st, "admin_note": note},
        )
        assert upd.status_code == 200, upd.text
        fb = upd.json()["feedback"]
        assert fb["status"] == st
        assert fb["admin_note"] == note

    # Final history has 4 entries (creation + 3 admin transitions)
    final_list = client.get("/api/admin/technical-feedback?status=closed").json()["items"]
    matched = next(i for i in final_list if i["id"] == target_id)
    assert len(matched["history"]) == 4
    assert [h["to_status"] for h in matched["history"]] == ["new", "in_review", "resolved", "closed"]

    # Invalid status and nonexistent id
    assert client.patch(
        f"/api/admin/technical-feedback/{target_id}",
        json={"status": "bogus"},
    ).status_code == 400
    assert client.patch(
        "/api/admin/technical-feedback/fb_doesnotexist",
        json={"status": "resolved"},
    ).status_code == 404


def test_existing_content_reports_preserved(student_client, client):
    rep = student_client.post(
        "/api/legal/reports",
        json={
            "target_type": "atlas",
            "target_id": "atl_demo_380",
            "reason": "Нарушение правил",
            "details": "Проверка сохранности 149-ФЗ",
        },
    )
    assert rep.status_code == 200
    rid = rep.json()["report"]["id"]
    adm_reps = client.get("/api/admin/content-reports")
    assert adm_reps.status_code == 200
    assert any(r["id"] == rid for r in adm_reps.json()["reports"])


def test_help_center_deep_link_aliases_and_counts(anon_client, student_client, client):
    anon_data = anon_client.get("/api/help").json()
    stud_data = student_client.get("/api/help").json()
    adm_data = client.get("/api/help").json()

    assert len(anon_data["guides"]) == 17
    assert len(stud_data["guides"]) == 17
    assert len(adm_data["guides"]) == 21

    assert anon_data["aliases"]["laboratory"] == "lab"
    assert anon_data["aliases"]["maps3d"] == "terrain"
    assert "statistics" not in anon_data["aliases"]
    assert "statistics" not in stud_data["aliases"]
    assert adm_data["aliases"]["statistics"] == "data"
    assert adm_data["aliases"]["map-manager"] == "manager"


def test_frontend_a11y_help_feedback_contracts():
    a11y_js = Path("public/a11y.js").read_text(encoding="utf-8")
    nav_js = Path("public/nav.js").read_text(encoding="utf-8")
    nav_css = Path("public/nav.css").read_text(encoding="utf-8")
    ds_css = Path("public/design-system.css").read_text(encoding="utf-8")
    help_html = Path("help.html").read_text(encoding="utf-8")
    help_js = Path("public/help.js").read_text(encoding="utf-8")
    admin_html = Path("admin.html").read_text(encoding="utf-8")
    admin_js = Path("public/admin.js").read_text(encoding="utf-8")

    assert "initTablistKeyboard" in a11y_js
    assert "trapStack" in a11y_js
    assert "fallbackFocus" in a11y_js

    assert "openGeoAtlasFeedbackModal" in nav_js
    assert "data-ga-feedback-trigger" in nav_js
    assert "ga-feedback-dialog" in nav_js
    assert "document.cookie" not in nav_js
    assert "44px" in nav_css
    assert "dialog.ga-feedback-dialog" in ds_css

    assert "data-ga-feedback-trigger=\"help\"" in help_html
    assert "id=\"zoom-prev\"" in help_html and "id=\"zoom-next\"" in help_html
    assert "resolveDeepLinkKey" in help_js
    assert "ArrowLeft" in help_js and "ArrowRight" in help_js

    assert "id=\"lc-tech-feedback-section\"" in admin_html
    assert "/api/admin/technical-feedback" in admin_js
    assert "updateTechnicalFeedbackRow" in admin_js
