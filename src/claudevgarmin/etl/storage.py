"""SQLite storage layer.

We keep this intentionally boring: one table per domain object + a
``kv`` table for athlete profile & goal blobs. SQLAlchemy gives us
migrations-for-free via ``create_all`` but we don't need the ORM at
query time — the analysis layer is happier pulling from a pandas
DataFrame loaded straight from SQL.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

import pandas as pd
from sqlalchemy import (
    JSON,
    Column,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    delete,
    select,
)
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from claudevgarmin.models.activity import Activity
from claudevgarmin.models.athlete import Athlete
from claudevgarmin.models.goal import Goal
from claudevgarmin.models.plan import TrainingPlan

log = logging.getLogger(__name__)

metadata = MetaData()

activities_table = Table(
    "activities",
    metadata,
    Column("activity_id", String, primary_key=True),
    Column("sport", String, nullable=False),
    Column("start_time", DateTime, nullable=False, index=True),
    Column("total_elapsed_time_s", Float, nullable=False),
    Column("total_distance_m", Float, nullable=False),
    Column("avg_heart_rate", Integer),
    Column("max_heart_rate", Integer),
    Column("avg_speed_mps", Float),
    Column("avg_power_watts", Integer),
    Column("normalized_power_watts", Integer),
    Column("total_ascent_m", Float),
    Column("training_load", Float),
    Column("perceived_exertion", Integer),
    Column("notes", Text),
    Column("source", String, nullable=False),
    Column("raw_path", Text),
    Column("data", JSON, nullable=False),  # full pydantic dump
)

wellness_table = Table(
    "wellness",
    metadata,
    Column("day", String, primary_key=True),  # ISO date
    Column("resting_hr", Integer),
    Column("hrv_rmssd", Float),
    Column("sleep_score", Float),
    Column("body_battery_min", Float),
    Column("body_battery_max", Float),
    Column("stress_avg", Float),
    Column("weight_kg", Float),
    Column("raw", JSON),
)

plans_table = Table(
    "plans",
    metadata,
    Column("plan_id", String, primary_key=True),
    Column("goal_id", String, nullable=False),
    Column("generated_at", DateTime, nullable=False),
    Column("horizon_weeks", Integer, nullable=False),
    Column("model", String, nullable=False),
    Column("data", JSON, nullable=False),
)

kv_table = Table(
    "kv",
    metadata,
    Column("key", String, primary_key=True),
    Column("value", JSON, nullable=False),
)


class Storage:
    def __init__(self, db_path: Path):
        self.db_path = db_path
        db_path.parent.mkdir(parents=True, exist_ok=True)
        self.engine = create_engine(f"sqlite:///{db_path}")
        metadata.create_all(self.engine)

    # ---------- Activities ----------

    def upsert_activities(self, activities: Iterable[Activity]) -> int:
        """Insert or update activities. Returns the count written."""
        count = 0
        with self.engine.begin() as conn:
            for act in activities:
                # Dump with mode='json' so datetimes become ISO strings.
                payload = act.model_dump(mode="json")
                stmt = sqlite_insert(activities_table).values(
                    activity_id=act.activity_id,
                    sport=act.sport.value,
                    start_time=act.start_time,
                    total_elapsed_time_s=act.total_elapsed_time_s,
                    total_distance_m=act.total_distance_m,
                    avg_heart_rate=act.avg_heart_rate,
                    max_heart_rate=act.max_heart_rate,
                    avg_speed_mps=act.avg_speed_mps,
                    avg_power_watts=act.avg_power_watts,
                    normalized_power_watts=act.normalized_power_watts,
                    total_ascent_m=act.total_ascent_m,
                    training_load=act.training_load,
                    perceived_exertion=act.perceived_exertion,
                    notes=act.notes,
                    source=act.source,
                    raw_path=act.raw_path,
                    data=payload,
                )
                stmt = stmt.on_conflict_do_update(
                    index_elements=["activity_id"],
                    set_={
                        "sport": stmt.excluded.sport,
                        "start_time": stmt.excluded.start_time,
                        "total_elapsed_time_s": stmt.excluded.total_elapsed_time_s,
                        "total_distance_m": stmt.excluded.total_distance_m,
                        "avg_heart_rate": stmt.excluded.avg_heart_rate,
                        "max_heart_rate": stmt.excluded.max_heart_rate,
                        "avg_speed_mps": stmt.excluded.avg_speed_mps,
                        "avg_power_watts": stmt.excluded.avg_power_watts,
                        "normalized_power_watts": stmt.excluded.normalized_power_watts,
                        "total_ascent_m": stmt.excluded.total_ascent_m,
                        "training_load": stmt.excluded.training_load,
                        "perceived_exertion": stmt.excluded.perceived_exertion,
                        "notes": stmt.excluded.notes,
                        "data": stmt.excluded.data,
                    },
                )
                conn.execute(stmt)
                count += 1
        return count

    def load_activities_df(
        self, *, since: datetime | None = None, sport: str | None = None
    ) -> pd.DataFrame:
        """Load activities as a pandas DataFrame for analysis."""
        stmt = select(activities_table)
        if since is not None:
            stmt = stmt.where(activities_table.c.start_time >= since)
        if sport is not None:
            stmt = stmt.where(activities_table.c.sport == sport)
        stmt = stmt.order_by(activities_table.c.start_time)
        with self.engine.connect() as conn:
            df = pd.read_sql(stmt, conn, parse_dates=["start_time"])
        return df

    def load_activity(self, activity_id: str) -> Activity | None:
        stmt = select(activities_table).where(
            activities_table.c.activity_id == activity_id
        )
        with self.engine.connect() as conn:
            row = conn.execute(stmt).mappings().first()
        if row is None:
            return None
        return Activity.model_validate(row["data"])

    # ---------- Wellness ----------

    def upsert_wellness(self, day: str, fields: dict[str, Any]) -> None:
        values = {"day": day, **fields}
        stmt = sqlite_insert(wellness_table).values(**values)
        stmt = stmt.on_conflict_do_update(index_elements=["day"], set_=values)
        with self.engine.begin() as conn:
            conn.execute(stmt)

    def load_wellness_df(self) -> pd.DataFrame:
        with self.engine.connect() as conn:
            df = pd.read_sql(select(wellness_table), conn)
        if not df.empty:
            df["day"] = pd.to_datetime(df["day"])
        return df

    # ---------- Plans ----------

    def save_plan(self, plan: TrainingPlan) -> str:
        plan_id = f"plan-{plan.generated_at.strftime('%Y%m%d%H%M%S')}"
        payload = plan.model_dump(mode="json")
        stmt = sqlite_insert(plans_table).values(
            plan_id=plan_id,
            goal_id=plan.goal_id,
            generated_at=plan.generated_at,
            horizon_weeks=plan.horizon_weeks,
            model=plan.model,
            data=payload,
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["plan_id"],
            set_={"data": stmt.excluded.data},
        )
        with self.engine.begin() as conn:
            conn.execute(stmt)
        return plan_id

    def latest_plan(self) -> TrainingPlan | None:
        stmt = (
            select(plans_table)
            .order_by(plans_table.c.generated_at.desc())
            .limit(1)
        )
        with self.engine.connect() as conn:
            row = conn.execute(stmt).mappings().first()
        if row is None:
            return None
        return TrainingPlan.model_validate(row["data"])

    # ---------- KV (athlete + goal) ----------

    def _kv_set(self, key: str, value: Any) -> None:
        stmt = sqlite_insert(kv_table).values(key=key, value=value)
        stmt = stmt.on_conflict_do_update(
            index_elements=["key"], set_={"value": stmt.excluded.value}
        )
        with self.engine.begin() as conn:
            conn.execute(stmt)

    def _kv_get(self, key: str) -> Any | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                select(kv_table.c.value).where(kv_table.c.key == key)
            ).first()
        if row is None:
            return None
        val = row[0]
        # SQLite JSON round-trips as string on older SQLA versions.
        if isinstance(val, str):
            return json.loads(val)
        return val

    def save_athlete(self, athlete: Athlete) -> None:
        self._kv_set("athlete", athlete.model_dump(mode="json"))

    def load_athlete(self) -> Athlete | None:
        raw = self._kv_get("athlete")
        return Athlete.model_validate(raw) if raw else None

    def save_goal(self, goal: Goal) -> None:
        self._kv_set("goal", goal.model_dump(mode="json"))

    def load_goal(self) -> Goal | None:
        raw = self._kv_get("goal")
        return Goal.model_validate(raw) if raw else None

    # ---------- Admin ----------

    def reset(self) -> None:
        with self.engine.begin() as conn:
            for tbl in (activities_table, wellness_table, plans_table, kv_table):
                conn.execute(delete(tbl))
