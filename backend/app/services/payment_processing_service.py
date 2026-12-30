"""Coordinate simulated payment outcomes with the transaction database."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy.orm import Session

from app.models.case import Case
from app.models.case_event import CaseEvent
from app.models.payment_event import PaymentEvent
from app.models.transaction import Transaction
from app.services.payment_simulator import (
    PaymentOutcome,
    PaymentSimulationResult,
    PaymentSimulator,
)
from app.services.transaction_service import (
    InvalidStatusTransitionError,
    TransactionNotFoundError,
)


@dataclass(frozen=True)
class PaymentProcessingResult:
    """Transaction and simulator response returned after processing."""

    transaction: Transaction
    simulation: PaymentSimulationResult


def _get_owned_transaction(
    db: Session,
    *,
    user_id: int,
    transaction_id: int,
) -> Transaction:
    """Lock and retrieve a transaction owned by the requesting user."""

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

    return transaction


def _generate_bank_reference() -> str:
    """Generate a clearly synthetic bank reference."""

    return f"SIM-BANK-{uuid4().hex[:16].upper()}"


def _apply_simulation_result(
    transaction: Transaction,
    simulation: PaymentSimulationResult,
) -> None:
    """Apply synthetic response details to the transaction."""

    transaction.status = simulation.outcome.value

    if simulation.outcome == PaymentOutcome.FAILED:
        transaction.failure_code = simulation.response_code
        transaction.failure_reason = simulation.response_message
        transaction.bank_reference = None

    elif simulation.outcome == PaymentOutcome.SUCCESS:
        transaction.failure_code = None
        transaction.failure_reason = None
        transaction.bank_reference = _generate_bank_reference()

    else:
        transaction.failure_code = None
        transaction.failure_reason = None
        transaction.bank_reference = None


def _record_payment_event(
    db: Session,
    *,
    transaction_id: int,
    event_type: str,
    previous_status: str,
    new_status: str,
    description: str,
    metadata: dict,
) -> None:
    """Append a payment event with structured simulation metadata."""

    db.add(
        PaymentEvent(
            transaction_id=transaction_id,
            event_type=event_type,
            previous_status=previous_status,
            new_status=new_status,
            description=description,
            event_metadata=metadata,
        )
    )


def _create_recovery_case(
    db: Session,
    *,
    transaction: Transaction,
    simulation: PaymentSimulationResult,
) -> Case:
    """Create a recovery case and its initial event for a failed payment."""

    now = datetime.now(timezone.utc)

    recovery_case = Case(
        transaction_id=transaction.id,
        due_date=now + timedelta(hours=24),
        recovery_status="OPEN",
        retry_count=0,
    )
    db.add(recovery_case)
    db.flush()

    db.add(
        CaseEvent(
            case_id=recovery_case.id,
            event_type="RECOVERY_CASE_CREATED",
            description="Recovery case automatically created after payment failure.",
            event_metadata={
                "simulation": True,
                "response_code": simulation.response_code,
                "failure_reason": simulation.response_message,
                "retry_limit": 3,
            },
        )
    )

    return recovery_case


def process_payment(
    db: Session,
    *,
    user_id: int,
    transaction_id: int,
    outcome: PaymentOutcome | None = None,
    simulator: PaymentSimulator | None = None,
) -> PaymentProcessingResult:
    """Process an initiated transaction using a synthetic payment outcome.

    Pass an outcome for controlled simulation, or omit it for random
    simulation. The status and both payment events are committed atomically.
    """

    active_simulator = simulator or PaymentSimulator()

    if outcome is not None:
        if not isinstance(outcome, PaymentOutcome):
            raise ValueError("A valid PaymentOutcome is required.")
        simulation = active_simulator.simulate_controlled(outcome)
    else:
        simulation = active_simulator.simulate_random()

    try:
        transaction = _get_owned_transaction(
            db,
            user_id=user_id,
            transaction_id=transaction_id,
        )

        if transaction.status != "INITIATED":
            raise InvalidStatusTransitionError(
                f"Cannot process a transaction in {transaction.status} status."
            )

        _record_payment_event(
            db,
            transaction_id=transaction.id,
            event_type="PAYMENT_PROCESSING_STARTED",
            previous_status="INITIATED",
            new_status="PROCESSING",
            description="Payment simulation processing started.",
            metadata={"simulation": True},
        )

        _apply_simulation_result(transaction, simulation)

        _record_payment_event(
            db,
            transaction_id=transaction.id,
            event_type="SIMULATED_PAYMENT_RESULT",
            previous_status="PROCESSING",
            new_status=simulation.outcome.value,
            description=simulation.response_message,
            metadata={
                "simulation": True,
                "response_code": simulation.response_code,
                "response_delay_ms": simulation.response_delay_ms,
            },
        )

        if simulation.outcome == PaymentOutcome.FAILED:
            _create_recovery_case(
                db,
                transaction=transaction,
                simulation=simulation,
            )

        db.commit()
        db.refresh(transaction)

        return PaymentProcessingResult(
            transaction=transaction,
            simulation=simulation,
        )

    except Exception:
        db.rollback()
        raise


def resolve_pending_payment(
    db: Session,
    *,
    user_id: int,
    transaction_id: int,
    outcome: PaymentOutcome,
    simulator: PaymentSimulator | None = None,
) -> PaymentProcessingResult:
    """Resolve a pending payment into SUCCESS or FAILED."""

    if outcome not in (PaymentOutcome.SUCCESS, PaymentOutcome.FAILED):
        raise InvalidStatusTransitionError(
            "A pending payment can only resolve to SUCCESS or FAILED."
        )

    active_simulator = simulator or PaymentSimulator()
    simulation = active_simulator.simulate_controlled(outcome)

    try:
        transaction = _get_owned_transaction(
            db,
            user_id=user_id,
            transaction_id=transaction_id,
        )

        if transaction.status != "PENDING":
            raise InvalidStatusTransitionError(
                f"Cannot resolve a transaction in {transaction.status} status."
            )

        _apply_simulation_result(transaction, simulation)

        _record_payment_event(
            db,
            transaction_id=transaction.id,
            event_type="PENDING_PAYMENT_RESOLVED",
            previous_status="PENDING",
            new_status=simulation.outcome.value,
            description=simulation.response_message,
            metadata={
                "simulation": True,
                "response_code": simulation.response_code,
                "response_delay_ms": simulation.response_delay_ms,
            },
        )

        if simulation.outcome == PaymentOutcome.FAILED:
            _create_recovery_case(
                db,
                transaction=transaction,
                simulation=simulation,
            )

        db.commit()
        db.refresh(transaction)

        return PaymentProcessingResult(
            transaction=transaction,
            simulation=simulation,
        )

    except Exception:
        db.rollback()
        raise
