"""API and atomic 3-phase commit / rollback tests for Month-End Intake (/intake/*, P13)."""
from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from src.api.dependencies import get_db
from src.api.main import app
from src.database.connector import DatabaseConnector
from src.database.schema import initialize_schema


@pytest.fixture
def intake_env(tmp_path, monkeypatch):
    db_path = tmp_path / "intake.duckdb"
    conn = DatabaseConnector(str(db_path))
    initialize_schema(conn)
    conn.run_migrations()
    conn.close()

    sources = tmp_path / "sources"
    schwab_dir = sources / "schwab"
    ibkr_dir = sources / "ibkr"
    schwab_dir.mkdir(parents=True)
    ibkr_dir.mkdir(parents=True)

    settings = {
        "source_registry": {
            "schwab": {
                "enabled": True,
                "data_dir": str(schwab_dir),
                "file_patterns": {
                    "positions": "Individual-Positions-*.csv",
                    "transactions": "Individual_*_Transactions_*.csv",
                },
            },
            "ibkr": {
                "enabled": True,
                "data_dir": str(ibkr_dir),
                "file_patterns": {"flex": "IBKR_UIS_Report*.csv"},
            },
        }
    }
    staging_root = tmp_path / "staging"
    monkeypatch.setattr("src.services.intake.staging.default_staging_root", lambda: staging_root)
    monkeypatch.setattr("src.services.settings_manager.load_settings", lambda: settings)
    monkeypatch.delenv("UIS_GCS_BUCKET", raising=False)

    def _override_get_db():
        c = DatabaseConnector(str(db_path), read_only=True)
        try:
            yield c
        finally:
            c.close()

    app.dependency_overrides[get_db] = _override_get_db
    try:
        yield {
            "client": TestClient(app),
            "db_path": db_path,
            "schwab_dir": schwab_dir,
            "ibkr_dir": ibkr_dir,
            "settings": settings,
            "staging_root": staging_root,
        }
    finally:
        app.dependency_overrides.clear()


def _schwab_pos_bytes():
    return (
        '"Positions for account as of 11/30/2026"\n\n'
        '"Symbol","Description","Qty (Quantity)","Price","Mkt Val (Market Value)","Cost Basis","Security Type"\n'
        '"VOO","ETF","10","$500","$5,000.00","$4,000.00","ETF"\n'
    ).encode("utf-8")


def _schwab_tx_bytes(day="11/20/2026"):
    return (
        '"Date","Action","Symbol","Description","Quantity","Price","Fees & Comm","Amount"\n'
        f'"{day}","Buy","VOO","Buy","1","$500","$0","-$500"\n'
    ).encode("utf-8")


def _ttfund_bytes():
    return json.dumps({
        "format": "huinsight.ttfund_cli_pull.v1",
        "pulled_at": "2026-12-01T10:00:00",
        "query": {"start": "2026-11-01", "end": "2026-11-30"},
        "responses": [{"trade_type": "all", "result": {"success": True, "trade_list_result": {"trades": []}}}],
    }).encode("utf-8")


