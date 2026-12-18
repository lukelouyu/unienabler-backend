"""Tasks ("activities"): their priority, their order, checking new ones, and their JSON shape.

Ported from the Node API (apps/api/src/activities.js). Error messages are the same word for word,
because the app shows them to the student as they are.
"""
import re
from datetime import date as Date

DEMANDS = {"LOW", "MEDIUM", "HIGH"}
DEMAND_RANK = {"HIGH": 3, "MEDIUM": 2, "LOW": 1}
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_TIME = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _is_int(n):
    return isinstance(n, int) and not isinstance(n, bool)


def priority_score(importance, urgency, commitment):
    """urgency² × (importance + commitment), or None if a rating is missing or not 1–5."""
    vals = [importance, urgency, commitment]
    if any(v is None for v in vals):
        return None
    if not all(_is_int(v) and 1 <= v <= 5 for v in vals):
        return None
    return urgency * urgency * (importance + commitment)


def _minutes(s):
    return int(s[:2]) * 60 + int(s[3:])


def validate_activity(payload):
    """Gives a plain error message, or None if the task is fine."""
    if not isinstance(payload, dict):
        return "Expected a JSON object"
    name = payload.get("name")
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        return "Name must be 1–120 characters"
    d = payload.get("date")
    if not isinstance(d, str) or not _DATE.match(d):
        return "Date must be a real YYYY-MM-DD date"
    try:
        Date.fromisoformat(d)
    except ValueError:
        return "Date must be a real YYYY-MM-DD date"
    start, end = payload.get("startTime"), payload.get("endTime")
    if not all(isinstance(s, str) and _TIME.match(s) for s in (start, end)):
        return "Times must be HH:mm"
    if end <= start:
        return "End time must be after start time"
    if payload.get("demand") not in DEMANDS:
        return "Demand must be LOW, MEDIUM or HIGH"
    if "durationMin" in payload and payload["durationMin"] is not None:
        dur = payload["durationMin"]
        if not _is_int(dur) or dur < 1 or dur > _minutes(end) - _minutes(start):
            return "Duration must fit the available window"
    for key in ("energy", "sensory"):
        n = payload.get(key)
        if n is not None and (not _is_int(n) or n < 1 or n > 5):
            return f"{key} must be 1–5"
    for key in ("importance", "urgency", "commitment"):
        n = payload.get(key)
        if n is not None and (not _is_int(n) or n < 1 or n > 5):
            return f"{key} must be 1–5 or null"
    # Track C: minutes before the start to remind the student (up to a day). null = no reminder.
    n = payload.get("reminderMinutes")
    if n is not None and (not _is_int(n) or n < 1 or n > 1440):
        return "reminderMinutes must be a whole number from 1 to 1440, or null"
    return None


def to_json(a):
    """An Activity as the app expects it (camelCase, like apps/mobile/src/types.ts)."""
    item = {
        "id": str(a.id),
        "name": a.name,
        "date": a.date.isoformat() if hasattr(a.date, "isoformat") else a.date,
        "startTime": a.start_time.strftime("%H:%M") if hasattr(a.start_time, "strftime") else a.start_time,
        "endTime": a.end_time.strftime("%H:%M") if hasattr(a.end_time, "strftime") else a.end_time,
        "demand": a.demand,
        "importance": a.importance,
        "urgency": a.urgency,
        "commitment": a.commitment,
        "completed": a.completed,
    }
    # Optional fields are left out when empty, as the Node API did.
    for key, attr in (("durationMin", "duration_min"), ("energy", "energy"), ("sensory", "sensory"),
                      ("reminderMinutes", "reminder_minutes")):
        value = getattr(a, attr)
        if value is not None:
            item[key] = value
    if a.planned_start is not None:  # only after "Use this plan"
        item["plannedStart"] = a.planned_start.strftime("%H:%M")
        item["plannedEnd"] = a.planned_end.strftime("%H:%M")
    if getattr(a, "series_id", None) is not None:  # Track B: a session of a weekly series
        item["seriesId"] = str(a.series_id)
        item["occurrenceIndex"] = a.occurrence_index
        item["seriesOverride"] = a.series_override
    if getattr(a, "source", "manual") != "manual":
        item["source"] = a.source
    item["priorityScore"] = priority_score(a.importance, a.urgency, a.commitment)
    return item


def sort_items(items, order="chronological"):
    """Sorts JSON items: chronological (default), priority (highest first) or demand (HIGH first)."""
    def by_date(i):
        return (i["date"], i["startTime"])

    if order == "priority":
        return sorted(items, key=lambda i: (-(i["priorityScore"] if i["priorityScore"] is not None else -1), *by_date(i)))
    if order == "demand":
        return sorted(items, key=lambda i: (-DEMAND_RANK[i["demand"]], *by_date(i)))
    return sorted(items, key=by_date)
