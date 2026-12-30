
"""Coordinate synthetic recovery retries for failed payments."""

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.case import Case
from app.models.case_event import CaseEvent
from app.models.transaction import Transaction
from app.services.payment_simulator import (
    PaymentOutcome,
    PaymentSimulationResult,
    PaymentSimulator,
)


MAX_RETRY_ATTEMPTS = 3


class RecoveryCaseNotFoundError(Exception):
    """Raised when an owned recovery case cannot be found."""


class RecoveryNotAvailableError(Exception):
    """Raised when a recovery case cannot be retried."""


@dataclass(frozen=True)
class RecoveryRetryResult:
    """Recovery case and synthetic retry result."""

    recovery_case: Case
    simulation: PaymentSimulationResult


def _get_owned_case(
    db: Session,
    *,
    user_id: int,
    case_id: int,
) -> Case:
    """Lock and retrieve a recovery case owned by the requesting user."""

    recovery_case = (
        db.query(Case)
        .join(Transaction, Case.transaction_id == Transaction.id)
        .filter(
            Case.id == case_id,
            Transaction.user_id == user_id,
        )
        .with_for_update()
        .populate_existing()
        .one_or_none()
    )

    if recovery_case is None:
        raise RecoveryCaseNotFoundError(
            "Recovery case was not found."
        )

    return recovery_case


def retry_recovery_case(
    db: Session,
    *,
    user_id: int,
    case_id: int,
    outcome: PaymentOutcome | None = None,
    simulator: PaymentSimulator | None = None,
) -> RecoveryRetryResult:
    """Run one controlled or random synthetic recovery attempt."""

    if outcome is not None and outcome not in (
        PaymentOutcome.SUCCESS,
        PaymentOutcome.FAILED,
    ):
        raise ValueError(
            "A recovery retry can only produce SUCCESS or FAILED."
        )

    try:
        recovery_case = _get_owned_case(
            db,
            user_id=user_id,
            case_id=case_id,
        )

        if recovery_case.recovery_status != "OPEN":
            raise RecoveryNotAvailableError(
                "This recovery case is not available for retry."
            )

        if recovery_case.retry_count >= MAX_RETRY_ATTEMPTS:
            raise RecoveryNotAvailableError(
                "The maximum number of retry attempts has been reached."
            )

        if recovery_case.transaction.status != "FAILED":
            raise RecoveryNotAvailableError(
                "Only failed transactions can be retried."
            )
        now = datetime.now(timezone.utc)
        deadline = recovery_case.due_date

        # SQLite may return a naive datetime during testing.
        if deadline.tzinfo is None:
            deadline = deadline.replace(tzinfo=timezone.utc)

        if now > deadline:
            raise RecoveryNotAvailableError(
                "The recovery deadline has expired."
            )

        active_simulator = simulator or PaymentSimulator(
            success_probability=0.85,
            failed_probability=0.15,
            pending_probability=0.0,
        )

        if outcome is not None:
            simulation = active_simulator.simulate_controlled(outcome)
        else:
            simulation = active_simulator.simulate_random()

        if simulation.outcome not in (
            PaymentOutcome.SUCCESS,
            PaymentOutcome.FAILED,
        ):
            raise ValueError(
                "Recovery retries cannot produce a PENDING outcome."
            )

        attempt_number = recovery_case.retry_count + 1
        recovery_case.recovery_status = "RETRYING"
        recovery_case.retry_count = attempt_number
        recovery_case.last_retry_at = now

        db.add(
            CaseEvent(
                case_id=recovery_case.id,
                event_type="RETRY_ATTEMPT_STARTED",
                description=f"Recovery retry attempt {attempt_number} started.",
                event_metadata={
                    "simulation": True,
                    "attempt_number": attempt_number,
                },
            )
        )

        if simulation.outcome == PaymentOutcome.SUCCESS:
            recovery_case.recovery_status = "RECOVERED"
        elif attempt_number >= MAX_RETRY_ATTEMPTS:
            recovery_case.recovery_status = "EXHAUSTED"
        else:
            recovery_case.recovery_status = "OPEN"

        db.add(
            CaseEvent(
                case_id=recovery_case.id,
                event_type="RETRY_ATTEMPT_COMPLETED",
                description=simulation.response_message,
                event_metadata={
                    "simulation": True,
                    "attempt_number": attempt_number,
                    "outcome": simulation.outcome.value,
                    "response_code": simulation.response_code,
                    "response_delay_ms": simulation.response_delay_ms,
                    "recovery_status": recovery_case.recovery_status,
                },
            )
        )

        db.commit()
        db.refresh(recovery_case)

        return RecoveryRetryResult(
            recovery_case=recovery_case,
            simulation=simulation,
        )

    except Exception:
        db.rollback()
        raise