def test_full_intake_lifecycle_and_per_role_retention(intake_env):
    client = intake_env["client"]
    schwab_dir = intake_env["schwab_dir"]

    # Existing active Schwab positions file — must NOT be evicted when 4 transactions files commit!
    pos_file = schwab_dir / "Individual-Positions-2026-11-30.csv"
    pos_file.write_bytes(_schwab_pos_bytes())

    # Latest is initially null
    assert client.get("/intake/latest").json() == {"latest": None}

    # 1. Create batch
    r_create = client.post("/intake/batches", json={"target_month": "2026-11"})
    assert r_create.status_code == 201
    batch = r_create.json()
    batch_id = batch["batch_id"]
    assert batch["sync_allowed"] is False

    # 2. Upload 4 Schwab transaction CSVs + 1 TTFund CLI pull JSON (one file per request)
    for idx in range(1, 5):
        r_up = client.post(
            f"/intake/batches/{batch_id}/files",
            files={"file": (f"Individual_XXX_Transactions_2026110{idx}.csv", _schwab_tx_bytes(f"11/0{idx}/2026"), "text/csv")},
        )
        assert r_up.status_code == 200
    r_tt = client.post(
        f"/intake/batches/{batch_id}/files",
        files={"file": ("ttfund_nov.json", _ttfund_bytes(), "application/json")},
    )
    assert r_tt.status_code == 200 and len(r_tt.json()["files"]) == 5

    # 3. Validate
    r_val = client.post(f"/intake/batches/{batch_id}/validate", json={})
    assert r_val.status_code == 200
    assert r_val.json()["can_commit"] is True

    # 4. Localhost guard refuses trigger_sync=True
    r_local = client.post(f"/intake/batches/{batch_id}/commit", json={"trigger_sync": True})
    assert r_local.status_code == 422
    assert r_local.json()["error"]["code"] == "ERR_LOCAL_SYNC_DISABLED"

    # 5. Sync-running guard refuses EVEN when trigger_sync=False
    with patch("src.api.routes.intake.current_sync", return_value={"running": True}):
        r_busy = client.post(f"/intake/batches/{batch_id}/commit", json={"trigger_sync": False})
    assert r_busy.status_code == 409
    assert r_busy.json()["error"]["code"] == "ERR_SYNC_IN_PROGRESS"

    # 6. Commit cleanly
    r_commit = client.post(f"/intake/batches/{batch_id}/commit", json={"trigger_sync": False})
    assert r_commit.status_code == 200, r_commit.text
    body = r_commit.json()
    assert body["committed"] is True
    assert len(body["committed_files"]) == 4
    assert body["ttfund_imported"]["covered_to"] == "2026-11-30"

    # Existing schwab:positions file survived per-role retention, and all 4 committed txns are protected!
    assert pos_file.exists()
    for idx in range(1, 5):
        assert (schwab_dir / f"Individual_XXX_Transactions_2026110{idx}.csv").exists()

    # 7. DB records: source_upload_history (origin='intake_batch') + intake_batch_runs + GET /intake/latest
    with DatabaseConnector(str(intake_env["db_path"]), read_only=True) as conn:
        origins = [r[0] for r in conn.execute("SELECT origin FROM source_upload_history").fetchall()]
        assert origins == ["intake_batch"] * 4
    latest = client.get("/intake/latest").json()["latest"]
    assert latest["batch_id"] == batch_id and latest["file_count"] == 5

    # 8. Staging dir was cleaned up -> 410 on subsequent access
    assert client.post(f"/intake/batches/{batch_id}/validate").status_code == 410


def test_commit_guards_unknown_file_and_unconfirmed_warning(intake_env):
    client = intake_env["client"]
    batch_id = client.post("/intake/batches", json={"target_month": "2026-11"}).json()["batch_id"]

    # Unknown file blocks commit with 422 ERR_INTAKE_BLOCKED
    r_up = client.post(f"/intake/batches/{batch_id}/files", files={"file": ("doc.pdf", b"%PDF", "application/pdf")})
    file_id = r_up.json()["files"][0]["file_id"]
    r_blk = client.post(f"/intake/batches/{batch_id}/commit", json={})
    assert r_blk.status_code == 422 and r_blk.json()["error"]["code"] == "ERR_INTAKE_BLOCKED"

    # Delete unknown file, upload Schwab Positions that sorts behind existing file -> WARN
    assert client.delete(f"/intake/batches/{batch_id}/files/{file_id}").status_code == 200
    (intake_env["schwab_dir"] / "Individual-Positions-2026-12-31.csv").write_bytes(_schwab_pos_bytes())
    client.post(
        f"/intake/batches/{batch_id}/files",
        files={"file": ("Individual-Positions-2026-11-30.csv", _schwab_pos_bytes(), "text/csv")},
    )
    r_warn = client.post(f"/intake/batches/{batch_id}/commit", json={"acknowledge_warnings": False})
    assert r_warn.status_code == 422
    assert r_warn.json()["error"]["code"] == "ERR_INTAKE_WARNINGS_UNCONFIRMED"

    r_ok = client.post(f"/intake/batches/{batch_id}/commit", json={"acknowledge_warnings": True})
    assert r_ok.status_code == 200


