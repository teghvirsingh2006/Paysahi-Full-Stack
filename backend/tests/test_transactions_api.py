"""Focused route tests using an isolated in-memory SQLite database."""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token
from app.api.transactions import router as transactions_router
from app.database.connection import get_db
from app.main import app
from app.models.bank_account import BankAccount
from app.models.payment_event import PaymentEvent
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.transaction import TransactionCreate
from app.services.transaction_service import create_transaction


@pytest.fixture
def api_context() -> Iterator[tuple[TestClient, Session]]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    @event.listens_for(engine, "connect")
    def enable_foreign_keys(dbapi_connection: object, _: object) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    for model in (User, BankAccount, Transaction, PaymentEvent):
        model.__table__.create(bind=engine)

    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    missing_override = object()
    previous_override = app.dependency_overrides.get(get_db, missing_override)

    def override_get_db() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    test_session = session_factory()
    try:
        with TestClient(app) as client:
            yield client, test_session
    finally:
        test_session.close()
        if previous_override is missing_override:
            app.dependency_overrides.pop(get_db, None)
        else:
            app.dependency_overrides[get_db] = previous_override
        for model in (PaymentEvent, Transaction, BankAccount, User):
            model.__table__.drop(bind=engine)
        engine.dispose()


def _create_user(db: Session, email: str) -> User:
    user = User(
        full_name="Test Customer",
        email=email,
        hashed_password="test-hash",
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def _create_account(db: Session, user: User) -> BankAccount:
    account = BankAccount(
        user_id=user.id,
        bank_name="Test Bank",
        account_number=f"acct-{user.id}",
        account_holder_name="Test Customer",
        is_active=True,
    )
    db.add(account)
    db.commit()
    db.refresh(account)
    return account


def _headers(user: User) -> dict[str, str]:
    token = create_access_token({"sub": str(user.id), "role": user.role})
    return {"Authorization": f"Bearer {token}"}


def _create_owned_transaction(
    db: Session,
    user: User,
    account: BankAccount,
    key: str,
) -> Transaction:
    return create_transaction(
        db,
        user_id=user.id,
        payload=TransactionCreate(
            bank_account_id=account.id,
            amount_paise=12500,
            kind="P2P",
            payee_name="Test Payee",
            payee_vpa="payee@upi",
        ),
        idempotency_key=key,
    )


def _create_transaction_at_status(
    db: Session,
    user: User,
    account: BankAccount,
    status_value: str,
    key: str,
) -> Transaction:
    if status_value == "INITIATED":
        return _create_owned_transaction(db, user, account, key)

    transaction = Transaction(
        user_id=user.id,
        bank_account_id=account.id,
        transaction_ref=f"PS-test-{user.id}-{key}",
        kind="P2P",
        amount_paise=12500,
        payee_name="Test Payee",
        payee_vpa="payee@upi",
        status=status_value,
        idempotency_key=key,
    )
    db.add(transaction)
    db.commit()
    db.refresh(transaction)
    return transaction


def test_transaction_routes_are_registered_in_openapi() -> None:
    paths = app.openapi()["paths"]

    assert transactions_router.prefix == "/transactions"
    assert "/transactions" in paths
    assert {"get", "post"}.issubset(paths["/transactions"])
    assert "/transactions/{transaction_id}" in paths
    assert "get" in paths["/transactions/{transaction_id}"]
    assert "/transactions/{transaction_id}/events" in paths
    assert "get" in paths["/transactions/{transaction_id}/events"]
    assert "patch" in paths["/transactions/{transaction_id}/status"]


@pytest.mark.parametrize("kind", ["P2P", "P2M"])
def test_create_route_returns_original_for_identical_idempotent_retry(
    api_context: tuple[TestClient, Session],
    kind: str,
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    headers = {**_headers(user), "Idempotency-Key": "create-key"}
    payload = {
        "bank_account_id": account.id,
        "amount_paise": 12500,
        "kind": kind,
        "payee_name": "Test Payee",
        "payee_vpa": "payee@upi",
    }

    first = client.post("/transactions", json=payload, headers=headers)
    retry = client.post("/transactions", json=payload, headers=headers)

    assert first.status_code == retry.status_code == 201
    assert first.json()["id"] == retry.json()["id"]
    assert "user_id" not in first.json()
    assert "idempotency_key" not in first.json()
    assert "bank_reference" not in first.json()
    assert db.query(Transaction).count() == 1
    assert db.query(PaymentEvent).count() == 1


def test_create_route_maps_idempotency_and_account_errors(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    other = _create_user(db, "other@example.com")
    foreign_account = _create_account(db, other)
    headers = {**_headers(user), "Idempotency-Key": "create-key"}
    payload = {
        "bank_account_id": account.id,
        "amount_paise": 12500,
        "kind": "P2P",
        "payee_name": "Test Payee",
        "payee_vpa": "payee@upi",
    }

    client.post("/transactions", json=payload, headers=headers)
    conflict = client.post(
        "/transactions",
        json={**payload, "amount_paise": 20000},
        headers=headers,
    )
    unavailable = client.post(
        "/transactions",
        json={**payload, "bank_account_id": 99999},
        headers={**_headers(user), "Idempotency-Key": "other-key"},
    )
    foreign_account_response = client.post(
        "/transactions",
        json={**payload, "bank_account_id": foreign_account.id},
        headers={**_headers(user), "Idempotency-Key": "foreign-key"},
    )

    assert conflict.status_code == 409
    assert unavailable.status_code == 404
    assert foreign_account_response.status_code == 404
    assert foreign_account_response.json()["detail"] == unavailable.json()["detail"]
    assert unavailable.json()["detail"] == "The bank account is unavailable."
    assert db.query(Transaction).count() == 1


@pytest.mark.parametrize("key", [None, "", "   "])
def test_create_route_rejects_missing_or_blank_idempotency_key(
    api_context: tuple[TestClient, Session],
    key: str | None,
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    headers = _headers(user)
    if key is not None:
        headers["Idempotency-Key"] = key

    response = client.post(
        "/transactions",
        json={
            "bank_account_id": account.id,
            "amount_paise": 12500,
            "kind": "P2P",
            "payee_name": "Test Payee",
            "payee_vpa": "payee@upi",
        },
        headers=headers,
    )

    assert response.status_code == 400
    assert db.query(Transaction).count() == 0


def test_list_route_is_owner_scoped_and_paginated(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    owner = _create_user(db, "owner@example.com")
    other = _create_user(db, "other@example.com")
    own_account = _create_account(db, owner)
    other_account = _create_account(db, other)
    owned = [
        _create_owned_transaction(db, owner, own_account, f"owner-{index}")
        for index in range(3)
    ]
    date_base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    for index, transaction in enumerate(owned):
        transaction.created_at = date_base + timedelta(days=index)
    db.commit()
    other_transaction = _create_owned_transaction(db, other, other_account, "other")

    response = client.get(
        "/transactions?skip=1&limit=1",
        headers=_headers(owner),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 3
    assert len(body["items"]) == 1
    assert body["items"][0]["id"] == sorted(
        (item.id for item in owned), reverse=True
    )[1]
    assert body["items"][0]["id"] != other_transaction.id


def test_detail_and_events_routes_hide_foreign_transactions(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    owner = _create_user(db, "owner@example.com")
    other = _create_user(db, "other@example.com")
    account = _create_account(db, owner)
    transaction = _create_owned_transaction(db, owner, account, "owner-key")
    event_time = datetime.now(timezone.utc)
    initial_event = db.query(PaymentEvent).filter_by(transaction_id=transaction.id).one()
    initial_event.created_at = event_time
    db.add(
        PaymentEvent(
            transaction_id=transaction.id,
            event_type="EARLIER_EVENT",
            previous_status=None,
            new_status="INITIATED",
            event_metadata={"internal": "not returned"},
            created_at=event_time - timedelta(minutes=1),
        )
    )
    db.commit()

    own_detail = client.get(
        f"/transactions/{transaction.id}",
        headers=_headers(owner),
    )
    foreign_detail = client.get(
        f"/transactions/{transaction.id}",
        headers=_headers(other),
    )
    own_events = client.get(
        f"/transactions/{transaction.id}/events",
        headers=_headers(owner),
    )
    foreign_events = client.get(
        f"/transactions/{transaction.id}/events",
        headers=_headers(other),
    )
    missing_detail = client.get("/transactions/99999", headers=_headers(owner))
    missing_events = client.get("/transactions/99999/events", headers=_headers(owner))

    assert own_detail.status_code == 200
    assert own_detail.json()["id"] == transaction.id
    assert foreign_detail.status_code == 404
    assert own_events.status_code == 200
    assert [item["event_type"] for item in own_events.json()] == [
        "EARLIER_EVENT",
        "TRANSACTION_CREATED",
    ]
    assert all("event_metadata" not in item for item in own_events.json())
    assert foreign_events.status_code == 404
    assert missing_detail.status_code == missing_events.status_code == 404


@pytest.mark.parametrize(
    ("current_status", "next_status"),
    [
        ("INITIATED", "PROCESSING"),
        ("PROCESSING", "SUCCESS"),
        ("PROCESSING", "FAILED"),
        ("PROCESSING", "PENDING"),
        ("PENDING", "SUCCESS"),
        ("PENDING", "FAILED"),
        ("SUCCESS", "REVERSED"),
    ],
)
def test_status_route_applies_allowed_transition_and_records_one_event(
    api_context: tuple[TestClient, Session],
    current_status: str,
    next_status: str,
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_transaction_at_status(
        db, user, account, current_status, f"transition-{current_status}-{next_status}"
    )
    initial_event_count = (
        db.query(PaymentEvent).filter_by(transaction_id=transaction.id).count()
    )

    response = client.patch(
        f"/transactions/{transaction.id}/status",
        json={"status": next_status, "description": "Reviewed by test"},
        headers=_headers(user),
    )

    assert response.status_code == 200
    assert response.json()["status"] == next_status
    db.expire_all()
    assert db.get(Transaction, transaction.id).status == next_status
    events = (
        db.query(PaymentEvent)
        .filter_by(transaction_id=transaction.id, event_type="STATUS_CHANGED")
        .all()
    )
    assert len(events) == 1
    assert events[0].previous_status == current_status
    assert events[0].new_status == next_status
    assert events[0].description == "Reviewed by test"
    assert (
        db.query(PaymentEvent).filter_by(transaction_id=transaction.id).count()
        == initial_event_count + 1
    )


@pytest.mark.parametrize(
    ("current_status", "next_status"),
    [
        ("INITIATED", "SUCCESS"),
        ("INITIATED", "FAILED"),
        ("FAILED", "PROCESSING"),
        ("FAILED", "SUCCESS"),
        ("REVERSED", "SUCCESS"),
        ("SUCCESS", "PROCESSING"),
        ("PENDING", "PROCESSING"),
        ("CREDITED", "INITIATED"),
        ("CREDITED", "PROCESSING"),
        ("CREDITED", "SUCCESS"),
        ("CREDITED", "FAILED"),
        ("CREDITED", "PENDING"),
        ("CREDITED", "REVERSED"),
    ],
)
def test_status_route_rejects_invalid_transition_without_event(
    api_context: tuple[TestClient, Session],
    current_status: str,
    next_status: str,
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_transaction_at_status(
        db, user, account, current_status, f"invalid-{current_status}-{next_status}"
    )
    initial_event_count = (
        db.query(PaymentEvent).filter_by(transaction_id=transaction.id).count()
    )

    response = client.patch(
        f"/transactions/{transaction.id}/status",
        json={"status": next_status},
        headers=_headers(user),
    )

    assert response.status_code == 409
    db.expire_all()
    assert db.get(Transaction, transaction.id).status == current_status
    assert (
        db.query(PaymentEvent).filter_by(transaction_id=transaction.id).count()
        == initial_event_count
    )


def test_status_route_hides_foreign_and_missing_transactions(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    owner = _create_user(db, "owner@example.com")
    other = _create_user(db, "other@example.com")
    account = _create_account(db, owner)
    transaction = _create_owned_transaction(db, owner, account, "status-owner")

    foreign = client.patch(
        f"/transactions/{transaction.id}/status",
        json={"status": "PROCESSING"},
        headers=_headers(other),
    )
    missing = client.patch(
        "/transactions/99999/status",
        json={"status": "PROCESSING"},
        headers=_headers(owner),
    )

    assert foreign.status_code == missing.status_code == 404
    assert foreign.json()["detail"] == missing.json()["detail"]
    assert db.get(Transaction, transaction.id).status == "INITIATED"


def test_status_route_rejects_extra_fields_and_overlong_description(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_owned_transaction(db, user, account, "status-extra")

    extra_field = client.patch(
        f"/transactions/{transaction.id}/status",
        json={
            "status": "PROCESSING",
            "user_id": user.id,
            "previous_status": "INITIATED",
            "event_metadata": {"internal": True},
            "created_at": "2026-01-01T00:00:00Z",
            "transaction_ref": "client-provided-ref",
            "bank_reference": "client-provided-bank-ref",
        },
        headers=_headers(user),
    )
    long_description = client.patch(
        f"/transactions/{transaction.id}/status",
        json={"status": "PROCESSING", "description": "x" * 256},
        headers=_headers(user),
    )

    assert extra_field.status_code == long_description.status_code == 422
    assert db.get(Transaction, transaction.id).status == "INITIATED"
    assert db.query(PaymentEvent).filter_by(transaction_id=transaction.id).count() == 1


def test_status_route_rejects_repeated_transition(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_owned_transaction(db, user, account, "status-repeat")
    url = f"/transactions/{transaction.id}/status"

    first = client.patch(url, json={"status": "PROCESSING"}, headers=_headers(user))
    second = client.patch(url, json={"status": "PROCESSING"}, headers=_headers(user))

    assert first.status_code == 200
    assert second.status_code == 409
    assert db.query(PaymentEvent).filter_by(transaction_id=transaction.id).count() == 2


def test_status_event_failure_rolls_back_status_update(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_owned_transaction(db, user, account, "status-event-failure")
    db.connection().exec_driver_sql(
        "CREATE TRIGGER reject_status_event "
        "BEFORE INSERT ON payment_events WHEN NEW.event_type = 'STATUS_CHANGED' "
        "BEGIN SELECT RAISE(ABORT, 'simulated status event failure'); END"
    )
    db.commit()

    with pytest.raises(IntegrityError):
        client.patch(
            f"/transactions/{transaction.id}/status",
            json={"status": "PROCESSING"},
            headers=_headers(user),
        )

    db.rollback()
    db.expire_all()
    assert db.get(Transaction, transaction.id).status == "INITIATED"
    assert db.query(PaymentEvent).filter_by(transaction_id=transaction.id).count() == 1


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("get", "/transactions", None),
        ("get", "/transactions/1", None),
        ("get", "/transactions/1/events", None),
        ("patch", "/transactions/1/status", {"status": "PROCESSING"}),
        (
            "post",
            "/transactions",
            {
                "bank_account_id": 1,
                "amount_paise": 100,
                "kind": "P2P",
                "payee_name": "Test Payee",
                "payee_vpa": "payee@upi",
            },
        ),
    ],
)
def test_transaction_routes_require_authentication(
    api_context: tuple[TestClient, Session],
    method: str,
    path: str,
    body: dict[str, object] | None,
) -> None:
    client, _ = api_context
    kwargs: dict[str, object] = {}
    if body is not None:
        kwargs["json"] = body
    if method == "post":
        kwargs["headers"] = {"Idempotency-Key": "unauthenticated"}

    response = getattr(client, method)(path, **kwargs)

    assert response.status_code == 401
