"""Inductive / Split Conformal Uncertainty Quantification (`EQ-08-09`, Coverage >= 90%).

Enforces `GATE-08-06` locked in `docs/software_specs/schemas/08_software_arch_llm_mdo.yaml`:
  - Non-parametric Conformal intervals `[y_hat - q_{1-alpha} * sigma_hat, y_hat + q_{1-alpha} * sigma_hat]`
    achieving empirical coverage `>= 90.0%` (default nominal `95.0%`, #053 p.8, 15).
  - Cross-validation `NRMSE_CV <= 10.0%` (#051 p.15).

Implemented in pure NumPy with exact finite-sample order-statistic quantile
`k = ceil((n_cal + 1) * (1 - alpha))` so finite-sample distribution-free coverage holds
without Gaussian residual assumptions.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence, Tuple

import numpy as np

# Immutable GATE-08-06 UQ bounds
HARD_CONFORMAL_MIN_COVERAGE_PCT: float = 90.0
HARD_CV_NRMSE_MAX_PCT: float = 10.0


@dataclass(frozen=True, slots=True)
class ConformalInterval:
    """Single prediction interval produced by `SplitConformalUQ` (EQ-08-09)."""

    y_pred: float
    lower: float
    upper: float
    half_width: float
    q_hat: float
    nominal_coverage_pct: float


@dataclass(frozen=True, slots=True)
class ConformalCoverageReport:
    """Empirical validation metrics checked directly against `GATE-08-06`."""

    n_samples: int
    nominal_coverage_pct: float
    empirical_coverage_pct: float
    min_required_coverage_pct: float
    mean_half_width: float
    cv_nrmse_pct: float
    max_allowed_nrmse_pct: float
    q_hat: float
    normalized_by_sigma: bool
    passes_conformal_gate: bool
    passes_nrmse_gate: bool
    passes_gate_08_06: bool


def _to_finite_1d(arr: Sequence[float] | np.ndarray, name: str) -> np.ndarray:
    raw = np.asarray(arr)
    if raw.dtype == np.bool_:
        raise ValueError(f"{name} must be numeric, not boolean")
    if not isinstance(arr, np.ndarray) and any(isinstance(v, bool) for v in arr):
        raise ValueError(f"{name} contains boolean values; expected finite floats")
    out = np.asarray(raw, dtype=np.float64)
    if out.ndim != 1:
        raise ValueError(f"{name} must be 1D, got shape {out.shape}")
    if out.size == 0:
        raise ValueError(f"{name} must be non-empty")
    if not np.all(np.isfinite(out)):
        raise ValueError(f"{name} contains NaN or Inf values")
    return out


class SplitConformalUQ:
    """Distribution-free Split Conformal Prediction calibrator (EQ-08-09, >= 90% coverage)."""

    def __init__(
        self,
        *,
        alpha: float = 0.05,
        min_coverage_pct: float = HARD_CONFORMAL_MIN_COVERAGE_PCT,
        sigma_floor: float = 1e-9,
    ) -> None:
        if isinstance(alpha, bool) or not isinstance(alpha, (int, float)):
            raise ValueError(f"alpha must be a float in (0, 0.10], got {alpha!r}")
        a = float(alpha)
        if not math.isfinite(a) or a <= 0.0 or a > 0.10 + 1e-12:
            raise ValueError(
                f"GATE-08-06 violation: miscoverage alpha={a} implies nominal coverage "
                f"{100.0 * (1.0 - a):.1f}% < 90.0% (must have 0 < alpha <= 0.10)"
            )
        if isinstance(min_coverage_pct, bool) or not isinstance(min_coverage_pct, (int, float)):
            raise ValueError(f"min_coverage_pct must be numeric, got {min_coverage_pct!r}")
        min_cov = float(min_coverage_pct)
        if not math.isfinite(min_cov) or min_cov < HARD_CONFORMAL_MIN_COVERAGE_PCT or min_cov > 100.0:
            raise ValueError(
                f"GATE-08-06 violation: min_coverage_pct={min_cov} must lie in "
                f"[{HARD_CONFORMAL_MIN_COVERAGE_PCT}, 100.0]"
            )
        if isinstance(sigma_floor, bool) or not isinstance(sigma_floor, (int, float)) or sigma_floor <= 0.0 or not math.isfinite(float(sigma_floor)):
            raise ValueError(f"sigma_floor must be finite > 0, got {sigma_floor!r}")

        self._alpha: float = a
        self._min_coverage_pct: float = min_cov
        self._sigma_floor: float = float(sigma_floor)
        self._calibrated: bool = False
        self._normalized: bool = False
        self._q_hat: float = float("nan")
        self._n_cal: int = 0
        self._rank_k: int = 0

    @property
    def alpha(self) -> float:
        return self._alpha

    @property
    def nominal_coverage_pct(self) -> float:
        return 100.0 * (1.0 - self._alpha)

    @property
    def min_coverage_pct(self) -> float:
        return self._min_coverage_pct

    @property
    def is_calibrated(self) -> bool:
        return self._calibrated

    @property
    def q_hat(self) -> float:
        if not self._calibrated:
            raise RuntimeError("SplitConformalUQ must be calibrated first")
        return self._q_hat

    @property
    def normalized_by_sigma(self) -> bool:
        return self._normalized

    def calibrate(
        self,
        y_true: Sequence[float] | np.ndarray,
        y_pred: Sequence[float] | np.ndarray,
        *,
        sigma_pred: Optional[Sequence[float] | np.ndarray] = None,
    ) -> "SplitConformalUQ":
        """Calibrate finite-sample split conformal quantile `q_{1-alpha}` on held-out residuals."""
        yt = _to_finite_1d(y_true, "y_true")
        yp = _to_finite_1d(y_pred, "y_pred")
        if yt.shape != yp.shape:
            raise ValueError(f"y_true shape {yt.shape} != y_pred shape {yp.shape}")

        n = int(yt.size)
        min_n = max(2, math.ceil((1.0 - self._alpha) / self._alpha))
        if n < min_n:
            raise ValueError(
                f"Calibration set too small (n={n}) for nominal coverage {self.nominal_coverage_pct:.1f}% "
                f"(alpha={self._alpha}); need at least {min_n} calibration points for finite quantile"
            )

        abs_res = np.abs(yt - yp)
        if sigma_pred is not None:
            sig = _to_finite_1d(sigma_pred, "sigma_pred")
            if sig.shape != yt.shape:
                raise ValueError(f"sigma_pred shape {sig.shape} != y_true shape {yt.shape}")
            if np.any(sig <= 0.0):
                raise ValueError("sigma_pred must be strictly positive for normalized conformal scores")
            scores = abs_res / np.maximum(sig, self._sigma_floor)
            normalized = True
        else:
            scores = abs_res
            normalized = False

        # Exact finite-sample split conformal order statistic (1-indexed k in [1, n])
        k = math.ceil((n + 1) * (1.0 - self._alpha))
        k = min(max(k, 1), n)
        sorted_scores = np.sort(scores)
        q_hat = float(sorted_scores[k - 1])

        self._q_hat = q_hat
        self._n_cal = n
        self._rank_k = k
        self._normalized = normalized
        self._calibrated = True
        return self

    def _ensure_calibrated(self) -> None:
        if not self._calibrated or not math.isfinite(self._q_hat):
            raise RuntimeError("SplitConformalUQ must be calibrated before prediction or evaluation")

    def predict_interval(
        self,
        y_pred: float,
        *,
        sigma_pred: Optional[float] = None,
    ) -> ConformalInterval:
        """Compute conformal prediction interval `[y_hat - hw, y_hat + hw]` for one query."""
        self._ensure_calibrated()
        if isinstance(y_pred, bool) or not isinstance(y_pred, (int, float)):
            raise ValueError(f"y_pred must be a finite number, got {y_pred!r}")
        yp = float(y_pred)
        if not math.isfinite(yp):
            raise ValueError(f"y_pred must be finite, got {y_pred!r}")
        if self._normalized:
            if sigma_pred is None:
                raise ValueError("Calibrator uses locally normalized residuals; sigma_pred is required")
            if isinstance(sigma_pred, bool) or not isinstance(sigma_pred, (int, float)):
                raise ValueError(f"sigma_pred must be a finite number > 0, got {sigma_pred!r}")
            sp = float(sigma_pred)
            if not math.isfinite(sp) or sp <= 0.0:
                raise ValueError(f"sigma_pred must be finite > 0, got {sigma_pred!r}")
            hw = self._q_hat * max(sp, self._sigma_floor)
        else:
            hw = self._q_hat

        return ConformalInterval(
            y_pred=yp,
            lower=yp - hw,
            upper=yp + hw,
            half_width=hw,
            q_hat=self._q_hat,
            nominal_coverage_pct=self.nominal_coverage_pct,
        )

    def predict_intervals(
        self,
        y_pred: Sequence[float] | np.ndarray,
        *,
        sigma_pred: Optional[Sequence[float] | np.ndarray] = None,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Vectorized conformal bounds `(lower, upper)` for a 1D batch."""
        self._ensure_calibrated()
        yp = _to_finite_1d(y_pred, "y_pred")
        if self._normalized:
            if sigma_pred is None:
                raise ValueError("Calibrator uses locally normalized residuals; sigma_pred is required")
            sig = _to_finite_1d(sigma_pred, "sigma_pred")
            if sig.shape != yp.shape:
                raise ValueError(f"sigma_pred shape {sig.shape} != y_pred shape {yp.shape}")
            if np.any(sig <= 0.0):
                raise ValueError("sigma_pred must be strictly positive")
            hw = self._q_hat * np.maximum(sig, self._sigma_floor)
        else:
            hw = np.full_like(yp, self._q_hat)
        return yp - hw, yp + hw

    def evaluate_coverage(
        self,
        y_true: Sequence[float] | np.ndarray,
        y_pred: Sequence[float] | np.ndarray,
        *,
        sigma_pred: Optional[Sequence[float] | np.ndarray] = None,
    ) -> ConformalCoverageReport:
        """Compute empirical coverage % & CV NRMSE % against `GATE-08-06` thresholds."""
        self._ensure_calibrated()
        yt = _to_finite_1d(y_true, "y_true")
        yp = _to_finite_1d(y_pred, "y_pred")
        if yt.shape != yp.shape:
            raise ValueError(f"y_true shape {yt.shape} != y_pred shape {yp.shape}")

        lo, hi = self.predict_intervals(yp, sigma_pred=sigma_pred)
        covered = (yt >= lo) & (yt <= hi)
        emp_cov_pct = 100.0 * float(np.mean(covered))
        mean_hw = float(np.mean(0.5 * (hi - lo)))

        rmse = float(np.sqrt(np.mean((yt - yp) ** 2)))
        y_span = float(np.max(yt) - np.min(yt))
        denom = y_span if y_span > 1e-12 else max(float(np.mean(np.abs(yt))), 1e-12)
        cv_nrmse_pct = 100.0 * rmse / denom

        pass_cov = emp_cov_pct >= self._min_coverage_pct
        pass_nrmse = cv_nrmse_pct <= HARD_CV_NRMSE_MAX_PCT
        return ConformalCoverageReport(
            n_samples=int(yt.size),
            nominal_coverage_pct=self.nominal_coverage_pct,
            empirical_coverage_pct=emp_cov_pct,
            min_required_coverage_pct=self._min_coverage_pct,
            mean_half_width=mean_hw,
            cv_nrmse_pct=cv_nrmse_pct,
            max_allowed_nrmse_pct=HARD_CV_NRMSE_MAX_PCT,
            q_hat=self._q_hat,
            normalized_by_sigma=self._normalized,
            passes_conformal_gate=pass_cov,
            passes_nrmse_gate=pass_nrmse,
            passes_gate_08_06=(pass_cov and pass_nrmse),
        )
