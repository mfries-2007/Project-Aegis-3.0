"""
Vectorized + incremental Kalman filter for XRP SCALP.

Two entry points:
  * kalman_batch(highs, lows, closes, ...) -> (fv, trend, deviation) arrays
    Full-window numpy computation for backtesting/research. O(N) over arrays.
  * KalmanFilter class -> update(price) -> (fair_value, trend)
    Incremental O(1) per-candle for live trading (microsecond latency).

State vector: x = [price, velocity]  (fair value + trend/velocity)
Observation:  z = close price
Process:      x_{t+1} = F x_t + w,  F = [[1, dt],[0, 1]],  w ~ N(0, Q)
Measurement:  z_t = H x_t + v,     H = [1, 0],             v ~ N(0, R)

Tuned for XRP 1m scalp: low process noise (smooth fair value),
low measurement noise (trust recent close), so deviation reacts fast
to mean-reversion extremes while trend tracks micro-trend.
"""

from __future__ import annotations

import numpy as np


# ---------------------------------------------------------------------------
# Batch (vectorized) Kalman filter — O(N) over numpy arrays
# ---------------------------------------------------------------------------

def kalman_batch(closes: np.ndarray,
                 process_noise: float = 1e-4,
                 measurement_noise: float = 0.01,
                 dt: float = 1.0):
    """
    Run a 2D Kalman filter (price + velocity) over the full close array.

    Returns (fair_value, trend, deviation) as float64 arrays of length N.
    fair_value = posterior state x[0] (smoothed price estimate)
    trend      = posterior state x[1] (velocity / micro-trend)
    deviation  = (close - fair_value) / fair_value
    """
    n = closes.shape[0]
    fv = np.empty(n, dtype=np.float64)
    trend = np.empty(n, dtype=np.float64)
    deviation = np.empty(n, dtype=np.float64)

    # State and covariance
    x = np.array([closes[0], 0.0], dtype=np.float64)
    P = np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float64)
    Q = np.array([[process_noise, 0.0], [0.0, process_noise]], dtype=np.float64)
    R = measurement_noise
    F = np.array([[1.0, dt], [0.0, 1.0]], dtype=np.float64)
    H = np.array([1.0, 0.0], dtype=np.float64)

    FT = F.T
    HT = H.T

    for i in range(n):
        z = closes[i]

        # ---- Predict ----
        x = F @ x
        P = F @ P @ FT + Q

        # ---- Update ----
        innovation = z - H @ x
        S = float(H @ P @ HT) + R
        K = P @ HT / S  # 2x1 gain

        x = x + K * innovation
        P = (np.eye(2) - np.outer(K, H)) @ P

        fv[i] = x[0]
        trend[i] = x[1]
        deviation[i] = (z - x[0]) / x[0] if x[0] > 0 else 0.0

    return fv, trend, deviation


def kalman_indicator(candles, lookback=50, process_noise=1e-4, measurement_noise=0.01):
    """
    Backward-compatible batch wrapper. candles = list of dicts with 'close'.
    Returns list of (fair_value, trend, deviation) tuples.
    """
    closes = np.array([float(c['close']) for c in candles], dtype=np.float64)
    fv, trend, dev = kalman_batch(closes, process_noise, measurement_noise)
    return list(zip(fv.tolist(), trend.tolist(), dev.tolist()))


# ---------------------------------------------------------------------------
# Incremental (live) Kalman filter — O(1) per candle, microsecond latency
# ---------------------------------------------------------------------------

class KalmanFilter:
    __slots__ = ("x", "P", "Q", "R", "F", "HT", "initialized", "dt")

    def __init__(self, process_noise=1e-4, measurement_noise=0.01, dt=1.0):
        self.x = np.array([0.0, 0.0], dtype=np.float64)
        self.P = np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float64)
        self.Q = np.array([[process_noise, 0.0], [0.0, process_noise]],
                          dtype=np.float64)
        self.R = measurement_noise
        self.F = np.array([[1.0, dt], [0.0, 1.0]], dtype=np.float64)
        self.HT = np.array([1.0, 0.0], dtype=np.float64)
        self.initialized = False
        self.dt = dt

    def update(self, price):
        """Incremental Kalman update. Returns (fair_value, trend). O(1)."""
        price = float(price)
        if not self.initialized:
            self.x = np.array([price, 0.0], dtype=np.float64)
            self.P = np.array([[1.0, 0.0], [0.0, 1.0]], dtype=np.float64)
            self.initialized = True
            return price, 0.0

        # Predict
        x = self.F @ self.x
        P = self.F @ self.P @ self.F.T + self.Q

        # Update
        innovation = price - float(self.HT @ x)
        S = float(self.HT @ P @ self.HT) + self.R
        K = P @ self.HT / S

        self.x = x + K * innovation
        self.P = (np.eye(2) - np.outer(K, self.HT)) @ P

        return float(self.x[0]), float(self.x[1])

    def state(self):
        """Return (fair_value, trend) without updating."""
        return float(self.x[0]), float(self.x[1])
