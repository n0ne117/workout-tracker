"""
The home page: how recovered you are this morning, and this week's training
against last week's. Sleep and the at-a-glance metrics come from
/api/wellness on the page itself, which already knows how to explain them.
"""
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Workout, WorkoutMetrics, WellnessDay
from app.services.recovery import BASELINE_DAYS, recovery

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])

HISTORY_DAYS = 14


def _daily_loads(db: Session, since: date) -> dict:
    """Training load per local day (started_at is local time)."""
    day = func.date(Workout.started_at)
    rows = (db.query(day, func.sum(WorkoutMetrics.icu_training_load))
            .join(WorkoutMetrics, WorkoutMetrics.workout_id == Workout.id)
            .filter(Workout.started_at >= since)
            .group_by(day).all())
    return {date.fromisoformat(d): float(v or 0) for d, v in rows}


def _week(db: Session, start: date, end: date, loads: dict) -> dict:
    """Totals and a per-day strip for the days start..end (inclusive)."""
    workouts = (db.query(Workout)
                .filter(Workout.started_at >= start, Workout.started_at < end + timedelta(days=1))
                .order_by(Workout.started_at).all())
    days = []
    for i in range((end - start).days + 1):
        d = start + timedelta(days=i)
        on = [w for w in workouts if w.started_at.date() == d]
        days.append({
            "date": d.isoformat(),
            "minutes": round(sum((w.moving_time_seconds or w.duration_seconds or 0) for w in on) / 60),
            "load": round(loads.get(d, 0.0), 1),
            "count": len(on),
        })
    return {
        "start": start.isoformat(), "end": end.isoformat(),
        "count": len(workouts),
        "minutes": sum(x["minutes"] for x in days),
        # Exact, so the total formats like each workout's own time does.
        "seconds": sum((w.moving_time_seconds or w.duration_seconds or 0) for w in workouts),
        "distance_km": round(sum((w.distance_meters or 0) for w in workouts) / 1000, 1),
        "load": round(sum(x["load"] for x in days), 1),
        "days": days,
        "workouts": workouts,
    }


@router.get("")
def dashboard(db: Session = Depends(get_db)):
    today = date.today()

    # ── Recovery: the latest morning with wellness data, and the days before ──
    since = today - timedelta(days=BASELINE_DAYS + HISTORY_DAYS + 1)
    days = {w.date: dict(w.data) for w in db.query(WellnessDay).filter(WellnessDay.date >= since)}
    loads = _daily_loads(db, since)
    latest = max((d for d in days if d <= today), default=None)
    history = []
    for i in range(HISTORY_DAYS - 1, -1, -1):
        d = today - timedelta(days=i)
        r = recovery(days, loads, d)
        history.append({"date": d.isoformat(), "score": r["score"] if r else None})
    current = recovery(days, loads, latest) if latest else None

    form = None
    if latest and days[latest].get("ctl") is not None and days[latest].get("atl") is not None:
        ctl, atl = days[latest]["ctl"], days[latest]["atl"]
        form = {"ctl": round(ctl, 1), "atl": round(atl, 1), "tsb": round(ctl - atl, 1)}

    # ── Training: this week (Monday to today) against all of last week ───────
    monday = today - timedelta(days=today.weekday())
    this_week = _week(db, monday, monday + timedelta(days=6), loads)
    last_week = _week(db, monday - timedelta(days=7), monday - timedelta(days=1), loads)
    workouts = this_week.pop("workouts")
    last_week.pop("workouts")
    metrics = {m.workout_id: m.icu_training_load for m in
               db.query(WorkoutMetrics).filter(WorkoutMetrics.workout_id.in_([w.id for w in workouts]))} if workouts else {}

    return {
        "today": today.isoformat(),
        "wellness_date": latest.isoformat() if latest else None,
        "recovery": current,
        "recovery_history": history,
        "form": form,
        "this_week": this_week,
        "last_week": last_week,
        "workouts": [{
            "id": w.id, "title": w.title, "sport": w.sport, "started_at": w.started_at.isoformat(),
            "moving_time_seconds": w.moving_time_seconds or w.duration_seconds,
            "distance_meters": w.distance_meters, "load": metrics.get(w.id),
        } for w in reversed(workouts)],
    }
