"""The API endpoints. Same paths and JSON as the old Node API, so the app's api.ts needs no change.

Interactive docs (try every endpoint in the browser): http://127.0.0.1:3001/api/docs
"""
import json
import logging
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


def find_activity(activity_id):
    try:
        return Activity.objects.get(id=uuid.UUID(activity_id))
    except (ValueError, Activity.DoesNotExist):
        raise HttpError(404, "Task not found")


# ----- Health -----
@api.get("/health", summary="Is the API running?")
def health(request):
    return JsonResponse({"ok": True})


# ----- Tasks -----
@api.get("/activities", summary="All tasks, with their priorityScore")
def list_activities(request, order: str = "chronological"):
    items = [to_json(a) for a in Activity.objects.all()]
    return JsonResponse({"items": sort_items(items, order)})


@api.post("/activities", summary="Add a task")
def create_activity(request):
    data = read_json(request)
    problem = validate_activity(data)
    if problem:
        return error(400, problem)
    a = Activity.objects.create(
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
    a = find_activity(activity_id)
    a.completed = data["completed"]
    a.save(update_fields=["completed", "updated_at"])
    return JsonResponse({"item": to_json(a)})


@api.delete("/activities/{activity_id}", summary="Delete a task")
def delete_activity(request, activity_id: str):
    find_activity(activity_id).delete()
    return JsonResponse({"deleted": True})


# ----- Talk -----
@api.get("/phrases", summary="The Talk phrase cards")
def list_phrases(request):
    items = [{"id": p.id, "group": p.group, "icon": p.icon, "label": p.label, "text": p.text} for p in Phrase.objects.all()]
    return JsonResponse({"items": items})
