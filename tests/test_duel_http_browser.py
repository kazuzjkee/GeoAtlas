"""Two independent authenticated sessions on an isolated local server."""
import os

import pytest

from tests.test_ux_32_browser import BASE, _launch_browser, _seed_users_and_sessions


@pytest.mark.skipif(not os.getenv("GEOATLAS_UX32_DATA_DIR") or not BASE.startswith("http://127.0.0.1:"),
                    reason="Needs disposable loopback browser server")
def test_duel_http_reconnect_match_and_surrender(monkeypatch):
    import server
    from playwright.sync_api import sync_playwright

    users = _seed_users_and_sessions(monkeypatch)
    with sync_playwright() as pw:
        browser = _launch_browser(pw)
        errors = []
        pages = []
        for role in ("student", "teacher"):
            ctx = browser.new_context(service_workers="block")
            ctx.add_cookies([dict(name=server.SESSION_COOKIE_NAME, value=users[role][1], url=BASE)])
            page = ctx.new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("websocket", lambda ws: errors.append(ws.url))
            pages.append(page)
        host, guest = pages
        for mode in ("center", "puzzle"):
            def post(page, path, body):
                response = page.request.post(BASE + "/api/duel/" + path, data=body,
                                             headers={"Origin": BASE, "Sec-Fetch-Site": "same-origin"})
                assert response.ok, response.status
                return response.json()

            h = post(host, "create", {"mode": mode, "region": "rostov"})
            g = post(guest, "join", {"room_id": h["room_id"]})
            for page, data in zip(pages, (h, g)):
                page.goto(BASE + data["map_url"], wait_until="domcontentloaded")
            for page in pages:
                page.wait_for_function("window.DuelManager?._gameplayStarted")
            if mode == "center":
                guest.context.set_offline(True)
                guest.wait_for_function("DuelManager._connState === 'lost'")
                guest.context.set_offline(False)
                guest.wait_for_function("DuelManager._connState === 'polling'")
                for idx in range(7):
                    for page in pages:
                        page.wait_for_function("i => DuelManager._activeRound === i", arg=idx)
                        page.evaluate("i => DuelManager.submitCenterAnswer(i, 0, 0, '', 47, 40)", idx)
                    if idx == 0:
                        guest.wait_for_function("DuelManager._activeRound === 1")
                        guest.reload(wait_until="domcontentloaded")
            else:
                guest.evaluate("DuelManager.executeSurrender()")
            for page in pages:
                page.locator("#duel-results-modal").wait_for(state="visible")
                result = page.evaluate("DuelManager.roomState")
                assert result["finish_reason"] == ("completed" if mode == "center" else "surrender")
                assert page.evaluate("DuelManager.transport === null")
            assert guest.evaluate("DuelManager.roomState.winner") == host.evaluate("DuelManager.roomState.winner")
        browser.close()
        assert not errors, errors
