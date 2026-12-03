from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from app.database import get_db
from app.main import app

client = TestClient(app)


@pytest.fixture(scope="module")
def registered_employee():
    email = f"registration-{uuid4().hex}@example.com"
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": email,
            "password": "secure-pass-123",
            "full_name": "Registration Test Employee",
            "department": "IT",
        },
    )
    assert response.status_code == 201
    return email


def test_successful_registration_creates_employee_without_authentication(registered_employee):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": f"success-{uuid4().hex}@example.com",
            "password": "secure-pass-123",
            "full_name": "New Employee",
            "department": "Operations",
        },
    )
    assert response.status_code == 201
    data = response.json()
    assert data["message"] == "Your account has been created successfully! Please sign in to continue."
    assert data["user"]["role"] == "employee"
    assert "access_token" not in data


def test_duplicate_registration_returns_conflict(registered_employee):
    response = client.post(
        "/api/v1/auth/register",
        json={
            "email": registered_employee,
            "password": "secure-pass-123",
            "full_name": "Duplicate Employee",
        },
    )
    assert response.status_code == 409
    assert "already exists" in response.json()["detail"]


def test_invalid_email_is_rejected():
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": "secure-pass-123", "full_name": "New Employee"},
    )
    assert response.status_code == 422


def test_missing_required_fields_are_rejected():
    response = client.post("/api/v1/auth/register", json={"department": "IT"})
    assert response.status_code == 422


def test_weak_password_is_rejected():
    response = client.post(
        "/api/v1/auth/register",
        json={"email": f"weak-{uuid4().hex}@example.com", "password": "123", "full_name": "New Employee"},
    )
    assert response.status_code == 422


def test_database_failure_returns_safe_service_error():
    def failing_db():
        db = MagicMock()
        db.query.side_effect = OperationalError("database unavailable", {}, Exception("private database detail"))
        yield db

    app.dependency_overrides[get_db] = failing_db
    try:
        response = client.post(
            "/api/v1/auth/register",
            json={
                "email": f"db-failure-{uuid4().hex}@example.com",
                "password": "secure-pass-123",
                "full_name": "New Employee",
            },
        )
    finally:
        app.dependency_overrides.pop(get_db, None)

    assert response.status_code == 503
    assert "temporarily unavailable" in response.json()["detail"]
    assert "private database detail" not in response.text


def test_new_employee_can_manually_sign_in(registered_employee):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": registered_employee, "password": "secure-pass-123"},
    )
    assert response.status_code == 200
    assert response.json()["access_token"]
    assert response.json()["user"]["role"] == "employee"


def test_login_token_opens_protected_employee_route(registered_employee):
    login_response = client.post(
        "/api/v1/auth/login",
        json={"email": registered_employee, "password": "secure-pass-123"},
    )
    token = login_response.json()["access_token"]
    protected_response = client.get(
        "/api/v1/chat/conversations",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert protected_response.status_code == 200


def test_protected_conversations_require_login():
    response = client.get("/api/v1/chat/conversations")
    assert response.status_code == 401
