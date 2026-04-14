"""Heart rate + power zones.

Running: Friel 7-zone model anchored on LTHR (preferred over %HRmax
because LTHR-based zones better track actual metabolic thresholds).

Cycling power: Coggan 7-zone model anchored on FTP.

We also expose a zone_distribution() helper that lets the coach ask
"how much time did the athlete spend in Z2 last week?" — the polarized
vs. pyramidal distribution question is a *killer* differentiator vs.
Garmin, which just tells you aggregate load.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd


@dataclass
class Zone:
    number: int
    name: str
    low: int  # inclusive
    high: int  # inclusive


def friel_run_zones(lthr: int) -> list[Zone]:
    """Joe Friel 7-zone running model, %LTHR.

    Z1 <81% — recovery
    Z2 81–89% — aerobic
    Z3 90–93% — tempo
    Z4 94–99% — SubLT
    Z5a 100–102% — LT
    Z5b 103–106% — VO2
    Z5c 107%+ — anaerobic
    """
    pct = [
        (0, 0.81, "Z1 Recovery"),
        (0.81, 0.89, "Z2 Aerobic"),
        (0.89, 0.93, "Z3 Tempo"),
        (0.93, 0.99, "Z4 SubLT"),
        (0.99, 1.02, "Z5a LT"),
        (1.02, 1.06, "Z5b VO2"),
        (1.06, 2.00, "Z5c Anaerobic"),
    ]
    zones = []
    for i, (lo, hi, name) in enumerate(pct, start=1):
        zones.append(
            Zone(
                number=i,
                name=name,
                low=int(round(lo * lthr)) if lo > 0 else 0,
                high=int(round(hi * lthr)) - (1 if hi < 2.0 else 0),
            )
        )
    # Final zone open-ended
    zones[-1] = Zone(
        number=zones[-1].number,
        name=zones[-1].name,
        low=int(round(1.06 * lthr)),
        high=300,
    )
    return zones


def power_zones_coggan(ftp: int) -> list[Zone]:
    """Coggan 7-zone cycling power model."""
    pct = [
        (0.00, 0.55, "Z1 Active Recovery"),
        (0.56, 0.75, "Z2 Endurance"),
        (0.76, 0.90, "Z3 Tempo"),
        (0.91, 1.05, "Z4 Threshold"),
        (1.06, 1.20, "Z5 VO2max"),
        (1.21, 1.50, "Z6 Anaerobic"),
        (1.51, 3.00, "Z7 Neuromuscular"),
    ]
    zones = []
    for i, (lo, hi, name) in enumerate(pct, start=1):
        zones.append(
            Zone(
                number=i,
                name=name,
                low=int(round(lo * ftp)),
                high=int(round(hi * ftp)),
            )
        )
    return zones


def zone_distribution(
    values: pd.Series,
    zones: list[Zone],
    *,
    sample_seconds: int = 1,
) -> pd.DataFrame:
    """Time-in-zone distribution from a series of samples.

    Parameters
    ----------
    values:
        pandas Series of HR (or power) samples at ``sample_seconds`` cadence.
    zones:
        Output of :func:`friel_run_zones` or :func:`power_zones_coggan`.
    sample_seconds:
        Seconds between samples. Garmin defaults to 1s.
    """
    series = values.dropna().astype(float)
    if series.empty:
        return pd.DataFrame(columns=["zone", "name", "seconds", "pct"])

    edges = [0] + [z.high + 1 for z in zones[:-1]] + [10_000]
    labels = list(range(1, len(zones) + 1))
    binned = pd.cut(series, bins=edges, labels=labels, right=False)
    counts = binned.value_counts().reindex(labels, fill_value=0)

    seconds = (counts * sample_seconds).astype(int)
    total = seconds.sum()
    rows = []
    for z, sec in zip(zones, seconds, strict=True):
        rows.append(
            {
                "zone": z.number,
                "name": z.name,
                "seconds": int(sec),
                "pct": float(sec / total) if total > 0 else 0.0,
            }
        )
    return pd.DataFrame(rows)


def polarization_index(distribution: pd.DataFrame) -> float | None:
    """Seiler-style polarization: log(Z1 * Z5 / Z3^2).

    > 2.0 is polarized, ~0 is pyramidal, <0 is threshold-heavy.
    Returns None if the math is undefined (no Z3 time or empty).
    """
    if distribution.empty:
        return None
    try:
        z1 = distribution.loc[distribution["zone"] == 1, "pct"].iloc[0]
        z3 = distribution.loc[distribution["zone"] == 3, "pct"].iloc[0]
        z5 = distribution.loc[distribution["zone"] == 5, "pct"].iloc[0]
    except IndexError:
        return None
    if z3 <= 0 or z1 <= 0 or z5 <= 0:
        return None
    return float(np.log((z1 * z5) / (z3**2)))
