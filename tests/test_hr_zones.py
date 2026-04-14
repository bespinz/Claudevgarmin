"""Tests for HR / power zones."""
from __future__ import annotations

import pandas as pd

from claudevgarmin.analysis.hr_zones import (
    friel_run_zones,
    polarization_index,
    power_zones_coggan,
    zone_distribution,
)


def test_friel_zones_count_and_order():
    zones = friel_run_zones(165)
    assert len(zones) == 7
    # Zones must be strictly increasing.
    for a, b in zip(zones, zones[1:], strict=False):
        assert b.low > a.low


def test_friel_lthr_boundary_in_z5a():
    """LTHR should land in Z5a (100–102% LTHR)."""
    zones = friel_run_zones(165)
    z5a = next(z for z in zones if "Z5a" in z.name)
    assert z5a.low <= 165 <= z5a.high


def test_coggan_power_zones_count():
    zones = power_zones_coggan(250)
    assert len(zones) == 7
    threshold = next(z for z in zones if "Threshold" in z.name)
    assert threshold.low <= 250 <= threshold.high


def test_zone_distribution_simple():
    zones = friel_run_zones(160)
    # 3 easy samples + 1 threshold sample.
    samples = pd.Series([110, 115, 120, 165])
    dist = zone_distribution(samples, zones)
    assert dist["seconds"].sum() == 4
    z1_sec = dist.loc[dist["zone"] == 1, "seconds"].iloc[0]
    assert z1_sec >= 3


def test_polarization_index_returns_none_when_empty():
    assert polarization_index(pd.DataFrame()) is None
