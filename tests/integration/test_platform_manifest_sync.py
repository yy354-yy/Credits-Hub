from __future__ import annotations

import json

from app.adapters import manifest
from app.db.migrate import migrate


def _platforms(client):
    response = client.get("/api/v1/platforms")
    assert response.status_code == 200
    return {item["platform_id"]: item for item in response.json()["items"]}


def test_platform_rows_have_no_synthetic_evidence(authed):
    by_id = _platforms(authed)
    assert by_id.keys() == set(manifest.PLATFORM_IDS)
    assert all(item["evidence"] != "SYNTHETIC" for item in by_id.values())
    assert by_id["workbuddy_cn"]["evidence"] == "LIVE"
    assert by_id["workbuddy_cn"]["capabilities"] == [
        "BALANCE_READ",
        "CHECKIN_STATUS",
        "CHECKIN_CLAIM",
        "VALIDATE",
    ]
    assert by_id["qoder_cn"]["evidence"] == "LIVE"
    assert by_id["trae_cn"]["evidence"] == "LIVE"
    assert by_id["minimax_cn"]["evidence"] == "LIVE"
    assert by_id["minimax_cn"]["capabilities"] == [
        "BALANCE_READ",
        "CHECKIN_STATUS",
        "CHECKIN_CLAIM",
        "VALIDATE",
    ]
    assert by_id["minimax_cn"]["login_methods"] == ["DEVICE_CODE", "IMPORT"]
    assert by_id["lobsterai"]["evidence"] == "NOT_INTEGRATED"
    assert by_id["lobsterai"]["capabilities"] == []
    for manual in ("qwen_office", "codearts_doer", "doubao_work"):
        assert by_id[manual]["evidence"] == "MANUAL_ONLY"
        assert by_id[manual]["capabilities"] == ["MANUAL_ONLY"]


def test_migrate_repairs_drifted_platform_rows(authed):
    db = authed.app.state.db
    with db.write() as conn:
        conn.execute(
            "UPDATE platforms SET evidence='SYNTHETIC', capability_json='[]', "
            "login_methods_json='[]' WHERE id='workbuddy_cn'"
        )
    assert _platforms(authed)["workbuddy_cn"]["evidence"] == "SYNTHETIC"

    # Startup runs migrate() again; it must realign DB rows with the manifest.
    migrate(db)

    by_id = _platforms(authed)
    assert by_id["workbuddy_cn"]["evidence"] == "LIVE"
    assert by_id["workbuddy_cn"]["capabilities"] == [
        "BALANCE_READ",
        "CHECKIN_STATUS",
        "CHECKIN_CLAIM",
        "VALIDATE",
    ]
    assert by_id["workbuddy_cn"]["login_methods"] == ["QR"]
    with db.read() as conn:
        rows = {
            row["id"]: row
            for row in conn.execute("SELECT * FROM platforms").fetchall()
        }
    for platform in manifest.PLATFORMS:
        row = rows[platform["platform_id"]]
        assert json.loads(row["capability_json"]) == list(platform["capabilities"])
        assert json.loads(row["login_methods_json"]) == list(platform["login_methods"])
