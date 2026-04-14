"""Physiological & performance analysis — the 'sports science core'.

All functions take plain DataFrames / floats so they're trivial to unit
test without loading the storage layer.
"""
from claudevgarmin.analysis.hr_zones import (
    friel_run_zones,
    power_zones_coggan,
    zone_distribution,
)
from claudevgarmin.analysis.performance import (
    critical_velocity,
    riegel_predict,
    vdot_from_race,
    vdot_training_paces,
)
from claudevgarmin.analysis.recovery import recovery_trend
from claudevgarmin.analysis.training_load import (
    banister_load,
    estimate_trimp,
    pmc_from_activities,
)

__all__ = [
    "friel_run_zones",
    "power_zones_coggan",
    "zone_distribution",
    "critical_velocity",
    "riegel_predict",
    "vdot_from_race",
    "vdot_training_paces",
    "recovery_trend",
    "banister_load",
    "estimate_trimp",
    "pmc_from_activities",
]
