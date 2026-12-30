"""Pydantic schemas for simulated payment processing."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.transaction import TransactionResponse


PaymentOutcomeValue = Literal["SUCCESS", "FAILED", "PENDING"]
PaymentResolutionValue = Literal["SUCCESS", "FAILED"]


class PaymentSimulationRequest(BaseModel):
    """Optional controlled outcome; omit it for random simulation."""

    outcome: PaymentOutcomeValue | None = None

    model_config = ConfigDict(extra="forbid")


class PendingPaymentResolutionRequest(BaseModel):
    """Requested final outcome for a pending simulated payment."""

    outcome: PaymentResolutionValue

    model_config = ConfigDict(extra="forbid")


class PaymentProcessingResponse(BaseModel):
    """Safe response containing transaction and synthetic result details."""

    transaction: TransactionResponse
    outcome: PaymentOutcomeValue
    response_code: str = Field(min_length=1, max_length=20)
    response_message: str = Field(min_length=1, max_length=255)
    response_delay_ms: int = Field(ge=0)
    is_simulation: Literal[True] = True

    model_config = ConfigDict(extra="forbid")
