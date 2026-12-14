"""GeoAtlas 3.8.0 P1 Integration Tests: Unified Geographic Context & Cross-Module Transitions."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _run_node_eval(script: str) -> dict:
    proc = subprocess.run(
        ["node", "-e", script],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout.strip())


def test_docs_geographic_context_exists_and_complete():
    doc = ROOT / "docs" / "geographic-context.md"
    assert doc.exists(), "docs/geographic-context.md must exist"
    text = doc.read_text(encoding="utf-8")
    for token in (
        "GeoAtlasWorkspace.context",
        "showContextBanner",
        "disabled_region",
        "unsupported_user_map",
        "stale_context",
        "pinned: true",
        "/education",
    ):
        assert token in text, f"Missing expected section/token {token!r} in docs/geographic-context.md"


def test_all_modified_js_files_pass_node_check():
    js_files = [
        "public/map-workspace.js",
        "quiz.js",
        "public/analytics.js",
        "public/timeline.js",
        "public/studio.js",
        "public/laboratory.js",
        "public/maps3d.js",
        "public/remote-sensing.js",
        "public/user-map.js",
        "public/education.js",
    ]
    for rel in js_files:
        proc = subprocess.run(
            ["node", "--check", str(ROOT / rel)],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"node --check failed for {rel}: {proc.stderr}"


def test_context_validation_precedence_and_banners_in_node():
    js_code = r"""
const fs = require('fs');
const vm = require('vm');

function makeStorage() {
  const store = new Map();
  return {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
    clear: () => store.clear(),
  };
}

function makeEl(tag) {
  return {
    tagName: String(tag || 'div').toUpperCase(),
    id: '',
    className: '',
    textContent: '',
    href: '',
    type: '',
    hidden: false,
    dataset: {},
    attrs: {},
    children: [],
    classList: {
      _set: new Set(),
      add(...c) { c.forEach((x) => this._set.add(x)); },
      remove(...c) { c.forEach((x) => this._set.delete(x)); },
      contains(c) { return this._set.has(c); },
      toggle(c, f) { if (f === undefined) { this._set.has(c) ? this._set.delete(c) : this._set.add(c); } else if (f) this._set.add(c); else this._set.delete(c); },
    },
    get childNodes() { return this.children; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return this.attrs[k]; },
    append(...nodes) { this.children.push(...nodes); },
    appendChild(n) { this.children.push(n); return n; },
    prepend(n) { this.children.unshift(n); return n; },
    replaceChildren(...nodes) { this.children = [...nodes]; },
    remove() {},
    addEventListener() {},
    querySelector(sel) {
      if (sel.includes('.ga-ctx-banner')) return this.children.find((c) => c.className === 'ga-ctx-banner') || null;
      return null;
    },
    contains() { return false; },
  };
}

const sessionStorage = makeStorage();
const localStorage = makeStorage();
const head = makeEl('head');
const doc = {
  readyState: 'complete',
  head,
  documentElement: head,
  body: makeEl('body'),
  activeElement: null,
  getElementById: () => null,
  querySelector: () => null,
  createElement: makeEl,
  addEventListener() {},
};
const sandbox = {
  window: null,
  document: doc,
  location: { origin: 'http://127.0.0.1:8000', pathname: '/analytics', search: '' },
  sessionStorage,
  localStorage,
  URLSearchParams,
  URL,
  AbortController,
  setTimeout,
  clearTimeout,
  setInterval,
  clearInterval,
  console,
};
sandbox.window = sandbox;
sandbox.window.addEventListener = () => {};

const src = fs.readFileSync('public/map-workspace.js', 'utf8');
vm.runInNewContext(src, sandbox);
const ws = sandbox.window.GeoAtlasWorkspace;
const ctx = ws.context;

// 1. Disabled region -> explicit warning banner, fallback to rostov
const disabledRes = ctx.resolve('analytics', { search: '?region=russia&oktmo=60701000' });

// 2. Custom user map in builtin-only module -> unsupported_user_map warning + return link
const customSlug = 'map-0123456789abcdef0123456789abcdef';
const customInStudio = ctx.resolve('studio', { search: `?region=${customSlug}` });

// 3. Session/local storage fallback & recent history
ctx.save({ region: 'krasnodar', oktmo: '03701000', indicator: 'population_avg', year: 2024, module: 'analytics', label: 'Краснодар' });
const fromSession = ctx.resolve('timeline', { search: '' });

