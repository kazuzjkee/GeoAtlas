import copy
import gzip
import json
import urllib.error
from pathlib import Path

import pytest

import geodata_monitor


def test_compiled_region_is_checked_when_source_shapefile_is_excluded(tmp_path):
    maps = tmp_path / "public" / "maps"
    maps.mkdir(parents=True)
    (maps / "rostov_meta.json").write_text(json.dumps({
        "EMBEDDED_DISTRICTS": [{"name": f"Район {index}"} for index in range(55)]
    }), encoding="utf-8")
    filenames = [f"rostov_{kind}_abc.geojson" for kind in ("rivers", "water_bodies")]
    (maps / "rostov_quiz_map.html").write_text("\n".join(filenames), encoding="utf-8")
    for filename in filenames:
        with gzip.open(maps / (filename + ".gz"), "wt", encoding="utf-8") as stream:
            json.dump({"type": "FeatureCollection", "features": [{"type": "Feature", "geometry": None, "properties": {}}]}, stream)
    boundaries = next(e for e in geodata_monitor.DATA_REGISTRY if e["id"] == "rostov_boundaries")
    hydro = next(e for e in geodata_monitor.DATA_REGISTRY if e["id"] == "rostov_hydrography")
    assert geodata_monitor.evaluate_dataset(boundaries, base_dir=tmp_path)["check_result"] == "pass"
    assert geodata_monitor.evaluate_dataset(hydro, base_dir=tmp_path)["check_result"] == "pass"
    (maps / (filenames[0] + ".gz")).unlink()
    assert geodata_monitor.evaluate_dataset(hydro, base_dir=tmp_path)["check_result"] == "fail"
    russia = next(e for e in geodata_monitor.DATA_REGISTRY if e["id"] == "russia_unified_boundaries")
    assert geodata_monitor.evaluate_dataset(russia, base_dir=tmp_path)["check_result"] == "not_applicable"


def test_real_registry_passes_offline():
    report = geodata_monitor.build_quality_report(check_remote=False)
    assert report["summary"]["total_datasets"] == len(geodata_monitor.DATA_REGISTRY)
    assert report["summary"]["failed"] == 0
    # The source has no 2025 preschool_places value for Советский район (60652000),
    # which is declared as coverage_latest=54/55 and must remain a visible warning.
    assert report["summary"]["warned"] == 1
    assert report["summary"]["overall_status"] == "warn"
    assert report["summary"]["not_checked"] == len(geodata_monitor.DATA_REGISTRY)
    assert all(ds["freshness_status"] == "not_checked" for ds in report["datasets"])
    assert all(ds["source_availability_status"] == "not_checked" for ds in report["datasets"])

    by_id = {d["id"]: d for d in report["datasets"]}
    assert by_id["rostov_passports"]["territory_count"] == 55
    assert by_id["rostov_passports"]["coverage_pct"] == 99.9
    assert by_id["rostov_passports"]["missing_total"] == 1
    assert by_id["krasnodar_passports"]["territory_count"] == 44
    assert by_id["krasnodar_passports"]["coverage_pct"] == 100.0
    # Latest stat year preserved per indicator (not conflated with download date)
    rostov_inds = {i["key"]: i for i in by_id["rostov_passports"]["indicators"]}
    assert rostov_inds["births"]["latest_year"] == 2023
    assert rostov_inds["housing_commissioned"]["latest_year"] == 2025
    assert rostov_inds["preschool_places"]["latest_year"] == 2025
    assert rostov_inds["preschool_places"]["territories_with_data"] == 54
    assert rostov_inds["preschool_places"]["missing_count"] == 1


def test_missing_metadata_and_missing_file_fail(tmp_path):
    bad_entry = copy.deepcopy(geodata_monitor.DATA_REGISTRY[0])
    bad_entry["local_path"] = "nonexistent/missing.json"
    bad_entry["license"] = ""
    res = geodata_monitor.evaluate_dataset(bad_entry, base_dir=tmp_path, check_remote=False)
    assert res["check_result"] == "fail"
    assert any("Отсутствует файл" in e for e in res["errors"])
    assert any("обязательные поля реестра" in e for e in res["errors"])


