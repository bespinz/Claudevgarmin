"""End-to-end storage round-trip tests."""
from __future__ import annotations

from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from claudevgarmin.etl.storage import Storage
from claudevgarmin.models.activity import Activity, ActivitySport
from claudevgarmin.models.athlete import Athlete, PhysiologicalSnapshot
from claudevgarmin.models.goal import Goal, GoalType


@pytest.fixture()
def storage(tmp_path: Path) -> Storage:
    return Storage(tmp_path / "athlete.db")


def test_athlete_round_trip(storage: Storage):
    a = Athlete(
        name="Ada",
        sex="female",
        latest_snapshot=PhysiologicalSnapshot(
            as_of=datetime.now(tz=timezone.utc),
            resting_hr=50,
            max_hr=185,
            lactate_threshold_hr=170,
            vo2max=58.0,
        ),
    )
    storage.save_athlete(a)
    out = storage.load_athlete()
    assert out is not None
    assert out.name == "Ada"
    assert out.latest_snapshot.lactate_threshold_hr == 170


def test_goal_round_trip(storage: Storage):
    g = Goal(
        type=GoalType.RUNNING_RACE,
        name="Sub-90 HM",
        target_date=date(2026, 10, 1),
        params={"distance_km": 21.0975, "target_time_s": 5400},
    )
    storage.save_goal(g)
    out = storage.load_goal()
    assert out is not None
    assert out.type == GoalType.RUNNING_RACE
    assert out.params["distance_km"] == pytest.approx(21.0975)


def test_activity_upsert_and_load(storage: Storage):
    act = Activity(
        activity_id="abc123",
        sport=ActivitySport.RUNNING,
        start_time=datetime(2024, 6, 1, 7, 0, tzinfo=timezone.utc),
        total_elapsed_time_s=3600,
        total_distance_m=10_000,
        avg_heart_rate=155,
    )
    n = storage.upsert_activities([act])
    assert n == 1

    df = storage.load_activities_df()
    assert len(df) == 1
    assert df.iloc[0]["activity_id"] == "abc123"

    loaded = storage.load_activity("abc123")
    assert loaded is not None
    assert loaded.total_distance_m == 10_000

    # Upsert same id with updated HR — should overwrite not duplicate.
    act2 = act.model_copy(update={"avg_heart_rate": 160})
    storage.upsert_activities([act2])
    df2 = storage.load_activities_df()
    assert len(df2) == 1
    assert df2.iloc[0]["avg_heart_rate"] == 160
