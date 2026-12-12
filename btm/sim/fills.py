"""Price sides for the two execution modes (Section 9.2).

MT5 bars are Bid. indicator mode: everything on Bid, no spread.
realistic mode: BUY enters Ask / exits Bid; SELL enters Bid / exits Ask.
"""
from __future__ import annotations

import numpy as np


def entry_fill(entry: float, sign: int, spread: float, mode: str) -> float:
    if mode == "realistic" and sign > 0:
        return entry + spread
    return entry


def exit_side_adj(sign: int, spread: np.ndarray, mode: str) -> np.ndarray:
    """Amount to add to Bid prices to get the exit-side price, per bar."""
    if mode == "realistic" and sign < 0:
        return spread
    return np.zeros_like(spread)
