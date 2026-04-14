"""Parse Garmin .fit files into our Activity model.

Uses ``fitdecode`` for a pure-Python, permissive reader. Garmin's FIT format
stores data in 3 kinds of frames relevant to us:

  * session   — one per file, holds the aggregate summary
  * lap       — one per structured step / auto-lap
  * record    — per-second (or per-sample) physiological + GPS data

We extract all three. The Activity model tolerates missing fields so
legacy exports and non-GPS workouts still flow through.
"""
from __future__ import annotations

import hashlib
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

import fitdecode

from claudevgarmin.models.activity import (
    Activity,
    ActivityRecord,
    ActivitySport,
    Lap,
)

log = logging.getLogger(__name__)


# Map Garmin FIT sport enums to our ActivitySport.
_SPORT_MAP: dict[str, ActivitySport] = {
    "running": ActivitySport.RUNNING,
    "cycling": ActivitySport.CYCLING,
    "swimming": ActivitySport.SWIMMING,
    "walking": ActivitySport.WALKING,
    "hiking": ActivitySport.HIKING,
    "training": ActivitySport.STRENGTH,
    "fitness_equipment": ActivitySport.CARDIO,
}


def _coerce_sport(value: Any) -> ActivitySport:
    if value is None:
        return ActivitySport.OTHER
    key = str(value).lower()
    return _SPORT_MAP.get(key, ActivitySport.OTHER)


def _semicircles_to_deg(semis: int | None) -> float | None:
    if semis is None:
        return None
    # FIT GPS is stored in semicircles; 2^31 semicircles = 180°.
    return semis * (180.0 / 2**31)


def _frame_values(frame: fitdecode.FitDataMessage) -> dict[str, Any]:
    """Pull all field values out of a fitdecode frame into a plain dict."""
    out: dict[str, Any] = {}
    for field in frame.fields:
        # Ignore unknown fields (name starts with "unknown_")
        if field.name.startswith("unknown"):
            continue
        out[field.name] = field.value
    return out


def _file_hash(path: Path) -> str:
    h = hashlib.sha1()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()[:16]


def _ensure_utc(dt: Any) -> datetime | None:
    if not isinstance(dt, datetime):
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def parse_fit_file(
    path: str | Path,
    *,
    include_records: bool = True,
) -> Activity | None:
    """Parse a single .fit file into an Activity.

    Parameters
    ----------
    path:
        Path to the .fit file.
    include_records:
        Whether to include every per-sample record. Off by default for
        batch ingest (records are the biggest payload in the file).
        The analysis layer can re-parse with records on demand.
    """
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(path)

    session: dict[str, Any] | None = None
    laps: list[Lap] = []
    records: list[ActivityRecord] = []

    try:
        with fitdecode.FitReader(str(path)) as fit:
            for frame in fit:
                if not isinstance(frame, fitdecode.FitDataMessage):
                    continue

                if frame.name == "session":
                    session = _frame_values(frame)

                elif frame.name == "lap":
                    lv = _frame_values(frame)
                    start = _ensure_utc(lv.get("start_time"))
                    if start is None:
                        continue
                    laps.append(
                        Lap(
                            start_time=start,
                            total_elapsed_time_s=float(lv.get("total_elapsed_time") or 0),
                            total_distance_m=float(lv.get("total_distance") or 0),
                            avg_speed_mps=lv.get("avg_speed"),
                            avg_heart_rate=lv.get("avg_heart_rate"),
                            max_heart_rate=lv.get("max_heart_rate"),
                            avg_power_watts=lv.get("avg_power"),
                            avg_cadence=lv.get("avg_cadence"),
                        )
                    )

                elif frame.name == "record" and include_records:
                    rv = _frame_values(frame)
                    ts = _ensure_utc(rv.get("timestamp"))
                    if ts is None:
                        continue
                    records.append(
                        ActivityRecord(
                            timestamp=ts,
                            distance_m=rv.get("distance"),
                            speed_mps=rv.get("speed") or rv.get("enhanced_speed"),
                            heart_rate=rv.get("heart_rate"),
                            cadence=rv.get("cadence"),
                            power_watts=rv.get("power"),
                            altitude_m=rv.get("altitude") or rv.get("enhanced_altitude"),
                            temperature_c=rv.get("temperature"),
                            latitude=_semicircles_to_deg(rv.get("position_lat")),
                            longitude=_semicircles_to_deg(rv.get("position_long")),
                        )
                    )
    except fitdecode.FitError as e:
        log.warning("Failed to parse %s: %s", path, e)
        return None

    if session is None:
        log.warning("No session frame in %s", path)
        return None

    start_time = _ensure_utc(session.get("start_time"))
    if start_time is None:
        return None

    activity_id = f"fit-{_file_hash(path)}"
    return Activity(
        activity_id=activity_id,
        sport=_coerce_sport(session.get("sport")),
        start_time=start_time,
        total_elapsed_time_s=float(session.get("total_elapsed_time") or 0),
        total_timer_time_s=session.get("total_timer_time"),
        total_distance_m=float(session.get("total_distance") or 0),
        avg_heart_rate=session.get("avg_heart_rate"),
        max_heart_rate=session.get("max_heart_rate"),
        avg_speed_mps=session.get("avg_speed") or session.get("enhanced_avg_speed"),
        max_speed_mps=session.get("max_speed") or session.get("enhanced_max_speed"),
        avg_power_watts=session.get("avg_power"),
        normalized_power_watts=session.get("normalized_power"),
        avg_cadence=session.get("avg_cadence"),
        total_calories=session.get("total_calories"),
        total_ascent_m=session.get("total_ascent"),
        total_descent_m=session.get("total_descent"),
        training_load=session.get("training_load_peak")
        or session.get("training_stress_score"),
        laps=laps,
        records=records,
        source="fit",
        raw_path=str(path),
    )


def parse_fit_directory(
    directory: str | Path,
    *,
    include_records: bool = False,
) -> Iterable[Activity]:
    """Walk a directory of .fit files and yield parsed activities.

    Used by ``coach ingest``. Records are excluded by default to keep
    batch ingest cheap; per-sample data is reloaded lazily by the
    analysis layer when needed.
    """
    directory = Path(directory)
    for fit_path in sorted(directory.rglob("*.fit")):
        try:
            activity = parse_fit_file(fit_path, include_records=include_records)
        except Exception as e:  # noqa: BLE001
            log.warning("Skipping %s: %s", fit_path, e)
            continue
        if activity is not None:
            yield activity
