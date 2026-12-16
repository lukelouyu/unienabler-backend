"""Plan my day: turn this phone's tasks for one date into a plan (POST /api/plan),
and save a plan's times onto the tasks (POST /api/plan/adopt)."""
from datetime import date as Date

from django.utils import timezone

from .activities import _TIME, _is_int
from .planner import DEFAULTS, minute, optimize_day, time


def now_local():
    """Now, in Singapore time (settings.TIME_ZONE). Tests replace this."""
    return timezone.localtime()


def parse_date(value):
    """A real YYYY-MM-DD date, or None."""
    if not isinstance(value, str) or len(value) != 10:
        return None
    try:
        return Date.fromisoformat(value)
    except ValueError:
        return None


def energy_budget(data):
    """The daily energy budget (the app offers 10, 15 or 20). Gives (value, error)."""
    prefs = data.get("preferences")
    if prefs is None:
        prefs = {}
    if not isinstance(prefs, dict):
        return None, "preferences must be an object"
    budget = prefs.get("energyBudget", DEFAULTS["cap"])
    if not _is_int(budget) or not 1 <= budget <= 50:
        return None, "energyBudget must be a whole number from 1 to 50"
    return budget, None


def now_minutes(day):
    """Where the plan may start: on today, from the next minute; on a later day, from 0. None if the day has passed."""
    now = now_local()
    if day < now.date():
        return None
    if day == now.date():
        return now.hour * 60 + now.minute + 1  # same as the app's Planner.tsx
    return 0


def as_planner_task(a):
    """An Activity row as the planner's task. A task without a duration is fixed: it keeps its times."""
    return {
        "id": str(a.id), "name": a.name,
        "start": a.start_time.hour * 60 + a.start_time.minute,
        "end": a.end_time.hour * 60 + a.end_time.minute,
        "fixed": a.duration_min is None, "duration": a.duration_min, "done": a.completed,
        "energy": a.energy, "sensory": a.sensory,
        "urgency": a.urgency, "importance": a.importance, "commitment": a.commitment,
    }


def make_plan(activities, day, budget, now):
    result = optimize_day([as_planner_task(a) for a in activities], now, {**DEFAULTS, "cap": budget})
    return {
        "date": day.isoformat(),
        "energyBudget": budget,
        "energy": result["energy"],
        "overBudget": result["energy"] > budget,
        "sensoryClose": result["close"],  # two noisy (Busy-ness 4+) things less than 30 min apart
        "items": [{"id": s["task"]["id"], "name": s["task"]["name"], "start": time(s["start"]),
                   "end": time(s["end"]), "reason": s["reason"]} for s in result["slots"]],
        "missed": [{"id": m["task"]["id"], "name": m["task"]["name"], "reason": m["reason"]} for m in result["missed"]],
        "rounds": [{"id": r["task"]["id"], "name": r["task"]["name"], "start": time(r["start"]),
                    "minutes": r["len"], "breakMinutes": r["pause"]} for r in result["rounds"]],
    }


def sent_items(data):
    """The items of the plan the app is adopting, as [(id, start, end)]. Gives (items, error)."""
    items = data.get("items")
    if not isinstance(items, list):
        return None, "items must be a list"
    result = []
    for it in items:
        if not isinstance(it, dict) or not all(isinstance(it.get(k), str) for k in ("id", "start", "end")):
            return None, "Each item needs id, start and end"
        if not (_TIME.match(it["start"]) and _TIME.match(it["end"])):
            return None, "Times must be HH:mm"
        result.append((it["id"], it["start"], it["end"]))
    return result, None
