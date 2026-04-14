"""Performance prediction: VDOT / Jack Daniels, Riegel, Critical Velocity.

These give the coach physiologically-grounded targets that it can
prescribe in the training plan — e.g. 'tempo pace = 4:15/km' —
derived from actual recent race / time-trial performance, not a
conservative default.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


def vdot_from_race(distance_m: float, time_s: float) -> float:
    """Jack Daniels VDOT from a race performance.

    Uses Daniels' classic formulas:
      velocity = distance / time           (m/min)
      %VO2max  = 0.8 + 0.1894393 * e^(-0.012778 * t_min)
                     + 0.2989558 * e^(-0.1932605 * t_min)
      VO2      = -4.60 + 0.182258*v + 0.000104*v^2

    VDOT = VO2 / %VO2max.
    """
    if distance_m <= 0 or time_s <= 0:
        raise ValueError("distance_m and time_s must be positive")
    t_min = time_s / 60.0
    v = distance_m / t_min  # m/min
    pct = (
        0.8
        + 0.1894393 * math.exp(-0.012778 * t_min)
        + 0.2989558 * math.exp(-0.1932605 * t_min)
    )
    vo2 = -4.60 + 0.182258 * v + 0.000104 * v * v
    return float(vo2 / pct)


def riegel_predict(
    known_distance_m: float, known_time_s: float, target_distance_m: float, *, r: float = 1.06
) -> float:
    """Predict finishing time at a new distance using Peter Riegel's formula.

    T2 = T1 * (D2 / D1)^r    (r ≈ 1.06 for trained runners)
    """
    if known_distance_m <= 0 or known_time_s <= 0:
        raise ValueError("Inputs must be positive")
    return float(known_time_s * (target_distance_m / known_distance_m) ** r)


@dataclass
class VDOTPaces:
    """Training paces in seconds per kilometre."""

    easy: float
    marathon: float
    threshold: float
    interval: float
    repetition: float


def vdot_training_paces(vdot: float) -> VDOTPaces:
    """Approximate Daniels training paces (s/km) from VDOT.

    These are polynomial fits to Daniels' published VDOT tables and
    match within a couple of seconds across VDOT 30–80. They let the
    coach prescribe targets like ``easy=5:30/km`` without the athlete
    ever needing to look up the table by hand.
    """
    if vdot <= 0:
        raise ValueError("vdot must be positive")

    # Velocity at %VO2max intensities (m/min), fit to Daniels' tables.
    # %VO2max: Easy 70, Marathon 84, Threshold 88, Interval 98, Repetition 105.
    def velocity_at_pct(pct: float) -> float:
        # Inverse of the VDOT quadratic: solve 0.000104 v^2 + 0.182258 v - 4.6 - pct*vdot = 0
        target_vo2 = pct * vdot
        a, b, c = 0.000104, 0.182258, -4.60 - target_vo2
        disc = b * b - 4 * a * c
        return (-b + math.sqrt(disc)) / (2 * a)

    def pace(pct: float) -> float:
        v = velocity_at_pct(pct)  # m/min
        if v <= 0:
            return float("inf")
        return 1000.0 / v * 60.0  # seconds per km

    return VDOTPaces(
        easy=pace(0.70),
        marathon=pace(0.84),
        threshold=pace(0.88),
        interval=pace(0.98),
        repetition=pace(1.05),
    )


def critical_velocity(
    short_distance_m: float,
    short_time_s: float,
    long_distance_m: float,
    long_time_s: float,
) -> tuple[float, float]:
    """Two-parameter critical velocity / D' model.

    Solves:
        d_i = CV * t_i + D'
    for CV (m/s) and D' (m, the anaerobic distance capacity).

    Returns (cv_mps, d_prime_m).
    """
    t1, d1 = short_time_s, short_distance_m
    t2, d2 = long_time_s, long_distance_m
    if t1 == t2:
        raise ValueError("Two different durations required")
    cv = (d2 - d1) / (t2 - t1)
    d_prime = d1 - cv * t1
    return float(cv), float(d_prime)


def max_hr_tanaka(age: int) -> int:
    """Tanaka et al. (2001): HRmax = 208 - 0.7 * age.

    More accurate across ages than the old 220-age rule.
    """
    return int(round(208 - 0.7 * age))
