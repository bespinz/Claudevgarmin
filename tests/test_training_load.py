"""Tests for training-load math."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest

from claudevgarmin.analysis.training_load import (
    acute_chronic_ratio,
    banister_load,
    estimate_trimp,
    monotony_and_strain,
    pmc_from_activities,
)


def test_trimp_zero_duration_is_zero():
    assert estimate_trimp(0, 150, 55, 190) == 0.0


def test_trimp_missing_hr_falls_back_to_duration():
    # Should be duration_min * 0.5 fallback
    assert estimate_trimp(60, None, 55, 190) == pytest.approx(30.0)


def test_trimp_monotonic_in_hr():
    low = estimate_trimp(60, 120, 55, 190)
    high = estimate_trimp(60, 170, 55, 190)
    assert high > low > 0


def test_trimp_female_formula_differs():
    male = estimate_trimp(60, 150, 55, 190, sex="male")
    female = estimate_trimp(60, 150, 55, 190, sex="female")
    assert male != female


def test_banister_load_empty_series():
    empty = pd.Series(dtype=float)
    pmc = banister_load(empty)
    assert pmc.empty


def test_banister_load_converges_to_input():
    # Feed constant 100 TSS/day for 500 days — CTL & ATL should both
    # approach 100 and TSB should approach 0. CTL's tau is 42d so it
    # converges noticeably slower than ATL; we use a loose tolerance.
    idx = pd.date_range("2024-01-01", periods=500, freq="D")
    loads = pd.Series([100.0] * len(idx), index=idx)
    pmc = banister_load(loads)
    assert pmc.iloc[-1]["ctl"] == pytest.approx(100.0, abs=0.1)
    assert pmc.iloc[-1]["atl"] == pytest.approx(100.0, abs=0.1)
    assert pmc.iloc[-1]["tsb"] == pytest.approx(0.0, abs=0.1)


def test_banister_load_rest_day_tsb_positive():
    # Load for 60 days, then 14 days rest — TSB should become positive.
    idx = pd.date_range("2024-01-01", periods=74, freq="D")
    loads = [80.0] * 60 + [0.0] * 14
    pmc = banister_load(pd.Series(loads, index=idx))
    assert pmc.iloc[-1]["tsb"] > 0
    # And fitness should have decayed below the steady-state peak.
    assert pmc.iloc[-1]["ctl"] < 80.0


def test_acwr_basic():
    # After a long plateau of constant load both CTL and ATL approach
    # the input level, so ACWR ≈ 1. With tau_ctl=42 the CTL is still
    # catching up at 100 days, so we allow a looser tolerance.
    idx = pd.date_range("2024-01-01", periods=200, freq="D")
    loads = pd.Series([50.0] * len(idx), index=idx)
    pmc = banister_load(loads)
    ratio = acute_chronic_ratio(pmc)
    assert ratio is not None
    assert 0.95 < ratio < 1.05


def test_monotony_constant_load_is_infinite_or_zero_std():
    idx = pd.date_range("2024-01-01", periods=7, freq="D")
    loads = pd.Series([60.0] * 7, index=idx)
    result = monotony_and_strain(loads)
    assert result["monotony"] == 0.0  # zero std → undefined, we return 0


def test_pmc_from_activities_single_run():
    act_df = pd.DataFrame(
        {
            "activity_id": ["a1"],
            "start_time": [datetime(2024, 6, 1, tzinfo=timezone.utc)],
            "total_elapsed_time_s": [3600],
            "avg_heart_rate": [150],
        }
    )
    pmc = pmc_from_activities(
        act_df, resting_hr=55, max_hr=190, sex="male"
    )
    assert not pmc.empty
    # Single workout → CTL and ATL > 0 on that day
    first = pmc.iloc[0]
    assert first["atl"] > 0
    assert first["ctl"] > 0
