"""Isolated SQLite tests for transaction creation service behavior."""

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.bank_account import BankAccount
from app.models.payment_event import PaymentEvent
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.transaction import TransactionCreate
from app.services import transaction_service
from app.services.transaction_service import (
    BankAccountUnavailableError,
    IdempotencyConflictError,
    create_transaction,
)


@pytest.fixture
def db_session() -> Iterator[Session]:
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
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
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
    db.flush()
    return user


def _create_bank_account(
    db: Session,
    *,
    user_id: int,
    is_active: bool = True,
) -> BankAccount:
    bank_account = BankAccount(
        user_id=user_id,
        bank_name="Test Bank",
        account_number=f"acct-{user_id}",
        account_holder_name="Test Customer",
        is_active=is_active,
    )
    db.add(bank_account)
    db.flush()
    return bank_account


def _payload(bank_account_id: int, **overrides: object) -> TransactionCreate:
    data: dict[str, object] = {
        "bank_account_id": bank_account_id,
        "amount_paise": 25000,
        "kind": "P2P",
        "payee_name": "Test Payee",
        "payee_vpa": "payee@upi",
    }
    data.update(overrides)
    return TransactionCreate(**data)


def test_create_transaction_persists_initial_event(db_session: Session) -> None:
    user = _create_user(db_session, "owner@example.com")
    account = _create_bank_account(db_session, user_id=user.id)

    result = create_transaction(
        db_session,
        user_id=user.id,
        payload=_payload(account.id),
        idempotency_key="request-1",
    )

    assert result.user_id == user.id
    assert result.bank_account_id == account.id
    assert result.status == "INITIATED"
    assert result.transaction_ref.startswith("PS-")
    assert len(result.transaction_ref) <= 50
    events = db_session.query(PaymentEvent).filter_by(transaction_id=result.id).all()
    assert len(events) == 1
    assert events[0].event_type == "TRANSACTION_CREATED"
    assert events[0].previous_status is None
    assert events[0].new_status == "INITIATED"


def test_same_key_and_payload_returns_original_without_duplicate_event(
    db_session: Session,
) -> None:
    user = _create_user(db_session, "owner@example.com")
    account = _create_bank_account(db_session, user_id=user.id)
    payload = _payload(account.id)

    first = create_transaction(
        db_session,
        user_id=user.id,
        payload=payload,
        idempotency_key=" retry-key ",
    )
    retry = create_transaction(
        db_session,
        user_id=user.id,
        payload=payload,
        idempotency_key="retry-key",
    )

    assert retry.id == first.id
    assert db_session.query(Transaction).count() == 1
    assert db_session.query(PaymentEvent).count() == 1


def test_same_key_with_different_payload_conflicts(db_session: Session) -> None:
    user = _create_user(db_session, "owner@example.com")
    account = _create_bank_account(db_session, user_id=user.id)

    create_transaction(
        db_session,
        user_id=user.id,
        payload=_payload(account.id),
        idempotency_key="retry-key",
    )

    with pytest.raises(IdempotencyConflictError):
        create_transaction(
            db_session,
            user_id=user.id,
            payload=_payload(account.id, amount_paise=30000),
            idempotency_key="retry-key",
        )

    assert db_session.query(Transaction).count() == 1
    assert db_session.query(PaymentEvent).count() == 1


@pytest.mark.parametrize("account_case", ["foreign", "inactive"])
def test_unavailable_bank_account_is_rejected(
    db_session: Session,
    account_case: str,
) -> None:
    owner = _create_user(db_session, "owner@example.com")
    other_user = _create_user(db_session, "other@example.com")
    account = _create_bank_account(
        db_session,
        user_id=other_user.id if account_case == "foreign" else owner.id,
        is_active=account_case != "inactive",
    )

    with pytest.raises(BankAccountUnavailableError):
        create_transaction(
            db_session,
            user_id=owner.id,
            payload=_payload(account.id),
            idempotency_key="request-1",
        )

    assert db_session.query(Transaction).count() == 0
    assert db_session.query(PaymentEvent).count() == 0


def test_concurrent_idempotency_integrity_error_returns_matching_record(
    db_session: Session,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    user = _create_user(db_session, "owner@example.com")
    account = _create_bank_account(db_session, user_id=user.id)
    payload = _payload(account.id)
    original = create_transaction(
        db_session,
        user_id=user.id,
        payload=payload,
        idempotency_key="race-key",
    )

    real_lookup = transaction_service._find_existing_by_idempotency_key
    lookup_count = 0

    def simulate_racing_lookup(
        session: Session,
        *,
        user_id: int,
        idempotency_key: str,
    ) -> Transaction | None:
        nonlocal lookup_count
        lookup_count += 1
        if lookup_count == 1:
            return None
        return real_lookup(
            session,
            user_id=user_id,
            idempotency_key=idempotency_key,
        )

    real_flush = db_session.flush

    def fail_insert(*args: object, **kwargs: object) -> None:
        if any(
            isinstance(obj, Transaction)
            for obj in db_session.new
        ):
            raise IntegrityError(
                "simulated unique-key race",
                {},
                Exception(),
            )

        real_flush(*args, **kwargs)

    monkeypatch.setattr(
        transaction_service,
        "_find_existing_by_idempotency_key",
        simulate_racing_lookup,
    )
    monkeypatch.setattr(db_session, "flush", fail_insert)

    result = create_transaction(
        db_session,
        user_id=user.id,
        payload=payload,
        idempotency_key="race-key",
    )

    assert result.id == original.id
    assert db_session.query(Transaction).count() == 1
    assert db_session.query(PaymentEvent).count() == 1


def test_payment_event_failure_rolls_back_transaction(db_session: Session) -> None:
    user = _create_user(db_session, "owner@example.com")
    account = _create_bank_account(db_session, user_id=user.id)
    db_session.connection().exec_driver_sql(
        "CREATE TRIGGER reject_payment_event "
        "BEFORE INSERT ON payment_events BEGIN "
        "SELECT RAISE(ABORT, 'simulated event failure'); END"
    )

    with pytest.raises(IntegrityError):
        create_transaction(
            db_session,
            user_id=user.id,
            payload=_payload(account.id),
            idempotency_key="request-1",
        )

    assert db_session.query(Transaction).count() == 0
    assert db_session.query(PaymentEvent).count() == 0