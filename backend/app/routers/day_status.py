"""
A per-day marker of how you felt — fit, normal or sick. A general indicator,
set by hand; sick days are left out of the recovery score's baselines and
of the Health page's "usual". It stays in this app (not sent to Intervals.icu).
"""
from datetime import date, timedelta
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import DAY_STATUSES, DayStatus

router = APIRouter(prefix="/api/day-status", tags=["day-status"])


def sick_days(db: Session, since: Optional[date] = None) -> set:
    q = db.query(DayStatus.date).filter(DayStatus.status == "sick")
    if since:
        q = q.filter(DayStatus.date >= since)
    return {d for (d,) in q}


@router.get("")
def list_statuses(days: Optional[int] = None, db: Session = Depends(get_db)):
    """Marked days, oldest first; the last `days` only when given."""
    q = db.query(DayStatus).order_by(DayStatus.date)
    if days:
        q = q.filter(DayStatus.date > date.today() - timedelta(days=days))
    return [{"date": s.date.isoformat(), "status": s.status} for s in q]


class StatusIn(BaseModel):
    status: str


@router.put("/{day}")
def set_status(day: date, body: StatusIn, db: Session = Depends(get_db)):
    if body.status not in DAY_STATUSES:
        raise HTTPException(status_code=422, detail=f"status must be one of {DAY_STATUSES}")
    if day > date.today():
        raise HTTPException(status_code=422, detail="Can't mark a day that hasn't happened yet")
    db.merge(DayStatus(date=day, status=body.status))
    db.commit()
    return {"date": day.isoformat(), "status": body.status}


@router.delete("/{day}")
def clear_status(day: date, db: Session = Depends(get_db)):
    db.query(DayStatus).filter(DayStatus.date == day).delete()
    db.commit()
    return {"ok": True}
