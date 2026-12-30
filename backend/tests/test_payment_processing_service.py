"""Isolated SQLite tests for simulated payment processing."""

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
from app.services.payment_processing_service import (
    process_payment,
    resolve_pending_payment,
)
from app.services.payment_simulator import PaymentOutcome
from app.services.transaction_service import (
    InvalidStatusTransitionError,
    TransactionNotFoundError,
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


def _create_user(db: Session, email: str = "owner@example.com") -> User:
    user = User(
        full_name="Test Customer",
        email=email,
        hashed_password="test-hash",
    )
    db.add(user)
    db.flush()
    return user


def _create_transaction(db: Session, user_id: int) -> Transaction:
    account = BankAccount(
        user_id=user_id,
        bank_name="Test Bank",
        account_number=f"acct-{user_id}",
        account_holder_name="Test Customer",
        is_active=True,
    )
    db.add(account)
    db.flush()

    return create_transaction(
        db,
        user_id=user_id,
        payload=TransactionCreate(
            bank_account_id=account.id,
            amount_paise=25000,
            kind="P2P",
            payee_name="Test Payee",
            payee_vpa="payee@upi",
        ),
        idempotency_key=f"request-{user_id}",
    )


@pytest.mark.parametrize(
    ("outcome", "expected_status"),
    [
        (PaymentOutcome.SUCCESS, "SUCCESS"),
        (PaymentOutcome.FAILED, "FAILED"),
        (PaymentOutcome.PENDING, "PENDING"),
    ],
)
def test_process_payment_applies_controlled_outcome(
    db_session: Session,
    outcome: PaymentOutcome,
    expected_status: str,
) -> None:
    user = _create_user(db_session)
    transaction = _create_transaction(db_session, user.id)

    result = process_payment(
        db_session,
        user_id=user.id,
        transaction_id=transaction.id,
        outcome=outcome,
    )

    assert result.transaction.status == expected_status
    assert result.simulation.outcome == outcome

    events = (
        db_session.query(PaymentEvent)
        .filter_by(transaction_id=transaction.id)
        .order_by(PaymentEvent.id)
        .all()
    )
    assert len(events) == 3
    assert events[1].event_type == "PAYMENT_PROCESSING_STARTED"
    assert events[1].previous_status == "INITIATED"
    assert events[1].new_status == "PROCESSING"
    assert events[2].event_type == "SIMULATED_PAYMENT_RESULT"
    assert events[2].previous_status == "PROCESSING"
    assert events[2].new_status == expected_status
    assert events[2].event_metadata["simulation"] is True
    assert events[2].event_metadata["response_code"] == result.simulation.response_code
    assert (
        events[2].event_metadata["response_delay_ms"]
        == result.simulation.response_delay_ms
    )

    if outcome == PaymentOutcome.SUCCESS:
        assert result.transaction.bank_reference.startswith("SIM-BANK-")
        assert result.transaction.failure_code is None
        assert result.transaction.failure_reason is None
    elif outcome == PaymentOutcome.FAILED:
        assert result.transaction.bank_reference is None
        assert result.transaction.failure_code == result.simulation.response_code
        assert result.transaction.failure_reason == result.simulation.response_message
    else:
        assert result.transaction.bank_reference is None
        assert result.transaction.failure_code is None
        assert result.transaction.failure_reason is None


def test_resolve_pending_payment_to_success(db_session: Session) -> None:
    user = _create_user(db_session)
    transaction = _create_transaction(db_session, user.id)

    process_payment(
        db_session,
        user_id=user.id,
        transaction_id=transaction.id,
        outcome=PaymentOutcome.PENDING,
    )

    result = resolve_pending_payment(
        db_session,
        user_id=user.id,
        transaction_id=transaction.id,
        outcome=PaymentOutcome.SUCCESS,
    )

    assert result.transaction.status == "SUCCESS"
    assert result.transaction.bank_reference.startswith("SIM-BANK-")
    assert result.transaction.failure_code is None

    event_record = (
        db_session.query(PaymentEvent)
        .filter_by(
            transaction_id=transaction.id,
            event_type="PENDING_PAYMENT_RESOLVED",
        )
        .one()
    )
    assert event_record.previous_status == "PENDING"
    assert event_record.new_status == "SUCCESS"


def test_resolve_pending_payment_to_failed(db_session: Session) -> None:
    user = _create_user(db_session)
    transaction = _create_transaction(db_session, user.id)

    process_payment(
        db_session,
        user_id=user.id,
        transaction_id=transaction.id,
        outcome=PaymentOutcome.PENDING,
    )

    result = resolve_pending_payment(
        db_session,
        user_id=user.id,
        transaction_id=transaction.id,
        outcome=PaymentOutcome.FAILED,
    )

    assert result.transaction.status == "FAILED"
    assert result.transaction.bank_reference is None
    assert result.transaction.failure_code == result.simulation.response_code
    assert result.transaction.failure_reason == result.simulation.response_message


def test_pending_payment_cannot_resolve_to_pending(db_session: Session) -> None:
    user = _create_user(db_session)
    transaction = _create_transaction(db_session, user.id)

    process_payment(
        db_session,
        user_id=user.id,
        transaction_id=transaction.id,
        outcome=PaymentOutcome.PENDING,
    )

    with pytest.raises(InvalidStatusTransitionError):
        resolve_pending_payment(
            db_session,
            user_id=user.id,
            transaction_id=transaction.id,
            outcome=PaymentOutcome.PENDING,
        )

    assert transaction.status == "PENDING"


def test_transaction_cannot_be_processed_twice(db_session: Session) -> None:
    user = _create_user(db_session)
    transaction = _create_transaction(db_session, user.id)

    process_payment(
        db_session,
        user_id=user.id,
        transaction_id=transaction.id,
        outcome=PaymentOutcome.SUCCESS,
    )

    with pytest.raises(InvalidStatusTransitionError):
        process_payment(
            db_session,
            user_id=user.id,
            transaction_id=transaction.id,
            outcome=PaymentOutcome.FAILED,
        )

    assert transaction.status == "SUCCESS"
    assert db_session.query(PaymentEvent).filter_by(
        transaction_id=transaction.id
    ).count() == 3


def test_other_user_cannot_process_transaction(db_session: Session) -> None:
    owner = _create_user(db_session, "owner@example.com")
    other_user = _create_user(db_session, "other@example.com")
    transaction = _create_transaction(db_session, owner.id)

    with pytest.raises(TransactionNotFoundError):
        process_payment(
            db_session,
            user_id=other_user.id,
            transaction_id=transaction.id,
            outcome=PaymentOutcome.SUCCESS,
        )

    assert transaction.status == "INITIATED"
    assert db_session.query(PaymentEvent).filter_by(
        transaction_id=transaction.id
    ).count() == 1


def test_missing_transaction_is_rejected(db_session: Session) -> None:
    user = _create_user(db_session)

    with pytest.raises(TransactionNotFoundError):
        process_payment(
            db_session,
            user_id=user.id,
            transaction_id=99999,
            outcome=PaymentOutcome.SUCCESS,
        )


def test_payment_event_failure_rolls_back_processing(
    db_session: Session,
) -> None:
    user = _create_user(db_session)
    transaction = _create_transaction(db_session, user.id)

    db_session.connection().exec_driver_sql(
        "CREATE TRIGGER reject_simulated_result "
        "BEFORE INSERT ON payment_events "
        "WHEN NEW.event_type = 'SIMULATED_PAYMENT_RESULT' "
        "BEGIN SELECT RAISE(ABORT, 'simulated event failure'); END"
    )

    with pytest.raises(IntegrityError):
        process_payment(
            db_session,
            user_id=user.id,
            transaction_id=transaction.id,
            outcome=PaymentOutcome.SUCCESS,
        )

    db_session.refresh(transaction)
    assert transaction.status == "INITIATED"
    assert transaction.bank_reference is None
    assert db_session.query(PaymentEvent).filter_by(
        transaction_id=transaction.id
    ).count() == 1
