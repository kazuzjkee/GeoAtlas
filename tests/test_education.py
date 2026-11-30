import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def test_dictionary_map_links_point_to_real_targets():
    d = json.loads((BASE_DIR / "public" / "dictionary.json").read_text(encoding="utf-8"))
    terms = d["terms"]
    linked = [t for t in terms if t.get("map_links")]
    assert len(linked) >= 10

    rostov_inds = set(json.loads((BASE_DIR / "public" / "maps" / "rostov_passports.json").read_text(encoding="utf-8"))["metadata"]["indicators"].keys())
    krd_inds = set(json.loads((BASE_DIR / "public" / "maps" / "krasnodar_passports.json").read_text(encoding="utf-8"))["metadata"]["indicators"].keys())
    lc_classes = set(json.loads((BASE_DIR / "public" / "maps" / "land_cover_summary.json").read_text(encoding="utf-8"))["metadata"]["classes"].keys())

    for t in linked:
        for ml in t["map_links"]:
            assert ml["region"] in ("rostov", "krasnodar")
            if ml["type"] == "analytics_indicator":
                pool = rostov_inds if ml["region"] == "rostov" else krd_inds
                assert ml["indicator"] in pool, f"Missing indicator {ml['indicator']} in {t['slug']}"
            elif ml["type"] == "land_cover":
                if ml.get("class_id"):
                    assert ml["class_id"] in lc_classes
            elif ml["type"] == "quiz_map":
                assert (BASE_DIR / "public" / "maps" / f"{ml['region']}_quiz_map.html").is_file()


def test_practicum_tasks_explanations_and_dedup(anon_client):
    import secrets
    import db, auth_service, server

    assert anon_client.get("/practicum").status_code == 200

    for rk in ("rostov", "krasnodar"):
        r = anon_client.get(f"/api/practicum/tasks?region={rk}")
        assert r.status_code == 200
        tasks = r.json()["tasks"]
        types = {t["task_type"] for t in tasks}
        assert {"search_indicator", "nomenclature", "interpret_map", "land_cover"}.issubset(types)

    db.upsert_pending_registration_user(
        "prac_stud@sfedu.ru", "Prac Student", "G1", auth_service.hash_password("Pass12345!"),
    )
    db.mark_user_email_verified("prac_stud@sfedu.ru", True)
    uid = db.get_user_by_email("prac_stud@sfedu.ru")["id"]
    tok = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(tok, "session"), uid)
    anon_client.cookies.set(server.SESSION_COOKIE_NAME, tok)
    headers = {"Origin": "http://testserver"}

    # Submit wrong answer for Rostov population_avg max (guess Azov 60601000 instead of Rostov-on-Don 60701000)
    sub_wrong = anon_client.post(
        "/api/practicum/submit",
        json={
            "task_id": "rostov:search:population_avg:2024:max",
            "user_answer": "60601000",
            "submission_id": "test_prac_sub_1",
        },
        headers=headers,
    )
    assert sub_wrong.status_code == 200
    bw = sub_wrong.json()
    assert bw["is_correct"] is False
    assert bw["persisted"] is True
    ex = bw["explanation"]
    assert ex["correct_answer"] and ex["why_correct"] and ex["why_user_wrong"]
    assert ex["geo_context"] and ex["term_slug"] and ex["source"]
    assert (BASE_DIR / "public" / "dictionary.json").read_text(encoding="utf-8").find(ex["term_slug"]) != -1

    # Duplicate submission must deduplicate
    sub_dup = anon_client.post(
        "/api/practicum/submit",
        json={
            "task_id": "rostov:search:population_avg:2024:max",
            "user_answer": "60601000",
            "submission_id": "test_prac_sub_1",
        },
        headers=headers,
    )
    assert sub_dup.status_code == 200
    assert sub_dup.json()["deduplicated"] is True


