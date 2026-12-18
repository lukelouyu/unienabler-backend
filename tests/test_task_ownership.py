"""Track A: guest tasks, claiming them on sign-in, and keeping accounts apart."""
import pytest
from django.test import Client

from core.models import Activity

from .conftest import PASSWORD, PHONE_A, PHONE_B, bearer, sign_up

pytestmark = pytest.mark.django_db
JSON = "application/json"
TASK = {"name": "Read chapter 3", "date": "2099-01-05", "startTime": "09:00", "endTime": "10:00", "demand": "LOW"}


def _add(c, **extra):
    r = c.post("/api/activities", {**TASK, **extra}, content_type=JSON)
    assert r.status_code == 201, r.content
    return r.json()["item"]["id"]


def _ids(c):
    return {i["id"] for i in c.get("/api/activities").json()["items"]}


def test_register_claims_this_phones_guest_tasks(client):
    task = _add(client)
    body = sign_up(client)
    assert body["claimedTasks"] == 1
    assert Activity.objects.get(id=task).owner.email == "student@example.com"
    assert _ids(bearer(PHONE_A, body["accessToken"])) == {task}


def test_login_claims_guest_tasks_on_a_second_phone(client, other_phone):
    first = _add(client)
    sign_up(client)
    second = _add(other_phone)
    r = other_phone.post("/api/auth/login", {"email": "student@example.com", "password": PASSWORD}, content_type=JSON)
    assert r.json()["claimedTasks"] == 1
    assert _ids(bearer(PHONE_B, r.json()["accessToken"])) == {first, second}


def test_account_tasks_are_seen_from_any_phone(client):
    body = sign_up(client)
    task = _add(bearer(PHONE_A, body["accessToken"]))
    assert _ids(bearer(PHONE_B, body["accessToken"])) == {task}


def test_guest_does_not_see_account_tasks(client):
    body = sign_up(client)
    _add(bearer(PHONE_A, body["accessToken"]))
    assert _ids(client) == set()  # after logout this phone is a guest again


def test_another_accounts_task_is_404(client, other_phone):
    mine = sign_up(client)
    task = _add(bearer(PHONE_A, mine["accessToken"]))
    theirs = sign_up(other_phone, email="other@example.com")
    stranger = bearer(PHONE_B, theirs["accessToken"])
    assert stranger.patch(f"/api/activities/{task}", {"completed": True}, content_type=JSON).status_code == 404
    assert stranger.delete(f"/api/activities/{task}").status_code == 404


def test_claim_leaves_other_phones_and_owned_tasks_alone(client, other_phone):
    other = _add(other_phone)
    sign_up(client)
    assert Activity.objects.get(id=other).owner is None


def test_bad_bearer_on_tasks_is_401_not_guest(client):
    r = Client(headers={"X-Device-Id": PHONE_A, "Authorization": "Bearer expired"}).get("/api/activities")
    assert r.status_code == 401
