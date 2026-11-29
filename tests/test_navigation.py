from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def test_shared_nav_assets_served(anon_client):
    for asset in ("/public/nav.css", "/public/nav.js", "/public/theme.js"):
        r = anon_client.get(asset)
        assert r.status_code == 200, f"Failed to serve {asset}"


def test_unified_header_and_branding_across_pages(anon_client):
    routes = ["/", "/dictionary", "/dictionary/estestvennyy-prirost", "/analytics"]
    for route in routes:
        r = anon_client.get(route)
        assert r.status_code == 200, f"{route} returned {r.status_code}"
        html = r.text
        assert "/public/theme.js" in html
        assert "/public/nav.css" in html
        assert "/public/nav.js" in html
        assert 'class="top-navbar"' in html
        assert "/public/images/logo-sfedu-on-dark.png" in html
        assert "/public/images/logo-sfedu-on-light.png" in html
        assert "ИНоЗ ЮФУ" in html
        assert 'id="ga-more-btn"' in html
        assert 'id="ga-mobile-toggle"' in html
        assert 'id="ga-mobile-drawer"' in html
        assert 'id="theme-toggle"' in html

    admin_html = (BASE_DIR / "admin.html").read_text(encoding="utf-8")
    assert "/public/theme.js" in admin_html
    assert "/public/nav.css" in admin_html
    assert "/public/nav.js" in admin_html
    assert 'class="top-navbar"' in admin_html
    assert 'id="ga-more-btn"' in admin_html
    assert 'id="ga-mobile-drawer"' in admin_html
    assert admin_html.count('id="theme-toggle"') == 1


def test_auth_boundaries_preserved_with_unified_nav(anon_client):
    assert anon_client.get("/api/admin/groups").status_code == 401
    r_admin = anon_client.get("/admin", follow_redirects=False)
    assert r_admin.status_code in (302, 303, 307, 401, 403)
