"""Recovery score and the dashboard endpoint."""
import random
from datetime import date, datetime, timedelta

from app.models import WellnessDay, WorkoutMetrics
from app.services.recovery import recovery

from conftest import add_workout

TODAY = date(2026, 12, 21)


def _history(n=28, seed=1):
    """A steady month: HRV ~55, resting HR ~48, 7.3 h sleep, score ~80."""
    rnd = random.Random(seed)
    return {TODAY - timedelta(days=i): {
        "hrv": 55 + rnd.gauss(0, 4), "restingHR": 48 + rnd.gauss(0, 1.5),
        "sleepSecs": 7.3 * 3600 + rnd.gauss(0, 1800), "sleepScore": 80 + rnd.gauss(0, 5),
    } for i in range(1, n + 1)}


def test_a_good_morning_scores_high_and_a_bad_one_low():
    days = _history()
    days[TODAY] = {"hrv": 66, "restingHR": 45, "sleepSecs": 8.2 * 3600, "sleepScore": 92}
    good = recovery(days, {}, TODAY)
    days[TODAY] = {"hrv": 42, "restingHR": 53, "sleepSecs": 5.5 * 3600, "sleepScore": 60}
    bad = recovery(days, {TODAY - timedelta(days=1): 150}, TODAY)
    assert good["score"] >= 70 and good["band"] == "high"
    assert bad["score"] <= 30 and bad["label"] == "Take it easy"


def test_an_ordinary_day_is_near_fifty_and_points_explain_the_score():
    days = _history()
    days[TODAY] = {"hrv": 55, "restingHR": 48, "sleepSecs": 7.3 * 3600, "sleepScore": 80}
    r = recovery(days, {}, TODAY)
    assert 40 <= r["score"] <= 60
    assert abs(50 + sum(c["points"] for c in r["components"]) - r["score"]) <= 1.5
    assert {c["key"] for c in r["components"]} == {"hrv", "restingHR", "sleep", "strain"}


def test_hard_training_yesterday_costs_points():
    days = _history()
    days[TODAY] = {"hrv": 55, "restingHR": 48, "sleepSecs": 7.3 * 3600, "sleepScore": 80}
    rested = recovery(days, {}, TODAY)["score"]
    loads = {TODAY - timedelta(days=i): 40.0 for i in range(2, 29, 3)}
    loads[TODAY - timedelta(days=1)] = 160.0
    assert recovery(days, loads, TODAY)["score"] < rested


def test_too_little_data_gives_no_score():
    days = _history(n=4)
    days[TODAY] = {"hrv": 60, "restingHR": 46}
    assert recovery(days, {}, TODAY) is None
    assert recovery({}, {}, TODAY) is None


def test_one_odd_reading_cannot_run_off_the_scale():
    days = _history()
    days[TODAY] = {"hrv": 400, "restingHR": 48, "sleepSecs": 7.3 * 3600, "sleepScore": 80}
    hrv = next(c for c in recovery(days, {}, TODAY)["components"] if c["key"] == "hrv")
    assert hrv["z"] == 3.0


def test_dashboard_endpoint(client, db):
    today = date.today()
    for i, d in enumerate(sorted(_history().keys())):
        db.add(WellnessDay(date=today - (TODAY - d), data={**_history()[d], "ctl": 30.0, "atl": 25.0}))
    db.add(WellnessDay(date=today, data={"hrv": 60, "restingHR": 46, "sleepSecs": 28000, "sleepScore": 88,
                                         "ctl": 31.0, "atl": 27.5}))
    db.commit()
    monday = today - timedelta(days=today.weekday())
    w = add_workout(client, title="This week", started_at=f"{monday.isoformat()}T07:00:00")
    db.add(WorkoutMetrics(workout_id=w["id"], icu_training_load=55))
    db.commit()
    add_workout(client, title="Last week", started_at=f"{(monday - timedelta(days=3)).isoformat()}T07:00:00")

    body = client.get("/api/dashboard").json()
    assert body["wellness_date"] == today.isoformat()
    assert body["recovery"]["score"] > 50
    assert body["form"] == {"ctl": 31.0, "atl": 27.5, "tsb": 3.5}
    assert len(body["recovery_history"]) == 14 and body["recovery_history"][-1]["score"] == body["recovery"]["score"]
    assert body["this_week"]["count"] == 1 and body["this_week"]["load"] == 55
    assert len(body["this_week"]["days"]) == 7 and body["last_week"]["count"] == 1
    assert [x["title"] for x in body["workouts"]] == ["This week"] and body["workouts"][0]["load"] == 55


def test_dashboard_without_any_data(client):
    body = client.get("/api/dashboard").json()
    assert body["recovery"] is None and body["wellness_date"] is None and body["this_week"]["count"] == 0


def test_a_very_long_night_is_not_extra_recovery():
    days = _history()
    days[TODAY] = {"hrv": 55, "restingHR": 48, "sleepSecs": 8.0 * 3600, "sleepScore": 80}
    long_ish = recovery(days, {}, TODAY)
    days[TODAY] = {**days[TODAY], "sleepSecs": 12.0 * 3600}
    very_long = recovery(days, {}, TODAY)
    sleep = lambda r: next(c for c in r["components"] if c["key"] == "sleep")["z"]
    assert sleep(very_long) <= 1.0 and very_long["score"] <= long_ish["score"] + 2
