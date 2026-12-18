"""Track D: NUSMods import. The NUSMods API is never called: fetch_module reads fixture files."""
import json
from pathlib import Path

import pytest

from core import nusmods
from core.models import Activity, NusmodsImport, Series

from .conftest import PHONE_A, bearer, sign_up

pytestmark = pytest.mark.django_db
JSON = "application/json"
FIXTURES = Path(__file__).parent / "fixtures" / "nusmods"
LINK = "https://nusmods.com/timetable/sem-1/share?CS2113=LEC:1,TUT:5"
SWITCHED = "https://nusmods.com/timetable/sem-1/share?CS2113=LEC:1,TUT:7"
TWO = "https://nusmods.com/timetable/sem-1/share?CS2113=LEC:1,TUT:5&CS2040=LAB:3"
LECTURE = "CS2113|Lecture|1|Friday|16:00"
TUT5 = "CS2113|Tutorial|5|Thursday|10:00"
EXAM = "CS2113|Exam"


@pytest.fixture(autouse=True)
def fake_nusmods(monkeypatch):
    def fetch(code):
        path = FIXTURES / f"{code}.json"
        if not path.exists():
            raise nusmods.ImportProblem(f"NUSMods has no module {code} this year. Check the link.")
        return json.loads(path.read_text(encoding="utf-8"))
    monkeypatch.setattr(nusmods, "fetch_module", fetch)


def _post(c, path, body):
    return c.post(path, body, content_type=JSON)


def _import(c, link=LINK, ids=None):
    if ids is None:
        ids = [e["id"] for e in _post(c, "/api/nusmods/preview", {"link": link}).json()["entries"]]
    r = _post(c, "/api/nusmods/import", {"link": link, "entryIds": ids})
    assert r.status_code == 201, r.content
    return r.json()["import"]


# ----- the link -----

@pytest.mark.parametrize("link, words", [
    ("", "Paste the share link"),
    ("https://example.com/timetable/sem-1/share?CS2113=LEC:1", "isn't a NUSMods link"),
    ("https://nusmods.com/modules/CS2113", "isn't a timetable share link"),
    ("https://nusmods.com/timetable/st-i/share?CS2113=LEC:1", "Only Semester 1 and Semester 2"),
    ("https://nusmods.com/timetable/sem-1/share?hidden=", "no modules"),
])
def test_bad_links_get_plain_words(client, link, words):
    r = _post(client, "/api/nusmods/preview", {"link": link})
    assert r.status_code == 400
    assert words in r.json()["error"]


def test_unknown_class_number(client):
    r = _post(client, "/api/nusmods/preview", {"link": "https://nusmods.com/timetable/sem-1/share?CS2113=TUT:99"})
    assert r.status_code == 400 and "no Tutorial 99" in r.json()["error"]


def test_nusmods_down_saves_nothing(client, monkeypatch):
    def down(code):
        raise nusmods.ImportProblem("NUSMods isn't answering right now. Nothing was changed. Try again.", 502)
    monkeypatch.setattr(nusmods, "fetch_module", down)
    r = _post(client, "/api/nusmods/import", {"link": LINK, "entryIds": [LECTURE]})
    assert r.status_code == 502 and "Try again" in r.json()["error"]
    assert Activity.objects.count() == 0 and NusmodsImport.objects.count() == 0


# ----- preview -----

def test_preview_the_cs2113_example_saves_nothing(client):
    r = _post(client, "/api/nusmods/preview", {"link": LINK})
    assert r.status_code == 200, r.content
    body = r.json()
    assert body["semester"]["id"] == "2026-s1"
    ids = [e["id"] for e in body["entries"]]
    assert ids == [LECTURE, TUT5, EXAM]
    lecture, tutorial, exam = body["entries"]
    assert len(lecture["dates"]) == 12  # 13 Fridays, minus NUS Well-Being Day (9 Oct)
    assert "2026-10-09" not in lecture["dates"]
    assert "2026-09-25" not in lecture["dates"]  # recess week is not a teaching week
    assert len(tutorial["dates"]) == 10
    assert body["counts"] == {"classes": 2, "exams": 1, "sessions": 23}  # 22 classes + the exam
    assert exam["dates"] == ["2026-11-25"] and (exam["startTime"], exam["endTime"]) == ("09:00", "11:00")
    labels = [d["label"] for d in body["nonTeachingDates"]]
    assert "Recess week" in labels and "NUS Well-Being Day" in labels
    assert Activity.objects.count() == 0 and Series.objects.count() == 0


