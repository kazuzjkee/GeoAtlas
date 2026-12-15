"""Run the production image against disposable storage and inspect its real HTTP API."""

from __future__ import annotations

import json
import struct
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import uuid


def docker(*args: str, check: bool = True) -> str:
    result = subprocess.run(["docker", *args], capture_output=True, text=True)
    output = (result.stdout + result.stderr).strip()
    if check and result.returncode:
        safe_args = args[:3] if args and args[0] == "exec" else args
        raise RuntimeError(f"docker {' '.join(safe_args)} failed ({result.returncode}):\n{output}")
    return output


def wait_for_health(container: str, url: str) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        state = docker("inspect", "--format", "{{.State.Status}}", container)
        if state != "running":
            raise RuntimeError(f"Container stopped before health check: {state}")
        try:
            with urllib.request.urlopen(url + "/api/health", timeout=3) as response:
                payload = json.load(response)
                if response.status == 200 and payload == {"status": "ok"}:
                    return
                raise RuntimeError(f"Unexpected health response: {response.status} {payload}")
        except (OSError, urllib.error.URLError):
            time.sleep(1)
    raise TimeoutError("Uvicorn did not pass /api/health within 60 seconds")


def run_unmigrated_volume_guard_check(image: str, suffix: str) -> None:
    """Verify fail-closed exit 77 on root-owned (0:0) volumes and recovery via migrate_volume_permissions.py."""
    legacy_volume = "geoatlas_smoke_legacy_" + suffix
    docker("volume", "create", legacy_volume)
    try:
        docker(
            "run", "--rm", "--user", "0:0",
            "--mount", f"type=volume,src={legacy_volume},dst=/app/data",
            image, "python", "-c", """
import db, os, backup_service
db.SCHEMA_MIGRATIONS = tuple(m for m in db.SCHEMA_MIGRATIONS if m[0] <= 9)
db.init_db()
with db._conn() as c:
    assert c.execute('SELECT max(version) FROM schema_migrations').fetchone()[0] == 9
    assert not c.execute("SELECT 1 FROM sqlite_master WHERE name='technical_feedback'").fetchone()
    c.execute("INSERT INTO users(email,full_name,role,created_at,updated_at) VALUES ('legacy@example.test','Legacy','student',1,1)")
backup_service.create_backup(db.DB_FILE)
os.chown(db.DATA_DIR, 0, 0)
os.chmod(db.DATA_DIR, 0o700)
os.chmod(db.DB_FILE, 0o600)
""",
        )
        probe = subprocess.run(
            [
                "docker", "run", "--rm",
                "--read-only",
                "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m",
                "--security-opt", "no-new-privileges:true",
                "--cap-drop", "ALL",
                "--mount", f"type=volume,src={legacy_volume},dst=/app/data",
                image,
            ],
            capture_output=True,
            text=True,
        )
        if probe.returncode != 77:
            raise RuntimeError(
                f"Expected fail-closed exit 77 on unmigrated 0:0 volume, got {probe.returncode}:\n"
                f"{probe.stdout}\n{probe.stderr}"
            )
        docker(
            "run", "--rm", "--user", "0:0",
            "--mount", f"type=volume,src={legacy_volume},dst=/app/data",
            image, "python", "/app/scripts/migrate_volume_permissions.py", "/app/data",
        )
        docker(
            "run", "--rm",
            "--read-only",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m",
            "--security-opt", "no-new-privileges:true",
            "--cap-drop", "ALL",
            "--mount", f"type=volume,src={legacy_volume},dst=/app/data",
            image, "python", "/app/scripts/entrypoint_check.py",
        )
        docker(
            "run", "--rm", "--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m",
            "--security-opt", "no-new-privileges:true", "--cap-drop", "ALL",
            "--mount", f"type=volume,src={legacy_volume},dst=/app/data",
            image, "python", "-c", """
import os, sqlite3, db, backup_service
from pathlib import Path
assert (os.getuid(), os.getgid()) == (10001, 10001)
prior, = backup_service.backup_directory(db.DB_FILE).glob("*.db")
assert backup_service.verify_restore(prior)
with sqlite3.connect(f"file:{prior}?immutable=1", uri=True) as old:
    assert old.execute("SELECT max(version) FROM schema_migrations").fetchone()[0] == 9
    assert old.execute("SELECT full_name FROM users WHERE email='legacy@example.test'").fetchone() == ('Legacy',)
for _ in range(2):
    db.init_db()
    with db._conn() as c:
        assert [r[0] for r in c.execute("SELECT version FROM schema_migrations ORDER BY version")] == list(range(1, 12))
        assert c.execute("SELECT count(*) FROM user_achievements").fetchone()[0] == 0
        assert c.execute("SELECT count(*) FROM personal_duels").fetchone()[0] == 0
        assert c.execute("SELECT full_name FROM users WHERE email='legacy@example.test'").fetchone()[0] == 'Legacy'
        assert c.execute("SELECT count(*) FROM technical_feedback").fetchone()[0] == 0
        assert c.execute("PRAGMA journal_mode").fetchone()[0] == 'wal'
        assert c.execute("PRAGMA integrity_check").fetchone()[0] == 'ok'
        assert not c.execute("PRAGMA foreign_key_check").fetchall()
        for ext in ('-wal','-shm'):
            assert os.access(db.DB_FILE + ext, os.R_OK | os.W_OK)
assert backup_service.verify_restore(backup_service.create_backup(db.DB_FILE))
""",
        )
        print("Exit 77, migrated UID/GID 10001, v9 to v11, WAL/SHM, integrity, FK and restore OK", flush=True)
    finally:
        docker("volume", "rm", legacy_volume, check=False)


