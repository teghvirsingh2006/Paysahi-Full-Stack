"""API tests for authenticated simulated payment processing."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.security import create_access_token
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


def _create_transaction(
    db: Session,
    user: User,
    account: BankAccount,
    key: str = "payment-api-key",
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


def test_simulate_success_returns_safe_simulation_response(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_transaction(db, user, account)

    response = client.post(
        f"/transactions/{transaction.id}/simulate",
        json={"outcome": "SUCCESS"},
        headers=_headers(user),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] == "SUCCESS"
    assert body["response_code"] == "SIM-000"
    assert body["is_simulation"] is True
    assert body["response_delay_ms"] >= 0
    assert body["transaction"]["status"] == "SUCCESS"
    assert "bank_reference" not in body["transaction"]
    assert "event_metadata" not in body


def test_simulate_random_outcome_returns_valid_result(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_transaction(db, user, account)

    response = client.post(
        f"/transactions/{transaction.id}/simulate",
        json={},
        headers=_headers(user),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["outcome"] in {"SUCCESS", "FAILED", "PENDING"}
    assert body["response_code"].startswith("SIM-")
    assert body["is_simulation"] is True
    assert body["transaction"]["status"] == body["outcome"]


def test_simulate_failed_payment(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_transaction(db, user, account)

    response = client.post(
        f"/transactions/{transaction.id}/simulate",
        json={"outcome": "FAILED"},
        headers=_headers(user),
    )

    assert response.status_code == 200
    assert response.json()["outcome"] == "FAILED"
    assert response.json()["response_code"] in {
        "SIM-001",
        "SIM-002",
        "SIM-003",
    }


def test_simulate_rejects_invalid_outcome(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_transaction(db, user, account)

    response = client.post(
        f"/transactions/{transaction.id}/simulate",
        json={"outcome": "UNKNOWN"},
        headers=_headers(user),
    )

    assert response.status_code == 422
    assert transaction.status == "INITIATED"


def test_simulate_rejects_foreign_transaction(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    owner = _create_user(db, "owner@example.com")
    other = _create_user(db, "other@example.com")
    account = _create_account(db, owner)
    transaction = _create_transaction(db, owner, account)

    response = client.post(
        f"/transactions/{transaction.id}/simulate",
        json={"outcome": "SUCCESS"},
        headers=_headers(other),
    )

    assert response.status_code == 404
    assert transaction.status == "INITIATED"


def test_simulate_rejects_repeated_processing(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_transaction(db, user, account)

    first = client.post(
        f"/transactions/{transaction.id}/simulate",
        json={"outcome": "SUCCESS"},
        headers=_headers(user),
    )
    second = client.post(
        f"/transactions/{transaction.id}/simulate",
        json={"outcome": "FAILED"},
        headers=_headers(user),
    )

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json()["detail"]


def test_resolve_pending_payment_to_success(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_transaction(db, user, account)

    pending = client.post(
        f"/transactions/{transaction.id}/simulate",
        json={"outcome": "PENDING"},
        headers=_headers(user),
    )
    assert pending.status_code == 200

    response = client.post(
        f"/transactions/{transaction.id}/resolve",
        json={"outcome": "SUCCESS"},
        headers=_headers(user),
    )

    assert response.status_code == 200
    assert response.json()["outcome"] == "SUCCESS"
    assert response.json()["transaction"]["status"] == "SUCCESS"
    assert response.json()["is_simulation"] is True


def test_resolve_pending_payment_to_failed(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_transaction(db, user, account)

    client.post(
        f"/transactions/{transaction.id}/simulate",
        json={"outcome": "PENDING"},
        headers=_headers(user),
    )

    response = client.post(
        f"/transactions/{transaction.id}/resolve",
        json={"outcome": "FAILED"},
        headers=_headers(user),
    )

    assert response.status_code == 200
    assert response.json()["outcome"] == "FAILED"
    assert response.json()["transaction"]["status"] == "FAILED"


def test_resolve_rejects_non_pending_transaction(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_transaction(db, user, account)

    response = client.post(
        f"/transactions/{transaction.id}/resolve",
        json={"outcome": "SUCCESS"},
        headers=_headers(user),
    )

    assert response.status_code == 409
    assert transaction.status == "INITIATED"


def test_resolve_rejects_foreign_transaction(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    owner = _create_user(db, "owner@example.com")
    other = _create_user(db, "other@example.com")
    account = _create_account(db, owner)
    transaction = _create_transaction(db, owner, account)

    client.post(
        f"/transactions/{transaction.id}/simulate",
        json={"outcome": "PENDING"},
        headers=_headers(owner),
    )

    response = client.post(
        f"/transactions/{transaction.id}/resolve",
        json={"outcome": "SUCCESS"},
        headers=_headers(other),
    )

    assert response.status_code == 404
    db.refresh(transaction)
    assert transaction.status == "PENDING"


def test_payment_routes_require_authentication(
    api_context: tuple[TestClient, Session],
) -> None:
    client, _ = api_context

    simulate = client.post(
        "/transactions/1/simulate",
        json={"outcome": "SUCCESS"},
    )
    resolve = client.post(
        "/transactions/1/resolve",
        json={"outcome": "SUCCESS"},
    )

    assert simulate.status_code == 401
    assert resolve.status_code == 401


def test_simulation_event_failure_rolls_back_processing(
    api_context: tuple[TestClient, Session],
) -> None:
    client, db = api_context
    user = _create_user(db, "owner@example.com")
    account = _create_account(db, user)
    transaction = _create_transaction(db, user, account)

    db.connection().exec_driver_sql(
        "CREATE TRIGGER reject_simulated_result "
        "BEFORE INSERT ON payment_events "
        "WHEN NEW.event_type = 'SIMULATED_PAYMENT_RESULT' "
        "BEGIN SELECT RAISE(ABORT, 'simulated event failure'); END"
    )
    db.commit()

    with pytest.raises(IntegrityError):
        client.post(
            f"/transactions/{transaction.id}/simulate",
            json={"outcome": "SUCCESS"},
            headers=_headers(user),
        )

    db.rollback()
    db.expire_all()
    assert db.get(Transaction, transaction.id).status == "INITIATED"
    assert (
        db.query(PaymentEvent)
        .filter_by(transaction_id=transaction.id)
        .count()
        == 1
    )
