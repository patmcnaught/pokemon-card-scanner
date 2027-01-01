import math
import numpy as np


def _errors(predicted, truth) -> np.ndarray:
    try:
        p = np.asarray(predicted, dtype=np.float64)
        t = np.asarray(truth, dtype=np.float64)
    except (TypeError, ValueError) as e:
        raise ValueError(f"values must be numeric: {e}") from None
    if p.ndim != 1 or t.ndim != 1 or p.size == 0 or p.shape != t.shape:
        raise ValueError("predicted and truth must be non-empty 1-D sequences of equal length")
    if not (np.isfinite(p).all() and np.isfinite(t).all()):
        raise ValueError("values must be finite")
    return p - t


def accuracy_report(predicted, truth) -> dict:
    err = _errors(predicted, truth)
    a = np.abs(err)
    return {"n": int(err.size), "mae": float(a.mean()), "rmse": float(math.sqrt(np.mean(err**2))),
            "median": float(np.median(a)), "p95": float(np.percentile(a, 95)), "max": float(a.max()),
            "bias": float(err.mean())}


def within_tolerance(predicted, truth, tol: float) -> float:
    tol = float(tol)
    if not math.isfinite(tol) or tol < 0:
        raise ValueError("tol must be finite and >= 0")
    return float(np.mean(np.abs(_errors(predicted, truth)) <= tol))
