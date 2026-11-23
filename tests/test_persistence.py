"""Tests for sigmacurve.features.persistence (learning log week 1, session 2).

The two illustrative paths come straight from the learning log so the numbers
are checkable against the document.
"""

import numpy as np
import pytest

from sigmacurve.features.persistence import (
    directional_velocity,
    efficiency_ratio,
    net_displacement,
    total_absolute_movement,
)

PATH_A = np.array([24000.0, 24100.0, 24200.0, 24300.0, 24400.0, 24500.0])
PATH_B = np.array([24000.0, 24500.0, 24100.0, 24450.0, 24250.0, 24500.0])


def test_net_displacement_ignores_path() -> None:
    assert net_displacement(PATH_A) == 500.0
    assert net_displacement(PATH_B) == 500.0


def test_total_absolute_movement_counts_reversals() -> None:
    assert total_absolute_movement(PATH_A) == 500.0
    assert total_absolute_movement(PATH_B) == 1700.0


def test_efficiency_ratio_matches_learning_log_examples() -> None:
    assert efficiency_ratio(PATH_A) == pytest.approx(1.0)
    assert efficiency_ratio(PATH_B) == pytest.approx(500.0 / 1700.0)
    assert efficiency_ratio(PATH_B) == pytest.approx(0.294, abs=5e-4)


def test_efficiency_ratio_is_bounded() -> None:
    rng = np.random.default_rng(0)
    for _ in range(50):
        path = 24000.0 + rng.normal(0, 50, size=30).cumsum()
        er = efficiency_ratio(path)
        assert 0.0 <= er <= 1.0


def test_efficiency_ratio_is_nan_when_price_never_moves() -> None:
    flat = np.array([24000.0, 24000.0, 24000.0])
    assert np.isnan(efficiency_ratio(flat))


def test_directional_velocity_example_from_learning_log() -> None:
    # Two markets both gain 400 points: A over 5 sessions, B over 20 sessions.
    assert directional_velocity(start=24000.0, end=24400.0, elapsed=5) == pytest.approx(80.0)
    assert directional_velocity(start=24000.0, end=24400.0, elapsed=20) == pytest.approx(20.0)


def test_directional_velocity_is_signed() -> None:
    assert directional_velocity(start=24400.0, end=24000.0, elapsed=4) == pytest.approx(-100.0)


def test_directional_velocity_rejects_zero_elapsed() -> None:
    with pytest.raises(ValueError):
        directional_velocity(start=1.0, end=2.0, elapsed=0)


def test_rolling_efficiency_ratio_uses_only_past_information() -> None:
    from sigmacurve.features.persistence import rolling_efficiency_ratio

    out = rolling_efficiency_ratio(PATH_B, window=3)
    # First window-1 values cannot be computed without look-ahead.
    assert np.isnan(out[:2]).all()
    # Window ending at index 2 covers [24000, 24500, 24100]: |100| / (500 + 400)
    assert out[2] == pytest.approx(100.0 / 900.0)
    # Changing a future price must not change an earlier value.
    altered = PATH_B.copy()
    altered[-1] = 30000.0
    assert rolling_efficiency_ratio(altered, window=3)[2] == pytest.approx(out[2])
