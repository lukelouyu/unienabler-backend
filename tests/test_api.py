"""Ported from the Node API tests (apps/api/tests/api.test.js), plus checks that the JSON matches."""
import json

import pytest

from core.activities import priority_score, validate_activity

pytestmark = pytest.mark.django_db

OK = {"name": "Read", "date": "2026-12-15", "startTime": "09:00", "endTime": "10:00", "demand": "LOW"}


def post(client, path, body):
    return client.post(path, data=json.dumps(body), content_type="application/json")


def patch(client, path, body):
    return client.patch(path, data=json.dumps(body), content_type="application/json")


# ---------- Priority and checks ----------
def test_priority_formula():
    assert priority_score(importance=4, urgency=5, commitment=3) == 175


def test_priority_null_when_missing_or_out_of_range():
    assert priority_score(importance=None, urgency=5, commitment=3) is None
    assert priority_score(importance=4, urgency=6, commitment=3) is None


def test_task_needs_name_real_date_and_end_after_start():
    assert validate_activity(OK) is None
    assert "Name" in validate_activity({**OK, "name": " "})
    assert "Date" in validate_activity({**OK, "date": "2026-02-30"})
    assert "End time" in validate_activity({**OK, "endTime": "08:00"})
    assert "Duration" in validate_activity({**OK, "durationMin": 61})
    assert validate_activity({**OK, "importance": True}) == "importance must be 1–5 or null"


# ---------- The HTTP API ----------
def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json() == {"ok": True}
    assert r["Cache-Control"] == "no-store"


def test_phrases_gives_the_9_cards(client):
    items = client.get("/api/phrases").json()["items"]
    assert len(items) == 9
    assert items[0] == {"id": "help", "group": "Help", "icon": "🙋", "label": "I need help", "text": "I need assistance."}


def test_tasks_add_mark_done_delete(client):
    created = post(client, "/api/activities", {**OK, "name": "Read chapter 3", "importance": None, "urgency": None, "commitment": None})
    assert created.status_code == 201
    item = created.json()["item"]
    assert item["completed"] is False
    assert item["priorityScore"] is None

    done = patch(client, f"/api/activities/{item['id']}", {"completed": True})
    assert done.json()["item"]["completed"] is True

    listed = client.get("/api/activities").json()["items"]
    assert any(a["id"] == item["id"] for a in listed)

    assert client.delete(f"/api/activities/{item['id']}").status_code == 200
    assert client.delete(f"/api/activities/{item['id']}").status_code == 404


def test_task_json_shape_matches_the_app(client):
    body = {**OK, "name": "  Essay  ", "importance": 4, "urgency": 5, "commitment": 3, "durationMin": 30, "energy": 2}
    item = post(client, "/api/activities", body).json()["item"]
    assert item == {
        "id": item["id"], "name": "Essay", "date": "2026-12-15", "startTime": "09:00", "endTime": "10:00",
        "demand": "LOW", "importance": 4, "urgency": 5, "commitment": 3, "completed": False,
        "durationMin": 30, "energy": 2, "priorityScore": 175,
    }


def test_bad_task_refused_with_reason(client):
    r = post(client, "/api/activities", {"name": ""})
    assert r.status_code == 400
    assert "Name" in r.json()["error"]


def test_bad_json_and_bad_patch(client):
    r = client.post("/api/activities", data="{oops", content_type="application/json")
    assert r.status_code == 400 and r.json() == {"error": "Invalid JSON"}
    r = post(client, "/api/activities", [1, 2])
    assert r.json() == {"error": "Expected a JSON object"}
    item = post(client, "/api/activities", OK).json()["item"]
    r = patch(client, f"/api/activities/{item['id']}", {"completed": "yes"})
    assert r.status_code == 400 and r.json() == {"error": "completed must be true or false"}


def test_unknown_task_and_unknown_path(client):
    r = patch(client, "/api/activities/not-a-uuid", {"completed": True})
    assert r.status_code == 404 and r.json() == {"error": "Task not found"}
    r = client.get("/api/nothing-here")
    assert r.status_code == 404 and r.json()["error"] == "Endpoint not found"


def test_too_big_body(client):
    r = post(client, "/api/activities", {**OK, "name": "x" * 40000})
    assert r.status_code == 413 and r.json() == {"error": "Payload too large"}


def test_orders(client):
    post(client, "/api/activities", {**OK, "name": "Late high", "date": "2026-12-20", "demand": "HIGH", "importance": 5, "urgency": 5, "commitment": 5})
    post(client, "/api/activities", {**OK, "name": "Early low", "date": "2026-12-10"})
    names = lambda order: [a["name"] for a in client.get(f"/api/activities?order={order}").json()["items"]]
    assert names("chronological") == ["Early low", "Late high"]
    assert names("priority") == ["Late high", "Early low"]
    assert names("demand") == ["Late high", "Early low"]


def test_cors_preflight(client):
    r = client.options("/api/activities", HTTP_ORIGIN="http://localhost:8081", HTTP_ACCESS_CONTROL_REQUEST_METHOD="PATCH",
                       HTTP_ACCESS_CONTROL_REQUEST_HEADERS="content-type,x-device-id")
    assert r.status_code == 200
    assert r["Access-Control-Allow-Origin"] == "*"
    assert "x-device-id" in r["Access-Control-Allow-Headers"]


# ---------- Each phone only sees its own tasks ----------
def test_tasks_need_a_device_id(no_id):
    r = no_id.get("/api/activities")
    assert r.status_code == 400 and r.json() == {"error": "Missing device ID. Please update the app."}
    assert post(no_id, "/api/activities", OK).status_code == 400
    assert no_id.get("/api/phrases").status_code == 200  # phrases are the same for everyone


def test_bad_device_id_refused():
    from django.test import Client
    r = Client(headers={"X-Device-Id": "a b"}).get("/api/activities")
    assert r.status_code == 400 and "Device ID" in r.json()["error"]


def test_phones_cannot_see_or_change_each_others_tasks(client, other_phone):
    item = post(client, "/api/activities", OK).json()["item"]
    assert other_phone.get("/api/activities").json()["items"] == []
    assert patch(other_phone, f"/api/activities/{item['id']}", {"completed": True}).status_code == 404
    assert other_phone.delete(f"/api/activities/{item['id']}").status_code == 404
    mine = client.get("/api/activities").json()["items"]
    assert [a["id"] for a in mine] == [item["id"]] and mine[0]["completed"] is False
