"""Typer CLI — the user-facing entry point.

    coach init-athlete         — interactively configure athlete profile
    coach set-goal             — interactively configure the goal/KPI
    coach ingest <path>        — parse .fit files and load into storage
    coach sync [--days 30]     — pull recent activities from Garmin Connect
    coach log-wellness         — record a day of HRV / RHR / sleep
    coach status               — print PMC, recovery, recent activities
    coach plan [--weeks N]     — generate a full training plan via Claude
    coach chat "..."           — ask the coach a question (conversational)
    coach reset                — wipe the local database
"""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table

from claudevgarmin.analysis.recovery import recovery_trend
from claudevgarmin.analysis.training_load import pmc_from_activities
from claudevgarmin.coach.engine import CoachEngine
from claudevgarmin.config import get_settings
from claudevgarmin.etl.fit_parser import parse_fit_directory, parse_fit_file
from claudevgarmin.etl.storage import Storage
from claudevgarmin.goals.registry import available_goal_types, build_handler
from claudevgarmin.models.athlete import Athlete, PhysiologicalSnapshot
from claudevgarmin.models.goal import Goal, GoalType
from claudevgarmin.utils.time_parse import format_seconds, parse_time_to_seconds

app = typer.Typer(
    add_completion=False,
    help="Claude-powered endurance coach. Beats Garmin Coach via deep personalization.",
)
console = Console()
log = logging.getLogger("claudevgarmin")


def _storage() -> Storage:
    return Storage(get_settings().db_path)


def _require_athlete(storage: Storage) -> Athlete:
    athlete = storage.load_athlete()
    if athlete is None:
        console.print(
            "[red]No athlete profile set.[/red] Run `coach init-athlete` first."
        )
        raise typer.Exit(1)
    return athlete


def _require_goal(storage: Storage) -> Goal:
    goal = storage.load_goal()
    if goal is None:
        console.print("[red]No goal set.[/red] Run `coach set-goal` first.")
        raise typer.Exit(1)
    return goal


# --------------------------------------------------------------------
# init-athlete
# --------------------------------------------------------------------


@app.command("init-athlete")
def init_athlete(
    name: str = typer.Option(..., prompt=True),
    sex: str = typer.Option("other", prompt="Sex (male/female/other)"),
    age: Optional[int] = typer.Option(None, prompt="Age (optional)"),
    weight_kg: Optional[float] = typer.Option(None, prompt="Weight in kg (optional)"),
    resting_hr: Optional[int] = typer.Option(None, prompt="Resting HR (optional)"),
    max_hr: Optional[int] = typer.Option(None, prompt="Max HR (optional)"),
    lthr: Optional[int] = typer.Option(None, prompt="Lactate threshold HR (optional)"),
    vo2max: Optional[float] = typer.Option(None, prompt="VO2max estimate (optional)"),
    ftp_watts: Optional[int] = typer.Option(None, prompt="Cycling FTP watts (optional)"),
    weekly_mileage_km: Optional[float] = typer.Option(
        None, prompt="Recent weekly mileage km (optional)"
    ),
    constraints: str = typer.Option(
        "", prompt="Life constraints (comma-separated, optional)"
    ),
) -> None:
    """Create or overwrite the athlete profile."""
    storage = _storage()
    dob = None
    if age is not None:
        today = date.today()
        dob = date(today.year - age, today.month, today.day)

    snapshot = PhysiologicalSnapshot(
        as_of=datetime.now(tz=timezone.utc),
        resting_hr=resting_hr,
        max_hr=max_hr,
        lactate_threshold_hr=lthr,
        vo2max=vo2max,
        weight_kg=weight_kg,
        ftp_watts=ftp_watts,
    )
    athlete = Athlete(
        name=name,
        sex=sex,  # type: ignore[arg-type]
        dob=dob,
        weekly_mileage_km=weekly_mileage_km,
        constraints=[c.strip() for c in constraints.split(",") if c.strip()],
        latest_snapshot=snapshot,
    )
    storage.save_athlete(athlete)
    console.print(f"[green]\u2713 Saved athlete profile for {name}.[/green]")


# --------------------------------------------------------------------
# set-goal
# --------------------------------------------------------------------


@app.command("set-goal")
def set_goal(
    goal_type: str = typer.Option(
        ...,
        "--type",
        help=f"Goal type. One of: {', '.join(g.value for g in available_goal_types())}",
    ),
    name: str = typer.Option(..., "--name"),
    distance_km: Optional[float] = typer.Option(None),
    target_time: Optional[str] = typer.Option(
        None,
        help="Target time as HH:MM:SS (running race).",
    ),
    target_ftp: Optional[int] = typer.Option(None),
    race_date: Optional[str] = typer.Option(None, help="YYYY-MM-DD"),
) -> None:
    """Set the athletic goal/KPI to optimise for."""
    storage = _storage()

    try:
        gtype = GoalType(goal_type)
    except ValueError as e:
        console.print(f"[red]{e}[/red]")
        raise typer.Exit(1) from e

    params: dict = {}
    if gtype == GoalType.RUNNING_RACE:
        if distance_km is None:
            console.print("[red]--distance-km is required for running_race[/red]")
            raise typer.Exit(1)
        params["distance_km"] = distance_km
        if target_time:
            params["target_time_s"] = parse_time_to_seconds(target_time)
    elif gtype == GoalType.CYCLING_FTP:
        params["target_ftp_watts"] = target_ftp

    target = date.fromisoformat(race_date) if race_date else None

    goal = Goal(type=gtype, name=name, target_date=target, params=params)
    storage.save_goal(goal)
    console.print(f"[green]\u2713 Goal set:[/green] {goal.describe()}")


