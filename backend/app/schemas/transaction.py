"""Pydantic schemas for transaction and payment event API data."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


TransactionKind = Literal["P2P", "P2M"]
TransactionStatus = Literal[
    "INITIATED",
    "PROCESSING",
    "SUCCESS",
    "FAILED",
    "PENDING",
    "CREDITED",
    "REVERSED",
]


class TransactionCreate(BaseModel):
    """Client-provided fields for starting a transaction."""

    bank_account_id: int = Field(gt=0, strict=True)
    amount_paise: int = Field(gt=0, strict=True)
    kind: TransactionKind
    payee_name: str = Field(min_length=1, max_length=100, strict=True)
    payee_vpa: str = Field(min_length=1, max_length=100, strict=True)

    @field_validator("payee_name", "payee_vpa")
    @classmethod
    def validate_payee_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Payee details cannot be blank.")
        return value

    model_config = ConfigDict(extra="forbid")


class TransactionStatusUpdate(BaseModel):
    """Request to change a transaction's status."""

    status: TransactionStatus
    description: str | None = Field(default=None, max_length=255)

    model_config = ConfigDict(extra="forbid")


class TransactionResponse(BaseModel):
    """Safe transaction fields for a caller authorized to view the row."""

    id: int
    transaction_ref: str = Field(max_length=50)
    bank_account_id: int
    amount_paise: int
    kind: TransactionKind
    payee_name: str = Field(max_length=100)
    payee_vpa: str = Field(max_length=100)
    status: TransactionStatus
    txn_at: datetime
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class TransactionListResponse(BaseModel):
    """A page of transaction records and its total matching count."""

    items: list[TransactionResponse]
    total: int = Field(ge=0)


class PaymentEventResponse(BaseModel):
    """Safe payment event details without unrestricted event metadata."""

    id: int
    transaction_id: int
    event_type: str = Field(max_length=50)
    previous_status: TransactionStatus | None
    new_status: TransactionStatus
    description: str | None = Field(default=None, max_length=255)
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
