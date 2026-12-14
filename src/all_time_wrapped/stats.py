"""How often does each 'number of Wrapped years' occur, compared with Poisson fits."""

from __future__ import annotations

import math

import pandas as pd


def _pmf(k: int, lam: float) -> float:
    if lam <= 0:
        return 1.0 if k == 0 else 0.0
    return math.exp(-lam + k * math.log(lam) - math.lgamma(k + 1))


def zero_truncated_lambda(mean: float, iterations: int = 500) -> float:
    """Solves lam / (1 - e^-lam) = mean by fixed-point iteration (mean > 1 required)."""
    if mean <= 1.0:
        return 0.0
    lam = mean
    for _ in range(iterations):
        new = mean * (1 - math.exp(-lam))
        if abs(new - lam) < 1e-12:
            break
        lam = new
    return lam


def frequency_distribution(counts: pd.Series, k_max: int) -> tuple[pd.DataFrame, dict]:
    """Observed number of songs per k (= years in Wrapped) and expected counts.

    Songs with 0 appearances are never observed, so both fits are conditioned on k >= 1:
    a Poisson with lambda = sample mean, and a zero-truncated Poisson whose lambda is
    chosen so that its mean equals the sample mean.
    """
    counts = pd.Series(counts).astype(int)
    n = int(len(counts))
    mean = float(counts.mean()) if n else 0.0
    lam_ztp = zero_truncated_lambda(mean)
    ks = list(range(1, max(k_max, int(counts.max()) if n else 1) + 1))
    observed = counts.value_counts()
    p0 = _pmf(0, mean)
    rows = []
    for k in ks:
        rows.append(
            {
                "k": k,
                "observed": int(observed.get(k, 0)),
                "poisson": n * _pmf(k, mean) / (1 - p0) if mean > 0 else 0.0,
                "zt_poisson": n * _pmf(k, lam_ztp) / (1 - math.exp(-lam_ztp)) if lam_ztp > 0 else 0.0,
            }
        )
    df = pd.DataFrame(rows)
    var = float(counts.var(ddof=0)) if n else 0.0
    zt_var = 0.0
    if lam_ztp > 0:
        zt_var = lam_ztp * (1 + lam_ztp) / (1 - math.exp(-lam_ztp)) - mean**2
    info = {
        "n_songs": n,
        "mean": mean,
        "variance": var,
        "lambda_poisson": mean,
        "lambda_zt_poisson": lam_ztp,
        "zt_poisson_variance": zt_var,
        # > 1 means more spread than a (zero-truncated) Poisson allows: over-dispersion
        "dispersion_ratio": var / zt_var if zt_var > 0 else None,  # None: not enough repeats to say
    }
    return df, info
