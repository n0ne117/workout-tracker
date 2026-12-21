import io
import json
import zipfile
from datetime import date, datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from fastapi.responses import Response
from sqlalchemy.orm import Session
from app.cache import invalidate_stats_cache
from app.database import get_db
from app.models import (
    Workout, GearItem, WorkoutGear, WorkoutMetrics, RaceEntry, ChallengeItem,
    Exercise, StrengthSet, StrengthTemplate, DayStatus,
)
from app.services.timeutil import FILE_SOURCES, to_local, now_local

router = APIRouter(prefix="/api/backup", tags=["backup"])

MANIFEST_VERSION = "1"


# ── helpers ────────────────────────────────────────────────────────────────────

def _dt(v):
    """datetime → ISO string, or None."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.isoformat()
    return v


def _parse_dt(v):
    """ISO string → datetime, or None."""
    if not v:
        return None
    try:
        return datetime.fromisoformat(v)
    except (ValueError, TypeError):
        return None


def _workout_to_dict(w: Workout) -> dict:
    return {
        "id": w.id,
        "title": w.title,
        "sport": w.sport,
        "started_at": _dt(w.started_at),
        "duration_seconds": w.duration_seconds,
        "moving_time_seconds": w.moving_time_seconds,
        "distance_meters": w.distance_meters,
        "elevation_gain_meters": w.elevation_gain_meters,
        "elevation_loss_meters": w.elevation_loss_meters,
        "avg_heart_rate": w.avg_heart_rate,
        "max_heart_rate": w.max_heart_rate,
        "avg_speed_ms": w.avg_speed_ms,
        "max_speed_ms": w.max_speed_ms,
        "avg_cadence": w.avg_cadence,
        "avg_power_watts": w.avg_power_watts,
        "calories": w.calories,
        "is_race": w.is_race,
        "notes": w.notes,
        "track_points": w.track_points,
        "bbox_min_lat": w.bbox_min_lat,
        "bbox_max_lat": w.bbox_max_lat,
        "bbox_min_lon": w.bbox_min_lon,
        "bbox_max_lon": w.bbox_max_lon,
        "source": w.source,
        "garmin_activity_id": w.garmin_activity_id,
        "original_filename": w.original_filename,
        "created_at": _dt(w.created_at),
        "updated_at": _dt(w.updated_at),
    }


def _gear_to_dict(g: GearItem) -> dict:
    return {
        "id": g.id,
        "name": g.name,
        "type": g.type,
        "note": g.note,
        "max_range": g.max_range,
        "max_range_unit": g.max_range_unit,
        "retired": g.retired,
        "created_at": _dt(g.created_at),
        "updated_at": _dt(g.updated_at),
    }


# Everything but the key and the bookkeeping timestamp; the restore re-keys
# each row onto the workout's new id.
_METRIC_FIELDS = [
    c.name for c in WorkoutMetrics.__table__.columns
    if c.name not in ("workout_id", "updated_at")
]


def _metrics_to_dict(m: WorkoutMetrics) -> dict:
    return {"workout_id": m.workout_id, **{f: getattr(m, f) for f in _METRIC_FIELDS}}


def _strength_payload(db: Session) -> dict:
    """Sets plus the exercises they name, so a restore can re-link both."""
    return {
        "exercises.json": [
            {"id": e.id, "key": e.key, "name": e.name, "primary": e.primary,
             "secondary": e.secondary, "custom": bool(e.custom)}
            for e in db.query(Exercise).all()
        ],
        "strength_sets.json": [
            {"workout_id": s.workout_id, "round": s.round, "position": s.position, "set_no": s.set_no,
             "exercise_id": s.exercise_id, "weight_kg": s.weight_kg, "reps": s.reps}
            for s in db.query(StrengthSet).all()
        ],
    }


def _restore_exercises(db: Session, rows: list) -> dict:
    """Backup exercise id → id here: catalog entries by key, yours by name (created if missing)."""
    by_key = {e.key: e for e in db.query(Exercise).filter(Exercise.key.isnot(None))}
    by_name = {e.name: e for e in db.query(Exercise).all()}
    mapping = {}
    for row in rows:
        ex = by_key.get(row.get("key")) if row.get("key") else None
        ex = ex or by_name.get(row.get("name"))
        if ex is None:
            ex = Exercise(name=row["name"], primary=row.get("primary") or [],
                          secondary=row.get("secondary") or [], custom=True)
            db.add(ex)
            db.flush()
            by_name[ex.name] = ex
        mapping[row.get("id")] = ex.id
    return mapping


def _race_to_dict(r: RaceEntry) -> dict:
    return {
        "id": r.id,
        "name": r.name,
        "distance": r.distance,
        "date": _dt(r.date),
        "location": r.location,
        "website": r.website,
        "notes": r.notes,
        "status": r.status,
        "created_at": _dt(r.created_at),
        "updated_at": _dt(r.updated_at),
    }


def _challenge_to_dict(c: ChallengeItem) -> dict:
    return {
        "id": c.id,
        "name": c.name,
        "distance_km": c.distance_km,
        "purchase_date": _dt(c.purchase_date),
        "use_before": _dt(c.use_before),
        "start_date": _dt(c.start_date),
        "end_date": _dt(c.end_date),
        "year": c.year,
        "notes": c.notes,
        "created_at": _dt(c.created_at),
        "updated_at": _dt(c.updated_at),
    }


def _build_zip(payload: dict, filename: str) -> Response:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in payload.items():
            # Strings and bytes go in verbatim so callers can mix GPX or CSV
            # members into an otherwise-JSON archive.
            if isinstance(data, (str, bytes)):
                zf.writestr(name, data)
            else:
                zf.writestr(name, json.dumps(data, ensure_ascii=False, indent=2))
    # The archive is complete in memory already; sending it whole sets
    # Content-Length, which is what lets the UI show download progress.
    return Response(
        buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# ── endpoints ──────────────────────────────────────────────────────────────────

@router.get("/workouts")
def backup_workouts(db: Session = Depends(get_db)):
    """
    Download a ZIP archive containing all workouts.

    Gear links ride along, with the gear list for reference only: a workouts
    restore leaves gear alone, and uses the names to re-attach the links.
    """
    workouts = db.query(Workout).order_by(Workout.started_at).all()
    metrics  = db.query(WorkoutMetrics).all()
    gear     = db.query(GearItem).all()
    wg_rows  = db.query(WorkoutGear).all()
    manifest = {
        "version": MANIFEST_VERSION,
        "type": "workouts",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "file_times": "local",
        "counts": {"workouts": len(workouts), "workout_metrics": len(metrics),
                   "workout_gear": len(wg_rows)},
    }
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return _build_zip(
        {
            "manifest.json": manifest,
            "workouts.json": [_workout_to_dict(w) for w in workouts],
            "workout_metrics.json": [_metrics_to_dict(m) for m in metrics],
            "gear.json": [_gear_to_dict(g) for g in gear],
            "workout_gear.json": [{"workout_id": r.workout_id, "gear_id": r.gear_id} for r in wg_rows],
            **_strength_payload(db),
        },
        f"workouts_backup_{ts}.zip",
    )


@router.get("/full")
def backup_full(db: Session = Depends(get_db)):
    """Download a ZIP archive containing all data."""
    workouts   = db.query(Workout).order_by(Workout.started_at).all()
    metrics    = db.query(WorkoutMetrics).all()
    gear       = db.query(GearItem).all()
    wg_rows    = db.query(WorkoutGear).all()
    races      = db.query(RaceEntry).order_by(RaceEntry.date).all()
    challenges = db.query(ChallengeItem).all()

    manifest = {
        "version": MANIFEST_VERSION,
        "type": "full",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "file_times": "local",
        "counts": {
            "workouts": len(workouts),
            "workout_metrics": len(metrics),
            "gear": len(gear),
            "workout_gear": len(wg_rows),
            "races": len(races),
            "challenges": len(challenges),
        },
    }
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    return _build_zip(
        {
            "manifest.json": manifest,
            "workouts.json": [_workout_to_dict(w) for w in workouts],
            "workout_metrics.json": [_metrics_to_dict(m) for m in metrics],
            "gear.json": [_gear_to_dict(g) for g in gear],
            "workout_gear.json": [{"workout_id": r.workout_id, "gear_id": r.gear_id} for r in wg_rows],
            "races.json": [_race_to_dict(r) for r in races],
            "challenges.json": [_challenge_to_dict(c) for c in challenges],
            **_strength_payload(db),
            "strength_templates.json": [
                {"name": t.name, "rounds": t.rounds, "exercise_ids": t.exercise_ids}
                for t in db.query(StrengthTemplate).all()
            ],
            "day_status.json": [
                {"date": d.date.isoformat(), "status": d.status} for d in db.query(DayStatus).all()
            ],
        },
        f"full_backup_{ts}.zip",
    )


@router.post("/restore")
async def restore_backup(file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Restore data from a backup ZIP. Existing data is replaced."""
    if not file.filename.lower().endswith(".zip"):
        raise HTTPException(status_code=400, detail="File must be a .zip archive")

    content = await file.read()
    try:
        zf = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Invalid ZIP archive")

    names = zf.namelist()
    if "manifest.json" not in names:
        raise HTTPException(status_code=400, detail="Archive is missing manifest.json — not a valid backup")

    manifest = json.loads(zf.read("manifest.json"))
    backup_type = manifest.get("type", "workouts")
    version = manifest.get("version", "1")
    if version != MANIFEST_VERSION:
        raise HTTPException(status_code=400, detail=f"Unsupported backup version: {version}")

    stats = {"restored": {}, "errors": []}

    # ── Workouts ────────────────────────────────────────────────────────────
    if "workouts.json" in names:
        rows = json.loads(zf.read("workouts.json"))
        # Delete existing workouts with their gear links and metrics. Links are
        # rebuilt below from workout_gear.json; a backup without one (written
        # before links were included in workouts backups) cannot restore them.
        db.query(WorkoutGear).delete()
        db.query(WorkoutMetrics).delete()
        db.query(StrengthSet).delete()
        db.query(Workout).delete()
        db.flush()

        # Backups written before file imports were converted hold those start
        # times in UTC; bring them in line with everything else.
        convert_file_times = manifest.get("file_times") != "local"

        id_map = {}  # old_id → new_id (for workout_gear restore)
        imported = 0
        for row in rows:
            old_id = row.pop("id", None)
            row.pop("created_at", None)
            row.pop("updated_at", None)
            row["started_at"] = _parse_dt(row.get("started_at")) or now_local()
            if convert_file_times and row.get("source") in FILE_SOURCES:
                row["started_at"] = to_local(row["started_at"])
            w = Workout(**{k: v for k, v in row.items() if hasattr(Workout, k)})
            db.add(w)
            db.flush()
            if old_id is not None:
                id_map[old_id] = w.id
            imported += 1
        stats["restored"]["workouts"] = imported

        # ── Metrics ──────────────────────────────────────────────────────────
        if "workout_metrics.json" in names:
            count = 0
            for row in json.loads(zf.read("workout_metrics.json")):
                new_wid = id_map.get(row.get("workout_id"))
                if new_wid:
                    db.add(WorkoutMetrics(workout_id=new_wid,
                                          **{f: row.get(f) for f in _METRIC_FIELDS}))
                    count += 1
            stats["restored"]["workout_metrics"] = count

        # ── Strength sets ────────────────────────────────────────────────────
        if "strength_sets.json" in names:
            ex_map = _restore_exercises(db, json.loads(zf.read("exercises.json"))) if "exercises.json" in names else {}
            count = 0
            for row in json.loads(zf.read("strength_sets.json")):
                new_wid, new_eid = id_map.get(row.get("workout_id")), ex_map.get(row.get("exercise_id"))
                if new_wid and new_eid:
                    db.add(StrengthSet(workout_id=new_wid, exercise_id=new_eid,
                                       **{k: row.get(k) for k in ("round", "position", "set_no", "weight_kg", "reps")}))
                    count += 1
            stats["restored"]["strength_sets"] = count

        if "workout_gear.json" not in names and db.query(GearItem).count():
            stats["errors"].append(
                "This backup has no gear links, so workouts were restored without their gear."
            )

    # ── Gear ────────────────────────────────────────────────────────────────
    gear_id_map = None
    if "gear.json" in names and backup_type == "full":
        rows = json.loads(zf.read("gear.json"))
        db.query(GearItem).delete()
        db.flush()

        gear_id_map = {}
        imported = 0
        for row in rows:
            old_id = row.pop("id", None)
            row.pop("created_at", None)
            row.pop("updated_at", None)
            g = GearItem(**{k: v for k, v in row.items() if hasattr(GearItem, k)})
            db.add(g)
            db.flush()
            if old_id is not None:
                gear_id_map[old_id] = g.id
            imported += 1
        stats["restored"]["gear"] = imported
    elif "gear.json" in names:
        # Workouts-only restore: gear stays as it is, so match the backup's gear
        # onto what exists — same id and name first, then by name alone.
        existing = db.query(GearItem).all()
        by_id = {g.id: g for g in existing}
        by_name = {}
        for g in existing:
            by_name.setdefault(g.name, []).append(g.id)
        gear_id_map = {}
        for row in json.loads(zf.read("gear.json")):
            same = by_id.get(row.get("id"))
            if same is not None and same.name == row.get("name"):
                gear_id_map[row["id"]] = same.id
            elif len(by_name.get(row.get("name"), [])) == 1:
                gear_id_map[row["id"]] = by_name[row["name"]][0]

    # ── WorkoutGear links ────────────────────────────────────────────────────
    if "workouts.json" in names and "workout_gear.json" in names and gear_id_map is not None:
        links = json.loads(zf.read("workout_gear.json"))
        count = 0
        for link in links:
            new_wid = id_map.get(link["workout_id"])
            new_gid = gear_id_map.get(link["gear_id"])
            if new_wid and new_gid:
                db.add(WorkoutGear(workout_id=new_wid, gear_id=new_gid))
                count += 1
        stats["restored"]["workout_gear"] = count
        if count < len(links):
            stats["errors"].append(
                f"{len(links) - count} gear link(s) could not be matched to a workout or gear item."
            )

    # ── Races ────────────────────────────────────────────────────────────────
    if "races.json" in names and backup_type == "full":
        rows = json.loads(zf.read("races.json"))
        db.query(RaceEntry).delete()
        db.flush()

        imported = 0
        for row in rows:
            row.pop("id", None)
            row.pop("created_at", None)
            row.pop("updated_at", None)
            row["date"] = _parse_dt(row.get("date")) or datetime.now(timezone.utc)
            r = RaceEntry(**{k: v for k, v in row.items() if hasattr(RaceEntry, k)})
            db.add(r)
            imported += 1
        stats["restored"]["races"] = imported

    # ── Strength templates ───────────────────────────────────────────────────
    if "strength_templates.json" in names and backup_type == "full":
        ex_map = _restore_exercises(db, json.loads(zf.read("exercises.json"))) if "exercises.json" in names else {}
        db.query(StrengthTemplate).delete()
        count = 0
        for row in json.loads(zf.read("strength_templates.json")):
            ids = [ex_map[i] for i in row.get("exercise_ids") or [] if i in ex_map]
            if ids:
                db.add(StrengthTemplate(name=row["name"], rounds=row.get("rounds") or 1, exercise_ids=ids))
                count += 1
        stats["restored"]["strength_templates"] = count

    # ── Day markers (fit / normal / sick) ────────────────────────────────────
    if "day_status.json" in names and backup_type == "full":
        db.query(DayStatus).delete()
        rows = json.loads(zf.read("day_status.json"))
        for row in rows:
            db.add(DayStatus(date=date.fromisoformat(row["date"]), status=row["status"]))
        stats["restored"]["day_status"] = len(rows)

    # ── Challenges ───────────────────────────────────────────────────────────
    if "challenges.json" in names and backup_type == "full":
        rows = json.loads(zf.read("challenges.json"))
        db.query(ChallengeItem).delete()
        db.flush()

        imported = 0
        for row in rows:
            row.pop("id", None)
            row.pop("created_at", None)
            row.pop("updated_at", None)
            for df in ("purchase_date", "use_before", "start_date", "end_date"):
                row[df] = _parse_dt(row.get(df))
            c = ChallengeItem(**{k: v for k, v in row.items() if hasattr(ChallengeItem, k)})
            db.add(c)
            imported += 1
        stats["restored"]["challenges"] = imported

    db.commit()
    invalidate_stats_cache()
    return {"ok": True, "backup_type": backup_type, "stats": stats}
