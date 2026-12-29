"""Registration, login, password, and current-user authentication tests."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.core.security import (
    create_access_token,
    get_password_hash,
    verify_password,
)
from app.models.user import User


def _registration_payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "full_name": "Asha Customer",
        "email": "asha@example.com",
        "password": "correct-horse-42",
        "phone_number": "9876543210",
    }
    payload.update(overrides)
    return payload


def _create_user(
    db_session: Session,
    *,
    email: str = "asha@example.com",
    password: str = "correct-horse-42",
    phone_number: str | None = "9876543210",
    is_active: bool = True,
) -> User:
    user = User(
        full_name="Asha Customer",
        email=email,
        hashed_password=get_password_hash(password),
        phone_number=phone_number,
        is_active=is_active,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def test_valid_user_registration(client: TestClient, db_session: Session) -> None:
    response = client.post("/auth/register", json=_registration_payload())

    assert response.status_code == 201
    body = response.json()
    assert body["full_name"] == "Asha Customer"
    assert body["email"] == "asha@example.com"
    assert body["phone_number"] == "9876543210"
    assert body["role"] == "CUSTOMER"
    assert body["is_active"] is True
    assert "hashed_password" not in body

    stored_user = db_session.query(User).filter_by(email="asha@example.com").one()
    assert stored_user.hashed_password != "correct-horse-42"
    assert verify_password("correct-horse-42", stored_user.hashed_password)


def test_duplicate_email_returns_conflict(
    client: TestClient,
    db_session: Session,
) -> None:
    _create_user(db_session)

    response = client.post(
        "/auth/register",
        json=_registration_payload(phone_number="9123456780"),
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Email address is already registered."


def test_duplicate_phone_number_returns_conflict(
    client: TestClient,
    db_session: Session,
) -> None:
    _create_user(db_session)

    response = client.post(
        "/auth/register",
        json=_registration_payload(email="different@example.com"),
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "Phone number is already registered."


@pytest.mark.parametrize(
    "overrides",
    [
        {"email": "not-an-email"},
        {"full_name": " "},
        {"password": "short"},
        {"phone_number": "98A6543210"},
        {"phone_number": "123"},
    ],
    ids=["invalid-email", "blank-name", "short-password", "non-digit-phone", "short-phone"],
)
def test_invalid_registration_data_returns_422(
    client: TestClient,
    overrides: dict[str, str],
) -> None:
    response = client.post(
        "/auth/register",
        json=_registration_payload(**overrides),
    )

    assert response.status_code == 422


def test_password_hashing_and_verification() -> None:
    password = "correct-horse-42"
    password_hash = get_password_hash(password)

    assert password_hash != password
    assert verify_password(password, password_hash) is True
    assert verify_password("incorrect-password", password_hash) is False


def test_successful_login_returns_bearer_token(
    client: TestClient,
    db_session: Session,
) -> None:
    _create_user(db_session)

    response = client.post(
        "/auth/login",
        data={"username": "asha@example.com", "password": "correct-horse-42"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "bearer"
    assert isinstance(body["access_token"], str)
    assert body["access_token"]

    profile_response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {body['access_token']}"},
    )

    assert profile_response.status_code == 200
    profile = profile_response.json()
    assert profile["email"] == "asha@example.com"
    assert profile["full_name"] == "Asha Customer"
    assert "hashed_password" not in profile


def test_login_with_incorrect_password_returns_401(
    client: TestClient,
    db_session: Session,
) -> None:
    _create_user(db_session)

    response = client.post(
        "/auth/login",
        data={"username": "asha@example.com", "password": "wrong-password"},
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["detail"] == "Incorrect email or password."


def test_login_with_unknown_email_returns_401(
    client: TestClient,
) -> None:
    response = client.post(
        "/auth/login",
        data={"username": "unknown@example.com", "password": "correct-horse-42"},
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["detail"] == "Incorrect email or password."


def test_login_for_inactive_account_returns_403(
    client: TestClient,
    db_session: Session,
) -> None:
    _create_user(db_session, is_active=False)

    response = client.post(
        "/auth/login",
        data={"username": "asha@example.com", "password": "correct-horse-42"},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "This account has been deactivated."


def test_current_user_without_token_returns_401(client: TestClient) -> None:
    response = client.get("/auth/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_current_user_with_valid_token_returns_profile(
    client: TestClient,
    db_session: Session,
) -> None:
    user = _create_user(db_session)
    token = create_access_token({"sub": str(user.id), "role": user.role})

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == user.id
    assert body["email"] == "asha@example.com"
    assert body["full_name"] == "Asha Customer"
    assert "hashed_password" not in body


def test_current_user_with_invalid_jwt_returns_401(client: TestClient) -> None:
    response = client.get(
        "/auth/me",
        headers={"Authorization": "Bearer not-a-valid-jwt"},
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_current_user_with_expired_jwt_returns_401(
    client: TestClient,
    db_session: Session,
) -> None:
    user = _create_user(db_session)
    token = create_access_token(
        {"sub": str(user.id), "role": user.role},
        expires_delta=timedelta(seconds=-1),
    )

    response = client.get(
        "/auth/me",
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
