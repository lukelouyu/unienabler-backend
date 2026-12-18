"""The API endpoints. Same paths and JSON as the old Node API, so the app's api.ts needs no change.

Interactive docs (try every endpoint in the browser): http://127.0.0.1:3001/api/docs
"""
import json
import logging
import re
import uuid
from datetime import date as Date

from django.core.exceptions import RequestDataTooBig
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from ninja import NinjaAPI
from ninja.errors import AuthenticationError, HttpError

from accounts.api import router as auth_router
from accounts.auth import optional_user

from . import nusmods, plans, series as series_rules
from .activities import sort_items, to_json, validate_activity
from .models import Activity, NusmodsImport, Phrase, Series, Source
from .planner import minute

log = logging.getLogger(__name__)

api = NinjaAPI(title="UniEnabler API", version="0.2.0", description="Tasks and Talk phrases for UniEnabler 2.0.")


def error(status, message):
    """Every problem looks like { "error": "a plain message" }."""
    return JsonResponse({"error": message}, status=status)


@api.exception_handler(HttpError)
def on_http_error(request, exc):
    return error(exc.status_code, str(exc))


@api.exception_handler(AuthenticationError)
def on_auth_error(request, exc):
    return error(401, "Please sign in again.")


@api.exception_handler(Exception)
def on_unexpected(request, exc):
    log.exception("Unexpected server error")
    return error(500, "Unexpected server error")


def read_json(request):
    try:
        raw = request.body
    except RequestDataTooBig:
        raise HttpError(413, "Payload too large")
    try:
        value = json.loads(raw or b"{}")
    except ValueError:
        raise HttpError(400, "Invalid JSON")
    if not isinstance(value, dict):
        raise HttpError(400, "Expected a JSON object")
    return value


_DEVICE_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


def device_id(request):
    """The phone's random ID from the X-Device-Id header. Each phone only sees its own tasks."""
    value = request.headers.get("X-Device-Id", "")
    if not value:
        raise HttpError(400, "Missing device ID. Please update the app.")
    if not _DEVICE_ID.match(value):
        raise HttpError(400, "Device ID must be 8–64 letters, numbers or dashes")
    return value


def my_tasks(request):
    """The tasks this caller may see.

    Signed in: the account's tasks, from any phone. Guest: this phone's tasks that no account owns.
    """
    user = optional_user(request)
    if user is not None:
        tasks = Activity.objects.filter(owner=user)
    else:
        tasks = Activity.objects.filter(device_id=device_id(request), owner__isnull=True)
    return tasks.filter(cancelled=False)  # a skipped series session is hidden everywhere


def my_series(request):
    """The series this caller may see, scoped like my_tasks."""
    user = optional_user(request)
    if user is not None:
        return Series.objects.filter(owner=user)
    return Series.objects.filter(device_id=device_id(request), owner__isnull=True)


def find_activity(request, activity_id):
    try:
        return my_tasks(request).get(id=uuid.UUID(activity_id))
    except (ValueError, Activity.DoesNotExist):
        raise HttpError(404, "Task not found")  # another phone's or account's task is "not found" too


# ----- Health -----
@api.get("/health", summary="Is the API running?")
def health(request):
    return JsonResponse({"ok": True})


# ----- Tasks -----
MAX_TASKS_PER_PHONE = 500  # keeps one phone from filling the free database

# JSON field -> database column, for the fields a student can set or change.
EDITABLE = {
    "name": "name", "date": "date", "startTime": "start_time", "endTime": "end_time", "demand": "demand",
    "importance": "importance", "urgency": "urgency", "commitment": "commitment",
    "durationMin": "duration_min", "energy": "energy", "sensory": "sensory",
    "reminderMinutes": "reminder_minutes",  # Track C
}
# Changing one of these makes an adopted plan's times out of date.
SCHEDULE_FIELDS = {"date", "startTime", "endTime", "durationMin"}


def _day_param(value, name):
    if value is None:
        return None
    day = plans.parse_date(value)
    if day is None:
        raise HttpError(400, f"{name} must be a real YYYY-MM-DD date")
    return day


@api.get("/activities", summary="This phone's tasks, with their priorityScore. Optional ?from= and ?to= dates")
def list_activities(request, order: str = "chronological"):
    tasks = my_tasks(request)
    first = _day_param(request.GET.get("from"), "from")
    last = _day_param(request.GET.get("to"), "to")
    if first and last and last < first:
        return error(400, "to must be on or after from")
    if first:
        tasks = tasks.filter(date__gte=first)
    if last:
        tasks = tasks.filter(date__lte=last)
    items = [to_json(a) for a in tasks]
    return JsonResponse({"items": sort_items(items, order)})