# --------------------------------------------------------------------
# ingest
# --------------------------------------------------------------------


@app.command("ingest")
def ingest(
    path: Path = typer.Argument(..., help="Path to a .fit file or directory of them."),
    include_records: bool = typer.Option(
        False, "--with-records", help="Store per-second samples too (big)."
    ),
) -> None:
    """Parse .fit files and load them into the local database."""
    storage = _storage()

    if path.is_file():
        act = parse_fit_file(path, include_records=include_records)
        activities = [act] if act else []
    else:
        activities = list(parse_fit_directory(path, include_records=include_records))

    if not activities:
        console.print("[yellow]No activities found.[/yellow]")
        return

    written = storage.upsert_activities(activities)
    console.print(
        f"[green]\u2713 Ingested {written} activities into {get_settings().db_path}[/green]"
    )


# --------------------------------------------------------------------
# sync (Garmin Connect)
# --------------------------------------------------------------------


@app.command("sync")
def sync(
    days: int = typer.Option(30, help="How many days of history to pull."),
) -> None:
    """Download new activities from Garmin Connect."""
    settings = get_settings()
    from claudevgarmin.etl.garmin_sync import GarminSync

    sync = GarminSync(
        email=settings.garmin_email,
        password=settings.garmin_password,
        raw_dir=settings.raw_dir,
    )
    paths = sync.sync_recent(days=days)
    console.print(f"[green]\u2713 Downloaded {len(paths)} new activities.[/green]")
    if paths:
        console.print("[dim]Run `coach ingest data/raw` to parse them.[/dim]")


# --------------------------------------------------------------------
# log-wellness
# --------------------------------------------------------------------


@app.command("log-wellness")
def log_wellness(
    day: str = typer.Option(
        None, help="YYYY-MM-DD. Default: today."
    ),
    resting_hr: Optional[int] = typer.Option(None),
    hrv_rmssd: Optional[float] = typer.Option(None),
    sleep_score: Optional[float] = typer.Option(None),
    body_battery_max: Optional[float] = typer.Option(None),
    weight_kg: Optional[float] = typer.Option(None),
) -> None:
    """Record a day's wellness metrics (for athletes not syncing Garmin)."""
    day = day or date.today().isoformat()
    storage = _storage()
    storage.upsert_wellness(
        day,
        {
            "resting_hr": resting_hr,
            "hrv_rmssd": hrv_rmssd,
            "sleep_score": sleep_score,
            "body_battery_max": body_battery_max,
            "weight_kg": weight_kg,
            "raw": {},
        },
    )
    console.print(f"[green]\u2713 Wellness saved for {day}.[/green]")


# --------------------------------------------------------------------
# status
# --------------------------------------------------------------------


@app.command("status")
def status() -> None:
    """Print the current training load, recovery, and recent activities."""
    storage = _storage()
    athlete = _require_athlete(storage)

    df = storage.load_activities_df()
    console.print(f"[bold]Athlete:[/bold] {athlete.name} — {len(df)} activities on file")

    if not df.empty:
        snap = athlete.latest_snapshot
        rest = (snap.resting_hr if snap and snap.resting_hr else None) or 55
        mx = (
            snap.max_hr
            if snap and snap.max_hr
            else (208 - int(0.7 * (athlete.age or 40)))
        )
        pmc = pmc_from_activities(
            df,
            resting_hr=rest,
            max_hr=mx,
            sex=athlete.sex,
            as_of=date.today(),
        )
        if not pmc.empty:
            last = pmc.iloc[-1]
            table = Table(title="Performance Management Chart")
            table.add_column("Metric")
            table.add_column("Value", justify="right")
            table.add_row("CTL (fitness)", f"{last['ctl']:.1f}")
            table.add_row("ATL (fatigue)", f"{last['atl']:.1f}")
            table.add_row("TSB (form)", f"{last['tsb']:.1f}")
            console.print(table)

    wellness = storage.load_wellness_df()
    rt = recovery_trend(wellness)
    rtable = Table(title="Recovery trend")
    rtable.add_column("Metric")
    rtable.add_column("Value", justify="right")
    rtable.add_row("Readiness score", f"{rt.readiness_score:.0f}/100")
    rtable.add_row("HRV 7d mean", f"{rt.hrv_7d_mean}" if rt.hrv_7d_mean else "—")
    rtable.add_row(
        "HRV z-score (7d vs 28d)", f"{rt.hrv_z:.2f}" if rt.hrv_z is not None else "—"
    )
    rtable.add_row("RHR 7d mean", f"{rt.rhr_7d_mean}" if rt.rhr_7d_mean else "—")
    rtable.add_row("Sleep 7d mean", f"{rt.sleep_7d_mean}" if rt.sleep_7d_mean else "—")
    console.print(rtable)
    for flag in rt.flags:
        console.print(f"  [yellow]! {flag}[/yellow]")

    goal = storage.load_goal()
    if goal:
        console.print(f"\n[bold]Goal:[/bold] {goal.describe()}")
        handler = build_handler(goal, athlete)
        console.print(
            f"[dim]{handler.briefing().headline}[/dim]"
        )


