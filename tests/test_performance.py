"""Tests for VDOT / Riegel / Critical Velocity math."""
from __future__ import annotations

import pytest

from claudevgarmin.analysis.performance import (
    critical_velocity,
    max_hr_tanaka,
    riegel_predict,
    vdot_from_race,
    vdot_training_paces,
)


def test_vdot_5k_20min_is_around_50():
    """Classic anchor: 5K in 20:00 should give VDOT ≈ 50."""
    vdot = vdot_from_race(5000, 20 * 60)
    assert 48 < vdot < 52


def test_vdot_marathon_3h00_is_around_54():
    """Marathon 3:00 → VDOT ≈ 54 per Daniels tables."""
    vdot = vdot_from_race(42195, 3 * 3600)
    assert 52 < vdot < 56


def test_vdot_rejects_bad_input():
    with pytest.raises(ValueError):
        vdot_from_race(0, 600)
    with pytest.raises(ValueError):
        vdot_from_race(5000, 0)


def test_riegel_5k_to_10k_doubles_roughly():
    """5K 20min → 10K should be in the 41–43 min range (Riegel r=1.06)."""
    pred = riegel_predict(5000, 1200, 10000)
    assert 2450 < pred < 2600


def test_riegel_5k_to_marathon_sanity():
    """5K 20min → marathon should be around 3:10."""
    pred = riegel_predict(5000, 1200, 42195)
    # 3:10 ≈ 11400s
    assert 10_500 < pred < 12_500


def test_training_paces_order():
    """Paces should strictly increase in speed (decrease in s/km):
    easy > marathon > threshold > interval > repetition (as slower→faster)."""
    paces = vdot_training_paces(50.0)
    assert paces.easy > paces.marathon > paces.threshold > paces.interval > paces.repetition


def test_training_paces_vdot_50_threshold_near_4_minute_km():
    """VDOT 50 → threshold pace ≈ 4:04/km per Daniels."""
    paces = vdot_training_paces(50.0)
    # 4:04 = 244s; allow ±15s tolerance
    assert 225 < paces.threshold < 260


def test_critical_velocity_basic():
    """3K in 10:30, 5K in 18:00 — CV should be a plausible running speed."""
    cv, dprime = critical_velocity(3000, 630, 5000, 1080)
    assert 2.0 < cv < 7.0  # m/s
    assert 0 < dprime < 500  # m


def test_max_hr_tanaka_matches_formula():
    assert max_hr_tanaka(30) == round(208 - 0.7 * 30)
    assert max_hr_tanaka(50) == round(208 - 0.7 * 50)
