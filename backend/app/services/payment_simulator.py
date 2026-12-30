"""Standalone simulator for synthetic UPI payment outcomes."""

import random
from dataclasses import dataclass
from enum import Enum


class PaymentOutcome(str, Enum):
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"
    PENDING = "PENDING"


@dataclass(frozen=True)
class PaymentSimulationResult:
    outcome: PaymentOutcome
    response_code: str
    response_message: str
    response_delay_ms: int


class PaymentSimulator:
    """Generate controlled or probability-based synthetic payment outcomes."""

    def __init__(
        self,
        success_probability: float = 0.85,
        failed_probability: float = 0.10,
        pending_probability: float = 0.05,
        min_response_delay_ms: int = 100,
        max_response_delay_ms: int = 1500,
        seed: int | None = None,
    ) -> None:
        probabilities = (
            success_probability,
            failed_probability,
            pending_probability,
        )

        if any(
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not 0 <= value <= 1
            for value in probabilities
        ):
            raise ValueError("Probabilities must be numbers between 0 and 1.")

        if not abs(sum(probabilities) - 1.0) < 1e-9:
            raise ValueError("Outcome probabilities must add up to 1.")

        if (
            not isinstance(min_response_delay_ms, int)
            or isinstance(min_response_delay_ms, bool)
            or not isinstance(max_response_delay_ms, int)
            or isinstance(max_response_delay_ms, bool)
            or min_response_delay_ms < 0
            or max_response_delay_ms < min_response_delay_ms
        ):
            raise ValueError("Invalid response delay range.")

        self.probabilities = probabilities
        self.min_response_delay_ms = min_response_delay_ms
        self.max_response_delay_ms = max_response_delay_ms
        self.rng = random.Random(seed)

    def simulate_controlled(
        self,
        outcome: PaymentOutcome,
        response_delay_ms: int | None = None,
    ) -> PaymentSimulationResult:
        """Generate a specific outcome for controlled testing."""

        if not isinstance(outcome, PaymentOutcome):
            raise ValueError("A valid PaymentOutcome is required.")

        return self._build_result(outcome, response_delay_ms)

    def simulate_random(self) -> PaymentSimulationResult:
        """Generate an outcome using configured probabilities."""

        outcome = self.rng.choices(
            population=[
                PaymentOutcome.SUCCESS,
                PaymentOutcome.FAILED,
                PaymentOutcome.PENDING,
            ],
            weights=self.probabilities,
            k=1,
        )[0]

        return self._build_result(outcome)

    def _build_result(
        self,
        outcome: PaymentOutcome,
        response_delay_ms: int | None = None,
    ) -> PaymentSimulationResult:
        """Build a synthetic response without accessing the database."""

        if response_delay_ms is None:
            response_delay_ms = self.rng.randint(
                self.min_response_delay_ms,
                self.max_response_delay_ms,
            )
        elif (
            not isinstance(response_delay_ms, int)
            or isinstance(response_delay_ms, bool)
            or response_delay_ms < 0
        ):
            raise ValueError("Response delay must be a non-negative integer.")

        if outcome == PaymentOutcome.SUCCESS:
            response_code = "SIM-000"
            response_message = "Simulated payment completed successfully."

        elif outcome == PaymentOutcome.FAILED:
            failure_responses = [
                (
                    "SIM-001",
                    "Simulated payment declined by the issuing bank.",
                ),
                (
                    "SIM-002",
                    "Simulated issuing bank temporarily unavailable.",
                ),
                (
                    "SIM-003",
                    "Simulated payment processing failure.",
                ),
            ]
            response_code, response_message = self.rng.choice(
                failure_responses
            )

        else:
            response_code = "SIM-102"
            response_message = (
                "Simulated payment is awaiting confirmation."
            )

        return PaymentSimulationResult(
            outcome=outcome,
            response_code=response_code,
            response_message=response_message,
            response_delay_ms=response_delay_ms,
        )