@api.post("/activities", summary="Add a task")
def create_activity(request):
    device = device_id(request)
    user = optional_user(request)
    key = request.headers.get("Idempotency-Key") or None
    if key is not None and not _DEVICE_ID.match(key):
        return error(400, "Idempotency-Key must be 8–64 letters, numbers or dashes")
    if key is not None:
        earlier = Activity.objects.filter(device_id=device, idempotency_key=key).first()
        if earlier:
            return JsonResponse({"item": to_json(earlier)}, status=200)  # a resend: same task, nothing new
    data = read_json(request)
    problem = validate_activity(data)
    if problem:
        return error(400, problem)
    if my_tasks(request).count() >= MAX_TASKS_PER_PHONE:
        return error(400, f"You have {MAX_TASKS_PER_PHONE} tasks, the most allowed. Delete some old ones first.")
    a = Activity(device_id=device, owner=user, completed=False, idempotency_key=key)
    for key, column in EDITABLE.items():
        setattr(a, column, data.get(key))
    a.name = data["name"].strip()
    try:
        with transaction.atomic():
            a.save()
    except IntegrityError:  # the same key arrived twice at once: the other request saved it
        earlier = Activity.objects.get(device_id=device, idempotency_key=key)
        return JsonResponse({"item": to_json(earlier)}, status=200)
    a.refresh_from_db()  # turn the text date and times into real ones
    return JsonResponse({"item": to_json(a)}, status=201)


@api.patch("/activities/{activity_id}", summary="Change a task: mark it done, or edit any of its fields")
def update_activity(request, activity_id: str):
    data = read_json(request)
    if "completed" in data and not isinstance(data["completed"], bool):
        return error(400, "completed must be true or false")
    unknown = [k for k in data if k != "completed" and k not in EDITABLE]
    if unknown:
        return error(400, f"Unknown field: {unknown[0]}")
    if not data:
        return error(400, "Nothing to change")
    a = find_activity(request, activity_id)
    edits = {k: v for k, v in data.items() if k in EDITABLE}
    if edits:
        current = {k: v for k, v in to_json(a).items() if k in EDITABLE}
        problem = validate_activity({**current, **edits})
        if problem:
            return error(400, problem)
        for key, value in edits.items():
            setattr(a, EDITABLE[key], value.strip() if key == "name" else value)
        if SCHEDULE_FIELDS & edits.keys():
            a.planned_start = a.planned_end = None  # make a new plan for the new times
        if a.series_id is not None:
            a.series_override = True  # edited on its own: series-wide edits leave it alone
    if "completed" in data:
        a.completed = data["completed"]
    a.save()
    a.refresh_from_db()
    return JsonResponse({"item": to_json(a)})


@api.delete("/activities/{activity_id}", summary="Delete a task")
def delete_activity(request, activity_id: str):
    find_activity(request, activity_id).delete()
    return JsonResponse({"deleted": True})


# ----- Plan my day -----
def _plan_inputs(request, data):
    """Checks the body shared by /plan and /plan/adopt. Gives (tasks for that day, day, budget, now)."""
    day = plans.parse_date(data.get("date"))
    if day is None:
        raise HttpError(400, "Date must be a real YYYY-MM-DD date")
    budget, problem = plans.energy_budget(data)
    if problem:
        raise HttpError(400, problem)
    now = plans.now_minutes(day)
    if now is None:
        raise HttpError(400, "That day has passed. Choose today or a later day.")
    tasks = list(my_tasks(request).filter(date=day).order_by("start_time", "id"))
    return tasks, day, budget, now


@api.post("/plan", summary="Plan my day: a suggested order with a reason for each task. Nothing is saved")
def plan_day(request):
    data = read_json(request)
    tasks, day, budget, now = _plan_inputs(request, data)
    return JsonResponse(plans.make_plan(tasks, day, budget, now))


