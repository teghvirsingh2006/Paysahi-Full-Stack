
"""Pydantic schemas for recovery cases and retry operations."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


RecoveryStatus = Literal[
    "OPEN",
    "RETRYING",
    "RECOVERED",
    "EXHAUSTED",
]

RetryOutcome = Literal["SUCCESS", "FAILED"]


class RecoveryCaseResponse(BaseModel):
    """Safe recovery case details."""

    id: int
    transaction_id: int
    due_date: datetime
    reversed_on: datetime | None
    recovery_status: RecoveryStatus
    retry_count: int = Field(ge=0, le=3)
    last_retry_at: datetime | None
    escalation_status: str
    compensation_paise: int = Field(ge=0)
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RecoveryCaseListResponse(BaseModel):
    """Paginated recovery case records."""

    items: list[RecoveryCaseResponse]
    total: int = Field(ge=0)


class RecoveryCaseEventResponse(BaseModel):
    """Safe recovery event history."""

    id: int
    case_id: int
    event_type: str = Field(max_length=50)
    description: str | None = Field(default=None, max_length=500)
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class RecoveryRetryRequest(BaseModel):
    """Optional controlled synthetic retry outcome."""

    outcome: RetryOutcome | None = None

    model_config = ConfigDict(extra="forbid")


class RecoveryRetryResponse(BaseModel):
    """Recovery case and synthetic retry result."""

    recovery_case: RecoveryCaseResponse
    outcome: RetryOutcome
    response_code: str = Field(min_length=1, max_length=20)
    response_message: str = Field(min_length=1, max_length=255)
    response_delay_ms: int = Field(ge=0)
    is_simulation: Literal[True] = True

    model_config = ConfigDict(extra="forbid")
