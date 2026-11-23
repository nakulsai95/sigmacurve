"""Direction, velocity and directional efficiency (learning log, week 1, session 2).

Net displacement:        D  = |P_n - P_0|
Total absolute movement: T  = sum_t |P_t - P_(t-1)|
Efficiency Ratio:        ER = D / T, in [0, 1] when T > 0
Directional velocity:    (P_n - P_0) / elapsed

These are candidate measurements, not trading rules. ER describes how orderly a
move was; it says nothing about cause, buying pressure, continuation probability
or statistical significance. A single-window ER cannot distinguish a trend that
paused from one that ended and restarted (session 3), which is why the rolling
variant exists and why change-detection remains an open research question.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import ArrayLike, NDArray


def _as_path(prices: ArrayLike) -> NDArray[np.float64]:
    arr = np.asarray(prices, dtype=np.float64)
    if arr.ndim != 1:
        raise ValueError("prices must be one-dimensional")
    if arr.size < 2:
        raise ValueError("need at least two prices")
    return arr


def net_displacement(prices: ArrayLike) -> float:
    """D = |P_n - P_0|. Ignores the path taken."""
    arr = _as_path(prices)
    return float(abs(arr[-1] - arr[0]))


def total_absolute_movement(prices: ArrayLike) -> float:
    """T = sum |P_t - P_(t-1)|. Counts advances and reversals alike."""
    arr = _as_path(prices)
    return float(np.abs(np.diff(arr)).sum())


def efficiency_ratio(prices: ArrayLike) -> float:
    """ER = D / T. Returns NaN when the price never moved (T == 0)."""
    arr = _as_path(prices)
    total = total_absolute_movement(arr)
    if total == 0.0:
        return float("nan")
    return net_displacement(arr) / total


def rolling_efficiency_ratio(prices: ArrayLike, window: int) -> NDArray[np.float64]:
    """ER over a trailing window of `window` observations, aligned to the window's end.

    Index i uses prices[i - window + 1 : i + 1] only, so no value depends on any
    later price (no look-ahead). The first window - 1 entries are NaN.
    """
    arr = _as_path(prices)
    if window < 2:
        raise ValueError("window must be at least 2")
    out = np.full(arr.shape, np.nan, dtype=np.float64)
    for i in range(window - 1, arr.size):
        out[i] = efficiency_ratio(arr[i - window + 1 : i + 1])
    return out


def directional_velocity(*, start: float, end: float, elapsed: float) -> float:
    """(P_n - P_0) / elapsed. Signed: negative for a net decline."""
    if elapsed <= 0:
        raise ValueError("elapsed must be positive")
    return (end - start) / elapsed
