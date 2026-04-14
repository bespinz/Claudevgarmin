# claudevgarmin

**A Claude-powered endurance coach designed to beat Garmin Coach at its own
game** — by being precisely, transparently tailored to *this* athlete and
*this* goal instead of running a generic template.

Garmin's built-in Coach is a one-size-fits-most program. It doesn't know
your life constraints, doesn't explain its choices, and can't negotiate
when you're tired. This project gives Claude a full view of your training
history, recovery trend, and stated KPI — then asks it to coach like a
human expert would, with every prescription grounded in specific numbers
pulled from your own data.

## What it does

1. **Ingests your Garmin data.** Parses `.fit` files from a Garmin Connect
   export (or pulls directly via the unofficial `garminconnect` API) and
   stores them in a local SQLite database.
2. **Computes the sports-science core.** TRIMP-weighted training load,
   CTL / ATL / TSB (Banister PMC), ACWR, HRV / RHR trends, Friel HR zones,
   Coggan power zones, VDOT + Daniels training paces, Riegel predictions,
   Critical Velocity.
3. **Lets you state your goal.** Runtime-pluggable KPIs: running race
   target, cycling FTP target, general fitness. Adding a new goal is a
   single class + a registry entry.
4. **Hands the whole thing to Claude as a tool-using coach.** The coach
   prompt is split into a cached sports-science preamble and a dynamic
   athlete briefing. Claude is given tools to query PMC, recovery, recent
   activities, zone distribution, and workout detail — and is required to
   cite specific numbers in every recommendation.
5. **Emits a plan or answers a question.** `coach plan` generates a
   multi-week structured plan with rationale per session; `coach chat`
   answers a one-off question.

## Why it beats Garmin Coach

| Garmin Coach                             | claudevgarmin                                         |
| ---------------------------------------- | ----------------------------------------------------- |
| Template-based plans                     | Plan derived from *your* CTL, TSB, HRV, VDOT, zones   |
| Never explains reasoning                 | Every session has a rationale citing your numbers    |
| Doesn't know life constraints            | Constraints are first-class, enforced by the coach    |
| Can't negotiate mid-week                 | Conversational: `coach chat "I'm wrecked, swap?"`     |
| Opaque internal training-load model      | Transparent TRIMP + Banister PMC you can inspect      |
| One KPI profile (VO2max)                 | Pluggable KPIs: race target, FTP, general fitness     |
| Doesn't flag polarization / monotony     | Seiler polarization + Foster monotony/strain checks   |
| No integration of subjective state / RPE | `coach log-rpe` + `log-wellness` feed into decisions  |

## Quick start

```bash
# 1. Install
pip install -e ".[dev]"

# 2. Configure
cp .env.example .env
# add your ANTHROPIC_API_KEY (and optionally GARMIN_EMAIL/PASSWORD)

# 3. Initialise
coach init-athlete                 # interactive profile
coach set-goal --type running_race \
               --name "Berlin sub-3" \
               --distance-km 42.195 \
               --target-time 2:59:30 \
               --race-date 2026-09-27

# 4. Load data
coach sync --days 90               # OR
coach ingest ~/Downloads/garmin_export/

# 5. See the dashboard
coach status

# 6. Let Claude coach you
coach plan --weeks 6               # full plan, uses Sonnet
coach plan --weeks 12 --opus       # deeper plan, uses Opus
coach chat "Should I race the 10K this weekend or stay in base?"
coach explain-paces                # offline VDOT pace table
```

## Architecture

```
src/claudevgarmin/
├── models/         # Pydantic domain models: Athlete, Activity, Goal, TrainingPlan
├── etl/            # FIT parser, Garmin Connect sync, SQLite storage
├── analysis/       # training_load (PMC), hr_zones, performance (VDOT), recovery
├── goals/          # Pluggable KPI handlers (RunningRace, CyclingFTP, GeneralFitness)
├── coach/          # prompts, tools (Claude tool-use), engine (orchestrator)
├── utils/          # time parsing, helpers
└── cli.py          # Typer entry point
```

### The coach engine

`coach/engine.py` runs a standard Anthropic tool-use loop:

1. Build a 2-block system prompt:
   - a static preamble (sports-science principles, ~2k tokens) marked
     `cache_control: ephemeral` for prompt caching
   - a dynamic athlete + goal briefing
2. Send the user turn with all 7 tool schemas attached.
3. While `stop_reason == "tool_use"`: run the tool, append the result,
   call again. Capped at `MAX_TOOL_ROUNDS` rounds.
4. Return the final assistant text.

Each tool call is a tiny query against local SQLite — no raw tables are
pushed through the context window. This keeps plans cheap on Opus and
reasonable on Sonnet.

### The 7 tools Claude sees

- `get_training_load` — CTL / ATL / TSB / ACWR + interpretation
- `get_recovery_trend` — HRV z-score, RHR delta, sleep, readiness, flags
- `get_recent_activities` — recent workouts with pace / HR / RPE
- `get_performance_metrics` — VDOT, Daniels paces, Riegel predictions
- `get_zone_distribution` — time-in-HR-zone + Seiler polarization index
- `get_workout_details` — per-lap breakdown of any single activity
- `get_goal_brief` — KPI definition + success metrics + risks

## Testing

```bash
pytest               # all tests
pytest -k training   # just the PMC / TRIMP tests
ruff check .         # lint
```

Critical math (TRIMP, Banister PMC, VDOT, Riegel, Friel zones, recovery
scoring) is covered by unit tests with numeric anchors from published
sports-science literature so regressions surface immediately.

## Data privacy

All athlete data stays local — there is no cloud sync. The only network
calls are to the Claude API and (optionally) to Garmin Connect. The
`data/` directory is git-ignored by default.

## Roadmap

- [ ] Wellness sync from Garmin Connect (sleep, HRV, body battery)
- [ ] Strava adapter as an alternative ingest source
- [ ] Plan adherence tracking: did the athlete actually do what was prescribed?
- [ ] Multi-goal orchestration (e.g. running race + strength goal in parallel)
- [ ] Weather / environment context awareness (heat acclimation cues)
- [ ] Web UI once CLI flows are stable
