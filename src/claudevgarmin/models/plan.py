"""Training plan model — what the coach prescribes."""
from __future__ import annotations

from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, Field

from claudevgarmin.models.activity import ActivitySport


class SessionType(str, Enum):
    EASY = "easy"
    LONG = "long"
    TEMPO = "tempo"
    THRESHOLD = "threshold"
    VO2MAX = "vo2max"
    INTERVALS = "intervals"
    RECOVERY = "recovery"
    RACE = "race"
    REST = "rest"
    STRENGTH = "strength"
    CROSS_TRAIN = "cross_train"
    TEST = "test"


class PlannedSession(BaseModel):
    """A single prescribed workout."""

    date: date
    sport: ActivitySport
    session_type: SessionType
    title: str
    description: str = Field(
        description="Full workout description including warm-up, main set, cool-down."
    )
    target_duration_min: int | None = None
    target_distance_km: float | None = None
    target_tss: float | None = None
    target_hr_zone: int | None = None
    target_pace_min_per_km: float | None = None
    rationale: str = Field(
        description=(
            "Why THIS session, for THIS athlete, in THIS week. The part Garmin "
            "coach never explains — this is what makes the plan defensible and "
            "negotiable."
        )
    )


class TrainingWeek(BaseModel):
    week_start: date
    phase: str = Field(description="e.g. 'Base 2', 'Build 1', 'Peak', 'Taper'.")
    focus: str = Field(description="One-line focus: 'aerobic volume + form drills'.")
    target_volume_km: float | None = None
    target_load: float | None = None
    sessions: list[PlannedSession] = Field(default_factory=list)
    notes: str | None = None


class TrainingPlan(BaseModel):
    generated_at: datetime
    goal_id: str
    horizon_weeks: int
    model: str = Field(description="Claude model used to generate this plan.")
    summary: str = Field(
        description="Executive summary the athlete reads first."
    )
    periodization: str = Field(
        description="High-level periodization strategy with phase boundaries."
    )
    weeks: list[TrainingWeek] = Field(default_factory=list)
    assumptions: list[str] = Field(
        default_factory=list,
        description="Assumptions the coach made that the athlete should verify.",
    )
    open_questions: list[str] = Field(
        default_factory=list,
        description="Things the coach wants to ask the athlete next.",
    )