@api.post("/plan/adopt", summary="Use this plan: saves the plan's times onto the tasks")
def adopt_plan(request):
    data = read_json(request)
    tasks, day, budget, now = _plan_inputs(request, data)
    sent, problem = plans.sent_items(data)
    if problem:
        return error(400, problem)
    if any(minute(start) < now for _, start, _ in sent):
        return error(409, "A start time in this plan has passed. Please make a new plan.")
    fresh = plans.make_plan(tasks, day, budget, now)
    if sorted(sent) != sorted((i["id"], i["start"], i["end"]) for i in fresh["items"]):
        return error(409, "Your tasks changed since this plan was made. Please make a new plan.")
    times = {task_id: (start, end) for task_id, start, end in sent}
    with transaction.atomic():
        for a in tasks:
            a.planned_start, a.planned_end = times.get(str(a.id), (None, None))
            a.save(update_fields=["planned_start", "planned_end", "updated_at"])
    day_tasks = my_tasks(request).filter(date=day)
    return JsonResponse({"items": sort_items([to_json(a) for a in day_tasks])})


# ----- Weekly series (Track B) -----
def find_series(request, series_id):
    try:
        return my_series(request).get(id=int(series_id))
    except (ValueError, Series.DoesNotExist):
        raise HttpError(404, "Series not found")


def _scope_and_anchor(request, s):
    """Reads ?scope=one|future|all and ?session=<id> (needed for one and future)."""
    scope = request.GET.get("scope", "all")
    if scope not in series_rules.SCOPES:
        raise HttpError(400, "scope must be one, future or all")
    if scope == "all":
        return scope, None
    session_id = request.GET.get("session")
    if not session_id:
        raise HttpError(400, "Choose which session: add ?session=<task id>")
    try:
        anchor = s.sessions.get(id=uuid.UUID(session_id))
    except (ValueError, Activity.DoesNotExist):
        raise HttpError(404, "Session not found in this series")
    return scope, anchor


def _clash_error(clash):
    when = f"{clash.date.isoformat()} {clash.start_time:%H:%M}–{clash.end_time:%H:%M}"
    return JsonResponse(
        {
            "error": f"This clashes with \"{clash.name}\" on {when}. Change the time or skip that date.",
            "conflict": {"id": str(clash.id), "name": clash.name, "date": clash.date.isoformat(),
                         "startTime": f"{clash.start_time:%H:%M}", "endTime": f"{clash.end_time:%H:%M}"},
        },
        status=409,
    )


def _sessions(s):
    return s.sessions.filter(cancelled=False).order_by("occurrence_index")


@api.post("/series", summary="Add a weekly series of set-time sessions. Skipped dates are left out")
def create_series(request):
    device = device_id(request)
    user = optional_user(request)
    data = read_json(request)
    data.setdefault("demand", "MEDIUM")
    problem = series_rules.validate_shared(data)
    if problem:
        return error(400, problem)
    first, last, dates, skipped, problem = series_rules.session_dates(data)
    if problem:
        return error(400, problem)
    tasks = my_tasks(request)
    if tasks.count() + len(dates) > MAX_TASKS_PER_PHONE:
        return error(400, f"You can have at most {MAX_TASKS_PER_PHONE} tasks. Delete some old ones first.")
    clash = series_rules.find_clash(tasks, dates, data["startTime"], data["endTime"])
    if clash:
        return _clash_error(clash)
    with transaction.atomic():
        s = Series(device_id=device, owner=user, first_date=first, last_date=last)
        for key, column in series_rules.SHARED.items():
            setattr(s, column, data.get(key))
        s.name = data["name"].strip()
        s.save()
        Activity.objects.bulk_create([
            Activity(
                device_id=device, owner=user, series=s, occurrence_index=i, name=s.name, date=d,
                start_time=data["startTime"], end_time=data["endTime"], demand=s.demand,
                importance=s.importance, urgency=s.urgency, commitment=s.commitment,
            )
            for i, d in enumerate(dates)
        ])
    s.refresh_from_db()
    body = series_rules.series_json(s, _sessions(s))
    body["skippedDates"] = [d.isoformat() for d in skipped]
    return JsonResponse({"series": body}, status=201)


@api.get("/series/{series_id}", summary="One series and its sessions")
def get_series(request, series_id: str):
    s = find_series(request, series_id)
    return JsonResponse({"series": series_rules.series_json(s, _sessions(s))})


