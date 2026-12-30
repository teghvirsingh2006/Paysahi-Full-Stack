"""Authenticated API endpoints for simulated payment processing."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.database.connection import get_db
from app.models.user import User
from app.schemas.payment import (
    PaymentProcessingResponse,
    PaymentSimulationRequest,
    PendingPaymentResolutionRequest,
)
from app.services.payment_processing_service import (
    process_payment,
    resolve_pending_payment,
)
from app.services.payment_simulator import PaymentOutcome
from app.services.transaction_service import (
    InvalidStatusTransitionError,
    TransactionNotFoundError,
)


router = APIRouter(prefix="/transactions", tags=["Payment Simulation"])


@router.post(
    "/{transaction_id}/simulate",
    response_model=PaymentProcessingResponse,
)
def simulate_payment_endpoint(
    transaction_id: Annotated[int, Path(gt=0)],
    payload: PaymentSimulationRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaymentProcessingResponse:
    """Run a controlled or random synthetic payment simulation."""

    outcome = (
        PaymentOutcome(payload.outcome)
        if payload.outcome is not None
        else None
    )

    try:
        result = process_payment(
            db,
            user_id=current_user.id,
            transaction_id=transaction_id,
            outcome=outcome,
        )
    except TransactionNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="Transaction was not found.",
        ) from exc
    except InvalidStatusTransitionError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    return PaymentProcessingResponse(
        transaction=result.transaction,
        outcome=result.simulation.outcome.value,
        response_code=result.simulation.response_code,
        response_message=result.simulation.response_message,
        response_delay_ms=result.simulation.response_delay_ms,
        is_simulation=True,
    )


@router.post(
    "/{transaction_id}/resolve",
    response_model=PaymentProcessingResponse,
)
def resolve_pending_payment_endpoint(
    transaction_id: Annotated[int, Path(gt=0)],
    payload: PendingPaymentResolutionRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PaymentProcessingResponse:
    """Resolve a pending synthetic payment as successful or failed."""

    try:
        result = resolve_pending_payment(
            db,
            user_id=current_user.id,
            transaction_id=transaction_id,
            outcome=PaymentOutcome(payload.outcome),
        )
    except TransactionNotFoundError as exc:
        raise HTTPException(
            status_code=404,
            detail="Transaction was not found.",
        ) from exc
    except InvalidStatusTransitionError as exc:
        raise HTTPException(
            status_code=409,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=422,
            detail=str(exc),
        ) from exc

    return PaymentProcessingResponse(
        transaction=result.transaction,
        outcome=result.simulation.outcome.value,
        response_code=result.simulation.response_code,
        response_message=result.simulation.response_message,
        response_delay_ms=result.simulation.response_delay_ms,
        is_simulation=True,
    )
