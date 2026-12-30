"""Authenticated transaction API endpoints."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.database.connection import get_db
from app.models.payment_event import PaymentEvent
from app.models.transaction import Transaction
from app.models.user import User
from app.schemas.transaction import (
    PaymentEventResponse,
    TransactionCreate,
    TransactionListResponse,
    TransactionResponse,
    TransactionStatusUpdate,
)
from app.services.transaction_service import (
    BankAccountUnavailableError,
    InvalidStatusTransitionError,
    IdempotencyConflictError,
    TransactionNotFoundError,
    create_transaction,
    update_transaction_status,
)


router = APIRouter(prefix="/transactions", tags=["Transactions"])


@router.post(
    "",
    response_model=TransactionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_transaction_endpoint(
    payload: TransactionCreate,
    idempotency_key: Annotated[
        str | None,
        Header(alias="Idempotency-Key", max_length=100),
    ] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TransactionResponse:
    """Create an owned transaction using a required idempotency key."""
    if idempotency_key is None or not idempotency_key.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A nonblank Idempotency-Key header is required.",
        )

    try:
        return create_transaction(
            db,
            user_id=current_user.id,
            payload=payload,
            idempotency_key=idempotency_key,
        )
    except BankAccountUnavailableError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The bank account is unavailable.",
        ) from exc
    except IdempotencyConflictError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Idempotency key was already used for a different request.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc


@router.get("", response_model=TransactionListResponse)
def get_transactions(
    skip: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TransactionListResponse:
    """List the authenticated user's transactions, newest first."""
    query = db.query(Transaction).filter(Transaction.user_id == current_user.id)
    total = query.count()
    items = (
        query.order_by(Transaction.created_at.desc(), Transaction.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return TransactionListResponse(items=items, total=total)


@router.get("/{transaction_id}", response_model=TransactionResponse)
def get_transaction_endpoint(
    transaction_id: Annotated[int, Path(gt=0)],
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TransactionResponse:
    """Retrieve one transaction owned by the authenticated user."""
    transaction = (
        db.query(Transaction)
        .filter(
            Transaction.id == transaction_id,
            Transaction.user_id == current_user.id,
        )
        .one_or_none()
    )
    if transaction is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transaction was not found.",
        )
    return transaction


@router.get(
    "/{transaction_id}/events",
    response_model=list[PaymentEventResponse],
)
def get_transaction_events(
    transaction_id: Annotated[int, Path(gt=0)],
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[PaymentEventResponse]:
    """Return a transaction's safe event history in chronological order."""
    owned_transaction = (
        db.query(Transaction.id)
        .filter(
            Transaction.id == transaction_id,
            Transaction.user_id == current_user.id,
        )
        .one_or_none()
    )
    if owned_transaction is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transaction was not found.",
        )
    return (
        db.query(PaymentEvent)
        .filter(PaymentEvent.transaction_id == transaction_id)
        .order_by(PaymentEvent.created_at.asc(), PaymentEvent.id.asc())
        .all()
    )


@router.patch(
    "/{transaction_id}/status",
    response_model=TransactionResponse,
)
def update_transaction_status_endpoint(
    transaction_id: Annotated[int, Path(gt=0)],
    payload: TransactionStatusUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TransactionResponse:
    """Update an owned transaction through the service lifecycle rules."""
    try:
        return update_transaction_status(
            db,
            user_id=current_user.id,
            transaction_id=transaction_id,
            new_status=payload.status,
            description=payload.description,
        )
    except TransactionNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Transaction was not found.",
        ) from exc
    except InvalidStatusTransitionError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc
