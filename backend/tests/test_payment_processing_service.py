"""Isolated SQLite tests for simulated payment processing."""

from collections.abc import Iterator
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.models.bank_account import BankAccount
from app.models.case import Case
from app.models.case_event import CaseEvent
from app.models.payment_event import PaymentEvent
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.transaction import TransactionCreate
from app.services.payment_processing_service import (
    process_payment,
    resolve_pending_payment,
)
from app.services.recovery_service import (
    retry_recovery_case,
    RecoveryCaseNotFoundError,
    RecoveryNotAvailableError,
)
from app.services.payment_simulator import PaymentOutcome, PaymentSimulator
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

    for model in (User, BankAccount, Transaction, PaymentEvent, Case, CaseEvent):
        model.__table__.create(bind=engine)

    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = session_factory()
    try:
        yield session
    finally:
        session.close()
        for model in (CaseEvent, Case, PaymentEvent, Transaction, BankAccount, User):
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


def test_failed_payment_creates_recovery_case(db_session: Session) -> None:
    user = _create_user(db_session)
    transaction = _create_transaction(db_session, user.id)

    process_payment(
        db_session,
        user_id=user.id,
        transaction_id=transaction.id,
        outcome=PaymentOutcome.FAILED,
    )

    recovery_case = db_session.query(Case).filter_by(
        transaction_id=transaction.id
    ).one()

    assert recovery_case.recovery_status == "OPEN"
    assert recovery_case.retry_count == 0
    assert recovery_case.due_date > recovery_case.created_at

    events = db_session.query(CaseEvent).filter_by(
        case_id=recovery_case.id
    ).all()

    assert len(events) == 1
    assert events[0].event_type == "RECOVERY_CASE_CREATED"
    assert events[0].event_metadata["retry_limit"] == 3


def test_successful_payment_does_not_create_recovery_case(
    db_session: Session,
) -> None:
    user = _create_user(db_session)
    transaction = _create_transaction(db_session, user.id)

    process_payment(
        db_session,
        user_id=user.id,
        transaction_id=transaction.id,
        outcome=PaymentOutcome.SUCCESS,
    )

    assert db_session.query(Case).filter_by(
        transaction_id=transaction.id
    ).count() == 0


def test_pending_payment_resolving_failed_creates_recovery_case(
    db_session: Session,
) -> None:
    user = _create_user(db_session)
    transaction = _create_transaction(db_session, user.id)

    process_payment(
        db_session,
        user_id=user.id,
        transaction_id=transaction.id,
        outcome=PaymentOutcome.PENDING,
    )

    resolve_pending_payment(
        db_session,
        user_id=user.id,
        transaction_id=transaction.id,
        outcome=PaymentOutcome.FAILED,
    )

    recovery_case = db_session.query(Case).filter_by(
        transaction_id=transaction.id
    ).one()

    assert recovery_case.recovery_status == "OPEN"
    assert recovery_case.retry_count == 0
    assert db_session.query(CaseEvent).filter_by(
        case_id=recovery_case.id,
        event_type="RECOVERY_CASE_CREATED",
    ).count() == 1


def test_recovery_event_failure_rolls_back_payment_processing(
    db_session: Session,
) -> None:
    user = _create_user(db_session)
    transaction = _create_transaction(db_session, user.id)

    db_session.connection().exec_driver_sql(
        "CREATE TRIGGER reject_recovery_event "
        "BEFORE INSERT ON case_events "
        "BEGIN SELECT RAISE(ABORT, 'recovery event failure'); END"
    )

    with pytest.raises(IntegrityError):
        process_payment(
            db_session,
            user_id=user.id,
            transaction_id=transaction.id,
            outcome=PaymentOutcome.FAILED,
        )

    db_session.refresh(transaction)
    assert transaction.status == "INITIATED"
    assert db_session.query(Case).filter_by(
        transaction_id=transaction.id
    ).count() == 0
    assert db_session.query(PaymentEvent).filter_by(
        transaction_id=transaction.id
    ).count() == 1

def _create_failed_recovery_case(db: Session, user_id: int) -> Case:
    """Create a failed payment and return its recovery case."""
    transaction = _create_transaction(db, user_id)

    process_payment(
        db,
        user_id=user_id,
        transaction_id=transaction.id,
        outcome=PaymentOutcome.FAILED,
    )

    return db.query(Case).filter_by(
        transaction_id=transaction.id
    ).one()


