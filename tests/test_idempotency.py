"""DEF-004: a create that is sent twice (the phone lost the first answer and resent it) makes one task."""
import json

import pytest

from core.models import Activity
from tests.conftest import PHONE_A

pytestmark = pytest.mark.django_db

OK = {"name": "Read", "date": "2026-12-15", "startTime": "09:00", "endTime": "10:00", "demand": "LOW"}
KEY = "6f1c2a9e-0b7d-4e55-9a3c-1d2e3f405162"


def create(client, body=OK, key=KEY):
    headers = {"Idempotency-Key": key} if key else {}
    return client.post("/api/activities", data=json.dumps(body), content_type="application/json", headers=headers)


def test_same_key_twice_makes_one_task_and_gives_the_same_item(client):
    first = create(client)
    again = create(client)
    assert first.status_code == 201
    assert again.status_code == 200
    assert again.json()["item"] == first.json()["item"]
    assert Activity.objects.filter(device_id=PHONE_A).count() == 1


def test_different_keys_make_two_tasks(client):
    create(client, key=KEY)
    create(client, key="7f1c2a9e-0b7d-4e55-9a3c-1d2e3f405163")
    assert Activity.objects.filter(device_id=PHONE_A).count() == 2


def test_no_key_still_works_like_before(client):
    assert create(client, key=None).status_code == 201
    assert create(client, key=None).status_code == 201
    assert Activity.objects.filter(device_id=PHONE_A).count() == 2


def test_keys_are_per_phone(client, other_phone):
    create(client)
    theirs = create(other_phone)
    assert theirs.status_code == 201
    assert theirs.json()["item"]["id"] != create(client).json()["item"]["id"]


def test_bad_key_is_rejected_and_saves_nothing(client):
    r = create(client, key="bad key!")
    assert r.status_code == 400
    assert "Idempotency-Key" in r.json()["error"]
    assert Activity.objects.count() == 0