def test_flashcards_sync_and_progress_isolation(anon_client):
    import secrets
    import time
    import db, auth_service, server

    # Create two student users directly via db helpers & log in as student A
    db.upsert_pending_registration_user(
        "stud_a@sfedu.ru", "Student A", "G1", auth_service.hash_password("Pass12345!"),
    )
    db.mark_user_email_verified("stud_a@sfedu.ru", True)
    u1_id = db.get_user_by_email("stud_a@sfedu.ru")["id"]
    db.upsert_pending_registration_user(
        "stud_b@sfedu.ru", "Student B", "G2", auth_service.hash_password("Pass12345!"),
    )
    db.mark_user_email_verified("stud_b@sfedu.ru", True)

    tok_a = secrets.token_urlsafe(32)
    db.create_user_session(auth_service.hash_token(tok_a, "session"), u1_id)

    anon_client.cookies.set(server.SESSION_COOKIE_NAME, tok_a)
    headers = {"Origin": "http://testserver"}

    # Privacy: Student A cannot access Student B's dashboard or heatmap
    assert anon_client.get("/api/student/dashboard?email=stud_b@sfedu.ru").status_code == 403
    assert anon_client.get("/api/student/heatmap?email=stud_b@sfedu.ru").status_code == 403

    # Student A dashboard with 0 tests must NOT show fake 85%/92%
    d_res = anon_client.get("/api/student/dashboard")
    assert d_res.status_code == 200
    d_body = d_res.json()
    assert d_body["stats"]["avg_accuracy"] is None
    assert d_body["regions"]["rostov"]["avg_accuracy"] is None

    # Unowned legacy browser snapshots are quarantined, never assigned to this account.
    unowned = anon_client.post("/api/student/terms/sync", headers=headers, json={
        "items": [{"term_slug": "oktmo", "viewed": True, "card_status": "known"}]
    })
    assert unowned.json()["viewed_count"] == 0

    # Scoped offline snapshots merge by review time; replay must not count twice.
    reviewed_at = time.time() - 5
    sync_res = anon_client.post(
        "/api/student/terms/sync",
        headers=headers,
        json={
            "items": [
                {"term_slug": "oktmo", "owner_id": u1_id, "viewed": True, "card_status": "repeat", "last_reviewed_at": reviewed_at - 1},
                {"term_slug": "oktmo", "owner_id": u1_id, "viewed": True, "card_status": "known", "repetitions": 1, "last_reviewed_at": reviewed_at},
                {"term_slug": "plotnost-naseleniya", "owner_id": u1_id, "viewed": True, "card_status": "repeat", "last_reviewed_at": reviewed_at},
            ]
        },
    )
    assert sync_res.status_code == 200
    sb = sync_res.json()
    assert sb["viewed_count"] == 2
    assert sb["repeating_count"] == 2
    assert len(sb["items"]) == 2
    assert sb["items"]["oktmo"]["card_status"] == "known"
    assert sb["items"]["plotnost-naseleniya"]["card_status"] == "repeat"
    replay = anon_client.post("/api/student/terms/sync", headers=headers, json={"items": [
        {"term_slug": "oktmo", "owner_id": u1_id, "viewed": True, "card_status": "known", "repetitions": 1, "last_reviewed_at": reviewed_at}
    ]})
    assert replay.json()["items"]["oktmo"]["repetitions"] == 1

    # Re-running init_db is idempotent and preserves student_term_progress
    db.init_db()
    prog_after = db.get_student_terms_progress(u1_id)
    assert prog_after["viewed_count"] == 2


def test_legacy_and_structured_mistakes_log_compatibility():
    import db

    db.save_result(
        {
            "email": "compat@sfedu.ru",
            "name": "Compat Student",
            "group": "G-01",
            "quiz_type": "districts",
            "score": 4,
            "max_score": 5,
            "accuracy": 80,
            "time_spent": "1 мин",
            "mistakes_log": [
                "Азовский район",
                {"object_name": "Таганрог", "task_type": "center", "term_slug": "oktmo", "date": "30.11.2026"},
            ],
            "submission_id": "compat_sub_1",
        },
    )
    hm = db.get_student_mistakes_heatmap("compat@sfedu.ru")
    assert "Азовский район" in hm["by_object"]
    assert "Таганрог" in hm["by_object"]
    assert hm["by_object"]["Азовский район"]["has_valid_accuracy"] is False
    assert hm["by_object"]["Азовский район"]["accuracy"] is None
    assert hm["by_object"]["Таганрог"]["term_slug"] == "oktmo"