def test_duplicates_nulls_and_version_mismatch(tmp_path):
    # Create synthetic passport JSON with a duplicate OKTMO, a null value, and a version mismatch
    p = tmp_path / "sample_passports.json"
    payload = {
        "metadata": {
            "dataset_version": "v20260101",
            "updated_at": "2026-01-01",
            "license": "CC BY 4.0",
            "attribution": "Test attribution",
            "indicators": {
                "population_avg": {
                    "code": "41.8112013",
                    "name": "Население",
                    "unit": "Человек",
                    "latest_year": 2024,
                },
            },
        },
        "territories": {
            "60601000": {
                "oktmo": "60601000",
                "name": "Район 1",
                "indicators": {
                    "population_avg": {"latest_year": 2024, "latest_value": 1000, "series": {"2024": 1000}},
                },
            },
            "60601000_dup": {
                "oktmo": "60601000",
                "name": "Дубль",
                "indicators": {
                    "population_avg": {"latest_year": 2024, "latest_value": None, "series": {"2024": None}},
                },
            },
        },
    }
    p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    entry = {
        "id": "test_ds",
        "name": "Test DS",
        "kind": "passport_json",
        "region": "Тест",
        "local_path": "sample_passports.json",
        "expected_territories": 2,
        "source": "Test",
        "source_url": "https://example.com",
        "owner_org": "Test",
        "license": "CC BY 4.0",
        "attribution": "Test",
        "declared_version": "v20260928",
        "remote_check_type": "static_local",
    }
    res = geodata_monitor.evaluate_dataset(entry, base_dir=tmp_path, check_remote=False)
    assert res["check_result"] == "fail"
    assert res["missing_total"] == 1
    assert res["coverage_pct"] == 50.0
    assert any("дублирующий ОКТМО" in e for e in res["errors"])
    assert any("Несовпадение версии" in w for w in res["warnings"])


def test_remote_freshness_unknown_vs_stale_and_fresh(monkeypatch):
    # 1. Network error -> unknown, NEVER stale
    def _fail_urlopen(*args, **kwargs):
        raise urllib.error.URLError("timeout")

    monkeypatch.setattr(geodata_monitor.urllib.request, "urlopen", _fail_urlopen)
    # Use a fully covered passport; two independent checks are verified here:
    # unknown remote freshness must not turn the local validation into a failure,
    # while the separate declared Rostov coverage warning is covered above.
    entry = copy.deepcopy(geodata_monitor.DATA_REGISTRY[1])
    res_unknown = geodata_monitor.evaluate_dataset(entry, check_remote=True)
    assert res_unknown["freshness_status"] == "unknown"
    assert res_unknown["newer_available"] is False
    assert res_unknown["check_result"] == "pass"

    # 2. Newer remote version -> stale
    res_stale = geodata_monitor.evaluate_dataset(
        entry,
        check_remote=True,
        remote_checker=lambda _v: {
            "freshness_status": "stale",
            "remote_version": "v20261201",
            "newer_available": True,
            "note": "Newer version available",
        },
    )
    assert res_stale["freshness_status"] == "stale"
    assert res_stale["newer_available"] is True
    assert res_stale["remote_version"] == "v20261201"


def test_admin_quality_endpoints_and_public_sources_safety(anon_client, client, auth_headers):
    # Guest blocked from technical admin report
    assert anon_client.get("/api/admin/data-quality").status_code == 401

    # Student blocked with 403
    anon_client.post("/api/auth/register", json={
        "email": "dq_student@gmail.com",
        "password": "Password123",
        "password_confirm": "Password123",
        "full_name": "DQ Student",
        "accept_terms": True,
        "accept_pd_consent": True,
    })
    import auth_service, re
    code = next(m["code"] for m in reversed(auth_service.MOCK_MAILBOX) if m["to"] == "dq_student@gmail.com")
    anon_client.post("/api/auth/verify-code", json={"email": "dq_student@gmail.com", "code": code})
    assert anon_client.get("/api/admin/data-quality").status_code == 403

    # Admin gets full JSON report
    ok = client.get("/api/admin/data-quality", headers=auth_headers)
    assert ok.status_code == 200
    body = ok.json()
    assert body["summary"]["total_datasets"] == len(geodata_monitor.DATA_REGISTRY)

    # Public sources endpoint exposes no internal paths or sha256 hashes
    pub = anon_client.get("/api/data-sources")
    assert pub.status_code == 200
    pub_json = pub.text
    assert "Py_Geo" not in pub_json
    assert "sha256" not in pub_json
    assert len(pub.json()["sources"]) >= 2


def test_server_survives_when_geodata_monitor_unavailable(anon_client, client, auth_headers, monkeypatch):
    import server

    def _broken_monitor():
        raise ImportError("cannot import name '_multiarray_umath' from 'numpy._core'")

    monkeypatch.setattr(server, "_import_geodata_monitor", _broken_monitor)

    assert anon_client.get("/").status_code == 200
    assert anon_client.get("/api/passports/demo").status_code == 200

    dq = client.get("/api/admin/data-quality", headers=auth_headers)
    assert dq.status_code == 200
    dq_body = dq.json()
    assert dq_body["monitor_available"] is False
    assert dq_body["summary"]["overall_status"] == "unavailable"
    assert "недоступен" in dq_body["message"]

    pub = anon_client.get("/api/data-sources")
    assert pub.status_code == 200
    assert pub.json()["monitor_available"] is False


def test_geodata_monitor_survives_when_geopandas_unavailable(monkeypatch):
    monkeypatch.setattr(
        geodata_monitor,
        "_import_geopandas",
        lambda: (None, "ImportError: numpy._core._multiarray_umath"),
    )
    report = geodata_monitor.build_quality_report(check_remote=False)
    assert report["summary"]["total_datasets"] == len(geodata_monitor.DATA_REGISTRY)
    assert any(
        any("GeoPandas недоступен" in w for w in ds.get("warnings", []))
        for ds in report["datasets"]
    )
