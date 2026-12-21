"""
A daily recovery score from the wellness data Intervals.icu already holds.

Not Garmin's Body Battery, which is computed through the day from continuous
stress data: this is one value per morning, built from what changed against
your own usual — so it is personal, and every point of it can be explained.

Each part is a z-score against the 28 days before (how many of your normal
day-to-day swings above or below usual), clamped to ±3 so one odd reading
can't dominate:

  HRV            higher than usual is better        weight 0.40
  resting HR     lower than usual is better         weight 0.25
  sleep          duration and sleep score           weight 0.25
                 (longer than usual counts at most one swing)
  strain         yesterday's training load, lower   weight 0.10

score = 50 + 20 × (weighted mean of the available parts), within 0–100.
50 is an ordinary day; 70 is one full swing better than usual on every count.
"""
import statistics
from datetime import date, timedelta
from typing import Optional

BASELINE_DAYS = 28
MIN_BASELINE = 7
SCALE = 20
Z_CLAMP = 3.0
MAX_LONG_SLEEP = 1.0

WEIGHTS = {"hrv": 0.40, "restingHR": 0.25, "sleep": 0.25, "strain": 0.10}
LABELS = {"hrv": "HRV", "restingHR": "Resting HR", "sleep": "Sleep", "strain": "Training strain"}

# A typical day-to-day spread never below these, so a very steady metric
# doesn't turn a trivial change into a huge swing.
MIN_SPREAD = {"hrv": 2.0, "restingHR": 1.0, "sleepSecs": 900.0, "sleepScore": 3.0, "load": 10.0}

BANDS = [  # (from score, key, label)
    (70, "high", "Well recovered"),
    (55, "good", "Good"),
    (45, "usual", "As usual"),
    (30, "low", "Below usual"),
    (0, "poor", "Take it easy"),
]


def _z(value: float, history: list, metric: str, higher_is_better: bool = True) -> Optional[float]:
    if value is None or len(history) < MIN_BASELINE:
        return None
    usual = statistics.fmean(history)
    spread = max(statistics.pstdev(history), MIN_SPREAD[metric])
    z = (value - usual) / spread
    if not higher_is_better:
        z = -z
    return max(-Z_CLAMP, min(Z_CLAMP, z))


def band(score: int) -> tuple:
    for low, key, label in BANDS:
        if score >= low:
            return key, label
    return BANDS[-1][1:]


def recovery(days: dict, loads: dict, on: date, exclude=frozenset()) -> Optional[dict]:
    """
    The score for `on`. `days` maps dates to wellness dicts, `loads` maps
    dates to that day's training load (missing = rest day). Dates in
    `exclude` — days marked sick — are left out of the baseline, so a week
    of fever doesn't redefine "usual". None when there is too little data
    to say anything.
    """
    today = days.get(on)
    if not today:
        return None
    window = [d for d in (on - timedelta(days=i) for i in range(1, BASELINE_DAYS + 1)) if d not in exclude]
    past = [days[d] for d in window if d in days]

    def series(key):
        return [p[key] for p in past if p.get(key) is not None]

    parts = {}
    usual = {}

    z = _z(today.get("hrv"), series("hrv"), "hrv")
    if z is not None:
        parts["hrv"] = z
        usual["hrv"] = statistics.fmean(series("hrv"))

    z = _z(today.get("restingHR"), series("restingHR"), "restingHR", higher_is_better=False)
    if z is not None:
        parts["restingHR"] = z
        usual["restingHR"] = statistics.fmean(series("restingHR"))

    # Sleeping longer than usual helps only up to a point: a 12-hour night is
    # as often illness or exhaustion as recovery, so its reward is capped at
    # one typical swing. Short nights count in full.
    duration = _z(today.get("sleepSecs"), series("sleepSecs"), "sleepSecs")
    if duration is not None:
        duration = min(duration, MAX_LONG_SLEEP)
    sleep = [x for x in (duration, _z(today.get("sleepScore"), series("sleepScore"), "sleepScore")) if x is not None]
    if sleep:
        parts["sleep"] = statistics.fmean(sleep)
        if series("sleepSecs"):
            usual["sleep"] = statistics.fmean(series("sleepSecs"))

    # Rest days count as zero load; only days inside the wellness history.
    yesterday = on - timedelta(days=1)
    load_history = [loads.get(d, 0.0) for d in window if d in days]
    z = _z(loads.get(yesterday, 0.0), load_history, "load", higher_is_better=False)
    if z is not None:
        parts["strain"] = z
        usual["strain"] = statistics.fmean(load_history)

    # One signal alone is too thin to call a day.
    if len(parts) < 2:
        return None
    weight = sum(WEIGHTS[k] for k in parts)
    combined = sum(WEIGHTS[k] * v for k, v in parts.items()) / weight
    score = round(max(0, min(100, 50 + SCALE * combined)))
    key, label = band(score)

    values = {
        "hrv": today.get("hrv"),
        "restingHR": today.get("restingHR"),
        "sleep": today.get("sleepSecs"),
        "strain": loads.get(yesterday, 0.0),
    }
    components = [{
        "key": k,
        "label": LABELS[k],
        "value": values[k],
        "usual": round(usual[k], 1) if k in usual else None,
        "z": round(parts[k], 2),
        # What this part moved the score by, in points; together roughly score − 50.
        "points": round(SCALE * WEIGHTS[k] / weight * parts[k], 1),
        "sleep_score": today.get("sleepScore") if k == "sleep" else None,
    } for k in WEIGHTS if k in parts]
    return {"date": on.isoformat(), "score": score, "band": key, "label": label, "components": components}
