"""Editing tasks, the ?from=/?to= filter, and the per-phone task cap."""
import json

import pytest

from core import api as api_module

pytestmark = pytest.mark.django_db
OK = {"name": "Read", "date": "2026-12-15", "startTime": "09:00", "endTime": "10:00", "demand": "LOW"}


def post(client, body):
    return client.post("/api/activities", data=json.dumps(body), content_type="application/json")


def patch(client, task_id, body):
    return client.patch(f"/api/activities/{task_id}", data=json.dumps(body), content_type="application/json")


def new_task(client, **fields):
    return post(client, {**OK, **fields}).json()["item"]


def test_edit_fields(client):
    item = new_task(client)
    r = patch(client, item["id"], {"name": "  Read chapter 4 ", "importance": 4, "urgency": 5, "commitment": 3, "durationMin": 30})
    assert r.status_code == 200
    got = r.json()["item"]
    assert got["name"] == "Read chapter 4" and got["durationMin"] == 30 and got["priorityScore"] == 175
    assert got["completed"] is False


def test_edit_and_mark_done_together(client):
    item = new_task(client)
    got = patch(client, item["id"], {"demand": "HIGH", "completed": True}).json()["item"]
    assert got["demand"] == "HIGH" and got["completed"] is True


def test_edit_can_clear_a_rating_or_duration(client):
    item = new_task(client, importance=4, durationMin=30)
    got = patch(client, item["id"], {"importance": None, "durationMin": None}).json()["item"]
    assert got["importance"] is None and got["priorityScore"] is None and "durationMin" not in got


def test_edit_uses_the_same_checks_as_adding(client):
    item = new_task(client)
    r = patch(client, item["id"], {"endTime": "08:00"})
    assert r.status_code == 400 and r.json() == {"error": "End time must be after start time"}
    r = patch(client, item["id"], {"durationMin": 61})
    assert r.json() == {"error": "Duration must fit the available window"}
    r = patch(client, item["id"], {"startTime": "08:00", "durationMin": 61})  # fits once the window is longer
    assert r.status_code == 200


@pytest.mark.parametrize("body, message", [
    ({}, "Nothing to change"),
    ({"priorityScore": 5}, "Unknown field: priorityScore"),
    ({"id": "x"}, "Unknown field: id"),
    ({"completed": "yes"}, "completed must be true or false"),
])
def test_bad_edits(client, body, message):
    item = new_task(client)
    r = patch(client, item["id"], body)
    assert r.status_code == 400 and r.json() == {"error": message}


def test_changing_times_clears_an_adopted_plan(client):
    from core.models import Activity
    item = new_task(client, durationMin=30)
    Activity.objects.filter(id=item["id"]).update(planned_start="09:00", planned_end="09:30")
    assert patch(client, item["id"], {"name": "Renamed"}).json()["item"]["plannedStart"] == "09:00"
    assert "plannedStart" not in patch(client, item["id"], {"endTime": "11:00"}).json()["item"]


def test_another_phone_cannot_edit(client, other_phone):
    item = new_task(client)
    assert patch(other_phone, item["id"], {"name": "Hacked"}).status_code == 404


def test_date_range(client):
    for day in ("2026-12-14", "2026-12-15", "2026-12-16", "2026-12-20"):
        new_task(client, date=day, name=day)
    names = lambda q: [a["name"] for a in client.get("/api/activities" + q).json()["items"]]
    assert names("?from=2026-12-15&to=2026-12-16") == ["2026-12-15", "2026-12-16"]
    assert names("?from=2026-12-16") == ["2026-12-16", "2026-12-20"]
    assert names("?to=2026-12-14") == ["2026-12-14"]
    assert len(names("")) == 4


@pytest.mark.parametrize("query, message", [
    ("?from=2026-13-01", "from must be a real YYYY-MM-DD date"),
    ("?to=soon", "to must be a real YYYY-MM-DD date"),
    ("?from=2026-12-16&to=2026-12-15", "to must be on or after from"),
])
def test_bad_date_range(client, query, message):
    r = client.get("/api/activities" + query)
    assert r.status_code == 400 and r.json() == {"error": message}


def test_task_cap_per_phone(client, other_phone, monkeypatch):
    monkeypatch.setattr(api_module, "MAX_TASKS_PER_PHONE", 2)
    new_task(client)
    new_task(client)
    r = post(client, OK)
    assert r.status_code == 400 and r.json() == {"error": "You have 2 tasks, the most allowed. Delete some old ones first."}
    assert post(other_phone, OK).status_code == 201  # the cap is per phone
