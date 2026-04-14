"""Activity model — one workout session."""
from __future__ import annotations

from datetime import datetime, timedelta
from enum import Enum

from pydantic import BaseModel, Field


class ActivitySport(str, Enum):
    RUNNING = "running"
    CYCLING = "cycling"
    SWIMMING = "swimming"
    WALKING = "walking"
    HIKING = "hiking"
    STRENGTH = "strength"
    CARDIO = "cardio"
    OTHER = "other"


class ActivityRecord(BaseModel):
    """Per-second (or per-sample) record from the FIT file."""

    timestamp: datetime
    distance_m: float | None = None
    speed_mps: float | None = None
    heart_rate: int | None = None
    cadence: int | None = None
    power_watts: int | None = None
    altitude_m: float | None = None
    temperature_c: float | None = None
    latitude: float | None = None
    longitude: float | None = None


class Lap(BaseModel):
    start_time: datetime
    total_elapsed_time_s: float
    total_distance_m: float
    avg_speed_mps: float | None = None
    avg_heart_rate: int | None = None
    max_heart_rate: int | None = None
    avg_power_watts: int | None = None
    avg_cadence: int | None = None


class Activity(BaseModel):
    """Summary + optional detail for a single activity."""

    activity_id: str = Field(description="Stable unique id (garmin id or file hash).")
    sport: ActivitySport
    start_time: datetime
    total_elapsed_time_s: float
    total_timer_time_s: float | None = None
    total_distance_m: float = 0.0

    # Aggregates
    avg_heart_rate: int | None = None
    max_heart_rate: int | None = None
    avg_speed_mps: float | None = None
    max_speed_mps: float | None = None
    avg_power_watts: int | None = None
    normalized_power_watts: int | None = None
    avg_cadence: int | None = None
    total_calories: int | None = None
    total_ascent_m: float | None = None
    total_descent_m: float | None = None

    # Garmin's own scores (useful as sanity check / baseline we want to beat).
    training_effect_aerobic: float | None = None
    training_effect_anaerobic: float | None = None
    training_load: float | None = None

    # Athlete self-report (populated via CLI `coach log-rpe ...`).
    perceived_exertion: int | None = Field(
        default=None, description="Borg RPE 1–10 scale."
    )
    notes: str | None = None

    # Optional granular data — lap + sample detail.
    laps: list[Lap] = Field(default_factory=list)
    records: list[ActivityRecord] = Field(default_factory=list)

    # Provenance
    source: str = "fit"
    raw_path: str | None = None

    @property
    def duration(self) -> timedelta:
        return timedelta(seconds=self.total_elapsed_time_s)

    @property
    def pace_min_per_km(self) -> float | None:
        if not self.avg_speed_mps or self.avg_speed_mps <= 0:
            return None
        # minutes per km
        return (1000.0 / self.avg_speed_mps) / 60.0
