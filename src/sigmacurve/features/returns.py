"""Price returns (research document, section 5.1).

Simple return:  r_t = P_t / P_(t-1) - 1
Log return:     x_t = ln(P_t / P_(t-1))

Returns are preferred over raw price differences because they are comparable
across price levels. Log returns are additive across intervals.

The first element of every output is NaN: there is no return at t = 0, and we
never fabricate one.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike, NDArray


def _validate_prices(prices: ArrayLike) -> NDArray[np.float64]:
    arr = np.asarray(prices, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError("prices must be one-dimensional")
    if arr.size < 2:
        raise ValueError("need at least two prices to compute a return")
    if not np.all(arr > 0):
        raise ValueError("prices must be strictly positive")
    return arr


def simple_returns(prices: ArrayLike) -> NDArray[np.float64]:
    """r_t = P_t / P_(t-1) - 1, with NaN at index 0."""
    arr = _validate_prices(prices)
    out = np.full(arr.shape, np.nan, dtype=np.float64)
    out[1:] = arr[1:] / arr[:-1] - 1.0
    return out


def log_returns(prices: ArrayLike) -> NDArray[np.float64]:
    """x_t = ln(P_t / P_(t-1)), with NaN at index 0."""
    arr = _validate_prices(prices)
    out = np.full(arr.shape, np.nan, dtype=np.float64)
    out[1:] = np.log(arr[1:] / arr[:-1])
    return out
