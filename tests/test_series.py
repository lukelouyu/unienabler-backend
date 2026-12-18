"""Track B: weekly series, skipped dates, clashes, edit/delete scopes, and Plan my day."""
from datetime import datetime

import pytest
from django.utils import timezone

from core import plans
from core.models import Activity, Series

from .conftest import PHONE_A, bearer, sign_up

pytestmark = pytest.mark.django_db
JSON = "application/json"
# Mondays in Jan–Feb 2099: 5, 12, 19, 26 Jan, 2 Feb.
CLASS = {
    "name": "CS2113 Lecture", "startTime": "14:00", "endTime": "16:00", "demand": "MEDIUM",
    "firstDate": "2099-01-05", "lastDate": "2099-02-02",
}


def _create(c, **extra):
    r = c.post("/api/series", {**CLASS, **extra}, content_type=JSON)
    assert r.status_code == 201, r.content
    return r.json()["series"]


def _dates(series):
    return [s["date"] for s in series["sessions"]]


# ----- making a series -----

def test_weekly_sessions_on_the_first_dates_weekday(client):
    s = _create(client)
    assert _dates(s) == ["2099-01-05", "2099-01-12", "2099-01-19", "2099-01-26", "2099-02-02"]
    assert [x["occurrenceIndex"] for x in s["sessions"]] == [0, 1, 2, 3, 4]
    assert all(x["seriesId"] == s["id"] and "durationMin" not in x for x in s["sessions"])


def test_skipped_dates_are_left_out_and_reported(client):
    s = _create(client, skipDates=["2099-01-19"])
    assert "2099-01-19" not in _dates(s)
    assert s["skippedDates"] == ["2099-01-19"]
    assert Activity.objects.count() == 4  # nothing saved for the holiday


def test_explicit_teaching_dates(client):
    s = _create(client, firstDate=None, lastDate=None, dates=["2099-01-12", "2099-01-05"])
    assert _dates(s) == ["2099-01-05", "2099-01-12"]


def test_explicit_dates_must_share_a_weekday(client):
    r = client.post("/api/series", {**CLASS, "dates": ["2099-01-05", "2099-01-06"]}, content_type=JSON)
    assert r.status_code == 400


@pytest.mark.parametrize("change, message", [
    ({"lastDate": "2099-01-01"}, "lastDate"),
    ({"endTime": "13:00"}, "End time"),
    ({"name": ""}, "Name"),
    ({"skipDates": ["2099-01-05", "2099-01-12", "2099-01-19", "2099-01-26", "2099-02-02"]}, "no sessions"),
])
def test_bad_series_are_400(client, change, message):
    r = client.post("/api/series", {**CLASS, **change}, content_type=JSON)
    assert r.status_code == 400 and message in r.json()["error"]


def test_sessions_appear_in_the_task_list(client):
    _create(client)
    items = client.get("/api/activities?from=2099-01-05&to=2099-01-05").json()["items"]
    assert [i["name"] for i in items] == ["CS2113 Lecture"]


# ----- clashes -----

def test_clash_with_a_set_time_task_is_409_naming_it(client):
    client.post("/api/activities", {"name": "Tutorial", "date": "2099-01-12", "startTime": "15:00",
                                    "endTime": "16:00", "demand": "LOW"}, content_type=JSON)
    r = client.post("/api/series", CLASS, content_type=JSON)
    assert r.status_code == 409
    assert "Tutorial" in r.json()["error"] and r.json()["conflict"]["date"] == "2099-01-12"
    assert not Series.objects.exists()


def test_flexible_task_does_not_clash(client):
    client.post("/api/activities", {"name": "Reading", "date": "2099-01-12", "startTime": "09:00",
                                    "endTime": "18:00", "demand": "LOW", "durationMin": 60}, content_type=JSON)
    assert client.post("/api/series", CLASS, content_type=JSON).status_code == 201


def test_touching_times_do_not_clash(client):
    client.post("/api/activities", {"name": "Lab", "date": "2099-01-12", "startTime": "16:00",
                                    "endTime": "17:00", "demand": "LOW"}, content_type=JSON)
    assert client.post("/api/series", CLASS, content_type=JSON).status_code == 201


def test_another_phones_class_does_not_clash(client, other_phone):
    _create(other_phone)
    assert client.post("/api/series", CLASS, content_type=JSON).status_code == 201


# ----- edit scopes -----

def _patch(c, s, scope, session=None, **changes):
    q = f"?scope={scope}" + (f"&session={session}" if session else "")
    return c.patch(f"/api/series/{s['id']}{q}", changes, content_type=JSON)


def test_edit_one_session_only(client):
    s = _create(client)
    third = s["sessions"][2]["id"]
    r = _patch(client, s, "one", third, startTime="15:00", endTime="17:00")
    assert r.status_code == 200 and r.json()["changed"] == 1
    times = [(x["startTime"], x["seriesOverride"]) for x in r.json()["series"]["sessions"]]
    assert times[2] == ("15:00", True)
    assert all(t == ("14:00", False) for i, t in enumerate(times) if i != 2)