def test_weeks_given_by_date(client):
    body = _post(client, "/api/nusmods/preview", {"link": TWO}).json()
    lab = next(e for e in body["entries"] if e["moduleCode"] == "CS2040")
    assert lab["dates"] == ["2026-08-11", "2026-08-25"]  # every other Tuesday


def test_preview_shows_a_clash_with_a_set_time_task(client):
    _post(client, "/api/activities", {"name": "Physio", "date": "2026-08-14", "startTime": "16:30",
                                      "endTime": "17:00", "demand": "LOW"})
    lecture = _post(client, "/api/nusmods/preview", {"link": LINK}).json()["entries"][0]
    assert lecture["conflict"]["name"] == "Physio"


# ----- import -----

def test_import_creates_series_and_exam(client):
    batch = _import(client)
    assert batch["counts"] == {"classes": 2, "exams": 1, "sessions": 23}
    assert Series.objects.filter(source="nusmods").count() == 2
    assert Activity.objects.filter(source="nusmods").count() == 23
    lecture = Series.objects.get(nusmods_key=LECTURE)
    assert lecture.name == "CS2113 Lecture 1" and lecture.sessions.count() == 12
    items = client.get("/api/activities?from=2026-08-14&to=2026-08-14").json()["items"]
    assert items[0]["source"] == "nusmods" and items[0]["seriesId"] == str(lecture.id)


def test_import_only_the_chosen_entries(client):
    _import(client, ids=[LECTURE])
    assert Activity.objects.count() == 12


def test_import_needs_a_choice(client):
    r = _post(client, "/api/nusmods/import", {"link": LINK, "entryIds": []})
    assert r.status_code == 400
    r = _post(client, "/api/nusmods/import", {"link": LINK, "entryIds": ["CS9999|Exam"]})
    assert r.status_code == 400


def test_import_clash_saves_nothing(client):
    _post(client, "/api/activities", {"name": "Physio", "date": "2026-08-14", "startTime": "16:30",
                                      "endTime": "17:00", "demand": "LOW"})
    r = _post(client, "/api/nusmods/import", {"link": LINK, "entryIds": [LECTURE]})
    assert r.status_code == 409 and r.json()["conflict"]["name"] == "Physio"
    assert Activity.objects.count() == 1 and NusmodsImport.objects.count() == 0


# ----- re-import -----

def test_reimport_shows_changes_before_saving(client):
    batch = _import(client)
    r = _post(client, "/api/nusmods/reimport", {"batchId": batch["id"], "link": SWITCHED})
    body = r.json()
    assert r.status_code == 200 and body["applied"] is False
    assert body["diff"]["added"] == [] and body["diff"]["removed"] == []
    assert body["diff"]["unchanged"] == 2  # the lecture and the exam stay
    (change,) = body["diff"]["changed"]
    assert [e["id"] for e in change["before"]] == [TUT5]
    assert change["after"][0]["classNo"] == "7"
    assert Series.objects.filter(nusmods_key=TUT5).exists()  # nothing changed yet


def test_reimport_tutorial_switch_keeps_the_exam(client):
    batch = _import(client)
    exam_id = Activity.objects.get(nusmods_key=EXAM).id
    r = _post(client, "/api/nusmods/reimport", {"batchId": batch["id"], "link": SWITCHED, "confirm": True})
    assert r.status_code == 200, r.content
    assert r.json()["applied"] is True and r.json()["import"]["status"] == "reimported"
    assert not Series.objects.filter(nusmods_key=TUT5).exists()
    assert Series.objects.get(nusmods_key="CS2113|Tutorial|7|Wednesday|14:00").sessions.count() == 10
    assert Activity.objects.filter(id=exam_id).exists()  # same row: the exam was not touched


def test_reimport_keeps_sessions_the_student_changed(client):
    batch = _import(client)
    tut = Series.objects.get(nusmods_key=TUT5)
    first = tut.sessions.order_by("occurrence_index").first()
    r = client.patch(f"/api/series/{tut.id}?scope=one&session={first.id}", {"startTime": "10:30", "endTime": "11:30"},
                     content_type=JSON)
    assert r.status_code == 200
    preview = _post(client, "/api/nusmods/reimport", {"batchId": batch["id"], "link": SWITCHED}).json()
    assert preview["diff"]["changed"][0]["before"][0]["editedSessions"] == 1
    r = _post(client, "/api/nusmods/reimport", {"batchId": batch["id"], "link": SWITCHED, "confirm": True})
    assert r.json()["sessionsKept"] == 1
    kept = Activity.objects.get(id=first.id)
    assert kept.source == "manual" and kept.series_id is None and f"{kept.start_time:%H:%M}" == "10:30"


