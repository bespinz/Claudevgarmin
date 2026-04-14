"""Claude tool-use definitions + dispatcher.

The coach does not see raw tables. Instead, Claude calls these tools
with small, typed inputs and gets back concise JSON snippets. This
keeps the context window small, makes Claude's reasoning auditable,
and forces it to actually consult the data instead of hallucinating.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

import pandas as pd

from claudevgarmin.analysis.hr_zones import (
    friel_run_zones,
    power_zones_coggan,
    polarization_index,
    zone_distribution,
)
from claudevgarmin.analysis.performance import (
    max_hr_tanaka,
    riegel_predict,
    vdot_from_race,
    vdot_training_paces,
)
from claudevgarmin.analysis.recovery import recovery_trend
from claudevgarmin.analysis.training_load import (
    acute_chronic_ratio,
    monotony_and_strain,
    pmc_from_activities,
)
from claudevgarmin.etl.storage import Storage
from claudevgarmin.models.athlete import Athlete


TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "get_training_load",
        "description": (
            "Return the athlete's current Performance Management Chart values: "
            "CTL (fitness), ATL (fatigue), TSB (form), and the acute-chronic "
            "workload ratio (ACWR). Also returns 7- and 28-day daily load means."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "get_recovery_trend",
        "description": (
            "Return HRV, resting HR, sleep score, and body-battery trends over "
            "the last 7 and 28 days, plus a computed readiness score (0–100) "
            "and a list of flagged concerns."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "get_recent_activities",
        "description": (
            "Return a concise list of the athlete's activities in the last N "
            "days. Use this to see what was actually done recently before "
            "prescribing anything."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "description": "Lookback window in days. Default 14.",
                },
                "sport": {
                    "type": "string",
                    "description": "Optional filter: 'running', 'cycling', etc.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_performance_metrics",
        "description": (
            "Return physiological anchors: best-recent-VDOT (from the fastest "
            "recent race / TT), Daniels training paces, max HR estimate, LTHR "
            "if known, and any Riegel predictions for common race distances."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
    {
        "name": "get_zone_distribution",
        "description": (
            "Return time-in-HR-zone distribution over the last N days, plus "
            "a Seiler polarization index. Lets the coach detect monotonic "
            "training ('all Z3') or overly-polarized / insufficient threshold "
            "work. Requires LTHR to be set."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "description": "Lookback window. Default 28.",
                },
            },
            "required": [],
        },
    },
    {
        "name": "get_workout_details",
        "description": (
            "Return the full per-lap and (optionally) per-record breakdown of "
            "a single activity. Use when you want to inspect how an interval "
            "session actually played out — pacing, HR drift, power fade, etc."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "activity_id": {"type": "string"},
                "include_records": {
                    "type": "boolean",
                    "description": "Include per-second samples (expensive). Default false.",
                },
            },
            "required": ["activity_id"],
        },
    },
    {
        "name": "get_goal_brief",
        "description": (
            "Return the currently configured goal briefing: KPI definition, "
            "success metrics, priority workout types, risks to manage."
        ),
        "input_schema": {
            "type": "object",
            "properties": {},
            "required": [],
        },
    },
]


@dataclass
class AthleteDataTools:
    """Dispatcher: resolves tool calls against the storage layer."""

    storage: Storage
    athlete: Athlete
    goal_briefing_text: str

    # ---------- dispatch ----------

    def dispatch(self, name: str, input: dict[str, Any]) -> str:
        handler = getattr(self, f"_tool_{name}", None)
        if handler is None:
            return json.dumps({"error": f"unknown tool: {name}"})
        try:
            result = handler(**(input or {}))
        except TypeError as e:
            return json.dumps({"error": f"bad input for {name}: {e}"})
        except Exception as e:  # noqa: BLE001
            return json.dumps({"error": f"{name} failed: {e}"})
        return json.dumps(result, default=str)

    # ---------- tool implementations ----------

    def _physiology(self) -> tuple[int, int]:
        snap = self.athlete.latest_snapshot
        rest = (snap.resting_hr if snap and snap.resting_hr else None) or 55
        if snap and snap.max_hr:
            mx = snap.max_hr
        elif self.athlete.age is not None:
            mx = max_hr_tanaka(self.athlete.age)
        else:
            mx = 185
        return rest, mx

    def _tool_get_training_load(self) -> dict[str, Any]:
        df = self.storage.load_activities_df()
        if df.empty:
            return {"status": "no activities logged yet"}
        rest, mx = self._physiology()
        pmc = pmc_from_activities(
            df,
            resting_hr=rest,
            max_hr=mx,
            sex=self.athlete.sex,
            as_of=datetime.now(tz=timezone.utc).date(),
        )
        if pmc.empty:
            return {"status": "no load computed"}
        last = pmc.iloc[-1]
        daily = pmc["ctl"].index  # proxy for date range

        return {
            "as_of": str(pmc.index[-1].date()),
            "ctl_fitness": round(float(last["ctl"]), 1),
            "atl_fatigue": round(float(last["atl"]), 1),
            "tsb_form": round(float(last["tsb"]), 1),
            "acwr": round(acute_chronic_ratio(pmc) or 0.0, 2),
            "interpretation": _interpret_pmc(last["tsb"], last["ctl"]),
            "7d_load_avg": round(float(pmc.tail(7)["atl"].mean()), 1),
            "28d_load_avg": round(float(pmc.tail(28)["ctl"].mean()), 1),
            "monotony_strain": monotony_and_strain(_daily_trimp(df, rest, mx, self.athlete.sex)),
            "activities_considered": len(df),
            "range": f"{df['start_time'].min().date()} → {df['start_time'].max().date()}",
        }

    def _tool_get_recovery_trend(self) -> dict[str, Any]:
        wellness = self.storage.load_wellness_df()
        rt = recovery_trend(wellness)
        return rt.to_dict()

    def _tool_get_recent_activities(
        self, days: int = 14, sport: str | None = None
    ) -> dict[str, Any]:
        since = datetime.now(tz=timezone.utc) - timedelta(days=days)
        df = self.storage.load_activities_df(since=since, sport=sport)
        if df.empty:
            return {"activities": [], "count": 0}
        df = df.sort_values("start_time", ascending=False)

        out = []
        for _, row in df.iterrows():
            pace = None
            if row["avg_speed_mps"] and row["avg_speed_mps"] > 0:
                pace = round((1000 / row["avg_speed_mps"]) / 60, 2)
            out.append(
                {
                    "id": row["activity_id"],
                    "date": str(pd.Timestamp(row["start_time"]).date()),
                    "sport": row["sport"],
                    "distance_km": round(row["total_distance_m"] / 1000, 2),
                    "duration_min": round(row["total_elapsed_time_s"] / 60, 1),
                    "avg_hr": row.get("avg_heart_rate"),
                    "max_hr": row.get("max_heart_rate"),
                    "avg_pace_min_per_km": pace,
                    "avg_power": row.get("avg_power_watts"),
                    "rpe": row.get("perceived_exertion"),
                }
            )
        return {"count": len(out), "activities": out}

    def _tool_get_performance_metrics(self) -> dict[str, Any]:
        snap = self.athlete.latest_snapshot
        rest, mx = self._physiology()
        result: dict[str, Any] = {
            "max_hr": mx,
            "resting_hr": rest,
            "lthr": snap.lactate_threshold_hr if snap else None,
            "vo2max": snap.vo2max if snap else None,
            "ftp_watts": snap.ftp_watts if snap else None,
        }

        # Best recent running VDOT from the fastest 5–21 km activity in last 120 days.
        since = datetime.now(tz=timezone.utc) - timedelta(days=120)
        df = self.storage.load_activities_df(since=since, sport="running")
        if not df.empty:
            df = df[(df["total_distance_m"] >= 3000) & (df["total_distance_m"] <= 25000)]
            if not df.empty:
                df = df.assign(
                    _speed=df["total_distance_m"] / df["total_elapsed_time_s"]
                ).sort_values("_speed", ascending=False)
                best = df.iloc[0]
                try:
                    vdot = vdot_from_race(
                        distance_m=float(best["total_distance_m"]),
                        time_s=float(best["total_elapsed_time_s"]),
                    )
                    paces = vdot_training_paces(vdot)
                    result["best_recent_vdot"] = round(vdot, 1)
                    result["best_recent_effort"] = {
                        "date": str(pd.Timestamp(best["start_time"]).date()),
                        "distance_km": round(best["total_distance_m"] / 1000, 2),
                        "time_s": int(best["total_elapsed_time_s"]),
                    }
                    result["training_paces_s_per_km"] = {
                        "easy": round(paces.easy, 0),
                        "marathon": round(paces.marathon, 0),
                        "threshold": round(paces.threshold, 0),
                        "interval": round(paces.interval, 0),
                        "repetition": round(paces.repetition, 0),
                    }
                    result["riegel_predictions_s"] = {
                        "5k": round(
                            riegel_predict(
                                best["total_distance_m"],
                                best["total_elapsed_time_s"],
                                5_000,
                            )
                        ),
                        "10k": round(
                            riegel_predict(
                                best["total_distance_m"],
                                best["total_elapsed_time_s"],
                                10_000,
                            )
                        ),
                        "half_marathon": round(
                            riegel_predict(
                                best["total_distance_m"],
                                best["total_elapsed_time_s"],
                                21_097.5,
                            )
                        ),
                        "marathon": round(
                            riegel_predict(
                                best["total_distance_m"],
                                best["total_elapsed_time_s"],
                                42_195,
                            )
                        ),
                    }
                except ValueError:
                    pass
        return result

    def _tool_get_zone_distribution(self, days: int = 28) -> dict[str, Any]:
        snap = self.athlete.latest_snapshot
        if snap is None or snap.lactate_threshold_hr is None:
            return {
                "error": (
                    "LTHR not set on athlete profile — can't compute Friel zones."
                )
            }
        zones = friel_run_zones(snap.lactate_threshold_hr)

        since = datetime.now(tz=timezone.utc) - timedelta(days=days)
        df = self.storage.load_activities_df(since=since, sport="running")
        if df.empty:
            return {"status": "no running activities in window"}

        # Approximate time-in-zone from avg_hr × duration — coarse but
        # requires no record re-parse. Good enough for trend spotting.
        rows = []
        for _, r in df.iterrows():
            hr = r.get("avg_heart_rate")
            if hr is None:
                continue
            rows.append({"hr": int(hr), "seconds": int(r["total_elapsed_time_s"])})
        if not rows:
            return {"status": "no HR data in window"}

        import numpy as _np

        hr_samples = _np.repeat(
            [r["hr"] for r in rows],
            [r["seconds"] for r in rows],
        )
        dist = zone_distribution(pd.Series(hr_samples), zones)
        poly = polarization_index(dist)

        return {
            "zones": [
                {"z": z.number, "name": z.name, "low": z.low, "high": z.high}
                for z in zones
            ],
            "distribution": dist.to_dict(orient="records"),
            "polarization_index": poly,
            "seiler_interpretation": _interpret_polarization(poly),
        }

    def _tool_get_workout_details(
        self, activity_id: str, include_records: bool = False
    ) -> dict[str, Any]:
        act = self.storage.load_activity(activity_id)
        if act is None:
            return {"error": f"no activity with id {activity_id}"}
        payload = {
            "id": act.activity_id,
            "sport": act.sport.value,
            "start_time": act.start_time.isoformat(),
            "duration_min": round(act.total_elapsed_time_s / 60, 1),
            "distance_km": round(act.total_distance_m / 1000, 2),
            "avg_hr": act.avg_heart_rate,
            "max_hr": act.max_heart_rate,
            "avg_power": act.avg_power_watts,
            "laps": [
                {
                    "start": lap.start_time.isoformat(),
                    "elapsed_s": lap.total_elapsed_time_s,
                    "distance_m": lap.total_distance_m,
                    "avg_hr": lap.avg_heart_rate,
                    "avg_power": lap.avg_power_watts,
                    "avg_pace_s_per_km": (
                        round((1000 / lap.avg_speed_mps) , 1)
                        if lap.avg_speed_mps and lap.avg_speed_mps > 0
                        else None
                    ),
                }
                for lap in act.laps
            ],
        }
        if include_records:
            payload["sample_count"] = len(act.records)
        return payload

    def _tool_get_goal_brief(self) -> dict[str, Any]:
        return {"briefing": self.goal_briefing_text}


# ---------- helpers ----------


def _interpret_pmc(tsb: float, ctl: float) -> str:
    if tsb > 15:
        return "well rested — possibly under-training; green light for hard block"
    if tsb > 5:
        return "fresh — good for quality sessions or a race"
    if tsb > -10:
        return "neutral — in training rhythm"
    if tsb > -20:
        return "fatigued — appropriate for a build block, monitor recovery"
    return "deeply fatigued — recovery day(s) needed"


def _interpret_polarization(index: float | None) -> str:
    if index is None:
        return "insufficient data"
    if index > 2.0:
        return "polarized — Seiler-style, emphasis on Z1/Z2 + Z5"
    if index > 0:
        return "pyramidal — bias to easy with some threshold work"
    return "threshold-heavy — lots of Z3/Z4, watch for monotony"


def _daily_trimp(df: pd.DataFrame, rest: int, mx: int, sex) -> pd.Series:
    from claudevgarmin.analysis.training_load import estimate_trimp

    rows = []
    for _, r in df.iterrows():
        trimp = estimate_trimp(
            duration_min=r["total_elapsed_time_s"] / 60,
            avg_hr=r.get("avg_heart_rate"),
            resting_hr=rest,
            max_hr=mx,
            sex=sex,
        )
        rows.append({"day": pd.Timestamp(r["start_time"]).floor("D"), "trimp": trimp})
    if not rows:
        return pd.Series(dtype=float)
    daily = pd.DataFrame(rows).groupby("day")["trimp"].sum()
    return daily
