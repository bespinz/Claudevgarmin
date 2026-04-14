"""Tests for goal handlers."""
from __future__ import annotations

from datetime import date, timedelta

from claudevgarmin.goals.registry import (
    available_goal_types,
    build_handler,
)
from claudevgarmin.models.athlete import Athlete
from claudevgarmin.models.goal import Goal, GoalType


def _athlete() -> Athlete:
    return Athlete(name="Test", sex="male")


def test_available_goal_types_covers_core():
    types = available_goal_types()
    assert GoalType.RUNNING_RACE in types
    assert GoalType.CYCLING_FTP in types
    assert GoalType.GENERAL_FITNESS in types


def test_running_race_briefing_formats_time():
    goal = Goal(
        type=GoalType.RUNNING_RACE,
        name="Berlin sub-3",
        target_date=date.today() + timedelta(weeks=12),
        params={"distance_km": 42.195, "target_time_s": 3 * 3600},
    )
    handler = build_handler(goal, _athlete())
    brief = handler.briefing()
    assert "marathon" in brief.headline
    assert "3:00:00" in brief.headline
    assert brief.extra_context["weeks_to_race"] == 12


def test_5k_distance_label():
    goal = Goal(
        type=GoalType.RUNNING_RACE,
        name="5K PR",
        params={"distance_km": 5.0, "target_time_s": 19 * 60},
    )
    brief = build_handler(goal, _athlete()).briefing()
    assert "5K" in brief.headline


def test_ftp_goal_briefing():
    goal = Goal(
        type=GoalType.CYCLING_FTP,
        name="Winter FTP build",
        params={"current_ftp_watts": 240, "target_ftp_watts": 280},
    )
    brief = build_handler(goal, _athlete()).briefing()
    assert "280" in brief.headline
    assert any("sweet spot" in w.lower() for w in brief.key_workout_types)


def test_general_fitness_default():
    goal = Goal(type=GoalType.GENERAL_FITNESS, name="Stay fit")
    brief = build_handler(goal, _athlete()).briefing()
    assert brief.headline
    assert "150+ minutes" in "\n".join(brief.success_metrics)


def test_briefing_to_prompt_block_contains_sections():
    goal = Goal(
        type=GoalType.RUNNING_RACE,
        name="HM PR",
        params={"distance_km": 21.0975, "target_time_s": 90 * 60},
    )
    text = build_handler(goal, _athlete()).briefing().to_prompt_block()
    assert "KPI definition" in text
    assert "Success metrics" in text
    assert "Risks to actively manage" in text
