"""Goal / KPI model. Goals are pluggable at runtime."""
from __future__ import annotations

from datetime import date
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class GoalType(str, Enum):
    RUNNING_RACE = "running_race"
    CYCLING_FTP = "cycling_ftp"
    CYCLING_RACE = "cycling_race"
    GENERAL_FITNESS = "general_fitness"
    BODY_COMPOSITION = "body_composition"
    FIRST_TIME_DISTANCE = "first_time_distance"


class Goal(BaseModel):
    """A KPI the coach is optimizing for.

    `params` is free-form so each goal type can carry its own shape:

      RUNNING_RACE:
        distance_km: float
        target_time_s: int | None
        race_date: date | None
        goal_description: str  # e.g. "sub-3 marathon"

      CYCLING_FTP:
        target_ftp_watts: int | None
        current_ftp_watts: int | None
        test_date: date | None

      GENERAL_FITNESS:
        focus: list[str]   # e.g. ["HRV", "sleep", "weekly_aerobic_minutes"]

    This keeps the type system flexible while still giving us a single
    serializable structure to persist and hand to Claude as context.
    """

    type: GoalType
    name: str = Field(description="Human readable, e.g. 'Berlin sub-3'.")
    target_date: date | None = None
    priority: int = Field(default=1, ge=1, le=5)
    params: dict[str, Any] = Field(default_factory=dict)
    constraints: list[str] = Field(
        default_factory=list,
        description="Goal-level constraints layered on top of athlete constraints.",
    )

    def describe(self) -> str:
        """One-line summary suitable for prompts and CLI output."""
        parts = [f"{self.type.value}: {self.name}"]
        if self.target_date:
            parts.append(f"by {self.target_date.isoformat()}")
        if self.params:
            parts.append(
                ", ".join(f"{k}={v}" for k, v in self.params.items() if v is not None)
            )
        return " — ".join(parts)
