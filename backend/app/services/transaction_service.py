"""Database service for creating transactions and their initial events."""

from uuid import uuid4

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.bank_account import BankAccount
from app.models.payment_event import PaymentEvent
from app.models.transaction import Transaction
from app.schemas.transaction import TransactionCreate, TransactionStatus


class BankAccountUnavailableError(Exception):
    """Raised when the requested bank account is missing or unavailable."""


class IdempotencyConflictError(Exception):
    """Raised when an idempotency key is reused with a different payload."""


class TransactionNotFoundError(Exception):
    """Raised when a transaction is missing or not owned by the user."""


class InvalidStatusTransitionError(Exception):
    """Raised when a transaction status change is not permitted."""


ALLOWED_STATUS_TRANSITIONS: dict[str, frozenset[str]] = {
    "INITIATED": frozenset({"PROCESSING"}),
    "PROCESSING": frozenset({"SUCCESS", "FAILED", "PENDING"}),
    "PENDING": frozenset({"SUCCESS", "FAILED"}),
    "SUCCESS": frozenset({"REVERSED"}),
    "FAILED": frozenset(),
    "REVERSED": frozenset(),
    "CREDITED": frozenset(),
}


def generate_transaction_ref() -> str:
    """Return a high-entropy transaction reference within the model limit."""
    return f"PS-{uuid4().hex}"


def _find_existing_by_idempotency_key(
    db: Session,
    *,
    user_id: int,
    idempotency_key: str,
) -> Transaction | None:
    """Find a transaction for one user's idempotency key."""
    return (
        db.query(Transaction)
        .filter(
            Transaction.user_id == user_id,
            Transaction.idempotency_key == idempotency_key,
        )
        .one_or_none()
    )


def _payload_matches(
    existing: Transaction,
    payload: TransactionCreate,
) -> bool:
    """Compare the client-controlled fields used to create a transaction."""
    return (
        existing.bank_account_id == payload.bank_account_id
        and existing.amount_paise == payload.amount_paise
        and existing.kind == payload.kind
        and existing.payee_name == payload.payee_name
        and existing.payee_vpa == payload.payee_vpa
    )


def _get_owned_active_bank_account(
    db: Session,
    *,
    user_id: int,
    bank_account_id: int,
) -> BankAccount:
    """Return an active bank account owned by the user, or raise safely."""
    bank_account = (
        db.query(BankAccount)
        .filter(
            BankAccount.id == bank_account_id,
            BankAccount.user_id == user_id,
            BankAccount.is_active.is_(True),
        )
        .one_or_none()
    )

    if bank_account is None:
        raise BankAccountUnavailableError(
            "The bank account is unavailable."
        )

    return bank_account


def create_transaction(
    db: Session,
    *,
    user_id: int,
    payload: TransactionCreate,
    idempotency_key: str,
) -> Transaction:
    """Create a transaction and its initial event atomically.

    An existing key with the same request fields returns the original row.
    Reusing a key with different fields raises ``IdempotencyConflictError``.
    The service owns the write transaction and rolls it back if persistence
    fails.
    """
    if not isinstance(idempotency_key, str):
        raise ValueError("Idempotency key must be a string.")

    idempotency_key = idempotency_key.strip()
    if not idempotency_key:
        raise ValueError("Idempotency key cannot be blank.")
    if len(idempotency_key) > 100:
        raise ValueError("Idempotency key cannot exceed 100 characters.")

    existing = _find_existing_by_idempotency_key(
        db,
        user_id=user_id,
        idempotency_key=idempotency_key,
    )
    if existing is not None:
        if _payload_matches(existing, payload):
            return existing
        raise IdempotencyConflictError(
            "Idempotency key was already used for a different transaction."
        )

    _get_owned_active_bank_account(
        db,
        user_id=user_id,
        bank_account_id=payload.bank_account_id,
    )

    transaction = Transaction(
        user_id=user_id,
        bank_account_id=payload.bank_account_id,
        transaction_ref=generate_transaction_ref(),
        kind=payload.kind,
        amount_paise=payload.amount_paise,
        payee_name=payload.payee_name,
        payee_vpa=payload.payee_vpa,
        status="INITIATED",
        idempotency_key=idempotency_key,
    )

    try:
        db.add(transaction)
        db.flush()

        payment_event = PaymentEvent(
            transaction_id=transaction.id,
            event_type="TRANSACTION_CREATED",
            previous_status=None,
            new_status="INITIATED",
            description="Transaction created with INITIATED status.",
        )
        db.add(payment_event)
        db.commit()
    except IntegrityError:
        db.rollback()

        # A concurrent request may have inserted the same user's key after
        # the first lookup. Only map the error when that row now exists.
        existing = _find_existing_by_idempotency_key(
            db,
            user_id=user_id,
            idempotency_key=idempotency_key,
        )
        if existing is not None:
            if _payload_matches(existing, payload):
                return existing
            raise IdempotencyConflictError(
                "Idempotency key was already used for a different transaction."
            ) from None
        raise
    except Exception:
        db.rollback()
        raise

    db.refresh(transaction)
    return transaction


def update_transaction_status(
    db: Session,
    *,
    user_id: int,
    transaction_id: int,
    new_status: TransactionStatus,
    description: str | None = None,
) -> Transaction:
    """Atomically transition an owned transaction and append its event.

    PostgreSQL row locking serializes concurrent transitions. The conditional
    status update also prevents a stale read from overwriting a newer status.
    SQLite ignores row-level locking, so this does not promise equivalent
    cross-process concurrency guarantees there.
    """
    transaction = (
        db.query(Transaction)
        .filter(
            Transaction.id == transaction_id,
            Transaction.user_id == user_id,
        )
        .with_for_update()
        .populate_existing()
        .one_or_none()
    )
    if transaction is None:
        raise TransactionNotFoundError("Transaction was not found.")

    previous_status = transaction.status
    allowed_statuses = ALLOWED_STATUS_TRANSITIONS.get(previous_status, frozenset())
    if new_status not in allowed_statuses:
        raise InvalidStatusTransitionError(
            f"Transition from {previous_status} to {new_status} is not allowed."
        )

    if description is not None and len(description) > 255:
        raise ValueError("Description cannot exceed 255 characters.")

    try:
        updated_rows = (
            db.query(Transaction)
            .filter(
                Transaction.id == transaction_id,
                Transaction.user_id == user_id,
                Transaction.status == previous_status,
            )
            .update(
                {
                    Transaction.status: new_status,
                    Transaction.updated_at: func.now(),
                },
                synchronize_session=False,
            )
        )
        if updated_rows != 1:
            db.rollback()
            current_transaction = (
                db.query(Transaction)
                .filter(
                    Transaction.id == transaction_id,
                    Transaction.user_id == user_id,
                )
                .one_or_none()
            )
            if current_transaction is None:
                raise TransactionNotFoundError("Transaction was not found.")
            raise InvalidStatusTransitionError(
                "Transaction status changed concurrently; retry the request."
            )

        db.add(
            PaymentEvent(
                transaction_id=transaction_id,
                event_type="STATUS_CHANGED",
                previous_status=previous_status,
                new_status=new_status,
                description=description,
            )
        )
        db.commit()
    except Exception:
        db.rollback()
        raise

    db.refresh(transaction)
    return transaction