def test_successful_recovery_retry_marks_case_recovered(
    db_session: Session,
) -> None:
    user = _create_user(db_session)
    recovery_case = _create_failed_recovery_case(db_session, user.id)

    result = retry_recovery_case(
        db_session,
        user_id=user.id,
        case_id=recovery_case.id,
        outcome=PaymentOutcome.SUCCESS,
    )

    assert result.simulation.outcome == PaymentOutcome.SUCCESS
    assert result.recovery_case.recovery_status == "RECOVERED"
    assert result.recovery_case.retry_count == 1
    assert result.recovery_case.last_retry_at is not None
    assert result.recovery_case.transaction.status == "FAILED"

    events = db_session.query(CaseEvent).filter_by(
        case_id=recovery_case.id
    ).order_by(CaseEvent.id).all()

    assert [event.event_type for event in events] == [
        "RECOVERY_CASE_CREATED",
        "RETRY_ATTEMPT_STARTED",
        "RETRY_ATTEMPT_COMPLETED",
    ]


def test_failed_recovery_retry_keeps_case_open(
    db_session: Session,
) -> None:
    user = _create_user(db_session)
    recovery_case = _create_failed_recovery_case(db_session, user.id)

    result = retry_recovery_case(
        db_session,
        user_id=user.id,
        case_id=recovery_case.id,
        outcome=PaymentOutcome.FAILED,
    )

    assert result.recovery_case.recovery_status == "OPEN"
    assert result.recovery_case.retry_count == 1
    assert result.simulation.outcome == PaymentOutcome.FAILED


def test_three_failed_retries_exhaust_recovery_case(
    db_session: Session,
) -> None:
    user = _create_user(db_session)
    recovery_case = _create_failed_recovery_case(db_session, user.id)

    for attempt in range(1, 4):
        result = retry_recovery_case(
            db_session,
            user_id=user.id,
            case_id=recovery_case.id,
            outcome=PaymentOutcome.FAILED,
        )

        assert result.recovery_case.retry_count == attempt

    assert recovery_case.recovery_status == "EXHAUSTED"

    assert db_session.query(CaseEvent).filter_by(
        case_id=recovery_case.id,
        event_type="RETRY_ATTEMPT_COMPLETED",
    ).count() == 3


def test_exhausted_recovery_case_rejects_fourth_retry(
    db_session: Session,
) -> None:
    user = _create_user(db_session)
    recovery_case = _create_failed_recovery_case(db_session, user.id)

    for _ in range(3):
        retry_recovery_case(
            db_session,
            user_id=user.id,
            case_id=recovery_case.id,
            outcome=PaymentOutcome.FAILED,
        )

    with pytest.raises(RecoveryNotAvailableError):
        retry_recovery_case(
            db_session,
            user_id=user.id,
            case_id=recovery_case.id,
            outcome=PaymentOutcome.SUCCESS,
        )

    assert recovery_case.retry_count == 3
    assert recovery_case.recovery_status == "EXHAUSTED"


def test_other_user_cannot_retry_recovery_case(
    db_session: Session,
) -> None:
    owner = _create_user(db_session, "owner@example.com")
    other_user = _create_user(db_session, "other@example.com")

    recovery_case = _create_failed_recovery_case(db_session, owner.id)

    with pytest.raises(RecoveryCaseNotFoundError):
        retry_recovery_case(
            db_session,
            user_id=other_user.id,
            case_id=recovery_case.id,
            outcome=PaymentOutcome.SUCCESS,
        )

    assert recovery_case.retry_count == 0
    assert recovery_case.recovery_status == "OPEN"


def test_expired_recovery_deadline_rejects_retry(
    db_session: Session,
) -> None:
    user = _create_user(db_session)
    recovery_case = _create_failed_recovery_case(db_session, user.id)
    recovery_case.due_date = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.commit()

    with pytest.raises(RecoveryNotAvailableError, match="deadline has expired"):
        retry_recovery_case(
            db_session,
            user_id=user.id,
            case_id=recovery_case.id,
            outcome=PaymentOutcome.SUCCESS,
        )

    db_session.refresh(recovery_case)
    assert recovery_case.recovery_status == "OPEN"
    assert recovery_case.retry_count == 0
    assert recovery_case.last_retry_at is None
    assert db_session.query(CaseEvent).filter_by(
        case_id=recovery_case.id,
    ).count() == 1


def test_pending_simulator_result_is_rejected_without_mutation(
    db_session: Session,
) -> None:
    user = _create_user(db_session)
    recovery_case = _create_failed_recovery_case(db_session, user.id)
    pending_only_simulator = PaymentSimulator(
        success_probability=0.0,
        failed_probability=0.0,
        pending_probability=1.0,
    )

    with pytest.raises(ValueError, match="cannot produce a PENDING outcome"):
        retry_recovery_case(
            db_session,
            user_id=user.id,
            case_id=recovery_case.id,
            simulator=pending_only_simulator,
        )

    db_session.refresh(recovery_case)
    assert recovery_case.recovery_status == "OPEN"
    assert recovery_case.retry_count == 0
    assert recovery_case.last_retry_at is None
    assert db_session.query(CaseEvent).filter_by(
        case_id=recovery_case.id,
    ).count() == 1
