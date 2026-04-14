"""Athlete profile: who the athlete is, what their body currently looks like."""
from __future__ import annotations

from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field

Sex = Literal["male", "female", "other"]


class PhysiologicalSnapshot(BaseModel):
    """Point-in-time physiological state.

    All fields optional — most athletes won't have every metric, and the
    coach engine is designed to degrade gracefully when values are missing.
    """

    as_of: datetime
    resting_hr: int | None = None
    max_hr: int | None = None
    lactate_threshold_hr: int | None = Field(
        default=None,
        description="LTHR in bpm. Used to derive HR zones (Friel method).",
    )
    vo2max: float | None = Field(default=None, description="ml/kg/min")
    weight_kg: float | None = None
    body_fat_pct: float | None = None
    hrv_rmssd: float | None = Field(default=None, description="Nightly HRV in ms")
    sleep_score: float | None = None
    body_battery: float | None = None
    ftp_watts: int | None = None
    critical_power_watts: int | None = None
    w_prime_kj: float | None = None


class Athlete(BaseModel):
    """The person we're coaching."""

    name: str
    sex: Sex = "other"
    dob: date | None = None
    height_cm: float | None = None

    # Training background
    years_training: float | None = None
    weekly_mileage_km: float | None = Field(
        default=None, description="Recent average — used as starting volume."
    )
    injury_history: list[str] = Field(default_factory=list)
    constraints: list[str] = Field(
        default_factory=list,
        description=(
            "Human-readable life constraints the coach must respect, "
            "e.g. 'no running Tuesdays', 'kids in bed by 8pm'."
        ),
    )

    # Latest physiology (denormalized convenience; full history is in analysis layer).
    latest_snapshot: PhysiologicalSnapshot | None = None

    @property
    def age(self) -> int | None:
        if self.dob is None:
            return None
        today = date.today()
        return today.year - self.dob.year - (
            (today.month, today.day) < (self.dob.month, self.dob.day)
        )
