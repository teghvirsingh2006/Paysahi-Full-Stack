import pytest

from app.services.payment_simulator import (
    PaymentOutcome,
    PaymentSimulator,
)


def test_controlled_success():
    simulator = PaymentSimulator(seed=1)

    result = simulator.simulate_controlled(
        PaymentOutcome.SUCCESS,
        response_delay_ms=200,
    )

    assert result.outcome == PaymentOutcome.SUCCESS
    assert result.response_code == "SIM-000"
    assert result.response_delay_ms == 200


def test_controlled_failure():
    simulator = PaymentSimulator(seed=1)

    result = simulator.simulate_controlled(
        PaymentOutcome.FAILED,
        response_delay_ms=300,
    )

    assert result.outcome == PaymentOutcome.FAILED
    assert result.response_code in {"SIM-001", "SIM-002", "SIM-003"}
    assert result.response_message.startswith("Simulated")
    assert result.response_delay_ms == 300


def test_controlled_pending():
    simulator = PaymentSimulator(seed=1)

    result = simulator.simulate_controlled(
        PaymentOutcome.PENDING,
        response_delay_ms=400,
    )

    assert result.outcome == PaymentOutcome.PENDING
    assert result.response_code == "SIM-102"
    assert result.response_delay_ms == 400


def test_random_simulation_returns_valid_outcome():
    simulator = PaymentSimulator(seed=42)

    result = simulator.simulate_random()

    assert result.outcome in PaymentOutcome
    assert result.response_code.startswith("SIM-")


def test_random_simulation_delay_is_within_configured_range():
    simulator = PaymentSimulator(
        min_response_delay_ms=100,
        max_response_delay_ms=500,
        seed=42,
    )

    for _ in range(100):
        result = simulator.simulate_random()

        assert 100 <= result.response_delay_ms <= 500


def test_same_seed_produces_same_results():
    first = PaymentSimulator(seed=123)
    second = PaymentSimulator(seed=123)

    first_results = [first.simulate_random() for _ in range(20)]
    second_results = [second.simulate_random() for _ in range(20)]

    assert first_results == second_results


@pytest.mark.parametrize(
    "probabilities",
    [
        (-0.1, 0.8, 0.3),
        (1.1, -0.1, 0.0),
        (0.5, 0.5, 0.5),
        (0.4, 0.5, 0.0),
    ],
)
def test_invalid_probabilities_are_rejected(probabilities):
    with pytest.raises(ValueError):
        PaymentSimulator(
            success_probability=probabilities[0],
            failed_probability=probabilities[1],
            pending_probability=probabilities[2],
        )


def test_boolean_probability_is_rejected():
    with pytest.raises(ValueError):
        PaymentSimulator(
            success_probability=True,
            failed_probability=0,
            pending_probability=0,
        )


def test_invalid_delay_range_is_rejected():
    with pytest.raises(ValueError):
        PaymentSimulator(
            min_response_delay_ms=1000,
            max_response_delay_ms=100,
        )


@pytest.mark.parametrize("invalid_delay", [-1, 1.5, True])
def test_invalid_controlled_delay_is_rejected(invalid_delay):
    simulator = PaymentSimulator(seed=1)

    with pytest.raises(ValueError):
        simulator.simulate_controlled(
            PaymentOutcome.SUCCESS,
            response_delay_ms=invalid_delay,
        )


def test_invalid_controlled_outcome_is_rejected():
    simulator = PaymentSimulator(seed=1)

    with pytest.raises(ValueError):
        simulator.simulate_controlled("SUCCESS")


def test_result_is_immutable():
    simulator = PaymentSimulator(seed=1)
    result = simulator.simulate_controlled(PaymentOutcome.SUCCESS)

    with pytest.raises(AttributeError):
        result.response_code = "CHANGED"