def test_edit_this_and_later(client):
    s = _create(client)
    r = _patch(client, s, "future", s["sessions"][3]["id"], name="CS2113 Lecture (new room)")
    names = [x["name"] for x in r.json()["series"]["sessions"]]
    assert names[:3] == ["CS2113 Lecture"] * 3
    assert names[3:] == ["CS2113 Lecture (new room)"] * 2


def test_edit_whole_series_keeps_single_session_overrides(client):
    s = _create(client)
    _patch(client, s, "one", s["sessions"][1]["id"], startTime="09:00", endTime="11:00")
    r = _patch(client, s, "all", startTime="13:00", endTime="15:00")
    starts = [x["startTime"] for x in r.json()["series"]["sessions"]]
    assert starts == ["13:00", "09:00", "13:00", "13:00", "13:00"]
    assert r.json()["series"]["startTime"] == "13:00"


def test_a_task_edit_on_a_session_counts_as_an_override(client):
    s = _create(client)
    first = s["sessions"][0]["id"]
    client.patch(f"/api/activities/{first}", {"name": "Moved lecture"}, content_type=JSON)
    r = _patch(client, s, "all", name="Renamed")
    assert r.json()["series"]["sessions"][0]["name"] == "Moved lecture"


def test_edit_into_a_clash_is_409(client):
    s = _create(client)
    client.post("/api/activities", {"name": "Tutorial", "date": "2099-01-26", "startTime": "10:00",
                                    "endTime": "11:00", "demand": "LOW"}, content_type=JSON)
    r = _patch(client, s, "all", startTime="10:00", endTime="12:00")
    assert r.status_code == 409


def test_scope_needs_a_session(client):
    s = _create(client)
    assert _patch(client, s, "future", name="X").status_code == 400
    assert _patch(client, s, "sometimes", name="X").status_code == 400


# ----- delete scopes -----

def _delete(c, s, scope, session=None):
    q = f"?scope={scope}" + (f"&session={session}" if session else "")
    return c.delete(f"/api/series/{s['id']}{q}")


def test_delete_one_session_hides_it(client):
    s = _create(client)
    assert _delete(client, s, "one", s["sessions"][2]["id"]).status_code == 200
    assert len(client.get(f"/api/series/{s['id']}").json()["series"]["sessions"]) == 4
    assert all(i["date"] != "2099-01-19" for i in client.get("/api/activities").json()["items"])


def test_delete_this_and_later(client):
    s = _create(client)
    _delete(client, s, "future", s["sessions"][2]["id"])
    left = client.get(f"/api/series/{s['id']}").json()["series"]
    assert _dates(left) == ["2099-01-05", "2099-01-12"] and left["lastDate"] == "2099-01-12"


def test_delete_whole_series(client):
    s = _create(client)
    assert _delete(client, s, "all").json() == {"deleted": True, "sessions": 5}
    assert not Activity.objects.exists() and not Series.objects.exists()


def test_delete_future_from_the_first_removes_the_series(client):
    s = _create(client)
    _delete(client, s, "future", s["sessions"][0]["id"])
    assert not Series.objects.exists()


# ----- ownership -----

def test_another_phones_series_is_404(client, other_phone):
    s = _create(client)
    assert other_phone.get(f"/api/series/{s['id']}").status_code == 404
    assert _delete(other_phone, s, "all").status_code == 404


def test_series_moves_into_the_account_on_sign_in(client):
    s = _create(client)
    body = sign_up(client)
    assert body["claimedTasks"] == 5
    account = bearer("test-phone-cccc-3333", body["accessToken"])
    assert account.get(f"/api/series/{s['id']}").status_code == 200
    assert client.get(f"/api/series/{s['id']}").status_code == 404  # guest again after sign-out


def test_account_series_is_seen_from_another_phone(client):
    body = sign_up(client)
    s = _create(bearer(PHONE_A, body["accessToken"]))
    assert bearer("test-phone-cccc-3333", body["accessToken"]).get(f"/api/series/{s['id']}").status_code == 200


# ----- Plan my day never plans over a class -----

def test_plan_keeps_the_class_and_plans_around_it(client, monkeypatch):
    monkeypatch.setattr(plans, "now_local", lambda: timezone.make_aware(datetime(2099, 1, 4, 8, 0)))
    _create(client)
    client.post("/api/activities", {"name": "Essay", "date": "2099-01-05", "startTime": "13:00", "endTime": "18:00",
                                    "demand": "MEDIUM", "durationMin": 50, "importance": 3, "urgency": 3,
                                    "commitment": 3}, content_type=JSON)
    plan = client.post("/api/plan", {"date": "2099-01-05"}, content_type=JSON).json()
    # A class is fixed: it keeps its own times and is never in the plan's items or missed list.
    assert all(i["name"] != "CS2113 Lecture" for i in plan["items"] + plan["missed"])
    essay = next(i for i in plan["items"] if i["name"] == "Essay")
    assert essay["end"] <= "14:00" or essay["start"] >= "16:00"


def test_plan_ignores_a_skipped_session(client, monkeypatch):
    monkeypatch.setattr(plans, "now_local", lambda: timezone.make_aware(datetime(2099, 1, 4, 8, 0)))
    s = _create(client)
    _delete(client, s, "one", s["sessions"][0]["id"])
    plan = client.post("/api/plan", {"date": "2099-01-05"}, content_type=JSON).json()
    assert plan["items"] == [] and plan["missed"] == []
