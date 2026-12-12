"""Bootstrap confidence intervals (seeded -> deterministic)."""
from __future__ import annotations

import numpy as np


def bootstrap_ci(values, stat=np.mean, iters: int = 2000, seed: int = 42, alpha: float = 0.05):
    v = np.asarray(values, dtype=float)
    if len(v) == 0:
        return (None, None)
    rng = np.random.default_rng(seed)
    samples = rng.choice(v, size=(iters, len(v)), replace=True)
    stats = np.apply_along_axis(stat, 1, samples)
    return float(np.quantile(stats, alpha / 2)), float(np.quantile(stats, 1 - alpha / 2))
