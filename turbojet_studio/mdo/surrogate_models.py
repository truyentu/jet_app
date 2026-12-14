"""Subsystem 08 — Multi-Fidelity Surrogates, Active Learning, PINN/Generative Metrics & RAG Reliability.

Implements the exact mathematical formulations locked in
`docs/software_specs/schemas/08_software_arch_llm_mdo.yaml` (`EQ-08-03..EQ-08-07`,
`EQ-08-10..EQ-08-12`, `EQ-08-14`) verified directly against 180 DPI PNG renders of original PDFs:
  - EQ-08-03 (#050 Eqs. 1-4 p.3): Ordinary Kriging & Auto-Regressive Co-Kriging (y_H = rho*y_L + Z_d).
  - EQ-08-04 (#050 Eqs. 5-6 & Fig. 2 p.3): MSFO DBSCAN high-density clustering, reciprocal-variance
    ensemble prediction (y_EMFS, s_EMFS) & Max Expected Improvement EI(x).
  - EQ-08-05 (#112 Eqs. 7-9 p.4): PRESS-based Weighted Multi-Surrogate Average (PBA) with xi=0.05, kappa=-1.
  - EQ-08-06 (#048 Alg. 1 p.3): Online ActiveCompDesign GP uncertainty + Mahalanobis OOD deterministic oracle fallback.
  - EQ-08-07 (#115 Fig. 9 p.14): Two-stage Active Learning (Stage 1: nearest-neighbor diversity Top-50;
    Stage 2: physics/PINN residual loss Top-10).
  - EQ-08-10 (#049 Eqs. 13-14 p.8): PINN frozen-field vs full adjoint total sensitivity (dJ/dq = J_q + J_theta*dtheta*/dq)
    and relative surface pressure error E_p,s / E_bar_p.
  - EQ-08-11 (#046 Eq. 17 p.13 & #051 Eq. 12 p.7): Generative Diffusion relative RMSE (RMSE_PR, RMSE_eta)
    and cINN exact conditional change-of-variables log-likelihood.
  - EQ-08-12 (#052 Eqs. 3-7 p.6): RL-CRN LBO temperature reward R_t = exp(-|T_t - T_c|/100) - 1,
    TD critic loss L_V, total actor-critic loss L_total & blowout criterion T_max < T_c.
  - EQ-08-14 (#078 Sec. 4.3 & Fig. 15 p.24): Inter-rater Cohen's kappa = (p_0 - p_e) / (1 - p_e).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np

from turbojet_studio.mdo.ood_mahalanobis import MahalanobisOODGuard


# ---------------------------------------------------------------------------
# Standard Normal PDF / CDF Helpers (exact via math.erf, zero scipy dependency)
# ---------------------------------------------------------------------------
def _norm_pdf(u: float) -> float:
    return math.exp(-0.5 * u * u) / math.sqrt(2.0 * math.pi)


def _norm_cdf(u: float) -> float:
    return 0.5 * (1.0 + math.erf(u / math.sqrt(2.0)))


def _gaussian_corr_matrix(X1: np.ndarray, X2: np.ndarray, theta: np.ndarray) -> np.ndarray:
    """Anisotropic Gaussian correlation matrix R_ij = exp(-sum_k theta_k * (x1_ik - x2_jk)^2)."""
    diff = X1[:, None, :] - X2[None, :, :]
    sq_dist = np.sum(theta[None, None, :] * (diff ** 2), axis=2)
    return np.exp(-sq_dist)


# ---------------------------------------------------------------------------
# EQ-08-03: Ordinary Kriging & Auto-Regressive Co-Kriging (#050 Eqs. 1-4 p.3)
# ---------------------------------------------------------------------------
class KrigingSurrogate:
    """Ordinary Kriging predictor y_hat(x) = mu_hat + r^T R^-1 (y - 1*mu_hat) (#050 Eqs. 1-2 p.3)."""

    def __init__(self, theta: float | Sequence[float] = 1.0, nugget: float = 1e-8) -> None:
        self._theta_init = theta
        self._nugget = float(nugget)
        self._X: Optional[np.ndarray] = None
        self._y: Optional[np.ndarray] = None
        self._theta: Optional[np.ndarray] = None
        self._R_inv: Optional[np.ndarray] = None
        self._mu_hat: float = 0.0
        self._sigma2: float = 0.0
        self._alpha: Optional[np.ndarray] = None
        self._one_Rinv_one: float = 1.0

    def fit(self, X: np.ndarray, y: np.ndarray) -> "KrigingSurrogate":
        X_arr = np.atleast_2d(np.asarray(X, dtype=np.float64))
        y_arr = np.asarray(y, dtype=np.float64).reshape(-1)
        n, d = X_arr.shape
        if y_arr.shape[0] != n or n < 2:
            raise ValueError("Kriging requires at least 2 matching (X, y) samples")
        if np.ndim(self._theta_init) == 0:
            theta = np.full(d, float(self._theta_init), dtype=np.float64)
        else:
            theta = np.asarray(self._theta_init, dtype=np.float64).reshape(d)

        R = _gaussian_corr_matrix(X_arr, X_arr, theta) + self._nugget * np.eye(n)
        R_inv = np.linalg.pinv(R)
        ones = np.ones(n, dtype=np.float64)
        one_Rinv_one = float(ones @ R_inv @ ones)
        mu_hat = float((ones @ R_inv @ y_arr) / max(1e-15, one_Rinv_one))
        resid = y_arr - mu_hat * ones
        alpha = R_inv @ resid
        sigma2 = max(1e-15, float((resid @ alpha) / n))

        self._X = X_arr
        self._y = y_arr
        self._theta = theta
        self._R_inv = R_inv
        self._mu_hat = mu_hat
        self._sigma2 = sigma2
        self._alpha = alpha
        self._one_Rinv_one = max(1e-15, one_Rinv_one)
        return self

    def predict(self, x: np.ndarray) -> Tuple[float, float]:
        """Return (y_hat, std_s) at single query point x."""
        if self._X is None or self._theta is None or self._R_inv is None or self._alpha is None:
            raise RuntimeError("KrigingSurrogate must be fitted before predict()")
        xq = np.asarray(x, dtype=np.float64).reshape(1, -1)
        r = _gaussian_corr_matrix(self._X, xq, self._theta).reshape(-1)
        y_hat = self._mu_hat + float(r @ self._alpha)
        ones = np.ones(self._X.shape[0], dtype=np.float64)
        u_term = 1.0 - float(ones @ self._R_inv @ r)
        var_factor = max(0.0, 1.0 - float(r @ self._R_inv @ r) + (u_term * u_term) / self._one_Rinv_one)
        std_s = math.sqrt(max(0.0, self._sigma2 * var_factor))
        return y_hat, std_s


class AutoRegressiveCoKriging:
    """Auto-regressive multi-fidelity Co-Kriging: y_H(x) = rho * y_L(x) + Z_d(x) (#050 Eqs. 3-4 p.3)."""

    def __init__(self, theta_L: float = 1.0, theta_d: float = 1.0, nugget: float = 1e-8) -> None:
        self._lf_model = KrigingSurrogate(theta=theta_L, nugget=nugget)
        self._diff_model = KrigingSurrogate(theta=theta_d, nugget=nugget)
        self.rho: float = 1.0
        self.hf_lf_correlation_r: float = 0.0

    def fit(self, X_L: np.ndarray, y_L: np.ndarray, X_H: np.ndarray, y_H: np.ndarray) -> "AutoRegressiveCoKriging":
        X_L_arr = np.atleast_2d(np.asarray(X_L, dtype=np.float64))
        y_L_arr = np.asarray(y_L, dtype=np.float64).reshape(-1)
        X_H_arr = np.atleast_2d(np.asarray(X_H, dtype=np.float64))
        y_H_arr = np.asarray(y_H, dtype=np.float64).reshape(-1)
        if X_H_arr.shape[0] != y_H_arr.shape[0] or X_H_arr.shape[0] < 2:
            raise ValueError("Co-Kriging requires at least 2 matching (X_H, y_H) samples")
        if X_H_arr.shape[1] != X_L_arr.shape[1]:
            raise ValueError("X_L and X_H must have identical feature dimensionality")

        self._lf_model.fit(X_L_arr, y_L_arr)
        y_L_at_H = np.array([self._lf_model.predict(xh)[0] for xh in X_H_arr], dtype=np.float64)

        # Estimate Pearson correlation r & auto-regressive scale factor rho (#050 Eq. 3)
        y_L_c = y_L_at_H - float(np.mean(y_L_at_H))
        y_H_c = y_H_arr - float(np.mean(y_H_arr))
        var_L = float(y_L_c @ y_L_c) / max(1, len(y_L_c))
        var_H = float(y_H_c @ y_H_c) / max(1, len(y_H_c))
        std_L = math.sqrt(max(0.0, var_L))
        std_H = math.sqrt(max(0.0, var_H))
        if std_L > 1e-12 and std_H > 1e-12:
            self.hf_lf_correlation_r = float((y_L_c @ y_H_c) / (len(y_L_c) * std_L * std_H))
        else:
            self.hf_lf_correlation_r = 0.0

        # Centered OLS slope rho = cov(y_L, y_H) / var(y_L) so affine constant offsets
        # handled by Ordinary Kriging discrepancy Z_d(x) (#050 Eq. 3) never bias rho.
        cov_LH = float(y_L_c @ y_H_c) / max(1, len(y_L_c))
        self.rho = float(cov_LH / var_L) if std_L > 1e-12 else 1.0
        d_H = y_H_arr - self.rho * y_L_at_H
        self._diff_model.fit(X_H_arr, d_H)
        return self

    def predict(self, x: np.ndarray) -> Tuple[float, float]:
        """Return (y_H_hat, std_H) combining rho * y_L_hat(x) + Z_d_hat(x)."""
        y_l, s_l = self._lf_model.predict(x)
        y_d, s_d = self._diff_model.predict(x)
        y_h = self.rho * y_l + y_d
        s_h = math.sqrt((self.rho * s_l) ** 2 + s_d * s_d)
        return y_h, s_h


# ---------------------------------------------------------------------------
# EQ-08-04: MSFO DBSCAN Clustering, Ensemble Weighting & Expected Improvement (#050 Eqs. 5-6)
# ---------------------------------------------------------------------------
def msfo_dbscan_cluster_indices(X: np.ndarray, eps: float, min_pts: int = 4) -> Dict[str, Any]:
    """Pure-NumPy DBSCAN high-density cluster identification (#050 Fig. 1-2 p.3)."""
    X_arr = np.atleast_2d(np.asarray(X, dtype=np.float64))
    n = X_arr.shape[0]
    labels = np.full(n, -1, dtype=int)  # -1 = noise
    if n == 0:
        return {"labels": labels, "core_indices": [], "largest_cluster_indices": [], "cluster_condition_met": False}

    dists = np.linalg.norm(X_arr[:, None, :] - X_arr[None, :, :], axis=2)
    neighbors = [np.flatnonzero(dists[i] <= float(eps)) for i in range(n)]
    core_mask = np.array([len(nb) >= int(min_pts) for nb in neighbors], dtype=bool)

    cluster_id = 0
    for i in range(n):
        if labels[i] != -1 or not core_mask[i]:
            continue
        queue = [i]
        labels[i] = cluster_id
        while queue:
            cur = queue.pop(0)
            if core_mask[cur]:
                for nb in neighbors[cur]:
                    if labels[nb] == -1:
                        labels[nb] = cluster_id
                        queue.append(int(nb))
        cluster_id += 1

    largest: List[int] = []
    for cid in range(cluster_id):
        idx = np.flatnonzero(labels == cid).tolist()
        if len(idx) > len(largest):
            largest = idx

    return {
        "labels": labels,
        "core_indices": np.flatnonzero(core_mask).tolist(),
        "largest_cluster_indices": largest,
        "cluster_condition_met": len(largest) >= int(min_pts),
    }


def msfo_ensemble_predict(y_mfs: float, s_mfs: float, y_sfs: float, s_sfs: float) -> Tuple[float, float, float, float]:
    """Reciprocal-of-variance MSFO combination surrogate (y_EMFS, s_EMFS, p_G, p_L) (#050 Eq. 6 p.4 PNG)."""
    ym, sm, ys, ss = float(y_mfs), float(s_mfs), float(y_sfs), float(s_sfs)
    if not all(math.isfinite(v) for v in (ym, sm, ys, ss)) or sm < 0.0 or ss < 0.0:
        raise ValueError("MSFO ensemble inputs must be finite with non-negative standard deviations")
    v1 = max(1e-18, sm ** 2)
    v2 = max(1e-18, ss ** 2)
    w_mfs = v2 / (v1 + v2)
    w_sfs = v1 / (v1 + v2)
    # Exact #050 Eq. (6) p.4 PNG & YAML EQ-08-04 linear convex combination for both mean & std
    # (MFS and SFS share HF training samples and are NOT independent; linear s avoids underestimating EI!)
    y_emfs = w_mfs * ym + w_sfs * ys
    s_emfs = w_mfs * sm + w_sfs * ss
    return y_emfs, s_emfs, w_mfs, w_sfs


def expected_improvement(y_hat: float, s: float, f_min: float) -> float:
    """Exact Max Expected Improvement acquisition function EI(x) (#050 Eq. 5 p.3)."""
    yh, s_f, fm = float(y_hat), float(s), float(f_min)
    if not (math.isfinite(yh) and math.isfinite(s_f) and math.isfinite(fm)):
        raise ValueError("expected_improvement inputs (y_hat, s, f_min) must be finite")
    if s_f <= 0.0:
        return 0.0
    diff = fm - yh
    u = diff / s_f
    return max(0.0, diff * _norm_cdf(u) + s_f * _norm_pdf(u))


# ---------------------------------------------------------------------------
# EQ-08-05: PRESS-Based Weighted Multi-Surrogate Average (PBA) (#112 Eqs. 7-9 p.4)
# ---------------------------------------------------------------------------
def pba_multisurrogate_weights(
    gmse_values: Sequence[float],
    *,
    xi: float = 0.05,
    kappa: float = -1.0,
) -> Dict[str, Any]:
    """Exact Samad & Kim (#112 Eq. 8 p.4) PRESS-based averaging weights (xi=0.05, kappa=-1).

    Uses paper-verbatim normalized ratio w_i* = (E_i / E_avg + xi)^kappa, which is algebraically
    identical to (E_i + xi * E_avg)^kappa after normalization w_i = w_i* / sum(w_j*).
    """
    if not gmse_values:
        raise ValueError("gmse_values must be non-empty")
    if kappa >= 0.0 or not (0.0 < xi < 1.0):
        raise ValueError("PBA requires kappa < 0 and 0 < xi < 1 (#112 Eq. 8)")
    gmse = np.asarray(gmse_values, dtype=np.float64)
    if np.any(gmse < 0.0):
        raise ValueError("GMSE values must be non-negative")
    E = np.sqrt(gmse)
    E_avg = float(np.mean(E))
    if E_avg <= 1e-15:
        w = np.full(len(E), 1.0 / len(E), dtype=np.float64)
        return {"E_rmse": E.tolist(), "E_avg": E_avg, "weights": w.tolist()}
    w_star = (E / E_avg + float(xi)) ** float(kappa)
    w = w_star / float(np.sum(w_star))
    return {"E_rmse": E.tolist(), "E_avg": E_avg, "weights": w.tolist()}


def pba_predict(predictions: Sequence[float], weights: Sequence[float]) -> float:
    """Compute weighted multi-surrogate average F_wt_avg(x) = sum(w_i * F_hat_i(x)) (#112 Eq. 7)."""
    if len(predictions) != len(weights) or not predictions:
        raise ValueError("predictions and weights must have identical non-empty length")
    return float(sum(float(w) * float(p) for w, p in zip(weights, predictions)))


# ---------------------------------------------------------------------------
# EQ-08-06: Online ActiveCompDesign GP Uncertainty + OOD Oracle Fallback (#048 Alg. 1 p.3)
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class ActiveOracleEvalResult:
    value: float
    used_physics_oracle: bool
    gp_mean: float
    gp_rel_std_pct: float
    mahalanobis_dist: float
    fallback_reason: str


def active_learning_oracle_eval(
    x: np.ndarray,
    *,
    gp_predict_fn: Callable[[np.ndarray], Tuple[float, float]],
    ood_detector: MahalanobisOODGuard,
    physics_oracle_fn: Callable[[np.ndarray], float],
    u_b_pct: float = 5.0,
    d_m_max: float = 3.5,
) -> ActiveOracleEvalResult:
    """Online ActiveCompDesign oracle router (EQ-08-06, #048 Alg. 1 line 14 strict '<' + GATE-08-06 OOD)."""
    xq = np.asarray(x, dtype=np.float64).reshape(-1)
    mu_gp, std_gp = gp_predict_fn(xq)
    mu_f, std_f = float(mu_gp), float(std_gp)
    ood_res = ood_detector.evaluate(xq)
    d_m = float(ood_res.distance)

    if not (math.isfinite(mu_f) and math.isfinite(std_f) and math.isfinite(d_m)):
        y_phys = float(physics_oracle_fn(xq))
        return ActiveOracleEvalResult(
            value=y_phys,
            used_physics_oracle=True,
            gp_mean=mu_f,
            gp_rel_std_pct=float("inf"),
            mahalanobis_dist=d_m,
            fallback_reason="non_finite_surrogate_or_ood",
        )

    rel_std_pct = 100.0 * abs(std_f) / max(1e-9, abs(mu_f))

    # Strict '<' for GP uncertainty (#048 Alg. 1 line 14) and '<=' for Mahalanobis OOD (GATE-08-06)
    if (rel_std_pct < float(u_b_pct)) and (d_m <= float(d_m_max)):
        return ActiveOracleEvalResult(
            value=mu_f,
            used_physics_oracle=False,
            gp_mean=mu_f,
            gp_rel_std_pct=rel_std_pct,
            mahalanobis_dist=d_m,
            fallback_reason="surrogate_in_domain_confident",
        )

    reasons = []
    if rel_std_pct >= float(u_b_pct):
        reasons.append(f"gp_uq={rel_std_pct:.2f}%>={u_b_pct:.2f}%")
    if d_m > float(d_m_max):
        reasons.append(f"d_M={d_m:.2f}>{d_m_max:.2f}")
    y_phys = float(physics_oracle_fn(xq))
    return ActiveOracleEvalResult(
        value=y_phys,
        used_physics_oracle=True,
        gp_mean=mu_f,
        gp_rel_std_pct=rel_std_pct,
        mahalanobis_dist=d_m,
        fallback_reason=",".join(reasons),
    )


# ---------------------------------------------------------------------------
# EQ-08-07: Two-Stage Active Learning (KD-Tree Diversity Top-50 + Residual Top-10) (#115 Fig. 9 p.14)
# ---------------------------------------------------------------------------
def two_stage_active_learning_select(
    candidates: np.ndarray,
    existing_samples: np.ndarray,
    loss_eval_fn: Callable[[np.ndarray], float],
    *,
    n_coarse: int = 50,
    n_fine: int = 10,
) -> Dict[str, Any]:
    """Exact 2-stage Active Learning sample enrichment (#115 Fig. 9 p.14).

    Stage 1 (Coarse Screening): Compute nearest-neighbor distance to existing_samples and keep
      top `n_coarse` candidates with largest min-distances.
    Stage 2 (Fine Screening): Evaluate physics/PINN loss `[L_b, L_0]` on the coarse set and keep
      top `n_fine` candidates with largest losses for high-fidelity CFD labeling.
    """
    cand = np.atleast_2d(np.asarray(candidates, dtype=np.float64))
    exist = np.atleast_2d(np.asarray(existing_samples, dtype=np.float64))
    if cand.shape[1] != exist.shape[1]:
        raise ValueError("candidates and existing_samples must have identical feature dimensionality")

    # Exact Euclidean nearest-neighbor distance (equivalent to KD-tree query_ball/k=1)
    diff = cand[:, None, :] - exist[None, :, :]
    min_dists = np.min(np.linalg.norm(diff, axis=2), axis=1)

    k_coarse = min(int(n_coarse), cand.shape[0])
    # Descending sort by nearest-neighbor distance
    coarse_idx = np.argsort(-min_dists)[:k_coarse]

    coarse_losses = np.array([float(loss_eval_fn(cand[i])) for i in coarse_idx], dtype=np.float64)
    k_fine = min(int(n_fine), len(coarse_idx))
    fine_local_order = np.argsort(-coarse_losses)[:k_fine]
    fine_idx = coarse_idx[fine_local_order]

    return {
        "coarse_indices": coarse_idx.tolist(),
        "fine_indices": fine_idx.tolist(),
        "coarse_min_distances": min_dists[coarse_idx].tolist(),
        "fine_losses": coarse_losses[fine_local_order].tolist(),
    }


# ---------------------------------------------------------------------------
# EQ-08-10: PINN Frozen-Field vs Full Adjoint Sensitivity & Surface Pressure Error (#049 Eqs. 13-14 p.8)
# ---------------------------------------------------------------------------
def pinn_frozen_vs_full_adjoint_sensitivity(
    J_q: np.ndarray,
    J_theta: np.ndarray,
    dtheta_dq: np.ndarray,
) -> Dict[str, Any]:
    """Compare frozen-field partial derivative J_q vs full adjoint total sensitivity dJ/dq (#049 Eq. 13 p.8)."""
    jq = np.asarray(J_q, dtype=np.float64).reshape(-1)
    jt = np.asarray(J_theta, dtype=np.float64).reshape(-1)
    dtdq = np.atleast_2d(np.asarray(dtheta_dq, dtype=np.float64))
    indirect = jt @ dtdq
    total = jq + indirect
    rel_diff = float(np.linalg.norm(indirect) / max(1e-12, np.linalg.norm(total)))
    return {
        "frozen_field_J_q": jq.tolist(),
        "indirect_adjoint_term": indirect.tolist(),
        "full_adjoint_dJ_dq": total.tolist(),
        "relative_frozen_discrepancy": rel_diff,
    }


def pinn_surface_pressure_rel_error_pct(
    p_ps_pred: Sequence[float],
    p_ps_target: Sequence[float],
    p_ss_pred: Sequence[float],
    p_ss_target: Sequence[float],
    p_t_in: float,
) -> Dict[str, float]:
    """Exact PINN surface pressure RMSE normalized by p_t,in (#049 Eq. 14 p.8)."""
    pt = float(p_t_in)
    if not math.isfinite(pt) or pt <= 0.0:
        raise ValueError("p_t_in must be finite and strictly positive")
    ps_p = np.asarray(p_ps_pred, dtype=np.float64).reshape(-1)
    ps_t = np.asarray(p_ps_target, dtype=np.float64).reshape(-1)
    ss_p = np.asarray(p_ss_pred, dtype=np.float64).reshape(-1)
    ss_t = np.asarray(p_ss_target, dtype=np.float64).reshape(-1)
    if ps_p.size == 0 or ss_p.size == 0 or ps_p.shape != ps_t.shape or ss_p.shape != ss_t.shape:
        raise ValueError("PS and SS prediction/target pressure sequences must be non-empty with matching lengths")
    ps_err = (ps_p - ps_t) / pt
    ss_err = (ss_p - ss_t) / pt
    E_p_PS = 100.0 * float(np.sqrt(np.mean(ps_err ** 2)))
    E_p_SS = 100.0 * float(np.sqrt(np.mean(ss_err ** 2)))
    E_bar_p = 0.5 * (E_p_PS + E_p_SS)
    return {"E_p_PS_pct": E_p_PS, "E_p_SS_pct": E_p_SS, "E_bar_p_pct": E_bar_p}


# ---------------------------------------------------------------------------
# EQ-08-11: Diffusion Relative RMSE (#046 Eq. 17 p.13) & cINN Log-Likelihood (#051 Eq. 12 p.7)
# ---------------------------------------------------------------------------
def diffusion_relative_rmse(actual: Sequence[float], target: Sequence[float]) -> float:
    """Exact relative RMSE for generative diffusion validation (#046 Eq. 17 p.13)."""
    a = np.asarray(actual, dtype=np.float64)
    t = np.asarray(target, dtype=np.float64)
    if a.shape != t.shape or a.size == 0 or np.any(np.abs(t) <= 1e-15):
        raise ValueError("actual and target must have identical non-empty shape with non-zero targets")
    return float(np.sqrt(np.mean(((a - t) / t) ** 2)))


def cinn_conditional_log_likelihood(
    z_samples: np.ndarray,
    log_abs_det_jacobians: Sequence[float],
) -> float:
    """Exact cINN conditional log-likelihood log p_theta(X | Y_tilde) (#051 Eq. 12 p.7)."""
    Z = np.atleast_2d(np.asarray(z_samples, dtype=np.float64))
    ladj = np.asarray(log_abs_det_jacobians, dtype=np.float64).reshape(-1)
    if Z.shape[0] != ladj.shape[0]:
        raise ValueError("z_samples rows and log_abs_det_jacobians length must match")
    d = Z.shape[1]
    # Standard isotropic Gaussian latent p(z) = (2*pi)^(-d/2) * exp(-0.5 * ||z||^2)
    log_pz = -0.5 * d * math.log(2.0 * math.pi) - 0.5 * np.sum(Z ** 2, axis=1)
    return float(np.sum(log_pz + ladj))


# ---------------------------------------------------------------------------
# EQ-08-12: RL-CRN LBO Reward, TD Loss & Blowout Criterion (#052 Eqs. 3-7 p.6)
# ---------------------------------------------------------------------------
def rl_crn_lbo_reward(T_t_K: float, T_c_K: float) -> float:
    """Exact RL-CRN temperature reward R_t = exp(-|T_t - T_c| / 100) - 1 (#052 Eq. 3 p.6)."""
    return math.exp(-abs(float(T_t_K) - float(T_c_K)) / 100.0) - 1.0


def rl_crn_td_and_total_loss(
    *,
    R_t: float,
    V_cur: float,
    V_next: float,
    J_actor: float = 0.0,
    L_entropy: float = 0.0,
    gamma: float = 0.99,
    lambda_V: float = 0.5,
    lambda_H: float = 0.01,
) -> Dict[str, float]:
    """Exact RL-CRN temporal-difference error & total actor-critic objective (#052 Eqs. 5-7 p.6)."""
    delta_t = float(R_t) + float(gamma) * float(V_next) - float(V_cur)
    L_V = delta_t * delta_t
    L_total = -float(J_actor) + float(lambda_V) * L_V - float(lambda_H) * float(L_entropy)
    return {"delta_t": delta_t, "L_V": L_V, "L_total": L_total}


def rl_crn_blowout_check(T_max_K: float, T_c_K: float) -> bool:
    """Exact RL-CRN blowout indicator: True iff T_max < T_c (#052 Sec. 2.2 p.6)."""
    return float(T_max_K) < float(T_c_K)


# ---------------------------------------------------------------------------
# EQ-08-14: Inter-Rater Reliability Cohen's Kappa (#078 Sec. 4.3 & Fig. 15 p.24)
# ---------------------------------------------------------------------------
def compute_cohens_kappa_from_rates(p_0: float, p_e: float) -> float:
    """Exact Cohen's kappa = (p_0 - p_e) / (1 - p_e) (#078 Sec. 4.3 p.24)."""
    if not (0.0 <= p_0 <= 1.0 and 0.0 <= p_e <= 1.0):
        raise ValueError("p_0 and p_e must lie in [0, 1]")
    if abs(1.0 - p_e) <= 1e-12:
        return 1.0 if abs(p_0 - 1.0) <= 1e-12 else 0.0
    return (float(p_0) - float(p_e)) / (1.0 - float(p_e))


def compute_cohens_kappa(y_pred: Sequence[Any], y_ref: Sequence[Any]) -> float:
    """Compute exact multi-class Cohen's kappa directly from predicted & reference labels (#078 p.24)."""
    if len(y_pred) != len(y_ref) or not y_pred:
        raise ValueError("y_pred and y_ref must be non-empty sequences of equal length")
    n = len(y_pred)
    labels = sorted(set(y_pred) | set(y_ref), key=str)
    p_0 = sum(1 for a, b in zip(y_pred, y_ref) if a == b) / n
    p_e = sum((sum(1 for a in y_pred if a == lbl) / n) * (sum(1 for b in y_ref if b == lbl) / n) for lbl in labels)
    return compute_cohens_kappa_from_rates(p_0, p_e)
