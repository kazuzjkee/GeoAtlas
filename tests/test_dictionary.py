import json
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DICT_PATH = BASE_DIR / "public" / "dictionary.json"


def test_dictionary_json_structure_uniqueness_and_links():
    assert DICT_PATH.exists(), "public/dictionary.json must exist"
    data = json.loads(DICT_PATH.read_text(encoding="utf-8"))

    categories = data["categories"]
    terms = data["terms"]
    assert len(categories) == 6
    assert len(terms) >= 240

    cat_ids = {c["id"] for c in categories}
    seen_ids = set()
    seen_slugs = set()
    seen_titles = set()

    for t in terms:
        assert t["category"] in cat_ids
        for field in (
            "id", "slug", "title", "category_name",
            "short_def", "academic_def", "simple_explanation",
            "practical_use", "example",
        ):
            assert isinstance(t.get(field), str) and t[field].strip(), f"Missing {field} in {t.get('slug')}"
        assert isinstance(t.get("sources"), list) and len(t["sources"]) >= 1
        assert t["id"] not in seen_ids
        assert t["slug"] not in seen_slugs
        assert t["title"].strip().lower() not in seen_titles
        seen_ids.add(t["id"])
        seen_slugs.add(t["slug"])
        seen_titles.add(t["title"].strip().lower())

    for t in terms:
        for rel in t.get("related", []):
            assert rel in seen_slugs, f"Broken related link: {t['slug']} -> {rel}"

    # Verify key slugs linked from GeoAtlas passports & maps
    for required_slug in (
        "estestvennyy-prirost",
        "plotnost-naseleniya",
        "chislennost-naseleniya",
        "oktmo",
        "proekciya-albersa",
        "geojson",
        "topojson",
    ):
        assert required_slug in seen_slugs


def test_dictionary_routes_public_access(anon_client):
    r_page = anon_client.get("/dictionary")
    assert r_page.status_code == 200
    assert "Географический словарь" in r_page.text

    r_term = anon_client.get("/dictionary/estestvennyy-prirost")
    assert r_term.status_code == 200
    assert anon_client.get("/dictionary/nesushchestvuyushchiy-termin").status_code == 404

    r_api = anon_client.get("/api/dictionary")
    assert r_api.status_code == 200
    body = r_api.json()
    assert body["metadata"]["total_categories"] == 6
    assert len(body["terms"]) >= 240

    r_static = anon_client.get("/public/dictionary.json")
    assert r_static.status_code == 200


def test_dictionary_term_of_the_day_and_logo_assets(anon_client):
    # Logo assets referenced by dictionary.html and index.html must load with 200
    assert anon_client.get("/public/images/logo-sfedu-on-dark.png").status_code == 200
    assert anon_client.get("/public/images/logo-sfedu-on-light.png").status_code == 200

    dict_html = anon_client.get("/dictionary").text
    nav_js = anon_client.get("/public/nav.js").text
    assert "/public/sfedu_logo.png" not in dict_html
    assert "/public/sfedu_logo.png" not in nav_js
    assert "/public/nav.js" in dict_html
    assert "/public/images/logo-sfedu-on-dark.png" in nav_js
    assert "/public/images/logo-sfedu-on-light.png" in nav_js

    # Term of the Day must be deterministic per Moscow calendar date
    t1 = anon_client.get("/api/dictionary/term-of-the-day?date=2026-11-29")
    t2 = anon_client.get("/api/dictionary/term-of-the-day?date=2026-11-29")
    assert t1.status_code == 200
    b1, b2 = t1.json(), t2.json()
    assert b1["timezone"] == "Europe/Moscow"
    assert b1["date_msk"] == "2026-11-29"
    assert b1["total_terms"] >= 240
    assert b1["term"] == b2["term"]
    assert b1["term"]["title"] and b1["term"]["category_name"] and b1["term"]["short_def"]

    # Default current-date call also succeeds
    cur = anon_client.get("/api/dictionary/term-of-the-day")
    assert cur.status_code == 200
    assert cur.json()["term"]["slug"]