// 4. Pinned mode ignores session/local storage (Education snapshot reproducibility)
const pinnedRes = ctx.resolve('timeline', { search: '?region=rostov&indicator=births', pinned: true });

const switched = ctx.resolve('laboratory', {search: '?region=rostov'}).context;
ctx.save({region:'rostov', oktmo:'60601000', module:'laboratory'});
const saved = ctx.readStored().data;

// 5. Stale context notice
localStorage.setItem('geoatlas_geo_ctx_v1', JSON.stringify({ region: 'krasnodar', updatedAt: Date.now() - 40 * 86400 * 1000 }));
sessionStorage.clear();
const staleRes = ctx.resolve('analytics', { search: '' });

// 6. buildUrl & showContextBanner & showObjectCard for user_map
const studioUrl = ctx.buildUrl('/studio', { region: 'krasnodar', oktmo: '03701000', source: 'history', indicator: 'population_avg', year: 2024 });
const host = makeEl('div');
const banner = ws.showContextBanner(host, customInStudio.notice);

const cardHost = makeEl('div');
ws.showObjectCard(cardHost, { name: 'Участок 1', region: customSlug, region_title: 'Моя карта' }, { capabilities: { practicum: true, statistics: true } });
const cardNote = cardHost.children.find((c) => c.className === 'ga-ws-card-note');

console.log(JSON.stringify({
  disabledCode: disabledRes.notice?.code,
  disabledFallback: disabledRes.context.region,
  customCode: customInStudio.notice?.code,
  customActionHref: customInStudio.notice?.actions?.[0]?.href,
  fromSessionRegion: fromSession.context.region,
  fromSessionOktmo: fromSession.context.oktmo,
  fromSessionSource: fromSession.source,
  switched, saved,
  pinnedRegion: pinnedRes.context.region,
  pinnedOktmo: pinnedRes.context.oktmo || '',
  pinnedSource: pinnedRes.source,
  staleCode: staleRes.notice?.code,
  studioUrl,
  bannerRole: banner?.attrs?.role,
  bannerCode: banner?.dataset?.code,
  recentCount: ctx.getRecent(5).length,
  userMapNote: cardNote?.textContent || '',
}));
"""
    res = _run_node_eval(js_code)
    assert res["disabledCode"] == "disabled_region"
    assert res["disabledFallback"] == "rostov"
    assert res["customCode"] == "unsupported_user_map"
    assert res["customActionHref"] == "/region/map-0123456789abcdef0123456789abcdef"
    assert res["fromSessionRegion"] == "krasnodar"
    assert res["fromSessionOktmo"] == "03701000"
    assert res["fromSessionSource"] == "session"
    assert res["switched"]["region"] == "rostov"
    assert not res["switched"].get("oktmo") and not res["switched"].get("label")
    assert res["saved"]["oktmo"] == "60601000" and not res["saved"].get("label")
    assert res["pinnedRegion"] == "rostov"
    assert res["pinnedOktmo"] == ""
    assert res["pinnedSource"] == "pinned"
    assert res["staleCode"] == "stale_context"
    assert "region=krasnodar" in res["studioUrl"]
    assert "oktmo=03701000" in res["studioUrl"]
    assert "source=history" in res["studioUrl"]
    assert "indicator=population_avg" in res["studioUrl"]
    assert "year=2024" in res["studioUrl"]
    assert res["bannerRole"] == "status"
    assert res["bannerCode"] == "unsupported_user_map"
    assert res["recentCount"] >= 1
    assert "Практикум на карте" in res["userMapNote"]
    assert "не поддерживаются" in res["userMapNote"]


def test_cross_module_html_and_js_wiring_and_no_duplicate_polling():
    analytics_html = (ROOT / "analytics.html").read_text(encoding="utf-8")
    assert 'id="an-ctx-banner"' in analytics_html
    assert 'id="an-open-studio"' in analytics_html
    assert 'id="an-open-lab"' in analytics_html

    timeline_html = (ROOT / "timeline.html").read_text(encoding="utf-8")
    assert 'id="tl-ctx-banner"' in timeline_html
    assert 'id="tl-studio"' in timeline_html

    studio_html = (ROOT / "studio.html").read_text(encoding="utf-8")
    assert 'id="st-ctx-banner"' in studio_html
    assert 'id="st-open-timeline"' in studio_html
    assert 'id="st-open-lab"' in studio_html

    education_html = (ROOT / "education.html").read_text(encoding="utf-8")
    assert "/public/map-workspace.js" in education_html
    assert 'id="edu-workspace-hub"' in education_html
    assert 'id="edu-recent-context"' in education_html
    assert 'id="edu-recent-projects"' in education_html

    quiz_js = (ROOT / "quiz.js").read_text(encoding="utf-8")
    assert "passport-cross-links" in quiz_js
    assert "GeoAtlasWorkspace?.context" in quiz_js

    # Verify zero duplicate watchStatistics registrations per module
    for rel in ("public/analytics.js", "public/timeline.js", "public/studio.js", "public/user-map.js"):
        src = (ROOT / rel).read_text(encoding="utf-8")
        assert src.count("watchStatistics") == 1, f"Unexpected watchStatistics count in {rel}"


def test_backend_contracts_and_no_new_workspace_tables(tmp_path):
    """Run isolated FastAPI contract checks in a clean Python 3.11 subprocess with temp data dir."""
    data_dir = tmp_path / "data"
    duel_dir = tmp_path / "duel"
    data_dir.mkdir()
    duel_dir.mkdir()

    env = os.environ.copy()
    env["GEOATLAS_DATA_DIR"] = str(data_dir)
    env["DUEL_DATA_DIR"] = str(duel_dir)
    env["GEOATLAS_HYDROLOGY_ENABLED"] = "0"

    py_script = r"""
