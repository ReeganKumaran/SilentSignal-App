"""Alert-level metrics shared by train.py (threshold choice) and evaluate.py (METRICS.md).

Alerts are simulated the way the live system fires them: score above the threshold
continuously for `sustain_s` seconds; re-armed once the score drops below the threshold.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

EPISODE_MIN_S = 10       # a pain episode must last this long to count
EPISODE_GAP_S = 2        # gaps up to this long do not split an episode
GRACE_AFTER_S = 30       # alerts this soon after an episode ends are not false alarms


def simulate_alerts(ts: np.ndarray, scores: np.ndarray, threshold: float, sustain_s: float) -> list[float]:
    alerts, above_since, armed = [], None, True
    for t, s in zip(ts, scores):
        if s >= threshold:
            if above_since is None:
                above_since = t
            if armed and t - above_since >= sustain_s:
                alerts.append(float(t))
                armed = False
        else:
            above_since, armed = None, True
    return alerts


def pain_episodes(ts: np.ndarray, labels: np.ndarray) -> list[tuple[float, float]]:
    eps, start, last = [], None, None
    for t, y in zip(ts, labels):
        if y >= 1:
            if start is None or (last is not None and t - last > EPISODE_GAP_S):
                if start is not None and last - start >= EPISODE_MIN_S:
                    eps.append((start, last))
                start = t
            last = t
    if start is not None and last - start >= EPISODE_MIN_S:
        eps.append((start, last))
    return eps


def session_alert_stats(ts, labels, scores, threshold, sustain_s) -> dict:
    ts, labels, scores = np.asarray(ts, float), np.asarray(labels), np.asarray(scores, float)
    alerts = simulate_alerts(ts, scores, threshold, sustain_s)
    eps = pain_episodes(ts, labels)
    detected, latencies, tp_alerts = 0, [], set()
    for a, b in eps:
        hits = [x for x in alerts if a <= x <= b + GRACE_AFTER_S]
        if hits:
            detected += 1
            latencies.append(hits[0] - a)
            tp_alerts.update(hits)
    # false alarms: alerts not explained by any episode
    fa = [x for x in alerts if x not in tp_alerts]
    calm_s = float((labels == 0).sum())  # 1 frame per second
    return {"alerts": len(alerts), "episodes": len(eps), "detected": detected, "false_alarms": len(fa),
            "calm_s": calm_s, "latencies": latencies, "tp_alerts": len(tp_alerts)}


def aggregate(df: pd.DataFrame, score_col: str, threshold: float, sustain_s: float,
              by: str | None = None) -> pd.DataFrame | dict:
    """df needs columns session, t, label, <score_col> (and `by` if grouping)."""
    def one(sub: pd.DataFrame) -> dict:
        tot = {"alerts": 0, "episodes": 0, "detected": 0, "false_alarms": 0, "calm_s": 0.0, "latencies": [], "tp_alerts": 0}
        for _, s in sub.sort_values("t").groupby("session"):
            r = session_alert_stats(s["t"].values, s["label"].values, s[score_col].values, threshold, sustain_s)
            for k in tot:
                tot[k] = tot[k] + r[k]
        calm_h = tot["calm_s"] / 3600
        return {
            "episodes": tot["episodes"],
            "recall": tot["detected"] / tot["episodes"] if tot["episodes"] else float("nan"),
            "precision": tot["tp_alerts"] / tot["alerts"] if tot["alerts"] else float("nan"),
            "false_alarms": tot["false_alarms"],
            "calm_hours": calm_h,
            "fa_per_hour": tot["false_alarms"] / calm_h if calm_h > 0 else float("nan"),
            "latency_median_s": float(np.median(tot["latencies"])) if tot["latencies"] else float("nan"),
            "latency_max_s": float(np.max(tot["latencies"])) if tot["latencies"] else float("nan"),
        }

    if by is None:
        return one(df)
    return pd.DataFrame({k: one(g) for k, g in df.groupby(by)}).T


def choose_threshold(df: pd.DataFrame, score_col: str, sustain_s: float, max_fa_per_hour: float = 1.0) -> tuple[float, dict]:
    """Highest recall with <= max_fa_per_hour false alarms on calm data; ties -> higher threshold."""
    best_t, best = None, None
    for thr in np.round(np.arange(0.05, 0.96, 0.01), 2):
        r = aggregate(df, score_col, float(thr), sustain_s)
        fa = r["fa_per_hour"]
        if not (fa == fa) or fa > max_fa_per_hour:  # NaN (no calm data) or too many
            continue
        rec = r["recall"] if r["recall"] == r["recall"] else 0.0
        if best is None or rec > best["recall_v"] or (rec == best["recall_v"] and thr > best_t):
            best_t, best = float(thr), dict(r, recall_v=rec)
    if best is None:  # nothing meets the FA budget: be conservative
        best_t = 0.95
        best = dict(aggregate(df, score_col, best_t, sustain_s), recall_v=0.0)
    best.pop("recall_v", None)
    return best_t, best
