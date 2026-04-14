"""Garmin Connect sync via the unofficial `garminconnect` library.

Notes:
  * Garmin's private API is rate-limited and occasionally breaks auth —
    we retry with exponential backoff and surface clear errors.
  * The CLI path `coach sync` downloads new .fit files into
    ``settings.raw_dir`` and leaves parsing to the regular `coach ingest`
    flow. This keeps a single code path for FIT → Activity conversion.
"""
from __future__ import annotations

import logging
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

try:  # import lazily so the package still works without credentials set
    from garminconnect import (
        Garmin,
        GarminConnectAuthenticationError,
        GarminConnectConnectionError,
        GarminConnectTooManyRequestsError,
    )

    _HAS_GARMIN = True
except ImportError:  # pragma: no cover
    _HAS_GARMIN = False


class GarminSync:
    def __init__(self, email: str, password: str, raw_dir: Path):
        if not _HAS_GARMIN:
            raise RuntimeError(
                "garminconnect not installed. `pip install garminconnect`."
            )
        if not email or not password:
            raise ValueError(
                "Garmin credentials missing — set GARMIN_EMAIL and GARMIN_PASSWORD."
            )
        self.email = email
        self.password = password
        self.raw_dir = raw_dir
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self._client: Any | None = None

    def _connect(self) -> Any:
        if self._client is not None:
            return self._client
        client = Garmin(self.email, self.password)
        for attempt in range(4):
            try:
                client.login()
                self._client = client
                return client
            except (  # type: ignore[misc]
                GarminConnectAuthenticationError,
                GarminConnectConnectionError,
                GarminConnectTooManyRequestsError,
            ) as e:
                wait = 2 ** (attempt + 1)
                log.warning(
                    "Garmin login failed (%s) — retrying in %ds", e, wait
                )
                time.sleep(wait)
        raise RuntimeError("Failed to authenticate with Garmin Connect after 4 tries.")

    def list_recent_activities(self, days: int = 30) -> list[dict[str, Any]]:
        client = self._connect()
        end = date.today()
        start = end - timedelta(days=days)
        return client.get_activities_by_date(
            start.isoformat(), end.isoformat()
        )

    def download_activity_fit(self, activity_id: int | str) -> Path:
        """Download the original .fit (zipped) for an activity and return the
        path it was saved to. The zip is expanded in place."""
        client = self._connect()
        zip_bytes = client.download_activity(
            activity_id,
            dl_fmt=client.ActivityDownloadFormat.ORIGINAL,
        )
        zip_path = self.raw_dir / f"{activity_id}.zip"
        zip_path.write_bytes(zip_bytes)

        # Expand zip → one or more .fit files.
        import zipfile

        with zipfile.ZipFile(zip_path) as z:
            z.extractall(self.raw_dir)
        zip_path.unlink(missing_ok=True)
        fit_candidates = list(self.raw_dir.glob(f"*{activity_id}*.fit"))
        if not fit_candidates:
            raise FileNotFoundError(
                f"No .fit file extracted for activity {activity_id}"
            )
        return fit_candidates[0]

    def sync_recent(self, days: int = 30) -> list[Path]:
        """Download any activity whose FIT file isn't already on disk."""
        activities = self.list_recent_activities(days=days)
        paths: list[Path] = []
        for act in activities:
            aid = act.get("activityId")
            if aid is None:
                continue
            existing = list(self.raw_dir.glob(f"*{aid}*.fit"))
            if existing:
                continue
            try:
                path = self.download_activity_fit(aid)
                paths.append(path)
            except Exception as e:  # noqa: BLE001
                log.warning("Failed to download activity %s: %s", aid, e)
        return paths

    def fetch_wellness(self, day: date) -> dict[str, Any]:
        """Pull body-battery / sleep / HRV / steps for a single day.

        The structure is opaque enough that we store it raw and let the
        analysis layer extract the fields it wants.
        """
        client = self._connect()
        return {
            "date": day.isoformat(),
            "stats": client.get_stats(day.isoformat()),
            "sleep": client.get_sleep_data(day.isoformat()),
            "hrv": client.get_hrv_data(day.isoformat()),
            "body_battery": client.get_body_battery(day.isoformat()),
        }
