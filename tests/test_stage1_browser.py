"""Optional local browser regression using a disposable server and synthetic teacher."""

import os

import pytest


@pytest.mark.parametrize("width", [390, 1366])
def test_private_admin_page_is_not_available_from_offline_cache(width):
    base = os.environ.get("GEOATLAS_BROWSER_URL")
    username = os.environ.get("GEOATLAS_BROWSER_USER")
    password = os.environ.get("GEOATLAS_BROWSER_PASSWORD")
    if not base or not username or not password:
        pytest.skip("Local isolated browser server and synthetic credentials are required")
    playwright = pytest.importorskip("playwright.sync_api")

    with playwright.sync_playwright() as driver:
        browser = driver.chromium.launch(channel=os.environ.get("GEOATLAS_BROWSER_CHANNEL", "chrome"), headless=True)
        context = browser.new_context(viewport={"width": width, "height": 850}, service_workers="allow")
        page = context.new_page()
        page.goto(base + "/", wait_until="domcontentloaded")
        login = page.evaluate("""async ({username, password}) => {
            const response = await fetch('/api/auth/login', {method:'POST', headers:{'Content-Type':'application/json'},
                body:JSON.stringify({email:username, password})});
            return response.status;
        }""", {"username": username, "password": password})
        assert login == 200
        assert page.goto(base + "/admin", wait_until="domcontentloaded").status == 200
        page.evaluate("navigator.serviceWorker.register('/sw.js')")
        page.evaluate("navigator.serviceWorker.ready")
        page.reload(wait_until="domcontentloaded")
        assert page.evaluate("navigator.serviceWorker.controller !== null")
        cached = page.evaluate("""async () => (await Promise.all((await caches.keys())
            .filter(key => key.startsWith('geoatlas-')).map(async key =>
                (await (await caches.open(key)).keys()).map(req => new URL(req.url).pathname)))).flat()""")
        assert "/admin" not in cached and "/admin.html" not in cached
        assert "/quiz.js" in cached
        assert page.evaluate("async () => (await fetch('/api/auth/logout', {method:'POST'})).status") == 200
        assert page.evaluate("async () => (await fetch('/api/auth/me')).status") == 401
        context.set_offline(True)
        response = page.goto(base + "/admin", wait_until="domcontentloaded")
        assert response.status == 503
        assert "Нет подключения к серверу" in page.locator("body").inner_text()
        assert "Преподаватель" not in page.locator("body").inner_text()
        browser.close()
