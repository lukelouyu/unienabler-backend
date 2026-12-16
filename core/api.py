"""The API endpoints. Same paths and JSON as the old Node API, so the app's api.ts needs no change.

Interactive docs (try every endpoint in the browser): http://127.0.0.1:3001/api/docs
"""
import json
import logging
import re
import uuid

from django.core.exceptions import RequestDataTooBig
from django.http import JsonResponse
from ninja import NinjaAPI
from ninja.errors import HttpError

from .activities import sort_items, to_json, validate_activity
from .models import Activity, Phrase

log = logging.getLogger(__name__)

api = NinjaAPI(title="UniEnabler API", version="0.2.0", description="Tasks and Talk phrases for UniEnabler 2.0.")


def error(status, message):
    """Every problem looks like { "error": "a plain message" }."""
    return JsonResponse({"error": message}, status=status)


@api.exception_handler(HttpError)
def on_http_error(request, exc):
    return error(exc.status_code, str(exc))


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
    return Activity.objects.filter(device_id=device_id(request))


def find_activity(request, activity_id):
    try:
        return my_tasks(request).get(id=uuid.UUID(activity_id))
    except (ValueError, Activity.DoesNotExist):
        raise HttpError(404, "Task not found")  # another phone's task is "not found" too


# ----- Health -----
@api.get("/health", summary="Is the API running?")
def health(request):
    return JsonResponse({"ok": True})


# ----- Tasks -----
@api.get("/activities", summary="All tasks, with their priorityScore")
def list_activities(request, order: str = "chronological"):
    items = [to_json(a) for a in my_tasks(request)]
    return JsonResponse({"items": sort_items(items, order)})


@api.post("/activities", summary="Add a task")
def create_activity(request):
    device = device_id(request)
    data = read_json(request)
    problem = validate_activity(data)
    if problem:
        return error(400, problem)
    a = Activity.objects.create(
        device_id=device,
        name=data["name"].strip(),
        date=data["date"],
        start_time=data["startTime"],
        end_time=data["endTime"],
        demand=data["demand"],
        importance=data.get("importance"),
        urgency=data.get("urgency"),
        commitment=data.get("commitment"),
        duration_min=data.get("durationMin"),
        energy=data.get("energy"),
        sensory=data.get("sensory"),
    )
    a.refresh_from_db()  # turn the text date and times into real ones
    return JsonResponse({"item": to_json(a)}, status=201)


@api.patch("/activities/{activity_id}", summary="Mark a task done or not done")
def update_activity(request, activity_id: str):
    data = read_json(request)
    if not isinstance(data.get("completed"), bool):
        return error(400, "completed must be true or false")
    a = find_activity(request, activity_id)
    a.completed = data["completed"]
    a.save(update_fields=["completed", "updated_at"])
    return JsonResponse({"item": to_json(a)})


@api.delete("/activities/{activity_id}", summary="Delete a task")
def delete_activity(request, activity_id: str):
    find_activity(request, activity_id).delete()
    return JsonResponse({"deleted": True})


# ----- Talk -----
@api.get("/phrases", summary="The Talk phrase cards")
def list_phrases(request):
    items = [{"id": p.id, "group": p.group, "icon": p.icon, "label": p.label, "text": p.text} for p in Phrase.objects.all()]
    return JsonResponse({"items": items})
