"""Track C: a task's reminder (reminderMinutes). The phone schedules the notification itself."""
import json

import pytest

pytestmark = pytest.mark.django_db
OK = {"name": "Read", "date": "2026-12-15", "startTime": "09:00", "endTime": "10:00", "demand": "LOW"}


def post(client, body):
    return client.post("/api/activities", data=json.dumps(body), content_type="application/json")


def patch(client, task_id, body):
    return client.patch(f"/api/activities/{task_id}", data=json.dumps(body), content_type="application/json")


def test_no_reminder_is_left_out(client):
    item = post(client, OK).json()["item"]
    assert "reminderMinutes" not in item


def test_add_a_task_with_a_reminder(client):
    r = post(client, {**OK, "reminderMinutes": 15})
    assert r.status_code == 201 and r.json()["item"]["reminderMinutes"] == 15
    listed = client.get("/api/activities").json()["items"][0]
    assert listed["reminderMinutes"] == 15


def test_change_and_clear_a_reminder(client):
    item = post(client, OK).json()["item"]
    got = patch(client, item["id"], {"reminderMinutes": 30}).json()["item"]
    assert got["reminderMinutes"] == 30
    got = patch(client, item["id"], {"reminderMinutes": None}).json()["item"]
    assert "reminderMinutes" not in got


def test_a_reminder_change_keeps_the_adopted_plan(client):
    from core.models import Activity
    item = post(client, {**OK, "durationMin": 30}).json()["item"]
    Activity.objects.filter(id=item["id"]).update(planned_start="09:15", planned_end="09:45")
    got = patch(client, item["id"], {"reminderMinutes": 5}).json()["item"]
    assert got["plannedStart"] == "09:15" and got["reminderMinutes"] == 5


@pytest.mark.parametrize("value", [0, -5, 1441, 2.5, "15", True])
def test_a_bad_reminder_is_refused(client, value):
    r = post(client, {**OK, "reminderMinutes": value})
    assert r.status_code == 400
    assert r.json() == {"error": "reminderMinutes must be a whole number from 1 to 1440, or null"}
    item = post(client, OK).json()["item"]
    assert patch(client, item["id"], {"reminderMinutes": value}).status_code == 400
