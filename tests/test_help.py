from pathlib import Path
from urllib.parse import urlsplit

import education_templates as templates
from help_center import GUIDES, catalogue


def test_help_visibility(anon_client, student_client, client):
    assert anon_client.get("/help").status_code == 200
    for session, authenticated, count in ((anon_client, False, 17), (student_client, True, 17), (client, True, 21)):
        response = session.get("/api/help")
        assert "no-store" in response.headers["cache-control"]
        payload = response.json()
        assert payload["authenticated"] is authenticated
        assert len(payload["guides"]) == count
        assert any(g["url"] == "/admin" for g in payload["guides"]) == (count == 21)
    assert len(catalogue({"role": "teacher"})["guides"]) == 18
    assert anon_client.get("/api/help/image/lab.jpg").status_code == 401
    assert student_client.get("/api/help/image/other.jpg").status_code == 404
    for g in GUIDES:
        if g["picture"]:
            response = student_client.get("/api/help/image/" + g["picture"] + ".jpg")
            assert response.content.startswith(b"\xff\xd8")
            assert "no-store" in response.headers["cache-control"]


def test_help_references_and_work_bank():
    methods = Path("methodology.html").read_text(encoding="utf8")
    assert len({g["id"] for g in GUIDES}) == len(GUIDES)
    for role in ("student", "teacher", "admin"):
        guides = catalogue({"role": role})["guides"]
        keys = {g["id"] for g in guides}
        for g in guides:
            assert set(g["related"]) <= keys
            assert f'id="{g["method"]}"' in methods
            assert g["url"].startswith("/") and not urlsplit(g["url"]).netloc
            assert len(g["steps"]) >= 2 and all(g[k] for k in ("example", "warning", "data", "interpretation"))
    assert len(templates.ACADEMIC) == 8
    assert len({w["id"] for w in templates.TEMPLATES}) == len(templates.TEMPLATES)
    for w in templates.ACADEMIC:
        assert w in templates.TEMPLATES and w["guide"] in keys
        assert all(w[k] for k in ("goal", "instruction", "questions", "report", "rubric"))
        assert "Ожидаемый результат" in w["instruction"]
