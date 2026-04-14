"""Tests for recovery trend analysis."""
from __future__ import annotations

import pandas as pd

from claudevgarmin.analysis.recovery import recovery_trend


def _wellness(days: int, hrv: float, rhr: int, sleep: float) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "day": pd.date_range("2024-06-01", periods=days, freq="D"),
            "hrv_rmssd": [hrv] * days,
            "resting_hr": [rhr] * days,
            "sleep_score": [sleep] * days,
            "body_battery_max": [80] * days,
        }
    )


def test_empty_wellness_returns_default():
    rt = recovery_trend(pd.DataFrame())
    assert rt.readiness_score == 50.0
    assert "no wellness data" in rt.flags


def test_healthy_stable_bumps_readiness():
    df = _wellness(28, hrv=70, rhr=52, sleep=85)
    rt = recovery_trend(df)
    assert rt.readiness_score >= 70
    assert rt.hrv_7d_mean == 70.0


def test_rhr_elevation_flags_and_drops_score():
    # 21 days normal, then 7 days with RHR elevated by 8 bpm.
    df = _wellness(21, hrv=70, rhr=52, sleep=80)
    tail = _wellness(7, hrv=70, rhr=60, sleep=80)
    tail["day"] = pd.date_range(df["day"].iloc[-1] + pd.Timedelta(days=1), periods=7, freq="D")
    combined = pd.concat([df, tail], ignore_index=True)
    rt = recovery_trend(combined)
    assert any("RHR elevated" in f for f in rt.flags)


def test_low_sleep_penalises_score():
    df = _wellness(14, hrv=65, rhr=55, sleep=45)
    rt = recovery_trend(df)
    assert rt.readiness_score < 70
    assert any("sleep score low" in f for f in rt.flags)