# --------------------------------------------------------------------
# plan
# --------------------------------------------------------------------


@app.command("plan")
def plan(
    weeks: int = typer.Option(4, help="Plan horizon in weeks."),
    use_opus: bool = typer.Option(
        False, "--opus", help="Use Opus for this plan (more expensive, deeper reasoning)."
    ),
    save: bool = typer.Option(True, help="Save the plan to the database."),
) -> None:
    """Generate a tailored training plan for the next N weeks."""
    settings = get_settings()
    storage = _storage()
    athlete = _require_athlete(storage)
    goal = _require_goal(storage)

    model = settings.planning_model if use_opus else settings.model
    engine = CoachEngine(
        api_key=settings.anthropic_api_key,
        model=model,
        storage=storage,
        athlete=athlete,
        goal=goal,
    )

    user_prompt = (
        f"Generate a {weeks}-week training plan optimised for the current "
        f"goal. Use your tools to ground every decision in the athlete's "
        f"actual data. Today is {date.today().isoformat()}."
    )
    console.print(f"[dim]Calling {model} with {weeks}-week horizon...[/dim]\n")
    reply = engine.run(user_prompt, is_planning=True)

    console.print(Markdown(reply.text))
    console.print(
        f"\n[dim]Model: {reply.model} · "
        f"tools called: {len(reply.tool_calls)} · "
        f"tokens in/out: {reply.usage['input_tokens']}/{reply.usage['output_tokens']} · "
        f"cache read: {reply.usage['cache_read_input_tokens']}[/dim]"
    )

    if save:
        # Persist the raw markdown + metadata as a TrainingPlan row.
        from claudevgarmin.models.plan import TrainingPlan

        tp = TrainingPlan(
            generated_at=datetime.now(tz=timezone.utc),
            goal_id=goal.name,
            horizon_weeks=weeks,
            model=reply.model,
            summary=reply.text[:400],
            periodization="see summary markdown",
            weeks=[],
            assumptions=[],
            open_questions=[],
        )
        plan_id = storage.save_plan(tp)
        # Also dump the full markdown next to the DB so it's easy to review.
        out_path = settings.processed_dir / f"{plan_id}.md"
        out_path.write_text(reply.text)
        console.print(f"[green]\u2713 Plan saved: {out_path}[/green]")


# --------------------------------------------------------------------
# chat
# --------------------------------------------------------------------


@app.command("chat")
def chat(
    message: str = typer.Argument(..., help="Question for the coach."),
    use_opus: bool = typer.Option(False, "--opus"),
) -> None:
    """Ask the coach a single question."""
    settings = get_settings()
    storage = _storage()
    athlete = _require_athlete(storage)
    goal = _require_goal(storage)

    model = settings.planning_model if use_opus else settings.model
    engine = CoachEngine(
        api_key=settings.anthropic_api_key,
        model=model,
        storage=storage,
        athlete=athlete,
        goal=goal,
    )
    reply = engine.run(message, is_planning=False)
    console.print(Markdown(reply.text))
    console.print(
        f"\n[dim]tools called: {len(reply.tool_calls)} · "
        f"in/out tokens: {reply.usage['input_tokens']}/{reply.usage['output_tokens']}[/dim]"
    )


# --------------------------------------------------------------------
# show-last-tools — debug helper
# --------------------------------------------------------------------


@app.command("explain-paces")
def explain_paces() -> None:
    """Print computed training paces from the athlete's best recent effort."""
    storage = _storage()
    athlete = _require_athlete(storage)
    # Borrow the tool dispatcher without firing Claude.
    from claudevgarmin.coach.tools import AthleteDataTools

    tools = AthleteDataTools(
        storage=storage, athlete=athlete, goal_briefing_text=""
    )
    data = json.loads(tools.dispatch("get_performance_metrics", {}))
    paces = data.get("training_paces_s_per_km")
    if not paces:
        console.print("[yellow]No recent race/TT found to derive paces.[/yellow]")
        return
    table = Table(title=f"Training paces (VDOT {data.get('best_recent_vdot')})")
    table.add_column("Pace")
    table.add_column("min/km", justify="right")
    for name, secs in paces.items():
        table.add_row(name, format_seconds(secs))
    console.print(table)


@app.command("reset")
def reset(
    yes: bool = typer.Option(False, "--yes", help="Don't prompt."),
) -> None:
    """Wipe all local athlete data."""
    if not yes:
        typer.confirm("This will delete every activity, goal, and plan. Proceed?", abort=True)
    _storage().reset()
    console.print("[green]\u2713 Reset complete.[/green]")


if __name__ == "__main__":
    app()
