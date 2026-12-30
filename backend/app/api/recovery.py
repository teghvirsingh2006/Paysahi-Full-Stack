
"""Authenticated recovery case and retry API endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.database.connection import get_db
from app.models.case import Case
from app.models.case_event import CaseEvent
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.recovery import (
    RecoveryCaseEventResponse,
    RecoveryCaseListResponse,
    RecoveryCaseResponse,
    RecoveryRetryRequest,
    RecoveryRetryResponse,
)
from app.services.payment_simulator import PaymentOutcome
from app.services.recovery_service import (
    RecoveryCaseNotFoundError,
    RecoveryNotAvailableError,
    retry_recovery_case,
)


router = APIRouter(prefix="/recovery/cases", tags=["Recovery"])


@router.get("", response_model=RecoveryCaseListResponse)
def list_recovery_cases(
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecoveryCaseListResponse:
    """List recovery cases belonging to the authenticated user."""

    query = (
        db.query(Case)
        .join(Transaction, Case.transaction_id == Transaction.id)
        .filter(Transaction.user_id == current_user.id)
    )

    total = query.count()

    items = (
        query.order_by(Case.created_at.desc(), Case.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )

    return RecoveryCaseListResponse(items=items, total=total)


@router.get("/{case_id}", response_model=RecoveryCaseResponse)
def get_recovery_case(
    case_id: Annotated[int, Path(gt=0)],
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecoveryCaseResponse:
    """Retrieve one recovery case owned by the authenticated user."""

    recovery_case = (
        db.query(Case)
        .join(Transaction, Case.transaction_id == Transaction.id)
        .filter(
            Case.id == case_id,
            Transaction.user_id == current_user.id,
        )
        .one_or_none()
    )

    if recovery_case is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recovery case was not found.",
        )

    return recovery_case


@router.get(
    "/{case_id}/events",
    response_model=list[RecoveryCaseEventResponse],
)
def get_recovery_case_events(
    case_id: Annotated[int, Path(gt=0)],
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RecoveryCaseEventResponse]:
    """Return chronological events for an owned recovery case."""

    owned_case = (
        db.query(Case.id)
        .join(Transaction, Case.transaction_id == Transaction.id)
        .filter(
            Case.id == case_id,
            Transaction.user_id == current_user.id,
        )
        .one_or_none()
    )

    if owned_case is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recovery case was not found.",
        )

    return (
        db.query(CaseEvent)
        .filter(CaseEvent.case_id == case_id)
        .order_by(CaseEvent.created_at.asc(), CaseEvent.id.asc())
        .all()
    )


@router.post(
    "/{case_id}/retry",
    response_model=RecoveryRetryResponse,
)
def retry_recovery_case_endpoint(
    case_id: Annotated[int, Path(gt=0)],
    payload: RecoveryRetryRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecoveryRetryResponse:
    """Run a controlled or random synthetic recovery retry."""

    outcome = (
        PaymentOutcome(payload.outcome)
        if payload.outcome is not None
        else None
    )

    try:
        result = retry_recovery_case(
            db,
            user_id=current_user.id,
            case_id=case_id,
            outcome=outcome,
        )
    except RecoveryCaseNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Recovery case was not found.",
        ) from exc
    except RecoveryNotAvailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    return RecoveryRetryResponse(
        recovery_case=result.recovery_case,
        outcome=result.simulation.outcome.value,
        response_code=result.simulation.response_code,
        response_message=result.simulation.response_message,
        response_delay_ms=result.simulation.response_delay_ms,
        is_simulation=True,
    )
