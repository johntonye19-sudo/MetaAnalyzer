import os

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./test_metaanalyzer.db"

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as test_client:
        yield test_client


def register_user(client: TestClient, email: str = "analyst@example.com") -> dict:
    response = client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "a-secure-password",
            "full_name": "Test Analyst",
        },
    )
    assert response.status_code == 201
    return response.json()


def login_user(client: TestClient, email: str = "analyst@example.com") -> dict:
    response = client.post(
        "/api/auth/login",
        json={"email": email, "password": "a-secure-password"},
    )
    assert response.status_code == 200
    return response.json()


def create_investigation(client: TestClient, access_token: str, title: str = "Evidence case") -> dict:
    response = client.post(
        "/api/investigations",
        headers={"Authorization": f"Bearer {access_token}"},
        json={"title": title, "description": None},
    )
    assert response.status_code == 201
    return response.json()


def test_health(client: TestClient) -> None:
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "MetaAnalyzer"}


def test_register_login_refresh_and_investigations(client: TestClient) -> None:
    email = "investigator-api@example.com"
    registered = register_user(client, email)
    tokens = login_user(client, email)

    refresh_response = client.post(
        "/api/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert refresh_response.status_code == 200
    assert refresh_response.json()["access_token"]

    headers = {"Authorization": f"Bearer {tokens['access_token']}"}
    create_response = client.post(
        "/api/investigations",
        headers=headers,
        json={"title": "Device acquisition", "description": "Analyze submitted devices"},
    )
    assert create_response.status_code == 201
    investigation = create_response.json()

    get_response = client.get(
        f"/api/investigations/{investigation['id']}",
        headers=headers,
    )
    assert get_response.status_code == 200
    assert get_response.json()["title"] == "Device acquisition"

    list_response = client.get("/api/investigations", headers=headers)
    assert list_response.status_code == 200
    assert any(item["id"] == investigation["id"] for item in list_response.json())
    assert registered["email"] == email


def test_login_rejects_invalid_password(client: TestClient) -> None:
    email = "invalid-password@example.com"
    register_user(client, email)

    response = client.post(
        "/api/auth/login",
        json={"email": email, "password": "wrong-password"},
    )

    assert response.status_code == 401


def test_investigation_requires_authorization(client: TestClient) -> None:
    response = client.post(
        "/api/investigations",
        json={"title": "Unauthorized", "description": None},
    )

    assert response.status_code == 401


def test_evidence_upload_persists_hash_and_lists_record(client: TestClient, monkeypatch, tmp_path) -> None:
    import asyncio
    import hashlib
    from datetime import datetime, timezone

    from sqlalchemy import select, update

    from app.core.database import SessionLocal
    from app.investigations.audit import InvestigationAuditEvent

    class FakeExifTool:
        returncode = 0

        async def communicate(self):
            return (
                b'[{"SourceFile":"/private/path","File:FileType":"JPEG",'
                b'"EXIF:Make":"Camera Maker","System:Directory":"/container/path"}]',
                b"",
            )

    monkeypatch.setattr(
        "app.api.evidence.get_settings",
        lambda: Settings(storage_root=str(tmp_path), max_upload_size_mb=1),
    )
    monkeypatch.setattr(
        "app.api.evidence.celery_app.send_task",
        lambda *args, **kwargs: None,
    )
    email = "evidence-owner@example.com"
    register_user(client, email)
    tokens = login_user(client, email)
    investigation = create_investigation(client, tokens["access_token"])
    content = b"immutable evidence bytes"

    response = client.post(
        f"/api/investigations/{investigation['id']}/evidence",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
        files={"file": ("sample.bin", content, "application/octet-stream")},
    )

    assert response.status_code == 201
    evidence = response.json()
    assert evidence["original_filename"] == "sample.bin"
    assert evidence["size_bytes"] == len(content)
    assert evidence["sha256"] == hashlib.sha256(content).hexdigest()
    assert evidence["analysis_status"] == "queued"
    stored_file = list(tmp_path.glob("**/*.bin"))[0]
    assert stored_file.read_bytes() == content
    assert stored_file.stat().st_mode & 0o777 == 0o440

    download = client.get(
        f"/api/investigations/{investigation['id']}/evidence/{evidence['id']}/download",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert download.status_code == 200
    assert download.content == content
    assert download.headers["x-evidence-sha256"] == evidence["sha256"]

    monkeypatch.setattr(
        "app.investigations.tasks.get_settings",
        lambda: Settings(storage_root=str(tmp_path)),
    )

    async def fake_exiftool(*args, **kwargs):
        return FakeExifTool()

    monkeypatch.setattr("app.investigations.tasks.asyncio.create_subprocess_exec", fake_exiftool)
    from app.investigations.tasks import _extract_metadata

    asyncio.run(_extract_metadata(evidence["id"]))

    listing = client.get(
        f"/api/investigations/{investigation['id']}/evidence",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert listing.status_code == 200
    assert [item["id"] for item in listing.json()] == [evidence["id"]]
    processed = listing.json()[0]
    assert processed["analysis_status"] == "completed"
    assert processed["extracted_metadata"] == {
        "File:FileType": "JPEG",
        "EXIF:Make": "Camera Maker",
    }
    assert processed["analysis_error"] is None

    events_response = client.get(
        f"/api/investigations/{investigation['id']}/audit-events",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert events_response.status_code == 200
    event_types = [item["event_type"] for item in events_response.json()]
    assert event_types == [
        "evidence.uploaded",
        "evidence.download_requested",
        "analysis.started",
        "analysis.completed",
    ]

    verify_url = f"/api/investigations/{investigation['id']}/audit-events/verify"
    verification = client.get(verify_url, headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert verification.status_code == 200
    assert verification.json() == {
        "is_valid": True,
        "event_count": 4,
        "first_invalid_event_id": None,
    }

    async def reject_invalid_insert() -> None:
        async with SessionLocal() as db:
            db.add(
                InvestigationAuditEvent(
                    investigation_id=investigation["id"],
                    evidence_id=evidence["id"],
                    event_type="forged",
                    event_data={},
                    previous_hash=None,
                    event_hash="0" * 64,
                    created_at=datetime.now(timezone.utc),
                )
            )
            with pytest.raises(ValueError, match="hash does not match"):
                await db.commit()
            await db.rollback()

    asyncio.run(reject_invalid_insert())

    async def reject_orm_mutation() -> None:
        async with SessionLocal() as db:
            event_result = await db.execute(
                select(InvestigationAuditEvent).where(
                    InvestigationAuditEvent.id == events_response.json()[0]["id"]
                )
            )
            audit_event = event_result.scalar_one()
            audit_event.event_type = "altered"
            with pytest.raises(ValueError, match="append-only"):
                await db.commit()
            await db.rollback()

    asyncio.run(reject_orm_mutation())

    async def tamper_with_event() -> None:
        async with SessionLocal() as db:
            await db.execute(
                update(InvestigationAuditEvent)
                .where(InvestigationAuditEvent.id == events_response.json()[0]["id"])
                .values(event_data={"filename": "altered.bin"})
            )
            await db.commit()

    asyncio.run(tamper_with_event())
    verification = client.get(verify_url, headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert verification.json()["is_valid"] is False
    assert verification.json()["first_invalid_event_id"] == events_response.json()[0]["id"]

    evidence_path = next(tmp_path.glob("**/*.bin"))
    evidence_path.chmod(0o640)
    evidence_path.write_bytes(b"tampered bytes")
    tampered_download = client.get(
        f"/api/investigations/{investigation['id']}/evidence/{evidence['id']}/download",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert tampered_download.status_code == 500
    latest_events = client.get(
        f"/api/investigations/{investigation['id']}/audit-events",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert latest_events.json()[-1]["event_type"] == "evidence.integrity_check_failed"


def test_evidence_upload_rejects_nonmember_and_over_limit(
    client: TestClient,
    monkeypatch,
    tmp_path,
) -> None:
    owner_email = "evidence-owner-auth@example.com"
    register_user(client, owner_email)
    owner_tokens = login_user(client, owner_email)
    investigation = create_investigation(client, owner_tokens["access_token"])

    other_email = "evidence-nonmember@example.com"
    register_user(client, other_email)
    other_tokens = login_user(client, other_email)
    headers = {"Authorization": f"Bearer {other_tokens['access_token']}"}

    denied = client.post(
        f"/api/investigations/{investigation['id']}/evidence",
        headers=headers,
        files={"file": ("private.bin", b"private", "application/octet-stream")},
    )
    assert denied.status_code == 404
    denied_audit = client.get(
        f"/api/investigations/{investigation['id']}/audit-events",
        headers=headers,
    )
    assert denied_audit.status_code == 404

    monkeypatch.setattr(
        "app.api.evidence.get_settings",
        lambda: Settings(storage_root=str(tmp_path), max_upload_size_mb=1),
    )
    monkeypatch.setattr(
        "app.api.evidence.celery_app.send_task",
        lambda *args, **kwargs: None,
    )
    too_large = client.post(
        f"/api/investigations/{investigation['id']}/evidence",
        headers={"Authorization": f"Bearer {owner_tokens['access_token']}"},
        files={"file": ("large.bin", b"x" * (1024 * 1024 + 1), "application/octet-stream")},
    )
    assert too_large.status_code == 413
    assert not [path for path in tmp_path.rglob("*") if path.is_file()]
