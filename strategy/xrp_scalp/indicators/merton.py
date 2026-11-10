"""
Merton (1976) jump-diffusion indicator for XRP SCALP.

Models price as:
    dS/S = (mu - lambda*k) dt + sigma dW + (e^J - 1) dN

where N is a Poisson process with intensity lambda (jumps per minute),
J ~ N(mu_j, delta_j^2) is the log-jump size, and k = E[e^J - 1] is the
compensator so the diffusion drift stays unbiased.

Practical outputs used by the strategy:
  * lambda_hat          — estimated jump intensity (jumps/minute)
  * jump_prob(T)        — P(at least one jump in horizon T) = 1 - exp(-lambda*T)
  * jump_risk_score     — 0-100; high when jumps are frequent and large
  * jump_adj_barrier_p  — BS barrier probability down-weighted by jump risk
                          so gap-past-stop events are priced in
  * jump_drift          — (mu - lambda*k) drift estimate for the BS leg

The Merton layer is a RISK overlay, not an entry trigger: it never
creates a signal, it only shrinks or kills setups when jump risk is
elevated. This is what keeps a scalp alive through news spikes and
flash crashes that pure GBM/Kalman models would walk into.
"""

from __future__ import annotations

import math
from collections import deque

import numpy as np


class MertonJumpDiffusion:
    """
    Incremental Merton jump-diffusion parameter estimator.

    Receives one log-return per candle. Maintains:
      * diffusion vol sigma  (EWMA of squared returns, jump-filtered)
      * jump intensity lambda  (count of |ret| > threshold * sigma, per minute)
      * jump size mean / vol  (of the extreme returns that qualify as jumps)

    All estimates are exponentially weighted so recent regimes dominate.
    """

    def __init__(
        self,
        lookback: int = 200,
        jump_threshold_sigma: float = 3.0,
        ewma_alpha: float = 0.05,
        minutes_per_candle: float = 1.0,
    ):
        self.lookback = lookback
        self.jump_threshold_sigma = jump_threshold_sigma
        self.ewma_alpha = ewma_alpha
        self.minutes_per_candle = minutes_per_candle

        self._returns = deque(maxlen=lookback)
        self._sigma2 = None          # EWMA diffusion variance (per minute)
        self._lambda_ewma = 0.0      # EWMA jump intensity (jumps/minute)
        self._jump_sizes = deque(maxlen=lookback)  # log-jump sizes observed
        self._jump_mean_ewma = 0.0
        self._jump_var_ewma = 0.0
        self._initialized = False

    # ------------------------------------------------------------------ update

    def update(self, ret: float) -> dict:
        """Feed one log-return. Returns the current parameter snapshot."""
        ret = float(ret)
        self._returns.append(ret)
        n = len(self._returns)

        if n < 10:
            return self._snapshot()

        # Diffusion variance: EWMA of squared returns (jump-filtered below)
        if self._sigma2 is None:
            self._sigma2 = ret * ret
        else:
            # Exclude obvious jumps from the diffusion vol estimate
            prev_sigma = math.sqrt(max(self._sigma2, 1e-12))
            if abs(ret) <= self.jump_threshold_sigma * prev_sigma:
                self._sigma2 = (
                    self.ewma_alpha * ret * ret
                    + (1.0 - self.ewma_alpha) * self._sigma2
                )
        self._sigma2 = max(self._sigma2, 1e-12)
        sigma = math.sqrt(self._sigma2)

        # Jump detection: returns beyond threshold * sigma
        is_jump = abs(ret) > self.jump_threshold_sigma * sigma
        if is_jump and n > 1:
            # Jump size = the part of the return beyond diffusion expectation
            jump_size = ret  # log-return of the jump (approx)
            self._jump_sizes.append(jump_size)
            # EWMA jump size moments
            m = len(self._jump_sizes)
            if self._jump_mean_ewma == 0.0 and not self._initialized:
                self._jump_mean_ewma = jump_size
                self._jump_var_ewma = jump_size * jump_size
            else:
                a = self.ewma_alpha
                self._jump_mean_ewma = a * jump_size + (1.0 - a) * self._jump_mean_ewma
                self._jump_var_ewma = (
                    a * jump_size * jump_size + (1.0 - a) * self._jump_var_ewma
                )
            self._jump_var_ewma = max(
                self._jump_var_ewma - self._jump_mean_ewma * self._jump_mean_ewma,
                1e-12,
            )

        # Jump intensity: EWMA of jump count per minute
        jump_count = sum(1 for r in self._returns if abs(r) > self.jump_threshold_sigma * sigma)
        lambda_instant = jump_count / max(n * self.minutes_per_candle, 1.0)
        self._lambda_ewma = (
            self.ewma_alpha * lambda_instant
            + (1.0 - self.ewma_alpha) * self._lambda_ewma
        )
        self._initialized = True

        return self._snapshot()

    # ------------------------------------------------------------------ queries

    def snapshot(self) -> dict:
        sigma = math.sqrt(max(self._sigma2, 1e-12)) if self._sigma2 else 0.0
        lambda_ = max(self._lambda_ewma, 0.0)
        k = self._expected_jump_payoff()
        return {
            "sigma": sigma,
            "lambda": lambda_,
            "jump_mean": self._jump_mean_ewma if self._initialized else 0.0,
            "jump_vol": math.sqrt(max(self._jump_var_ewma, 0.0)) if self._initialized else 0.0,
            "k": k,
            "drift_adjust": -lambda_ * k,  # (mu - lambda*k) adjustment term
            "initialized": self._initialized,
        }

    def _snapshot(self) -> dict:
        """Backward-compatible alias for snapshot()."""
        return self.snapshot()

    def _expected_jump_payoff(self) -> float:
        """k = E[e^J - 1] ≈ exp(mu_j + delta_j^2/2) - 1."""
        if not self._initialized or len(self._jump_sizes) < 2:
            return 0.0
        mj = self._jump_mean_ewma
        dj2 = max(self._jump_var_ewma, 1e-12)
        return math.exp(mj + 0.5 * dj2) - 1.0

    def jump_probability(self, horizon_minutes: float) -> float:
        """P(at least one jump in horizon T) = 1 - exp(-lambda * T)."""
        if not self._initialized or horizon_minutes <= 0:
            return 0.0
        return 1.0 - math.exp(-self._lambda_ewma * horizon_minutes)

    def jump_risk_score(self, horizon_minutes: float = 30.0) -> float:
        """0-100 jump risk. High lambda * large jumps * long horizon = high risk."""
        if not self._initialized:
            return 50.0
        p_jump = self.jump_probability(horizon_minutes)
        # Size factor: how large a typical jump is relative to diffusion vol
        sigma = math.sqrt(max(self._sigma2, 1e-12))
        jv = math.sqrt(max(self._jump_var_ewma, 1e-12))
        size_factor = min(jv / max(sigma, 1e-12), 5.0) / 5.0  # cap at 5x vol
        # Intensity factor: jumps per hour
        intensity = self._lambda_ewma * 60.0
        intensity_factor = min(intensity / 2.0, 1.0)  # saturate at 2 jumps/hour
        score = 100.0 * p_jump * (0.5 + 0.5 * size_factor) * (0.5 + 0.5 * intensity_factor)
        return max(0.0, min(100.0, score))

    def jump_adjusted_barrier_probability(
        self,
        bs_prob: float,
        side: str,
        horizon_minutes: float,
    ) -> float:
        """
        Down-weight a Black-Scholes barrier probability by jump risk.

        A jump can gap price through our stop in either direction. The
        adjustment is symmetric: jump risk reduces confidence in both
        directions because a gap invalidates the diffusion path
        assumption underlying BS.
        """
        if not self._initialized:
            return bs_prob
        p_jump = self.jump_probability(horizon_minutes)
        if p_jump <= 0:
            return bs_prob
        # Multiplier in [0.4, 1.0]: high jump probability shrinks the edge
        multiplier = 1.0 - 0.6 * p_jump
        return max(0.01, min(0.99, bs_prob * multiplier))

    def regime_tag(self) -> str:
        """Human-readable regime label for logging / research."""
        if not self._initialized:
            return "unknown"
        score = self.jump_risk_score()
        if score >= 70:
            return "JUMP_CRISIS"
        if score >= 40:
            return "JUMP_ELEVATED"
        if score >= 15:
            return "JUMP_MODERATE"
        return "DIFFUSION_DOMINANT"


def merton_indicator(returns, lookback=200, jump_threshold_sigma=3.0):
    """
    Batch wrapper: feed a list of log-returns, return the final snapshot.
    Useful for backtest research and parameter sweeps.
    """
    m = MertonJumpDiffusion(
        lookback=lookback,
        jump_threshold_sigma=jump_threshold_sigma,
    )
    snap = {}
    for r in returns:
        snap = m.update(float(r))
    return snap
