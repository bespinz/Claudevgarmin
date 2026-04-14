"""Goal registry: each goal type contributes its own KPI evaluation and
briefing that the coach engine splices into the system prompt."""
from claudevgarmin.goals.registry import (
    GoalHandler,
    GoalBriefing,
    build_handler,
    available_goal_types,
)

__all__ = [
    "GoalHandler",
    "GoalBriefing",
    "build_handler",
    "available_goal_types",
]
