"""Pluggable goal handlers.

Each goal contributes a ``GoalBriefing`` — a structured packet the
coach engine uses to tailor its prompt. Adding a new KPI is a single
class + registry entry away.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from claudevgarmin.models.athlete import Athlete
from claudevgarmin.models.goal import Goal, GoalType


@dataclass
class GoalBriefing:
    """The payload the coach engine merges into its system prompt."""

    headline: str
    kpi_definition: str
    success_metrics: list[str] = field(default_factory=list)
    key_workout_types: list[str] = field(default_factory=list)
    scientific_priorities: list[str] = field(default_factory=list)
    risks_to_manage: list[str] = field(default_factory=list)
    extra_context: dict[str, Any] = field(default_factory=dict)

    def to_prompt_block(self) -> str:
        lines = [
            f"# GOAL: {self.headline}",
            "",
            f"**KPI definition:** {self.kpi_definition}",
            "",
            "**Success metrics:**",
            *[f"  - {m}" for m in self.success_metrics],
            "",
            "**Primary workout types for this goal:**",
            *[f"  - {w}" for w in self.key_workout_types],
            "",
            "**Scientific priorities:**",
            *[f"  - {p}" for p in self.scientific_priorities],
            "",
            "**Risks to actively manage:**",
            *[f"  - {r}" for r in self.risks_to_manage],
        ]
        return "\n".join(lines)


class GoalHandler(ABC):
    """Base class — subclass per goal type."""

    goal_type: GoalType

    def __init__(self, goal: Goal, athlete: Athlete):
        self.goal = goal
        self.athlete = athlete

    @abstractmethod
    def briefing(self) -> GoalBriefing: ...


class RunningRaceHandler(GoalHandler):
    goal_type = GoalType.RUNNING_RACE

    def briefing(self) -> GoalBriefing:
        distance_km = float(self.goal.params.get("distance_km", 0))
        target_time_s = self.goal.params.get("target_time_s")
        race_date = self.goal.target_date
        weeks_out = _weeks_out(race_date)

        distance_label = _running_distance_label(distance_km)
        time_label = _format_time(target_time_s) if target_time_s else "TBD"

        extras: dict[str, Any] = {
            "distance_km": distance_km,
            "target_time_s": target_time_s,
            "race_date": race_date.isoformat() if race_date else None,
            "weeks_to_race": weeks_out,
        }

        success: list[str] = [
            f"Finish {distance_label} in {time_label}",
        ]
        if weeks_out is not None:
            success.append(
                f"Arrive at race day ({weeks_out} weeks out) healthy and rested"
            )

        workouts = [
            "long run (progressive every 3–4 weeks)",
            "threshold / tempo (lactate threshold development)",
            "VO2 intervals (3–5 min @ 95–100% vVO2max)",
            "easy aerobic runs (80% of volume, Z1–Z2 HR)",
            "race-pace specific blocks in build phase",
            "strides to preserve neuromuscular sharpness",
        ]
        if distance_km >= 21:
            workouts.append("long runs with fuelling practice + race-pace finish")

        priorities = [
            "Aerobic base volume — 80/20 easy/hard distribution",
            "Lactate threshold (tempo + cruise intervals)",
            "Running economy via form drills, hill strides, strength",
            "Race-specific endurance (marathon: fuelling + glycogen tolerance)",
            "Taper: 2-week linear drop, preserve intensity, cut volume 30–50%",
        ]

        risks = [
            "Sudden volume jumps (>10% week-over-week) — injury risk",
            "Monotony: too many threshold days without Z2 recovery",
            "Insufficient sleep during high-load weeks",
            "Racing the long run (should be relaxed, not close to LT)",
        ]
        if distance_km >= 42:
            risks.append("Under-fuelling long runs → bonk history in race")

        return GoalBriefing(
            headline=f"{distance_label} — target {time_label}",
            kpi_definition=(
                f"Completing {distance_label} (~{distance_km:.1f} km) in "
                f"{time_label}{'.' if target_time_s else ' or fastest safe time.'}"
            ),
            success_metrics=success,
            key_workout_types=workouts,
            scientific_priorities=priorities,
            risks_to_manage=risks,
            extra_context=extras,
        )


class CyclingFTPHandler(GoalHandler):
    goal_type = GoalType.CYCLING_FTP

    def briefing(self) -> GoalBriefing:
        target = self.goal.params.get("target_ftp_watts")
        current = self.goal.params.get("current_ftp_watts")
        return GoalBriefing(
            headline=f"FTP → {target}W" if target else "FTP development",
            kpi_definition=(
                f"Raise 20-minute functional threshold power to {target} W"
                if target
                else "Maximise 20-minute functional threshold power."
            ),
            success_metrics=[
                f"FTP test result ≥ {target} W" if target else "New FTP PR",
                "Improved 20 / 60 min power-duration curve",
            ],
            key_workout_types=[
                "Sweet spot (88–94% FTP) 2×20 / 3×15",
                "Threshold (95–105% FTP) 2×12 / 4×8",
                "VO2max 30/30s or 3×5min @ 115–120% FTP",
                "Z2 endurance (long, steady) for aerobic base",
                "Over-unders to extend time at threshold",
            ],
            scientific_priorities=[
                "Progressive overload of TSS week over week",
                "Time at 88–105% FTP is the primary dose",
                "Aerobic base (Z2) supports recovery between hard sessions",
                "Periodised FTP test every 4–6 weeks",
            ],
            risks_to_manage=[
                "Over-reliance on VO2 work without Z2 base",
                "Testing when fatigued → underestimates true FTP",
                "Indoor-only training neglecting neuromuscular skills",
            ],
            extra_context={
                "target_ftp_watts": target,
                "current_ftp_watts": current,
            },
        )


class GeneralFitnessHandler(GoalHandler):
    goal_type = GoalType.GENERAL_FITNESS

    def briefing(self) -> GoalBriefing:
        focus = self.goal.params.get(
            "focus", ["weekly_aerobic_minutes", "HRV", "sleep"]
        )
        return GoalBriefing(
            headline="General fitness & longevity",
            kpi_definition=(
                "Maintain broad aerobic fitness, recovery quality, and "
                "injury resilience with no single performance target."
            ),
            success_metrics=[
                "150+ minutes of moderate aerobic work per week",
                "2 strength sessions per week",
                "HRV trending stable or improving over 28d baseline",
                "Resting HR stable",
            ],
            key_workout_types=[
                "Zone-2 steady state (running, cycling, rowing)",
                "1× weekly higher-intensity session (tempo or intervals)",
                "Compound-lift strength training",
                "Mobility + low-impact cross training",
            ],
            scientific_priorities=[
                "Aerobic base development",
                "Sleep and HRV as primary recovery signals",
                "Progressive but gentle overload — no race deadlines",
                "Daily movement + occasional hard efforts",
            ],
            risks_to_manage=[
                "Drift into monotonous intensity (all Z3, no Z2 or Z5)",
                "Under-recovered strength sessions",
                "Ignoring non-training stress (work, sleep) in load decisions",
            ],
            extra_context={"focus": focus},
        )


_REGISTRY: dict[GoalType, type[GoalHandler]] = {
    GoalType.RUNNING_RACE: RunningRaceHandler,
    GoalType.CYCLING_FTP: CyclingFTPHandler,
    GoalType.GENERAL_FITNESS: GeneralFitnessHandler,
}


def build_handler(goal: Goal, athlete: Athlete) -> GoalHandler:
    cls = _REGISTRY.get(goal.type)
    if cls is None:
        raise ValueError(
            f"No handler for goal type {goal.type}. "
            f"Available: {', '.join(g.value for g in _REGISTRY)}"
        )
    return cls(goal, athlete)


def available_goal_types() -> list[GoalType]:
    return list(_REGISTRY.keys())


# ---------- helpers ----------


def _weeks_out(target: date | None) -> int | None:
    if target is None:
        return None
    days = (target - date.today()).days
    return max(0, days // 7)


def _format_time(seconds: int | None) -> str:
    if seconds is None:
        return "TBD"
    h, rem = divmod(int(seconds), 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def _running_distance_label(km: float) -> str:
    labels = {
        5: "5K",
        10: "10K",
        21.0975: "half marathon",
        42.195: "marathon",
    }
    for canonical, label in labels.items():
        if abs(km - canonical) < 0.2:
            return label
    return f"{km:g} km"
