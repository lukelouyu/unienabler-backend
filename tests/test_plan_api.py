"""POST /api/plan and POST /api/plan/adopt."""
import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest

from core import plans

pytestmark = pytest.mark.django_db
SGT = ZoneInfo("Asia/Singapore")
TODAY, TOMORROW, YESTERDAY = "2026-12-16", "2026-12-17", "2026-12-15"


@pytest.fixture
def clock(monkeypatch):
    """Pretend it's 16 Dec 2026, 08:00 in Singapore. Move it with clock.set(h, m)."""
    class Clock:
        now = datetime(2026, 12, 16, 8, 0, tzinfo=SGT)

        def set(self, h, m):
            self.now = self.now.replace(hour=h, minute=m)

    c = Clock()
    monkeypatch.setattr(plans, "now_local", lambda: c.now)
    return c


def post(client, path, body):
    return client.post(path, data=json.dumps(body), content_type="application/json")


def add(client, **task):
    body = {"date": TOMORROW, "demand": "MEDIUM", **task}
    r = post(client, "/api/activities", body)
    assert r.status_code == 201, r.json()
    return r.json()["item"]["id"]


def practice_day(client, date=TOMORROW):
    """The practice day from the app's scripts/try-plan.ts."""
    ids = {}
    ids["class"] = add(client, date=date, name="CS2113 Tutorial", startTime="10:00", endTime="11:00", energy=3, sensory=4)
    ids["study"] = add(client, date=date, name="Study session", startTime="08:00", endTime="20:00", durationMin=90,
                       urgency=5, importance=5, commitment=4, energy=4, sensory=2)
    ids["slides"] = add(client, date=date, name="Review slides", startTime="08:00", endTime="10:00", durationMin=45,
                        urgency=4, importance=3, commitment=3, energy=2, sensory=1)
    ids["read"] = add(client, date=date, name="Read chapter 3", startTime="08:00", endTime="20:00", durationMin=20,
                      energy=2, sensory=1)
    return ids


def test_plan_matches_the_apps_practice_day(client, clock):
    ids = practice_day(client)
    r = post(client, "/api/plan", {"date": TOMORROW})
    assert r.status_code == 200
    plan = r.json()
    assert [(i["id"], i["start"], i["end"]) for i in plan["items"]] == [
        (ids["slides"], "08:00", "08:50"), (ids["read"], "09:15", "09:35"), (ids["study"], "11:15", "13:10")]
    assert plan["items"][1]["reason"] == "Priority 54 · Peak hours · 25 min after Review slides"
    assert plan["missed"] == []
    assert plan["energy"] == 11 and plan["energyBudget"] == 15 and plan["overBudget"] is False
    assert plan["sensoryClose"] is False
    assert plan["rounds"][0] == {"id": ids["slides"], "name": "Review slides", "start": "08:00", "minutes": 25, "breakMinutes": 5}


def test_plan_saves_nothing(client, clock):
    practice_day(client)
    post(client, "/api/plan", {"date": TOMORROW})
    assert all("plannedStart" not in a for a in client.get("/api/activities").json()["items"])


def test_plan_only_uses_this_phones_tasks_for_that_date(client, other_phone, clock):
    add(other_phone, name="Someone else's", startTime="08:00", endTime="20:00", durationMin=30)
    add(client, date="2026-12-20", name="Another day", startTime="08:00", endTime="20:00", durationMin=30)
    plan = post(client, "/api/plan", {"date": TOMORROW}).json()
    assert plan["items"] == [] and plan["missed"] == []


def test_today_starts_after_now(client, clock):
    clock.set(8, 0)  # next start on the quarter hour after 08:01 is 08:15
    add(client, date=TODAY, name="Essay", startTime="08:00", endTime="12:00", durationMin=30)
    assert post(client, "/api/plan", {"date": TODAY}).json()["items"][0]["start"] == "08:15"


def test_missed_tasks_say_why(client, clock):
    clock.set(8, 0)  # plans today can start at 08:15 at the earliest
    add(client, date=TODAY, name="Class", startTime="09:00", endTime="10:00")  # no duration: fixed, not planned or missed
    add(client, date=TODAY, name="Too late now", startTime="08:00", endTime="08:30", durationMin=30)
    plan = post(client, "/api/plan", {"date": TODAY}).json()
    assert plan["items"] == []
    assert [(m["name"], m["reason"]) for m in plan["missed"]] == [("Too late now", "Not enough time left in this window.")]