def test_reimport_added_module(client):
    batch = _import(client)
    body = _post(client, "/api/nusmods/reimport", {"batchId": batch["id"], "link": TWO}).json()
    assert [e["moduleCode"] for e in body["diff"]["added"]] == ["CS2040"]


def test_reimport_other_semester_is_refused(client):
    batch = _import(client)
    r = _post(client, "/api/nusmods/reimport", {"batchId": batch["id"], "link": LINK.replace("sem-1", "sem-2")})
    assert r.status_code == 400


def test_reimport_clash_keeps_everything(client):
    batch = _import(client)
    _post(client, "/api/activities", {"name": "Physio", "date": "2026-08-26", "startTime": "14:00",
                                      "endTime": "14:30", "demand": "LOW"})
    before = Activity.objects.count()
    r = _post(client, "/api/nusmods/reimport", {"batchId": batch["id"], "link": SWITCHED, "confirm": True})
    assert r.status_code == 409
    assert Activity.objects.count() == before and Series.objects.filter(nusmods_key=TUT5).exists()


# ----- removing -----

def test_remove_only_touches_imported_rows(client):
    _post(client, "/api/activities", {"name": "Laundry", "date": "2026-08-14", "startTime": "08:00",
                                      "endTime": "22:00", "demand": "LOW", "durationMin": 30})
    batch = _import(client)
    r = client.delete(f"/api/nusmods/entries/{batch['id']}")
    assert r.status_code == 200 and r.json()["sessions"] == 23
    assert list(Activity.objects.values_list("name", flat=True)) == ["Laundry"]
    assert Series.objects.count() == 0 and NusmodsImport.objects.count() == 0


def test_imports_list(client):
    _import(client)
    items = client.get("/api/nusmods/imports").json()["items"]
    assert len(items) == 1 and items[0]["semesterName"] == "Semester 1"


# ----- who sees what -----

def test_other_phone_cannot_see_or_remove(client, other_phone):
    batch = _import(client)
    assert other_phone.get("/api/nusmods/imports").json()["items"] == []
    assert other_phone.delete(f"/api/nusmods/entries/{batch['id']}").status_code == 404
    assert _post(other_phone, "/api/nusmods/reimport", {"batchId": batch["id"], "link": LINK}).status_code == 404


def test_guest_import_moves_into_the_account(client):
    _import(client)
    pair = sign_up(client)
    signed_in = bearer(PHONE_A, pair["accessToken"])
    items = signed_in.get("/api/nusmods/imports").json()["items"]
    assert len(items) == 1 and items[0]["counts"]["sessions"] == 23


def test_account_import_seen_on_another_phone(client):
    pair = sign_up(client)
    _import(bearer(PHONE_A, pair["accessToken"]))
    other = bearer("test-phone-cccc-3333", pair["accessToken"])
    assert len(other.get("/api/nusmods/imports").json()["items"]) == 1


def test_reimport_leaves_out_what_was_skipped_at_import(client):
    """A class the student left unticked at import (e.g. a clash) is not "added" when checking for changes."""
    batch = _import(client, ids=[LECTURE, EXAM])  # tutorial 5 skipped
    body = _post(client, "/api/nusmods/reimport", {"batchId": batch["id"], "link": LINK}).json()
    assert body["diff"]["added"] == [] and body["diff"]["changed"] == [] and body["diff"]["removed"] == []
    # a real change on NUSMods (tutorial 5 -> 7) still shows: the new class is new, the skipped one stays out
    body = _post(client, "/api/nusmods/reimport", {"batchId": batch["id"], "link": SWITCHED}).json()
    assert [e["classNo"] for e in body["diff"]["added"]] == ["7"]
    r = _post(client, "/api/nusmods/reimport", {"batchId": batch["id"], "link": LINK, "confirm": True})
    assert r.status_code == 200 and not Series.objects.filter(nusmods_key=TUT5).exists()
