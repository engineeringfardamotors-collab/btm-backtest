"""Cluster de-duplication (Section 8): same correlation group + same direction
within window_minutes of the cluster leader -> keep the leader, flag the rest.

Only signals that are otherwise eligible (passed earlier filters) take part,
so a rejected signal never becomes a leader.
"""
from __future__ import annotations

import pandas as pd

from btm.signals.loader import Signal

FILTERED_CLUSTER = "FILTERED_CLUSTER"


def cluster_signals(signals: list[Signal], cfg) -> dict[str, dict]:
    """Returns {signal_id: {cluster_id, cluster_leader_id, filtered}} for grouped signals."""
    if not cfg.get("filters.cluster.enabled", True):
        return {}
    win = pd.Timedelta(minutes=cfg.get("filters.cluster.window_minutes", 60))
    tf = cfg.get("time.base_tf_minutes", 5)
    out: dict[str, dict] = {}
    # chronological, ties broken by id for determinism
    ordered = sorted(signals, key=lambda s: (s.decision_time(tf), s.id))
    open_clusters: dict[tuple, tuple[str, pd.Timestamp, str]] = {}  # key -> (cluster_id, leader_time, leader_id)
    n = 0
    for s in ordered:
        group = cfg.correlation_group(s.symbol) or f"__{s.symbol}"
        key = (group, s.direction)
        dt = s.decision_time(tf)
        cur = open_clusters.get(key)
        if cur and dt - cur[1] <= win:
            out[s.id] = {"cluster_id": cur[0], "cluster_leader_id": cur[2], "filtered": True}
        else:
            n += 1
            cid = f"CL{n:05d}"
            open_clusters[key] = (cid, dt, s.id)
            out[s.id] = {"cluster_id": cid, "cluster_leader_id": s.id, "filtered": False}
    return out