def test_energy_budget(client, clock):
    practice_day(client)
    plan = post(client, "/api/plan", {"date": TOMORROW, "preferences": {"energyBudget": 10}}).json()
    assert plan["energyBudget"] == 10 and plan["overBudget"] is True


@pytest.mark.parametrize("body, message", [
    ({}, "Date must be a real YYYY-MM-DD date"),
    ({"date": "2026-02-30"}, "Date must be a real YYYY-MM-DD date"),
    ({"date": YESTERDAY}, "That day has passed. Choose today or a later day."),
    ({"date": TOMORROW, "preferences": {"energyBudget": 0}}, "energyBudget must be a whole number from 1 to 50"),
    ({"date": TOMORROW, "preferences": []}, "preferences must be an object"),
])
def test_bad_plan_requests(client, clock, body, message):
    r = post(client, "/api/plan", body)
    assert r.status_code == 400 and r.json() == {"error": message}


def test_plan_needs_a_device_id(no_id, clock):
    assert post(no_id, "/api/plan", {"date": TOMORROW}).status_code == 400


# ---------- Use this plan ----------
def adopt_body(plan, **extra):
    return {"date": plan["date"], "items": [{"id": i["id"], "start": i["start"], "end": i["end"]} for i in plan["items"]], **extra}


def test_use_this_plan_saves_the_times(client, clock):
    ids = practice_day(client)
    plan = post(client, "/api/plan", {"date": TOMORROW}).json()
    r = post(client, "/api/plan/adopt", adopt_body(plan))
    assert r.status_code == 200
    by_id = {a["id"]: a for a in r.json()["items"]}
    assert (by_id[ids["study"]]["plannedStart"], by_id[ids["study"]]["plannedEnd"]) == ("11:15", "13:10")
    assert by_id[ids["study"]]["startTime"] == "08:00"  # the task's window doesn't change
    assert "plannedStart" not in by_id[ids["class"]]     # fixed events keep their own times
    listed = {a["id"]: a for a in client.get("/api/activities").json()["items"]}
    assert listed[ids["slides"]]["plannedStart"] == "08:00"


def test_new_plan_replaces_the_old_one(client, clock):
    ids = practice_day(client)
    post(client, "/api/plan/adopt", adopt_body(post(client, "/api/plan", {"date": TOMORROW}).json()))
    client.patch(f"/api/activities/{ids['read']}", data=json.dumps({"completed": True}), content_type="application/json")
    plan = post(client, "/api/plan", {"date": TOMORROW}).json()
    assert ids["read"] not in [i["id"] for i in plan["items"]]
    items = {a["id"]: a for a in post(client, "/api/plan/adopt", adopt_body(plan)).json()["items"]}
    assert "plannedStart" not in items[ids["read"]]


def test_refused_if_tasks_changed(client, clock):
    practice_day(client)
    plan = post(client, "/api/plan", {"date": TOMORROW}).json()
    add(client, name="Urgent new thing", startTime="08:00", endTime="20:00", durationMin=60, urgency=5, importance=5, commitment=5)
    r = post(client, "/api/plan/adopt", adopt_body(plan))
    assert r.status_code == 409
    assert r.json() == {"error": "Your tasks changed since this plan was made. Please make a new plan."}


def test_refused_if_a_start_time_has_passed(client, clock):
    clock.set(8, 0)
    add(client, date=TODAY, name="Essay", startTime="08:00", endTime="12:00", durationMin=30)
    plan = post(client, "/api/plan", {"date": TODAY}).json()  # Essay at 08:15
    clock.set(8, 20)
    r = post(client, "/api/plan/adopt", adopt_body(plan))
    assert r.status_code == 409
    assert r.json() == {"error": "A start time in this plan has passed. Please make a new plan."}


def test_another_phone_cannot_adopt_my_plan(client, other_phone, clock):
    practice_day(client)
    plan = post(client, "/api/plan", {"date": TOMORROW}).json()
    assert post(other_phone, "/api/plan/adopt", adopt_body(plan)).status_code == 409


def test_bad_adopt_items(client, clock):
    r = post(client, "/api/plan/adopt", {"date": TOMORROW, "items": [{"id": "x", "start": "9:00", "end": "10:00"}]})
    assert r.status_code == 400 and r.json() == {"error": "Times must be HH:mm"}
    r = post(client, "/api/plan/adopt", {"date": TOMORROW})
    assert r.status_code == 400 and r.json() == {"error": "items must be a list"}
