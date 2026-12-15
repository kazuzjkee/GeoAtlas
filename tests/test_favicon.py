"""Public and nested page icons must work without a session or JS."""
from io import BytesIO
from pathlib import Path

from PIL import Image


ROOT = Path(__file__).resolve().parents[1]


def test_favicon_bundle(anon_client):
    response = anon_client.get("/favicon.ico")
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/x-icon"
    assert anon_client.head("/favicon.ico").status_code == 200
    with Image.open(BytesIO(response.content)) as ico:
        assert ico.ico.sizes() == {(16, 16), (32, 32), (48, 48)}
        for size in ico.ico.sizes():
            assert ico.ico.getimage(size).getbbox()
    for name, size in (("favicon-16", 16), ("favicon-32", 32), ("apple-touch-icon", 180)):
        response = anon_client.get(f"/public/images/{name}.png")
        assert response.status_code == 200
        with Image.open(BytesIO(response.content)) as image:
            assert image.format == "PNG" and image.size == (size, size)
            image.verify()


def test_single_absolute_icon_in_pages_and_generated_maps():
    pages = list(ROOT.glob("*.html"))
    pages.extend(ROOT / "public" / "maps" / f"{region}_quiz_map.html" for region in ("rostov", "krasnodar"))
    for path in pages:
        html = path.read_text(encoding="utf-8")
        if "<head>" not in html.lower():  # timeline is a fragment of analytics
            continue
        head = html.split("</head>", 1)[0]
        assert head.count('rel="icon"') == 1, path.name
        assert 'href="/favicon.ico"' in head, path.name
        assert "/public/theme.js" in html, path.name