def test_commit_rollback_on_phase1_gcs_error_and_phase2_db_error(intake_env, monkeypatch):
    client = intake_env["client"]
    schwab_dir = intake_env["schwab_dir"]
    monkeypatch.setenv("UIS_GCS_BUCKET", "test-bucket")

    # Pre-existing file to verify overwrite restore order (local FIRST, then GCS)
    existing = schwab_dir / "Individual-Positions-2026-11-30.csv"
    original_content = b"ORIGINAL_POSITIONS_CONTENT\n"
    existing.write_bytes(original_content)

    # Case A: Phase 1 GCS upload fails on 2nd file -> restores 1st overwritten file + deletes 2nd new file
    b1 = client.post("/intake/batches", json={"target_month": "2026-11"}).json()["batch_id"]
    client.post(f"/intake/batches/{b1}/files", files={"file": ("Individual-Positions-2026-11-30.csv", _schwab_pos_bytes(), "text/csv")})
    client.post(f"/intake/batches/{b1}/files", files={"file": ("Individual_XXX_Transactions_20261120.csv", _schwab_tx_bytes(), "text/csv")})

    gcs_calls = []

    def _flaky_upload(bucket, reader, local_path):
        gcs_calls.append(("upload", Path(local_path).name, Path(local_path).read_bytes()))
        if "Transactions" in str(local_path):
            raise RuntimeError("simulated GCS outage")

    def _del_gcs(bucket, reader, filename):
        gcs_calls.append(("delete", filename, None))

    with patch("src.services.intake.publish.upload_source_to_gcs", side_effect=_flaky_upload), \
         patch("src.services.intake.publish.delete_source_from_gcs", side_effect=_del_gcs):
        r_fail = client.post(f"/intake/batches/{b1}/commit", json={})

    assert r_fail.status_code == 503
    assert r_fail.json()["error"]["code"] == "ERR_INTAKE_COMMIT_FAILED"
    assert r_fail.json()["error"]["rollback_incomplete"] is False
    assert existing.read_bytes() == original_content
    assert not (schwab_dir / "Individual_XXX_Transactions_20261120.csv").exists()
    # Verify rollback re-uploaded original content AFTER restoring local file, and deleted the new GCS object
    assert ("delete", "Individual_XXX_Transactions_20261120.csv", None) in gcs_calls
    assert gcs_calls[-1] == ("upload", "Individual-Positions-2026-11-30.csv", original_content)

    # Case B: Phase 2 DB failure rolls back both DuckDB (zero stray TTFund rows!) AND Phase 1 files
    b2 = client.post("/intake/batches", json={"target_month": "2026-11"}).json()["batch_id"]
    client.post(f"/intake/batches/{b2}/files", files={"file": ("Individual_XXX_Transactions_20261125.csv", _schwab_tx_bytes(), "text/csv")})
    client.post(f"/intake/batches/{b2}/files", files={"file": ("ttfund.json", _ttfund_bytes(), "application/json")})

    with patch("src.services.intake.publish.upload_source_to_gcs"), \
         patch("src.services.intake.publish.delete_source_from_gcs") as mock_del, \
         patch("src.services.intake.commit.extend_flow_coverage", side_effect=RuntimeError("db boom")):
        r_db_fail = client.post(f"/intake/batches/{b2}/commit", json={})

    assert r_db_fail.status_code == 503
    assert not (schwab_dir / "Individual_XXX_Transactions_20261125.csv").exists()
    mock_del.assert_called_once()
    with DatabaseConnector(str(intake_env["db_path"]), read_only=True) as conn:
        assert conn.execute("SELECT COUNT(*) FROM cn_platform_coverage").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM intake_batch_runs").fetchone()[0] == 0


def test_commit_sync_kickoff_and_race_skipped_reason(intake_env, monkeypatch):
    client = intake_env["client"]
    monkeypatch.setenv("UIS_GCS_BUCKET", "test-bucket")

    b1 = client.post("/intake/batches", json={"target_month": "2026-11"}).json()["batch_id"]
    client.post(f"/intake/batches/{b1}/files", files={"file": ("Individual_XXX_Transactions_20261121.csv", _schwab_tx_bytes(), "text/csv")})
    with patch("src.services.intake.publish.upload_source_to_gcs"), \
         patch("src.services.intake.publish.prune_source_blobs"), \
         patch("src.api.routes.intake.begin_full_sync", return_value="2026-12-23T12:00:00"):
        r1 = client.post(f"/intake/batches/{b1}/commit", json={"trigger_sync": True})
    assert r1.status_code == 200
    assert r1.json()["sync_started_at"] == "2026-12-23T12:00:00"
    assert r1.json()["sync_skipped_reason"] is None

    # Concurrent sync races in after commit -> 200 with sync_skipped_reason="sync_in_progress"
    b2 = client.post("/intake/batches", json={"target_month": "2026-11"}).json()["batch_id"]
    client.post(f"/intake/batches/{b2}/files", files={"file": ("Individual_XXX_Transactions_20261122.csv", _schwab_tx_bytes(), "text/csv")})
    with patch("src.services.intake.publish.upload_source_to_gcs"), \
         patch("src.services.intake.publish.prune_source_blobs"), \
         patch("src.api.routes.intake.begin_full_sync", return_value=None):
        r2 = client.post(f"/intake/batches/{b2}/commit", json={"trigger_sync": True})
    assert r2.status_code == 200
    assert r2.json()["committed"] is True
    assert r2.json()["sync_started_at"] is None
    assert r2.json()["sync_skipped_reason"] == "sync_in_progress"
