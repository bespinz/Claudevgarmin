"""Core domain models: Athlete, Activity, Goal, TrainingPlan."""
from claudevgarmin.models.activity import Activity, ActivityRecord, ActivitySport, Lap
from claudevgarmin.models.athlete import Athlete, PhysiologicalSnapshot
from claudevgarmin.models.goal import Goal, GoalType
from claudevgarmin.models.plan import PlannedSession, SessionType, TrainingPlan, TrainingWeek

__all__ = [
    "Activity",
    "ActivityRecord",
    "ActivitySport",
    "Lap",
    "Athlete",
    "PhysiologicalSnapshot",
    "Goal",
    "GoalType",
    "PlannedSession",
    "SessionType",
    "TrainingPlan",
    "TrainingWeek",
]