import json, secrets, sqlite3, os
import db, auth_service, server
from fastapi.testclient import TestClient

db.init_db()
con = sqlite3.connect(db.DB_FILE)
tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
con.close()

# Create an isolated test user session
db.upsert_pending_registration_user(
    "ctx_tester@sfedu.ru", "Context Tester", "G1", auth_service.hash_password("CtxPass12345!"),
)
db.mark_user_email_verified("ctx_tester@sfedu.ru", True)
uid = db.get_user_by_email("ctx_tester@sfedu.ru")["id"]
tok = secrets.token_urlsafe(32)
db.create_user_session(auth_service.hash_token(tok, "session"), uid)

client = TestClient(server.app)
client.cookies.set(server.SESSION_COOKIE_NAME, tok)

# 1. Disabled regions still return 503
r_russia = client.get("/map/russia")
r_adygey = client.get("/map/adygey")

# 2. 404 JSON detail for non-existent user-map and laboratory project
r_um_404 = client.get("/api/user-maps/map-00000000000000000000000000000000")
r_proj_404 = client.get("/api/laboratory/projects/999999")

# 3. Pages render new integration markers
r_edu = client.get("/education")
r_an = client.get("/analytics")
r_tl = client.get("/timeline")
r_st = client.get("/studio")

print(json.dumps({
    "has_workspace_table": any("workspace" in t for t in tables),
    "russia_status": r_russia.status_code,
    "adygey_status": r_adygey.status_code,
    "um_404_status": r_um_404.status_code,
    "um_404_has_detail": isinstance(r_um_404.json().get("detail"), str),
    "proj_404_status": r_proj_404.status_code,
    "proj_404_has_detail": isinstance(r_proj_404.json().get("detail"), str),
    "edu_ok": r_edu.status_code == 200 and "edu-workspace-hub" in r_edu.text,
    "an_ok": r_an.status_code == 200 and "an-ctx-banner" in r_an.text and "an-open-studio" in r_an.text,
    "tl_ok": r_tl.status_code == 200 and "tl-ctx-banner" in r_tl.text and "tl-studio" in r_tl.text,
    "st_ok": r_st.status_code == 200 and "st-ctx-banner" in r_st.text and "st-open-timeline" in r_st.text,
}))
"""
    proc = subprocess.run(
        [sys.executable, "-c", py_script],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    out = json.loads(proc.stdout.strip().splitlines()[-1])
    assert out["has_workspace_table"] is False
    assert out["russia_status"] == 503
    assert out["adygey_status"] == 503
    assert out["um_404_status"] == 404 and out["um_404_has_detail"] is True
    assert out["proj_404_status"] == 404 and out["proj_404_has_detail"] is True
    assert out["edu_ok"] is True
    assert out["an_ok"] is True
    assert out["tl_ok"] is True
    assert out["st_ok"] is True