@api.patch("/series/{series_id}", summary="Change a series: ?scope=one|future|all, and ?session= for one/future")
def update_series(request, series_id: str):
    data = read_json(request)
    unknown = [k for k in data if k not in series_rules.SHARED]
    if unknown:
        return error(400, f"Unknown field: {unknown[0]}")
    if not data:
        return error(400, "Nothing to change")
    s = find_series(request, series_id)
    scope, anchor = _scope_and_anchor(request, s)
    current = {"startTime": f"{s.start_time:%H:%M}", "endTime": f"{s.end_time:%H:%M}"}
    if anchor is not None:
        current = {"startTime": f"{anchor.start_time:%H:%M}", "endTime": f"{anchor.end_time:%H:%M}"}
    merged = {**current, **data}
    problem = series_rules.validate_shared(merged, partial=True)
    if problem:
        return error(400, problem)

    if scope == "one":
        targets = [anchor]
    else:
        rows = s.sessions.filter(cancelled=False, series_override=False)
        if scope == "future":
            rows = rows.filter(occurrence_index__gte=anchor.occurrence_index)
        targets = list(rows)
    times_change = "startTime" in data or "endTime" in data
    if times_change and targets:
        clash = series_rules.find_clash(
            my_tasks(request).exclude(id__in=[t.id for t in targets]),
            [t.date for t in targets], merged["startTime"], merged["endTime"],
        )
        if clash:
            return _clash_error(clash)
    with transaction.atomic():
        for t in targets:
            for key, value in data.items():
                setattr(t, series_rules.SHARED[key], value.strip() if key == "name" else value)
            if times_change:
                t.planned_start = t.planned_end = None
            if scope == "one":
                t.series_override = True
            t.save()
        if scope == "all":
            for key, value in data.items():
                setattr(s, series_rules.SHARED[key], value.strip() if key == "name" else value)
            s.save()
    s.refresh_from_db()
    return JsonResponse({"series": series_rules.series_json(s, _sessions(s)), "changed": len(targets)})


@api.delete("/series/{series_id}", summary="Delete a series: ?scope=one|future|all, and ?session= for one/future")
def delete_series(request, series_id: str):
    s = find_series(request, series_id)
    scope, anchor = _scope_and_anchor(request, s)
    with transaction.atomic():
        if scope == "one":
            anchor.cancelled = True  # kept so the series still knows this date was skipped
            anchor.save(update_fields=["cancelled", "updated_at"])
            return JsonResponse({"deleted": True, "sessions": 1})
        if scope == "future":
            removed, _ = s.sessions.filter(occurrence_index__gte=anchor.occurrence_index).delete()
            left = s.sessions.filter(cancelled=False).order_by("-occurrence_index").first()
            if left is None:
                s.delete()
            else:
                s.last_date = left.date
                s.save(update_fields=["last_date", "updated_at"])
            return JsonResponse({"deleted": True, "sessions": removed})
        removed = s.sessions.filter(cancelled=False).count()
        s.delete()  # its sessions go with it
    return JsonResponse({"deleted": True, "sessions": removed})


# ----- NUSMods import (Track D) -----
def my_imports(request):
    user = optional_user(request)
    if user is not None:
        return NusmodsImport.objects.filter(owner=user)
    return NusmodsImport.objects.filter(device_id=device_id(request), owner__isnull=True)


def find_import(request, batch_id):
    try:
        return my_imports(request).get(id=int(batch_id))
    except (TypeError, ValueError, NusmodsImport.DoesNotExist):
        raise HttpError(404, "Import not found")


def _entries_or_problem(link):
    """(semester, entries), or raises HttpError with the plain message."""
    try:
        return nusmods.build_entries(link, fetch=nusmods.fetch_module)
    except nusmods.ImportProblem as p:
        raise HttpError(p.status, str(p))


def _saved_entries(batch):
    """The entries an import saved, rebuilt from its rows, with how many sessions the student edited."""
    entries = []
    for s in batch.series.all():
        parts = s.nusmods_key.split("|")
        if len(parts) != 5:
            continue
        rows = list(s.sessions.filter(cancelled=False).order_by("date"))
        entries.append({
            "id": s.nusmods_key, "kind": "class", "moduleCode": parts[0], "lessonType": parts[1],
            "classNo": parts[2], "day": parts[3], "startTime": f"{s.start_time:%H:%M}",
            "endTime": f"{s.end_time:%H:%M}", "venue": "", "dates": [a.date.isoformat() for a in rows],
            "editedSessions": sum(1 for a in rows if a.series_override),
        })
    for a in batch.activities.filter(series__isnull=True, cancelled=False):
        code = a.nusmods_key.split("|")[0]
        entries.append({
            "id": a.nusmods_key, "kind": "exam", "moduleCode": code, "lessonType": "Exam", "classNo": "",
            "day": nusmods.DAYS[a.date.weekday()], "startTime": f"{a.start_time:%H:%M}",
            "endTime": f"{a.end_time:%H:%M}", "venue": "", "dates": [a.date.isoformat()], "editedSessions": 0,
        })
    return entries