def main(image: str, require_terrain: bool = False, require_sentinel: bool = False,
         require_hydrology: bool = False) -> None:
    suffix = uuid.uuid4().hex[:12]
    container = "geoatlas_smoke_" + suffix
    volume = "geoatlas_smoke_data_" + suffix
    volume_created = False
    container_created = False
    passed = False
    try:
        platform = docker("image", "inspect", "--format", "{{.Os}}/{{.Architecture}}", image)
        print(f"Image platform: {platform}", flush=True)
        if platform != "linux/amd64":
            raise RuntimeError(f"Unexpected image platform: {platform}")

        run_unmigrated_volume_guard_check(image, suffix)

        docker("volume", "create", volume)
        volume_created = True
        docker(
            "run", "--detach", "--name", container,
            "--read-only",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m",
            "--security-opt", "no-new-privileges:true",
            "--cap-drop", "ALL",
            "--mount", f"type=volume,src={volume},dst=/app/data",
            "--publish", "127.0.0.1::8000", image,
        )
        container_created = True
        binding = docker("port", container, "8000/tcp").splitlines()[0]
        url = "http://127.0.0.1:" + binding.rsplit(":", 1)[1]
        wait_for_health(container, url)
        uid_gid = docker("exec", container, "sh", "-c", "echo $(id -u):$(id -g)").strip()
        if uid_gid != "10001:10001":
            raise RuntimeError(f"Expected non-root runtime 10001:10001, got {uid_gid}")
        print(f"Container non-root identity & read-only rootfs OK ({uid_gid})", flush=True)
        docker("exec", container, "python", "-c",
               "import geodata_monitor as g; r=g.build_quality_report(); by_id={d['id']:d for d in r['datasets']}; "
               "assert r['summary']['failed']==0, [(d['id'],d['errors']) for d in r['datasets'] if d['check_result']=='fail']; "
               "assert r['summary']['warned']==1, [(d['id'],d['warnings']) for d in r['datasets'] if d['check_result']=='warn']; "
               "assert all(d['diagnostic_scope']=='runtime_compiled' for d in r['datasets'] "
               "if d['id'] in ('rostov_passports','krasnodar_passports','rostov_boundaries','rostov_hydrography','krasnodar_boundaries','krasnodar_hydrography')); "
               "assert by_id['krasnodar_passports']['check_result']=='pass' and by_id['krasnodar_passports']['territory_count']==44 and not by_id['krasnodar_passports']['warnings']; "
               "assert by_id['rostov_passports']['check_result']=='warn' and by_id['rostov_passports']['territory_count']==55; "
               "assert by_id['rostov_passports']['warnings']==['Показатель preschool_places: пропуски за 2025 г. у 1 МО']; "
               "assert all(by_id[k]['info_notes'] for k in ('rostov_passports','krasnodar_passports')); "
               "assert not any('Py_Geo' in w or 'Связанный файл геометрии' in w for d in r['datasets'] for w in d.get('warnings',[]))")
        docker("exec", container, "python", "-c",
               "from pathlib import Path; assert not list(Path('/app/public/maps').glob('russia*'))")
        for path in ("russia_quiz_map.html", "russia_meta.json", "russia_rivers_395c138127c28cfa.geojson.gz"):
            try:
                urllib.request.urlopen(url + "/public/maps/" + path, timeout=5)
                raise RuntimeError(f"Disabled Russia resource was served: {path}")
            except urllib.error.HTTPError as error:
                if error.code != 503:
                    raise
        docker("exec", container, "python", "/app/scripts/backup_sqlite.py", "--retention-days", "7")
        docker("exec", container, "python", "-c",
               "import backup_service, db; s=backup_service.backup_status(db.DB_FILE, run_check=True); "
               "assert s['verified'] and s['integrity']=='pass' and s['restore_at']")
        docker("run", "--rm",
               "--read-only",
               "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m",
               "--security-opt", "no-new-privileges:true",
               "--cap-drop", "ALL",
               "--mount", f"type=volume,src={volume},dst=/source,readonly", image,
               "python", "-c", "from pathlib import Path; import backup_service; "
               "p=max(Path('/source/backups').glob('geoatlas-backup-*.db')); "
               "assert backup_service.verify_integrity(p) and backup_service.verify_restore(p)")

        with urllib.request.urlopen(url + "/", timeout=10) as response:
            if response.status != 200 or b"GeoAtlas" not in response.read():
                raise RuntimeError("Home page failed")
        with urllib.request.urlopen(url + "/analytics", timeout=10) as response:
            if response.status != 200 or b"analytics.js" not in response.read():
                raise RuntimeError("Analytics page failed")
        with urllib.request.urlopen(url + "/maps3d", timeout=10) as response:
            if response.status != 200 or b"maps3d.js" not in response.read():
                raise RuntimeError("3D map page failed")
        with urllib.request.urlopen(url + "/education", timeout=10) as response:
            if response.status != 200 or b"education.js" not in response.read():
                raise RuntimeError("Education page failed")
        with urllib.request.urlopen(url + "/timeline", timeout=10) as response:
            if response.status != 200 or b"timeline.js" not in response.read():
                raise RuntimeError("Time Atlas page failed")
        with urllib.request.urlopen(url + "/studio", timeout=10) as response:
            if response.status != 200 or b"studio.js" not in response.read():
                raise RuntimeError("Map Studio page failed")
        with urllib.request.urlopen(url + "/remote-sensing", timeout=10) as response:
            if response.status != 200 or b"remote-sensing.js" not in response.read():
                raise RuntimeError("Remote Sensing page failed")
        with urllib.request.urlopen(url + "/api/remote-sensing/catalog", timeout=10) as response:
            satellite = json.load(response)
            if satellite.get("collection") != "sentinel-2-l2a":
                raise RuntimeError("Sentinel catalog failed")
        installed = all(info["available"] for periods in satellite["regions"].values() for info in periods.values())
        if require_sentinel and not installed:
            raise RuntimeError("Verified Sentinel assets are missing from the published image")
        if installed:
            docker("exec", container, "python", "-c",
                   "import sentinel_runtime as s; "
                   "[s.load(r,p) for r, periods in s.MANIFEST['regions'].items() for p in periods]")
            for region, lon, lat in (("rostov", 39.75, 47.18), ("krasnodar", 39.2, 45.1)):
                with urllib.request.urlopen(url + f"/api/remote-sensing/image?region={region}&period=summer&mode=ndvi", timeout=15) as response:
                    if response.status != 200 or not response.read().startswith(b"\x89PNG"):
                        raise RuntimeError(f"Sentinel image failed for {region}")
                with urllib.request.urlopen(url + f"/api/remote-sensing/point?region={region}&period=summer&index=ndvi&lon={lon}&lat={lat}", timeout=10) as response:
                    point = json.load(response)
                    if response.status != 200 or point["pixel_size_m"] != 20:
                        raise RuntimeError(f"Sentinel point failed for {region}")
        with urllib.request.urlopen(url + "/hydrology", timeout=10) as response:
            if response.status != 200 or b"hydrology.js" not in response.read():
                raise RuntimeError("Hydrology page failed")
        with urllib.request.urlopen(url + "/api/hydrology/catalog", timeout=10) as response:
            hydro_cat = json.load(response)
            if "available" not in hydro_cat or "regions" not in hydro_cat:
                raise RuntimeError("Hydrology catalog malformed")
        hydro_installed = bool(hydro_cat.get("available"))
        if require_hydrology and not hydro_installed:
            raise RuntimeError("Hydrology pilot assets requested via --require-hydrology but not enabled")
        if not hydro_installed:
            try:
                urllib.request.urlopen(url + "/api/hydrology/rostov/layers/basins", timeout=10)
                raise RuntimeError("Disabled hydrology layer unexpectedly returned 200")
            except urllib.error.HTTPError as exc:
                if exc.code != 503:
                    raise RuntimeError(f"Expected 503 for unmounted hydrology, got {exc.code}")
        for region, count in (("rostov", 55), ("krasnodar", 44)):
            with urllib.request.urlopen(url + f"/api/timeline/series?region={region}&indicator=population_avg", timeout=10) as response:
                timeline = json.load(response)
                if response.status != 200 or timeline.get("total") != count or not timeline.get("years"):
                    raise RuntimeError(f"Time Atlas series failed for {region}")
        try:
            urllib.request.urlopen(url + "/api/education/groups", timeout=5)
            raise RuntimeError("Education groups exposed to anonymous user")
        except urllib.error.HTTPError as error:
            if error.code not in (401, 403):
                raise
        with urllib.request.urlopen(url + "/atlases", timeout=10) as response:
            if response.status != 200 or b"atlases.js" not in response.read():
                raise RuntimeError("Atlases page failed")
        with urllib.request.urlopen(url + "/api/atlases", timeout=10) as response:
            atl_data = json.load(response)
            ids = {a["id"] for a in atl_data.get("atlases") or []}
            if not {"demo-rostov-nature-economy", "demo-krasnodar-physical-geo"}.issubset(ids):
                raise RuntimeError(f"Built-in demo atlases missing: {ids}")
        for lpath in ("/legal", "/privacy", "/terms", "/consent", "/cookies", "/licenses"):
            with urllib.request.urlopen(url + lpath, timeout=10) as lresp:
                if lresp.status != 200:
                    raise RuntimeError(f"Legal page {lpath} failed: {lresp.status}")
        with urllib.request.urlopen(url + "/api/legal/documents", timeout=10) as lapi:
            ldata = json.load(lapi)
            if lapi.status != 200 or len(ldata.get("documents") or []) < 6:
                raise RuntimeError("Legal documents API incomplete")
        docker("exec", container, "python", "-c",
               "import db, education_store, education_templates, atlas_store, legal_store; "
               "assert len(education_templates.TEMPLATES) >= 6; "
               "legal_store.ensure_legal_documents(); "
               "c=db._conn(); "
               "assert c.execute(\"SELECT max(version) FROM schema_migrations\").fetchone()[0] >= 10; "
               "assert c.execute(\"SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='edu_submissions'\").fetchone()[0] == 1; "
               "assert c.execute(\"SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='edu_atlases'\").fetchone()[0] == 1; "
               "assert c.execute(\"SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='user_consents'\").fetchone()[0] == 1; "
               "c.close()")
        has_builtin_terrain = docker(
            "exec", container, "python", "-c",
            "from pathlib import Path; print('1' if Path('/app/geodata/terrain/rostov.mbtiles').is_file() else '0')"
        ).strip() == "1"
        if require_terrain and not has_builtin_terrain:
            raise RuntimeError("Required DEM MBTiles missing in /app/geodata/terrain inside image")
        if has_builtin_terrain:
            docker(
                "exec", container, "python", "-c",
                "import sqlite3; from pathlib import Path; "
                "files = sorted(Path('/app/geodata/terrain').glob('*.mbtiles')); "
                "assert len(files) >= 2, files; "
                "[sqlite3.connect(f'file:{p}?mode=ro', uri=True).execute('PRAGMA integrity_check').fetchone()[0] == 'ok' or (_ for _ in ()).throw(AssertionError(p)) for p in files]",
            )
            for reg, pt, tile_path, prof_qs in (
                (
                    "rostov",
                    "lat=47.0&lon=40.0",
                    "/api/terrain/rostov/tiles/8/156/90.png",
                    "start_lat=47.0&start_lon=39.8&end_lat=47.2&end_lon=40.2",
                ),
                (
                    "krasnodar",
                    "lat=44.8649528&lon=38.1578189",
                    "/api/terrain/krasnodar/tiles/8/155/92.png",
                    "start_lat=44.8&start_lon=38.1&end_lat=45.0&end_lon=38.3",
                ),
            ):
                with urllib.request.urlopen(f"{url}/api/terrain/{reg}/metadata", timeout=5) as resp:
                    meta = json.load(resp)
                    if resp.status != 200 or meta.get("region") != reg:
                        raise RuntimeError(f"Terrain metadata failed for {reg}: {meta}")
                with urllib.request.urlopen(f"{url}{tile_path}", timeout=5) as resp:
                    png = resp.read()
                    if resp.status != 200 or not png.startswith(b"\x89PNG"):
                        raise RuntimeError(f"Terrain tile failed for {reg}: {resp.status}")
                with urllib.request.urlopen(f"{url}/api/terrain/{reg}/point?{pt}", timeout=5) as resp:
                    pval = json.load(resp)
                    if resp.status != 200 or pval.get("elevation_m") is None:
                        raise RuntimeError(f"Terrain point failed for {reg}: {pval}")
                with urllib.request.urlopen(f"{url}/api/terrain/{reg}/profile?{prof_qs}", timeout=10) as resp:
                    prof = json.load(resp)
                    pts = prof.get("samples") or prof.get("points") or []
                    if resp.status != 200 or not pts:
                        raise RuntimeError(f"Terrain profile failed for {reg}: {prof}")
                with urllib.request.urlopen(f"{url}/api/terrain/{reg}/spot-heights", timeout=5) as resp:
                    sh = json.load(resp)
                    if resp.status != 200 or not sh.get("municipal_extremes"):
                        raise RuntimeError(f"Spot heights failed for {reg}: {sh}")
                c_path = docker(
                    "exec", container, "python", "-c",
                    f"import sqlite3; db=sqlite3.connect('file:/app/geodata/terrain/{reg}_contours.mbtiles?mode=ro', uri=True); "
                    "z,c,r=db.execute('SELECT zoom_level,tile_column,tile_row FROM tiles WHERE zoom_level=10 LIMIT 1').fetchone(); "
                    "print(f'{z}/{c}/{(1<<z)-1-r}')",
                ).strip()
                with urllib.request.urlopen(f"{url}/api/terrain/{reg}/contours/{c_path}.pbf", timeout=5) as resp:
                    if resp.status != 200 or not resp.read():
                        raise RuntimeError(f"Contour MVT tile failed for {reg}")
            with urllib.request.urlopen(f"{url}/api/analytics/historical?region=rostov", timeout=10) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"Statistical mode API failed: {resp.status}")
            print("Builtin DEM terrain metadata, tiles, point, profile, integrity and statistical APIs OK (with /app/data volume mounted)", flush=True)
        else:
            docker("exec", container, "python", "-c", "import terrain; assert terrain.metadata('rostov') is None")
            try:
                urllib.request.urlopen(url + "/api/terrain/rostov/metadata", timeout=5)
                raise RuntimeError("Optional DEM unexpectedly bundled into the application image")
            except urllib.error.HTTPError as error:
                if error.code != 503:
                    raise
        with urllib.request.urlopen(url + "/api/analytics/geometry?region=rostov", timeout=10) as response:
            if response.status != 200 or len(json.load(response)["features"]) != 55:
                raise RuntimeError("Analytics geometry API failed")

        seed_user = """
import auth_service, db
email = 'smoke@example.test'
db.upsert_pending_registration_user(email, 'Smoke Student', auth_service.hash_password('SmokePass123!'), 'SMOKE')
db.mark_user_email_verified(email)
user = db.get_user_by_email(email)
assert user and user['email_verified'] and auth_service.verify_password('SmokePass123!', user['password_hash'])
"""
        docker("exec", container, "python", "-c", seed_user)
        login = urllib.request.Request(url + "/api/auth/login",
            data=json.dumps({"email": "smoke@example.test", "password": "SmokePass123!"}).encode(),
            headers={"Content-Type": "application/json", "X-Forwarded-Proto": "https"}, method="POST")
        try:
            with urllib.request.urlopen(login, timeout=10) as response:
                if response.status != 200:
                    raise RuntimeError("Synthetic login failed")
                session_cookie = response.headers.get("Set-Cookie", "").split(";", 1)[0]
                if not session_cookie.startswith("geoatlas_session="):
                    raise RuntimeError("Synthetic login did not issue a session cookie")
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"Synthetic login failed: {error.code} {error.read().decode()}") from error
        # Synthetic practice history in the disposable smoke volume only.
        docker("exec", container, "python", "-c", """
import db, time
uid = db.get_user_by_email('smoke@example.test')['id']
with db._conn() as conn:
    for i in range(5):
        conn.execute("INSERT INTO practice_attempts(submission_id,user_id,task_id,task_type,region,is_correct,created_at) VALUES (?,?,?,?,?,?,?)",
                     (f'smoke-{i}', uid, str(i), 'nomenclature', 'rostov', 1, time.time()))
""")

        def verify_profile(cookie):
            headers = {"Cookie": cookie, "Sec-Fetch-Site": "same-origin", "X-Forwarded-Proto": "https"}
            with urllib.request.urlopen(urllib.request.Request(url + "/profile", headers=headers), timeout=10) as page:
                assert b"/public/profile.js" in page.read()
            with urllib.request.urlopen(urllib.request.Request(url + "/api/profile", headers=headers), timeout=10) as api:
                data = json.load(api)
            awards = {a["id"]: a["earned_at"] for a in data["achievements"] if a["earned_at"]}
            assert data["practice"]["answers"] == 5 and awards.get("first_steps")
            return awards

        original_awards = verify_profile(session_cookie)
        # Ensure the second check cannot pass merely by recomputing awards in memory.
        docker("exec", container, "python", "-c", """
import db
with db._read_conn() as conn:
    assert conn.execute("SELECT COUNT(*) FROM user_achievements WHERE achievement_id='first_steps'").fetchone()[0] == 1
""")
        map_request = urllib.request.Request(url + "/map/rostov", headers={
            "Cookie": session_cookie, "Sec-Fetch-Site": "same-origin", "X-Forwarded-Proto": "https"})
        with urllib.request.urlopen(map_request, timeout=15) as response:
            if response.status != 200 or b"GeoAtlasResources.deferLayer" not in response.read():
                raise RuntimeError("Protected Folium map failed")

        import_check = """
import numpy as np
import worldcover
from numpy._core import _multiarray_umath
baseline = {str(feature).upper() for feature in _multiarray_umath.__cpu_baseline__}
forbidden = {'X86_V2', 'SSE4_1', 'SSE4_2', 'SSE41', 'SSE42', 'SSSE3', 'POPCNT'}
assert not baseline.intersection(forbidden), f'Old x86-64 CPU incompatible with {baseline}'
assert worldcover.TILE_DB.is_file(), 'WorldCover MBTiles missing from image'
print(f'NumPy {np.__version__}; CPU baseline {sorted(baseline)}; worldcover import OK')
"""
        print(docker("exec", container, "python", "-c", import_check), flush=True)

        tile_url = url + "/api/analytics/land-cover/tiles/rostov/2021/6/39/22.png"
        with urllib.request.urlopen(tile_url, timeout=15) as response:
            tile = response.read()
            content_type = response.headers.get("Content-Type", "")
            if response.status != 200 or not content_type.startswith("image/png"):
                raise RuntimeError(f"Unexpected tile response: {response.status} {content_type}")
            if not tile.startswith(b"\x89PNG\r\n\x1a\n") or struct.unpack(">II", tile[16:24]) != (256, 256):
                raise RuntimeError("WorldCover tile is missing or transparent fallback was returned")
        # Publish into the disposable volume, replace the container, then read
        # both the SQLite registry and geometry through the new process.
        seed_map = """
import json, map_manager
features = [{'type':'Feature','properties':{'code':str(i),'name':f'Test {i}'},
    'geometry':{'type':'Polygon','coordinates':[[[38+i,47],[38.1+i,47],[38.1+i,47.1],[38+i,47.1],[38+i,47]]]}}
    for i in (0,1)]
draft = map_manager.create_draft(json.dumps({'type':'FeatureCollection','features':features}).encode(),
    'smoke.geojson', 'Smoke map')
map_manager.configure(draft['id'], 1, {'name_field':'name','id_field':'code',
    'source':'Synthetic smoke fixture','license':'Test only','rights_confirmed':True,'legal_reviewed':True})
map_manager.verify(draft['id'], 1)
slug = map_manager.publish(draft['id'], 1)['slug']
import geo_statistics as stats
cfg = stats.Config(region=slug, title="Smoke fixture", id_col="id", year=2025,
    indicators=[dict(code="test", field="test", name="Smoke", category="Test", unit="test",
                     kind="absolute", methodology="Synthetic")],
    source=dict(name="Smoke", author="CI", dataset="Synthetic", received="2025-01-01", period="2025",
                url="https://example.test/fixture", terms="Test", license="Test", limitations="Test", rights=True))
checked = stats.save(cfg, [(2, {"id":"0", "test":"0"}), (3, {"id":"1","test":"-3"})], None)
stats.publish(checked["version"], 0, None)
print(slug)
"""
        slug = docker("exec", container, "python", "-c", seed_map).strip().splitlines()[-1]
        if not slug.startswith("map-"):
            raise RuntimeError(f"Map Manager did not publish a region: {slug}")
        docker("exec", container, "python", "/app/scripts/backup_sqlite.py", "--retention-days", "7")
        docker("rm", "--force", container)
        container_created = False
        container = "geoatlas_smoke_replacement_" + suffix
        docker("run", "--detach", "--name", container,
               "--read-only",
               "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m",
               "--security-opt", "no-new-privileges:true",
               "--cap-drop", "ALL",
               "--mount", f"type=volume,src={volume},dst=/app/data",
               "--publish", "127.0.0.1::8000", image)
        container_created = True
        binding = docker("port", container, "8000/tcp").splitlines()[0]
        url = "http://127.0.0.1:" + binding.rsplit(":", 1)[1]
        wait_for_health(container, url)
        with urllib.request.urlopen(url + "/api/user-maps", timeout=10) as response:
            if slug not in {item["slug"] for item in json.load(response)["regions"]}:
                raise RuntimeError("Published user region was lost after container replacement")
        login = urllib.request.Request(url + "/api/auth/login",
            data=json.dumps({"email": "smoke@example.test", "password": "SmokePass123!"}).encode(),
            headers={"Content-Type": "application/json", "X-Forwarded-Proto": "https"}, method="POST")
        with urllib.request.urlopen(login, timeout=10) as response:
            session_cookie = response.headers.get("Set-Cookie", "").split(";", 1)[0]
        if verify_profile(session_cookie) != original_awards:
            raise RuntimeError("Personal achievements changed after container replacement")
        print("Profile, practice and awards survived container replacement", flush=True)
        for path in (f"/map/{slug}", f"/api/user-maps/{slug}/geometry"):
            request = urllib.request.Request(url + path, headers={"Cookie": session_cookie,
                "Sec-Fetch-Site": "same-origin", "X-Forwarded-Proto": "https"})
            with urllib.request.urlopen(request, timeout=15) as response:
                if response.status != 200 or not response.read():
                    raise RuntimeError(f"User map lost after container replacement: {path}")
        request = urllib.request.Request(url + f"/api/user-maps/{slug}/statistics",
            headers={"Cookie": session_cookie, "Sec-Fetch-Site": "same-origin", "X-Forwarded-Proto": "https"})
        with urllib.request.urlopen(request, timeout=15) as response:
            statistics = json.load(response)
            key, = statistics["catalog"]
            if (statistics["series"]["0"][key]["series"]["2025"] != 0
                    or statistics["series"]["1"][key]["series"]["2025"] != -3
                    or statistics["catalog"][key]["source"]["name"] != "Smoke"):
                raise RuntimeError("Published statistics lost after container replacement")
        print("Map Manager SQLite registry and geometry survived container replacement", flush=True)
        print("Published statistics, stable IDs and source survived container replacement", flush=True)
        print(f"Uvicorn, home, login, map, analytics and WorldCover tile OK ({len(tile)} bytes)", flush=True)
        passed = True
    finally:
        if container_created:
            if not passed:
                print("Full container status and log:", file=sys.stderr, flush=True)
                print(docker("inspect", "--format", "{{json .State}}", container, check=False), file=sys.stderr)
                print(docker("logs", container, check=False), file=sys.stderr)
            docker("rm", "--force", container, check=False)
        if volume_created:
            docker("volume", "rm", volume, check=False)


if __name__ == "__main__":
    try:
        req_terrain = "--require-terrain" in sys.argv[2:]
        main(
            sys.argv[1],
            require_terrain=req_terrain,
            require_sentinel="--require-sentinel" in sys.argv[2:],
            require_hydrology="--require-hydrology" in sys.argv[2:],
        )
    except Exception:
        traceback.print_exc()
        sys.exit(1)
