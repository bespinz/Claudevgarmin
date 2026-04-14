"""Recovery & readiness signals.

These are the differentiator vs. Garmin: we want Claude to
*reason* about recovery, not just read a "body battery" score.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class RecoveryTrend:
    as_of: pd.Timestamp
    hrv_7d_mean: float | None
    hrv_28d_mean: float | None
    hrv_z: float | None  # 7d vs 28d baseline, in std devs
    rhr_7d_mean: float | None
    rhr_28d_mean: float | None
    sleep_7d_mean: float | None
    body_battery_7d_mean: float | None
    readiness_score: float  # 0–100, our own composite
    flags: list[str]  # human-readable concerns

    def to_dict(self) -> dict:
        return {
            "as_of": self.as_of.isoformat(),
            "hrv_7d_mean": self.hrv_7d_mean,
            "hrv_28d_mean": self.hrv_28d_mean,
            "hrv_z": self.hrv_z,
            "rhr_7d_mean": self.rhr_7d_mean,
            "rhr_28d_mean": self.rhr_28d_mean,
            "sleep_7d_mean": self.sleep_7d_mean,
            "body_battery_7d_mean": self.body_battery_7d_mean,
            "readiness_score": self.readiness_score,
            "flags": self.flags,
        }


def _mean(series: pd.Series) -> float | None:
    series = series.dropna()
    if series.empty:
        return None
    return float(series.mean())


def _std(series: pd.Series) -> float | None:
    series = series.dropna()
    if len(series) < 2:
        return None
    return float(series.std())


def recovery_trend(wellness: pd.DataFrame) -> RecoveryTrend:
    """Compute a readiness trend from a wellness DataFrame.

    Expected columns: ``day``, ``hrv_rmssd``, ``resting_hr``,
    ``sleep_score``, ``body_battery_max``. Missing columns are tolerated.
    """
    if wellness.empty:
        return RecoveryTrend(
            as_of=pd.Timestamp.now(tz="UTC"),
            hrv_7d_mean=None,
            hrv_28d_mean=None,
            hrv_z=None,
            rhr_7d_mean=None,
            rhr_28d_mean=None,
            sleep_7d_mean=None,
            body_battery_7d_mean=None,
            readiness_score=50.0,
            flags=["no wellness data"],
        )

    w = wellness.sort_values("day").copy()
    w["day"] = pd.to_datetime(w["day"])
    w = w.set_index("day")

    tail7 = w.tail(7)
    tail28 = w.tail(28)

    hrv_7d = _mean(tail7.get("hrv_rmssd", pd.Series(dtype=float)))
    hrv_28d = _mean(tail28.get("hrv_rmssd", pd.Series(dtype=float)))
    hrv_std = _std(tail28.get("hrv_rmssd", pd.Series(dtype=float)))
    hrv_z: float | None = None
    if hrv_7d is not None and hrv_28d is not None and hrv_std:
        hrv_z = (hrv_7d - hrv_28d) / hrv_std

    rhr_7d = _mean(tail7.get("resting_hr", pd.Series(dtype=float)))
    rhr_28d = _mean(tail28.get("resting_hr", pd.Series(dtype=float)))
    sleep_7d = _mean(tail7.get("sleep_score", pd.Series(dtype=float)))
    bb_7d = _mean(tail7.get("body_battery_max", pd.Series(dtype=float)))

    # Readiness composite: start at 70, adjust based on signals.
    score = 70.0
    flags: list[str] = []

    if hrv_z is not None:
        score += np.clip(hrv_z * 10, -20, 15)
        if hrv_z < -1.0:
            flags.append("HRV suppressed >1 SD below baseline")

    if rhr_7d is not None and rhr_28d is not None:
        delta = rhr_7d - rhr_28d
        score -= np.clip(delta * 2, -10, 15)
        if delta > 5:
            flags.append(f"7d RHR elevated by {delta:.1f} bpm")

    if sleep_7d is not None:
        if sleep_7d < 60:
            score -= 10
            flags.append(f"sleep score low (7d avg {sleep_7d:.0f})")
        elif sleep_7d > 85:
            score += 5

    if bb_7d is not None and bb_7d < 50:
        flags.append(f"body battery trending low (7d max avg {bb_7d:.0f})")

    score = float(np.clip(score, 0, 100))

    return RecoveryTrend(
        as_of=pd.Timestamp(w.index.max()),
        hrv_7d_mean=hrv_7d,
        hrv_28d_mean=hrv_28d,
        hrv_z=hrv_z,
        rhr_7d_mean=rhr_7d,
        rhr_28d_mean=rhr_28d,
        sleep_7d_mean=sleep_7d,
        body_battery_7d_mean=bb_7d,
        readiness_score=score,
        flags=flags,
    )