def _import_json(batch):
    semester = next((s for s in nusmods.CALENDAR["semesters"] if s["id"] == batch.semester), None)
    saved = _saved_entries(batch)
    return {
        "id": str(batch.id), "link": batch.link, "semester": batch.semester,
        "semesterName": semester["name"] if semester else batch.semester, "status": batch.status,
        "createdAt": batch.created_at.isoformat(), "updatedAt": batch.updated_at.isoformat(),
        "counts": nusmods.counts(saved),
    }


def _first_clash(tasks, entries):
    """The first set-time task an entry would overlap, as (entry, task), or (None, None)."""
    for e in entries:
        clash = series_rules.find_clash(tasks, [Date.fromisoformat(d) for d in e["dates"]], e["startTime"], e["endTime"])
        if clash:
            return e, clash
    return None, None


def _save_entry(batch, device, user, entry):
    name = nusmods.entry_name(entry)
    dates = [Date.fromisoformat(d) for d in entry["dates"]]
    common = dict(device_id=device, owner=user, source=Source.NUSMODS, import_batch=batch, nusmods_key=entry["id"])
    if entry["kind"] == "exam":
        Activity.objects.create(
            name=name, date=dates[0], start_time=entry["startTime"], end_time=entry["endTime"], demand="HIGH", **common
        )
        return 1
    s = Series.objects.create(
        name=name, start_time=entry["startTime"], end_time=entry["endTime"], first_date=dates[0],
        last_date=dates[-1], demand="MEDIUM", **common,
    )
    Activity.objects.bulk_create([
        Activity(series=s, occurrence_index=i, name=name, date=d, start_time=entry["startTime"],
                 end_time=entry["endTime"], demand="MEDIUM", **common)
        for i, d in enumerate(dates)
    ])
    return len(dates)


def _keep_edited_then_remove(batch, keys):
    """Removes the import's rows for these keys. Sessions the student changed themself are kept
    as their own tasks (no longer imported), so a re-import or removal never loses their edits.
    Gives (removed, kept)."""
    kept = batch.activities.filter(nusmods_key__in=keys, series_override=True, cancelled=False).update(
        series=None, occurrence_index=None, series_override=False, source=Source.MANUAL,
        import_batch=None, nusmods_key="",
    )
    removed = batch.activities.filter(nusmods_key__in=keys, cancelled=False).count()
    batch.activities.filter(nusmods_key__in=keys).delete()
    batch.series.filter(nusmods_key__in=keys).delete()
    return removed, kept


def _entry_ids(data, entries, required):
    ids = data.get("entryIds")
    if ids is None and not required:
        return entries
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids):
        raise HttpError(400, "Choose at least one class or exam to import")
    known = {e["id"]: e for e in entries}
    missing = [i for i in ids if i not in known]
    if missing:
        raise HttpError(400, f"{missing[0]} isn't in this timetable. Check the link again.")
    return [e for e in entries if e["id"] in set(ids)]


def _semester_json(semester):
    return {"id": semester["id"], "name": semester["name"], "year": nusmods.CALENDAR["year"]}


@api.post("/nusmods/preview", summary="Read a NUSMods share link: classes, exams, non-teaching dates, clashes. Nothing saved")
def nusmods_preview(request):
    device_id(request)
    data = read_json(request)
    semester, entries = _entries_or_problem(data.get("link"))
    tasks = my_tasks(request)
    for e in entries:
        clash = series_rules.find_clash(tasks, [Date.fromisoformat(d) for d in e["dates"]], e["startTime"], e["endTime"])
        e["conflict"] = None if clash is None else {
            "id": str(clash.id), "name": clash.name, "date": clash.date.isoformat(),
            "startTime": f"{clash.start_time:%H:%M}", "endTime": f"{clash.end_time:%H:%M}",
        }
    return JsonResponse({
        "link": data["link"].strip(), "semester": _semester_json(semester), "entries": entries,
        "nonTeachingDates": nusmods.non_teaching(semester), "counts": nusmods.counts(entries),
    })


