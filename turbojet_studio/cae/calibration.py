"""Explicit, instance-local CalibrationModel. Fit residuals of the analytical loss offsets."""
from dataclasses import dataclass, replace
from math import isfinite
import numpy as np
from ..mdo.ood_mahalanobis import MahalanobisOODGuard
from ..mdo.surrogate_models import KrigingSurrogate
from ..mdo.uq_conformal import SplitConformalUQ
from ..solvers.calibration_models import Analytical3DMarginCalibration, CalibrationSource


@dataclass(frozen=True, slots=True)
class CalibrationSample:
    sample_id: str
    features: tuple
    delta_eta_c_offset: float
    delta_eta_t_offset: float

    def __post_init__(self):
        object.__setattr__(self, "features", tuple(self.features))
        if not self.sample_id or not all(isfinite(x) for x in (
                *self.features, self.delta_eta_c_offset, self.delta_eta_t_offset)):
            raise ValueError("Invalid calibration sample")


@dataclass(frozen=True, slots=True)
class CalibrationRecord:
    version: str
    feature_names: tuple
    calibration_set: tuple
    holdout_validation_set: tuple
    uq_sample_ids: tuple
    mahalanobis_threshold: float
    conformal_radius_pts: tuple


class VersionedCalibrationStore:
    """Fit, activate and roll back explicitly. Benchmarks use neither fit nor UQ rows."""
    def __init__(self, feature_names, baseline=None):
        self.features = tuple(feature_names)
        if not self.features or len(set(self.features)) != len(self.features):
            raise ValueError("Expected unique features")
        self._base = baseline or Analytical3DMarginCalibration()
        self._versions = {}
        self._history = []
        self._benchmarks = []

    @property
    def records(self):
        return tuple(item[0] for item in self._versions.values())

    @property
    def identity(self):
        if self.active_version is None:
            return None
        from dataclasses import asdict
        from hashlib import sha256
        import json
        record = self._versions[self.active_version][0]
        payload = json.dumps(asdict(record), sort_keys=True, allow_nan=False)
        return {"version": record.version, "sha256": sha256(payload.encode()).hexdigest()}

    def fork(self):
        """Share fitted models, keep activation and benchmark history transactional."""
        other = type(self)(self.features, self._base)
        other._versions = self._versions.copy()
        other._history = self._history.copy()
        other._benchmarks = self._benchmarks.copy()
        return other

    @property
    def active_version(self):
        return self._history[-1] if self._history else None

    @property
    def benchmarks(self):
        return tuple(self._benchmarks)

    def register(self, version, *, calibration_set, holdout_validation_set):
        rows, holdout = tuple(calibration_set), tuple(holdout_validation_set)
        if not version or version in self._versions or not holdout or len(rows) < 11:
            raise ValueError("Need new version, >=11 calibration and independent holdout rows")
        samples = rows + holdout
        if (len({r.sample_id for r in samples}) != len(samples)
                or len({r.features for r in samples}) != len(samples)
                or any(len(r.features) != len(self.features) for r in samples)):
            raise ValueError("Overlapping IDs, repeated operating points or dimension mismatch")
        # Deterministic split. Reserve >=9 rows for 90% split-conformal calibration.
        perm = np.random.default_rng(6).permutation(len(rows))
        nq = max(9, len(rows)//4)
        train, uq = perm[nq:], perm[:nq]
        X, y = self._arrays(rows)
        guard = MahalanobisOODGuard().fit(X[train], feature_names=self.features)
        models, radii = [], []
        for target in y.T:
            model = KrigingSurrogate().fit(X[train], target[train])
            pred = [model.predict(x)[0] for x in X[uq]]
            interval = SplitConformalUQ(alpha=.1).calibrate(target[uq], pred)
            models.append(model)
            radii.append(100*interval.q_hat)
        record = CalibrationRecord(version, self.features, rows, holdout,
                                   tuple(rows[i].sample_id for i in uq), guard.threshold, tuple(radii))
        self._versions[version] = record, guard, models
        return record

    @staticmethod
    def _arrays(rows):
        return (np.array([r.features for r in rows], float),
                np.array([(r.delta_eta_c_offset, r.delta_eta_t_offset) for r in rows], float))

    def _predict(self, x):
        if self.active_version is None:
            return None
        record, guard, models = self._versions[self.active_version]
        if guard.evaluate(x).is_ood:
            return None
        return tuple(m.predict(x)[0] for m in models), max(record.conformal_radius_pts)

    def evaluate(self, values):
        base = self._base.evaluate(values)
        if self.active_version is None:
            return base
        correction = self._predict([values[k] for k in self.features])
        if correction is None:
            return replace(base, in_applicability_domain=False)
        (dc, dt), radius = correction
        return replace(base, source=CalibrationSource.CFD_CALIBRATED,
                       eta_c_offset=base.eta_c_offset+dc, eta_t_offset=base.eta_t_offset+dt,
                       uncertainty_eta_pts=radius,
                       terms=dict(base.terms, surrogate_delta_c=dc, surrogate_delta_t=dt))

    def _benchmark(self, record):
        x, truth = self._arrays(record.holdout_validation_set)
        results = [self._predict(row) for row in x]
        pred = np.array([r[0] if r else (0., 0.) for r in results])
        rmse = float(np.sqrt(np.mean((pred-truth)**2)))
        if not isfinite(rmse):
            raise ValueError("Invalid benchmark")
        self._benchmarks.append((self.active_version, record.version, rmse,
                                 sum(r is not None for r in results)))
        return rmse

    def apply(self, version):
        record = self._versions[version][0]
        self._history.append(version)
        try:
            return self._benchmark(record)
        except Exception:
            self._history.pop()
            raise

    def rollback(self):
        if not self._history:
            raise ValueError("No active calibration")
        previous = self._history.pop()
        return self._benchmark(self._versions[self.active_version or previous][0])
