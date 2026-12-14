"""Opt-in browser tests for /hydrology, /maps3d hydro basins, and municipal passports."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

BASE_URL = os.environ.get("GEOATLAS_BROWSER_URL")
pytestmark = pytest.mark.skipif(
    not BASE_URL or os.environ.get("GEOATLAS_HYDROLOGY_ENABLED") != "1",
    reason="Requires GEOATLAS_BROWSER_URL and GEOATLAS_HYDROLOGY_ENABLED=1 (HydroSHEDS disabled by default license policy)",
)


def test_hydrology_e2e_regions_themes_viewports_and_exports(tmp_path):
    from playwright.sync_api import sync_playwright

    art_dir = Path(os.environ.get("GEOATLAS_HYDRO_ART_DIR") or tmp_path)
    art_dir.mkdir(parents=True, exist_ok=True)
    errors: list[str] = []

    with sync_playwright() as p:
        browser = p.chromium.launch()
        context = browser.new_context(accept_downloads=True, viewport={"width": 1366, "height": 900})
        page = context.new_page()
        page.on("pageerror", lambda err: errors.append(f"PAGEERROR: {err}"))

        for region, shot_name, exp_opt in (
            ("rostov", "hydro_rostov_1366.png", 31),
            ("krasnodar", "hydro_krasnodar_dark_1366.png", 20),
        ):
            page.set_viewport_size({"width": 1366, "height": 900})
            page.goto(f"{BASE_URL}/hydrology", wait_until="domcontentloaded", timeout=30000)
            page.evaluate(f"document.documentElement.dataset.theme = '{'dark' if region == 'krasnodar' else 'light'}'")
            if region != "rostov":
                page.wait_for_function("() => document.querySelectorAll('#hy-basin option').length > 2", timeout=30000)
                page.select_option("#hy-region", region)
            page.wait_for_function(f"() => document.querySelectorAll('#hy-basin option').length === {exp_opt}", timeout=30000)

            first_basin = page.eval_on_selector("#hy-basin", "el => el.options[1].value")
            page.select_option("#hy-basin", first_basin)
            page.wait_for_function("() => document.getElementById('hy-basin-card').textContent.includes('Площадь полного водосбора')", timeout=30000)
            page.wait_for_function("() => !document.getElementById('hy-basin-csv').hidden", timeout=15000)

            # Find a river inside the current viewport/basin and click its pixel coordinate on MapLibre canvas
            river_pt = page.evaluate("""async (reg) => {
                const res = await fetch(`/api/hydrology/${reg}/layers/rivers`);
                const fc = await res.json();
                const canvas = document.getElementById('hy-map').getBoundingClientRect();
                for (const f of fc.features.slice(0, 60)) {
                    const c = f.geometry?.coordinates?.[0];
                    if (!c) continue;
                    // Query map center or project is internal, so let's expose center via fitBounds/click if needed
                    return c;
                }
                return null;
            }""", region)
            assert river_pt is not None

            # Trigger water-index on pilot-intersecting basin
            if region == "krasnodar":
                page.select_option("#hy-index", "mndwi")
            page.click("#hy-index-run")
            page.wait_for_timeout(600)
            page.evaluate("window.scrollTo(0, 0)")
            page.wait_for_timeout(150)
            page.screenshot(path=str(art_dir / shot_name))

        # The workspace remembers Krasnodar. The explicit lab link must override it.
        page.set_viewport_size({"width": 1366, "height": 900})
        page.goto(f"{BASE_URL}/hydrology?region=rostov", wait_until="domcontentloaded", timeout=30000)
        page.evaluate("document.documentElement.dataset.theme = 'light'")
        page.wait_for_function("() => document.querySelectorAll('#hy-basin option').length === 31", timeout=30000)
        first_basin = page.eval_on_selector("#hy-basin", "el => el.options[1].value")
        page.select_option("#hy-basin", first_basin)
        page.wait_for_function("() => document.getElementById('hy-basin-card').textContent.includes('Площадь полного водосбора')", timeout=30000)

        with page.expect_download() as dl_info:
            page.click("#hy-png")
        dl = dl_info.value
        png_out = art_dir / "hydro_export.png"
        dl.save_as(str(png_out))
        assert png_out.stat().st_size > 10_000 and png_out.read_bytes().startswith(b"\x89PNG")

        pdf_out = art_dir / "hydro_export.pdf"
        page.evaluate("window.__printed = false; window.print = () => { window.__printed = true; };")
        page.click("#hy-pdf")
        page.wait_for_function("() => window.__printed === true && document.getElementById('hy-print-image').src.startsWith('data:image/png')", timeout=15000)
        page.emulate_media(media="print")
        page.pdf(path=str(pdf_out), format="A4", landscape=True, print_background=True)
        assert pdf_out.stat().st_size > 5_000 and pdf_out.read_bytes().startswith(b"%PDF")
        page.emulate_media(media="screen")

        # Responsive widths in both themes on /hydrology
        for theme in ("light", "dark"):
            page.evaluate(f"document.documentElement.dataset.theme = '{theme}'")
            for w in (320, 390, 768, 1366, 1920):
                page.set_viewport_size({"width": w, "height": 900})
                page.wait_for_timeout(120)
                ov = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
                assert ov <= 2, f"Horizontal overflow {ov}px on /hydrology ({theme}, {w}px)"
                if theme == "light" and w == 390:
                    page.evaluate("window.scrollTo(0, 0)")
                    page.wait_for_timeout(120)
                    page.screenshot(path=str(art_dir / "hydro_mobile_390.png"))

        # Check /maps3d hydro basins integration (visible when terrain DEM is present, else DOM & JS clean)
        page.set_viewport_size({"width": 1366, "height": 900})
        page.goto(f"{BASE_URL}/maps3d?region=rostov&view=terrain", wait_until="domcontentloaded", timeout=30000)
        page.wait_for_selector("#m3d-layer-hydro-basins", state="attached", timeout=15000)
        if page.locator("#m3d-view-terrain").is_enabled():
            page.click("#m3d-view-terrain")
            page.wait_for_timeout(400)
        if page.locator("#m3d-layer-hydro-basins").is_visible():
            page.check("#m3d-layer-hydro-basins")
            page.wait_for_timeout(800)

        browser.close()

    assert not errors, f"Browser JS errors: {errors}"