@api.post("/nusmods/import", summary="Save the chosen classes (weekly series) and exams from a NUSMods link")
def nusmods_import(request):
    device = device_id(request)
    user = optional_user(request)
    data = read_json(request)
    semester, entries = _entries_or_problem(data.get("link"))
    chosen = _entry_ids(data, entries, required=True)
    tasks = my_tasks(request)
    if tasks.count() + nusmods.counts(chosen)["sessions"] > MAX_TASKS_PER_PHONE:
        return error(400, f"You can have at most {MAX_TASKS_PER_PHONE} tasks. Delete some old ones first.")
    _, clash = _first_clash(tasks, chosen)
    if clash:
        return _clash_error(clash)
    with transaction.atomic():
        batch = NusmodsImport.objects.create(
            device_id=device, owner=user, link=data["link"].strip(), semester=semester["id"],
            status=NusmodsImport.Status.IMPORTED,
        )
        made = sum(_save_entry(batch, device, user, e) for e in chosen)
    return JsonResponse({"import": _import_json(batch), "sessions": made}, status=201)


def _without_skipped(batch, saved, wanted):
    """Leave out what the student unticked at import (it was in the link, but not saved), so checking
    for changes shows only what changed on NUSMods, not old choices.
    """
    try:
        _, before = nusmods.build_entries(batch.link, fetch=nusmods.fetch_module)
    except nusmods.ImportProblem:
        return wanted
    skipped = {e["id"] for e in before} - {e["id"] for e in saved}
    return [e for e in wanted if e["id"] not in skipped]


@api.post("/nusmods/reimport", summary="Compare a new NUSMods link with an import; confirm=true applies the changes")
def nusmods_reimport(request):
    device = device_id(request)
    user = optional_user(request)
    data = read_json(request)
    batch = find_import(request, data.get("batchId"))
    semester, entries = _entries_or_problem(data.get("link"))
    if semester["id"] != batch.semester:
        return error(400, f"This link is for {semester['name']}, but this import is a different semester. Import it as a new timetable.")
    saved = _saved_entries(batch)
    wanted = _entry_ids(data, entries, required=False)
    if data.get("entryIds") is None:
        wanted = _without_skipped(batch, saved, wanted)
    changes = nusmods.diff(saved, wanted)
    if data.get("confirm") is not True:
        return JsonResponse({"diff": changes, "applied": False})
    to_add = changes["added"] + [e for c in changes["changed"] for e in c["after"]]
    to_drop = [e["id"] for e in changes["removed"]] + [e["id"] for c in changes["changed"] for e in c["before"]]
    others = my_tasks(request).exclude(import_batch=batch, nusmods_key__in=to_drop)
    _, clash = _first_clash(others, to_add)
    if clash:
        return _clash_error(clash)
    with transaction.atomic():
        removed, kept = _keep_edited_then_remove(batch, to_drop)
        made = sum(_save_entry(batch, device, user, e) for e in to_add)
        batch.link = data["link"].strip()
        batch.status = NusmodsImport.Status.REIMPORTED
        batch.save()
    return JsonResponse({
        "diff": changes, "applied": True, "import": _import_json(batch),
        "sessionsAdded": made, "sessionsRemoved": removed, "sessionsKept": kept,
    })


@api.get("/nusmods/imports", summary="This phone's (or account's) NUSMods imports")
def nusmods_imports(request):
    return JsonResponse({"items": [_import_json(b) for b in my_imports(request)]})


@api.delete("/nusmods/entries/{batch_id}", summary="Remove an import's classes and exams. Manual tasks are never touched")
def nusmods_remove(request, batch_id: str):
    batch = find_import(request, batch_id)
    keys = set(batch.series.values_list("nusmods_key", flat=True)) | set(batch.activities.values_list("nusmods_key", flat=True))
    with transaction.atomic():
        removed, kept = _keep_edited_then_remove(batch, keys)
        batch.delete()
    return JsonResponse({"deleted": True, "sessions": removed, "kept": kept})


# ----- Accounts -----
api.add_router("/auth", auth_router)


# ----- Talk -----
@api.get("/phrases", summary="The Talk phrase cards")
def list_phrases(request):
    items = [{"id": p.id, "group": p.group, "icon": p.icon, "label": p.label, "text": p.text} for p in Phrase.objects.all()]
    return JsonResponse({"items": items})
