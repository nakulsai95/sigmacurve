"""Tests for sigmacurve.features.returns (doc section 5.1)."""

import numpy as np
import pytest

from sigmacurve.features.returns import log_returns, simple_returns


def test_simple_return_matches_definition() -> None:
    prices = np.array([100.0, 110.0, 99.0])
    out = simple_returns(prices)
    assert np.isnan(out[0])
    assert out[1] == pytest.approx(0.10)
    assert out[2] == pytest.approx(99.0 / 110.0 - 1)


def test_log_return_matches_definition() -> None:
    prices = np.array([100.0, 110.0, 99.0])
    out = log_returns(prices)
    assert np.isnan(out[0])
    assert out[1] == pytest.approx(np.log(1.10))
    assert out[2] == pytest.approx(np.log(99.0 / 110.0))


def test_log_returns_are_additive_across_intervals() -> None:
    prices = np.array([100.0, 105.0, 112.0, 108.0])
    out = log_returns(prices)
    assert np.nansum(out) == pytest.approx(np.log(108.0 / 100.0))


def test_simple_and_log_returns_agree_for_small_moves() -> None:
    prices = np.array([24000.0, 24001.0, 24002.5])
    assert simple_returns(prices)[1:] == pytest.approx(log_returns(prices)[1:], abs=1e-6)


def test_rejects_non_positive_prices() -> None:
    with pytest.raises(ValueError):
        log_returns(np.array([100.0, 0.0, 101.0]))


def test_rejects_too_short_series() -> None:
    with pytest.raises(ValueError):
        simple_returns(np.array([100.0]))
