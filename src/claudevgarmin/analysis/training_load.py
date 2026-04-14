"""Training load: TRIMP, CTL/ATL/TSB (Banister impulse-response model).

We accept that Garmin's internal Training Load is a black box. Instead
we compute our own so the model Claude reasons over is transparent,
inspectable, and tunable.

Formulas:
  TRIMP (Banister) = duration_min * HRr * 0.64 * e^(1.92 * HRr)   [male]
                   = duration_min * HRr * 0.86 * e^(1.67 * HRr)   [female]
    where HRr = (avg_hr - rest_hr) / (max_hr - rest_hr)

  CTL (fitness)   = EWMA of daily load, tau = 42 days
  ATL (fatigue)   = EWMA of daily load, tau =  7 days
  TSB (form)      = CTL - ATL
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Literal

import numpy as np
import pandas as pd

Sex = Literal["male", "female", "other"]


def estimate_trimp(
    duration_min: float,
    avg_hr: float | None,
    resting_hr: int,
    max_hr: int,
    sex: Sex = "male",
) -> float:
    """Banister weighted TRIMP.

    Falls back to a conservative linear estimate when HR is missing
    (duration × 0.5 per minute), so running logs without a HR strap
    still register as load — just less precisely.
    """
    if duration_min <= 0:
        return 0.0
    if avg_hr is None or max_hr <= resting_hr:
        return float(duration_min * 0.5)

    hr_reserve = (avg_hr - resting_hr) / (max_hr - resting_hr)
    hr_reserve = max(0.0, min(hr_reserve, 1.0))
    if sex == "female":
        weight = 0.86 * math.exp(1.67 * hr_reserve)
    else:
        weight = 0.64 * math.exp(1.92 * hr_reserve)
    return float(duration_min * hr_reserve * weight)


def banister_load(
    daily_load: pd.Series,
    *,
    ctl_tau: int = 42,
    atl_tau: int = 7,
) -> pd.DataFrame:
    """Compute the Performance Management Chart from a daily load series.

    Parameters
    ----------
    daily_load:
        Series indexed by ``pd.DatetimeIndex`` (daily frequency, zero-filled
        for rest days) with the day's total load (TRIMP or TSS).

    Returns
    -------
    DataFrame with columns ``ctl``, ``atl``, ``tsb`` aligned to the same
    index. Uses standard Banister exponentially-weighted means with the
    ``1 - exp(-1/tau)`` smoothing factor, which is what TrainingPeaks
    reports.
    """
    if daily_load.empty:
        return pd.DataFrame(columns=["ctl", "atl", "tsb"])

    idx = pd.date_range(
        daily_load.index.min(), daily_load.index.max(), freq="D"
    )
    loads = daily_load.reindex(idx, fill_value=0.0).astype(float)

    ctl_alpha = 1 - math.exp(-1 / ctl_tau)
    atl_alpha = 1 - math.exp(-1 / atl_tau)

    ctl = np.zeros(len(loads))
    atl = np.zeros(len(loads))
    for i, load in enumerate(loads.to_numpy()):
        prev_ctl = ctl[i - 1] if i > 0 else 0.0
        prev_atl = atl[i - 1] if i > 0 else 0.0
        ctl[i] = prev_ctl + ctl_alpha * (load - prev_ctl)
        atl[i] = prev_atl + atl_alpha * (load - prev_atl)

    return pd.DataFrame(
        {"ctl": ctl, "atl": atl, "tsb": ctl - atl},
        index=loads.index,
    )


def pmc_from_activities(
    activities: pd.DataFrame,
    resting_hr: int,
    max_hr: int,
    sex: Sex = "male",
    as_of: date | None = None,
) -> pd.DataFrame:
    """End-to-end: take the storage layer's activities DataFrame, return PMC.

    Expected columns: ``start_time``, ``total_elapsed_time_s``, ``avg_heart_rate``.
    """
    if activities.empty:
        return pd.DataFrame(columns=["ctl", "atl", "tsb"])

    df = activities.copy()
    df["duration_min"] = df["total_elapsed_time_s"] / 60.0
    df["trimp"] = df.apply(
        lambda r: estimate_trimp(
            duration_min=r["duration_min"],
            avg_hr=r.get("avg_heart_rate"),
            resting_hr=resting_hr,
            max_hr=max_hr,
            sex=sex,
        ),
        axis=1,
    )
    df["day"] = pd.to_datetime(df["start_time"]).dt.floor("D")
    daily = df.groupby("day")["trimp"].sum()

    if as_of is not None:
        end = pd.Timestamp(as_of)
        if daily.index.max() < end:
            # Extend series so the final CTL reflects the actual "today".
            daily = daily.reindex(
                pd.date_range(daily.index.min(), end, freq="D"),
                fill_value=0.0,
            )

    return banister_load(daily)


def acute_chronic_ratio(pmc: pd.DataFrame) -> float | None:
    """ACWR = ATL / CTL. Sport-science rule of thumb: 0.8–1.3 is the
    sweet spot; >1.5 flags injury risk."""
    if pmc.empty:
        return None
    ctl = pmc.iloc[-1]["ctl"]
    atl = pmc.iloc[-1]["atl"]
    if ctl <= 0:
        return None
    return float(atl / ctl)


def monotony_and_strain(daily_load: pd.Series, window_days: int = 7) -> dict[str, float]:
    """Foster's monotony & strain, computed over the most recent window.

    monotony = mean(load) / std(load)        (higher = more same-y)
    strain   = monotony * sum(load)          (illness/overtraining proxy)
    """
    tail = daily_load.tail(window_days)
    if tail.std() == 0 or tail.empty:
        return {"monotony": 0.0, "strain": 0.0}
    mono = float(tail.mean() / tail.std())
    strain = float(mono * tail.sum())
    return {"monotony": mono, "strain": strain}
