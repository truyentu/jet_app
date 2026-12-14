"""Out-of-Distribution (OOD) Mahalanobis Distance Guard (`EQ-08-08`) & GP UQ Fallback (`EQ-08-06`).

Enforces `GATE-08-06` locked in `docs/software_specs/schemas/08_software_arch_llm_mdo.yaml`:
  - `d_M(x) = sqrt((x - mu)^T Sigma^-1 (x - mu)) <= surrogate_ood_mahalanobis_max <= 3.5`
    (#113 Fig. 9a p.15 PNG; #053 MAD-OPT p.5, 12).
  - `surrogate_gp_uq_rel_std_pct <= surrogate_gp_uq_threshold_pct <= 5.0%`
    (#048 Algorithm 1 p.3 PNG).
  - Hard fail-closed policy: any point with `d_M > threshold`, `sigma_GP > gp_threshold`,
    or non-finite feature values MUST trigger deterministic physics fallback (`fallback_to_physics=True`).

Implemented in pure NumPy (zero `scikit-learn` dependency required) with scale-invariant
standardized covariance regularization + positive-definite spectral flooring so singular
or collinear engineering design sets remain numerically safe.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping, Optional, Sequence, Tuple

import numpy as np

from turbojet_studio.core.design_state import DesignState

# Immutable fixed_requirement safety ceilings from GATE-08-06 (cannot be relaxed by optimizer/LLM)
HARD_MAHALANOBIS_MAX: float = 3.5
HARD_GP_UQ_THRESHOLD_PCT: float = 5.0


@dataclass(frozen=True, slots=True)
class OODCheckResult:
    """Result of a single Mahalanobis OOD check (EQ-08-08)."""

    distance: float
    threshold: float
    is_ood: bool
    fallback_to_physics: bool
    reason: str


@dataclass(frozen=True, slots=True)
class SurrogateTrustDecision:
    """Combined OOD Mahalanobis (EQ-08-08) + GP UQ (EQ-08-06) trust verdict."""

    trusted: bool
    fallback_to_physics: bool
    mahalanobis_dist: float
    mahalanobis_threshold: float
    gp_rel_std_pct: Optional[float]
    gp_threshold_pct: float
    reasons: Tuple[str, ...]


class MahalanobisOODGuard:
    """Pure-NumPy scale-invariant Mahalanobis OOD guard locking `d_M <= 3.5` (EQ-08-08)."""

    def __init__(
        self,
        *,
        threshold: float = HARD_MAHALANOBIS_MAX,
        regularization: float = 1e-8,
    ) -> None:
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)):
            raise ValueError(f"threshold must be a finite number, got {threshold!r}")
        th = float(threshold)
        if not math.isfinite(th) or th <= 0.0:
            raise ValueError(f"threshold must be finite and > 0, got {threshold!r}")
        if th > HARD_MAHALANOBIS_MAX:
            raise ValueError(
                f"GATE-08-06 hard safety ceiling violated: Mahalanobis threshold {th} "
                f"exceeds immutable limit {HARD_MAHALANOBIS_MAX}"
            )
        if isinstance(regularization, bool) or not isinstance(regularization, (int, float)):
            raise ValueError(f"regularization must be a finite float >= 0, got {regularization!r}")
        reg = float(regularization)
        if not math.isfinite(reg) or reg < 0.0:
            raise ValueError(f"regularization must be finite and >= 0, got {regularization!r}")

        self._threshold: float = th
        self._regularization: float = reg
        self._fitted: bool = False
        self._feature_names: Tuple[str, ...] = ()
        self._n_samples: int = 0
        self._n_features: int = 0
        self._mean: Optional[np.ndarray] = None
        self._scale: Optional[np.ndarray] = None
        self._precision_std: Optional[np.ndarray] = None
        self._zero_var_mask: Optional[np.ndarray] = None
        self._condition_number: float = float("nan")

    @property
    def threshold(self) -> float:
        return self._threshold

    @property
    def is_fitted(self) -> bool:
        return self._fitted

    @property
    def feature_names(self) -> Tuple[str, ...]:
        return self._feature_names

    @property
    def n_samples(self) -> int:
        return self._n_samples

    @property
    def n_features(self) -> int:
        return self._n_features

    @property
    def condition_number(self) -> float:
        return self._condition_number

    def fit(
        self,
        X_train: Sequence[Sequence[float]] | np.ndarray,
        *,
        feature_names: Optional[Sequence[str]] = None,
    ) -> "MahalanobisOODGuard":
        """Fit mean and regularized precision matrix on finite 2D training design points."""
        X = np.asarray(X_train, dtype=np.float64)
        if X.ndim != 2:
            raise ValueError(f"X_train must be 2D (n_samples, n_features), got shape {X.shape}")
        n_samples, n_features = X.shape
        if n_samples < 2 or n_features < 1:
            raise ValueError(
                f"X_train requires at least 2 samples and 1 feature, got shape {X.shape}"
            )
        if not np.all(np.isfinite(X)):
            raise ValueError("X_train contains NaN or Inf values")

        if feature_names is not None:
            names = tuple(str(nm) for nm in feature_names)
            if len(names) != n_features:
                raise ValueError(
                    f"feature_names length ({len(names)}) != n_features ({n_features})"
                )
        else:
            names = tuple(f"x{i}" for i in range(n_features))

        mean = np.mean(X, axis=0)
        centered = X - mean
        std = np.std(centered, axis=0, ddof=1)

        # Standardize before covariance inversion so mixed-unit variables (e.g. D2~0.16 m vs Tt4~1200 K)
        # share an isotropic ridge floor. Constant features keep scale=1.0 and tiny variance floor
        # so any non-zero shift away from a constant training coordinate trips OOD cleanly.
        zero_var = std < 1e-12
        scale = np.where(zero_var, 1.0, std)
        Z = centered / scale

        cov_std = (Z.T @ Z) / float(n_samples - 1)
        cov_std = 0.5 * (cov_std + cov_std.T)

        eigvals, eigvecs = np.linalg.eigh(cov_std)
        reg_floor = max(self._regularization, 1e-12)
        eigvals_reg = np.maximum(eigvals, 0.0) + reg_floor
        # Symmetric positive-definite inverse in standardized coordinates
        precision_std = (eigvecs * (1.0 / eigvals_reg)) @ eigvecs.T
        precision_std = 0.5 * (precision_std + precision_std.T)

        self._mean = mean
        self._scale = scale
        self._precision_std = precision_std
        self._zero_var_mask = zero_var
        self._feature_names = names
        self._n_samples = int(n_samples)
        self._n_features = int(n_features)
        self._condition_number = float(np.max(eigvals_reg) / np.min(eigvals_reg))
        self._fitted = True
        return self

    @classmethod
    def fit_from_states(
        cls,
        states: Sequence[DesignState],
        feature_names: Sequence[str],
        *,
        threshold: float = HARD_MAHALANOBIS_MAX,
        regularization: float = 1e-8,
    ) -> "MahalanobisOODGuard":
        """Fit guard directly from a collection of immutable `DesignState` snapshots."""
        names = tuple(str(nm) for nm in feature_names)
        if not names:
            raise ValueError("feature_names must be non-empty")
        rows = []
        for st in states:
            row = [float(st[nm]) for nm in names]
            rows.append(row)
        guard = cls(threshold=threshold, regularization=regularization)
        return guard.fit(np.asarray(rows, dtype=np.float64), feature_names=names)

    def _ensure_fitted(self) -> None:
        if not self._fitted or self._mean is None or self._scale is None or self._precision_std is None:
            raise RuntimeError("MahalanobisOODGuard must be fitted before computing distances")

    def distance(self, x: Sequence[float] | np.ndarray) -> float:
        """Compute exact EQ-08-08 Mahalanobis distance `d_M(x)` for a single 1D point."""
        self._ensure_fitted()
        arr = np.asarray(x, dtype=np.float64)
        if arr.ndim != 1 or arr.shape[0] != self._n_features:
            raise ValueError(f"Expected 1D vector of length {self._n_features}, got shape {arr.shape}")
        if not np.all(np.isfinite(arr)):
            raise ValueError("Query vector contains NaN or Inf values")

        assert self._mean is not None and self._scale is not None and self._precision_std is not None
        z = (arr - self._mean) / self._scale
        d2 = float(z @ self._precision_std @ z)
        return math.sqrt(max(0.0, d2))

    def distance_batch(self, X: Sequence[Sequence[float]] | np.ndarray) -> np.ndarray:
        """Vectorized EQ-08-08 Mahalanobis distances for a 2D batch `(m, n_features)`."""
        self._ensure_fitted()
        arr = np.asarray(X, dtype=np.float64)
        if arr.ndim != 2 or arr.shape[1] != self._n_features:
            raise ValueError(
                f"Expected 2D array with {self._n_features} columns, got shape {arr.shape}"
            )
        if not np.all(np.isfinite(arr)):
            raise ValueError("Query batch contains NaN or Inf values")

        assert self._mean is not None and self._scale is not None and self._precision_std is not None
        Z = (arr - self._mean) / self._scale
        d2 = np.einsum("ij,jk,ik->i", Z, self._precision_std, Z)
        return np.sqrt(np.maximum(0.0, d2))

    def evaluate(self, x: Sequence[float] | np.ndarray) -> OODCheckResult:
        """Evaluate OOD status with fail-closed physics fallback semantics."""
        self._ensure_fitted()
        arr = np.asarray(x, dtype=np.float64)
        if arr.ndim != 1 or arr.shape[0] != self._n_features:
            raise ValueError(f"Expected 1D vector of length {self._n_features}, got shape {arr.shape}")
        if not np.all(np.isfinite(arr)):
            return OODCheckResult(
                distance=float("inf"),
                threshold=self._threshold,
                is_ood=True,
                fallback_to_physics=True,
                reason="Non-finite query feature vector -> forced deterministic physics fallback",
            )
        d = self.distance(arr)
        is_ood = (not math.isfinite(d)) or (d > self._threshold)
        if is_ood:
            reason = (
                f"OOD rejected: Mahalanobis d_M={d:.4f} > limit {self._threshold:.4f} "
                "(EQ-08-08 / GATE-08-06) -> fallback to deterministic physics oracle"
            )
        else:
            reason = f"In-distribution: Mahalanobis d_M={d:.4f} <= {self._threshold:.4f}"
        return OODCheckResult(
            distance=d,
            threshold=self._threshold,
            is_ood=is_ood,
            fallback_to_physics=is_ood,
            reason=reason,
        )

    def evaluate_state(self, state: DesignState) -> OODCheckResult:
        """Evaluate OOD distance directly from an immutable `DesignState`."""
        self._ensure_fitted()
        vec = [float(state[nm]) for nm in self._feature_names]
        return self.evaluate(vec)

    def evaluate_surrogate_trust(
        self,
        x: Sequence[float] | np.ndarray,
        *,
        gp_rel_std_pct: Optional[float] = None,
        gp_threshold_pct: float = HARD_GP_UQ_THRESHOLD_PCT,
        require_gp_uq: bool = False,
    ) -> SurrogateTrustDecision:
        """Joint EQ-08-06 (#048 Alg.1) + EQ-08-08 (#113 Fig.9a) surrogate acceptance gate."""
        if isinstance(gp_threshold_pct, bool) or not isinstance(gp_threshold_pct, (int, float)):
            raise ValueError(f"gp_threshold_pct must be a finite float, got {gp_threshold_pct!r}")
        gp_lim = float(gp_threshold_pct)
        if not math.isfinite(gp_lim) or gp_lim <= 0.0 or gp_lim > HARD_GP_UQ_THRESHOLD_PCT:
            raise ValueError(
                f"GATE-08-06 violation: gp_threshold_pct={gp_lim} must lie in (0, {HARD_GP_UQ_THRESHOLD_PCT}]"
            )

        ood = self.evaluate(x)
        reasons = []
        if ood.is_ood:
            reasons.append(ood.reason)

        gp_bad = False
        if gp_rel_std_pct is None:
            if require_gp_uq:
                gp_bad = True
                reasons.append("Missing GP relative std UQ (null) -> fail-closed physics fallback")
        else:
            if isinstance(gp_rel_std_pct, bool) or not isinstance(gp_rel_std_pct, (int, float)):
                raise ValueError(f"gp_rel_std_pct must be a finite number or None, got {gp_rel_std_pct!r}")
            gp_val = float(gp_rel_std_pct)
            if not math.isfinite(gp_val) or gp_val < 0.0 or gp_val > gp_lim:
                gp_bad = True
                reasons.append(
                    f"GP UQ rejected: sigma_GP={gp_val:.3f}% > limit {gp_lim:.3f}% (EQ-08-06 / #048 Alg.1)"
                )

        fallback = ood.fallback_to_physics or gp_bad
        if not reasons:
            reasons.append(
                f"Surrogate trusted: d_M={ood.distance:.4f} <= {self._threshold:.4f}"
                + (f", sigma_GP={float(gp_rel_std_pct):.3f}% <= {gp_lim:.3f}%" if gp_rel_std_pct is not None else "")
            )
        return SurrogateTrustDecision(
            trusted=not fallback,
            fallback_to_physics=fallback,
            mahalanobis_dist=ood.distance,
            mahalanobis_threshold=self._threshold,
            gp_rel_std_pct=None if gp_rel_std_pct is None else float(gp_rel_std_pct),
            gp_threshold_pct=gp_lim,
            reasons=tuple(reasons),
        )

    def to_summary_dict(self) -> Mapping[str, object]:
        """Export lightweight telemetry summary (zero raw training data upload)."""
        self._ensure_fitted()
        return {
            "n_samples": self._n_samples,
            "n_features": self._n_features,
            "feature_names": list(self._feature_names),
            "threshold": self._threshold,
            "condition_number": round(self._condition_number, 3),
        }
