import os

os.environ["DATABASE_URL"] = "sqlite+aiosqlite:///./test_metaanalyzer.db"

import pytest
from fastapi.testclient import TestClient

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
