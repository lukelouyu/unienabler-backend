"""Weekly series (Track B): making the sessions, checking clashes, and edit/delete scopes.

A series repeats on the weekday of its first date, every week up to its last date. Holidays and
other non-teaching days are left out before anything is saved. Each session is a normal Activity
row (a set-time task: no duration), so the planner keeps it fixed with no change to the planner.
"""
from datetime import date as Date, timedelta

from .activities import DEMANDS, _DATE, _TIME, _is_int

MAX_SESSIONS = 60  # a long term is ~14 weeks; this stops a runaway date range

# JSON field -> column, for fields a series and its sessions share.
SHARED = {
    "name": "name", "startTime": "start_time", "endTime": "end_time", "demand": "demand",
    "importance": "importance", "urgency": "urgency", "commitment": "commitment",
}
SCOPES = {"one", "future", "all"}


def _real_date(value):
    if not isinstance(value, str) or not _DATE.match(value):
        return None
    try:
        return Date.fromisoformat(value)
    except ValueError:
        return None


def _date_list(values, name):
    """A list of real YYYY-MM-DD dates. Gives (dates, error)."""
    if values is None:
        return [], None
    if not isinstance(values, list):
        return None, f"{name} must be a list of dates"
    result = []
    for v in values:
        d = _real_date(v)
        if d is None:
            return None, f"Each date in {name} must be a real YYYY-MM-DD date"
        result.append(d)
    return result, None


def validate_shared(data, partial=False):
    """Checks name, times, demand and ratings. Gives a plain error or None."""
    if not partial or "name" in data:
        name = data.get("name")
        if not isinstance(name, str) or not name.strip() or len(name) > 120:
            return "Name must be 1–120 characters"
    if not partial or "startTime" in data or "endTime" in data:
        start, end = data.get("startTime"), data.get("endTime")
        if not all(isinstance(t, str) and _TIME.match(t) for t in (start, end)):
            return "Times must be HH:mm"
        if end <= start:
            return "End time must be after start time"
    if "demand" in data and data["demand"] not in DEMANDS:
        return "Demand must be LOW, MEDIUM or HIGH"
    for key in ("importance", "urgency", "commitment"):
        n = data.get(key)
        if n is not None and (not _is_int(n) or n < 1 or n > 5):
            return f"{key} must be 1–5 or null"
    return None


def session_dates(data):
    """The dates a new series has sessions on. Gives (first, last, dates, skipped, error).

    Either `dates` (the exact teaching dates), or `firstDate` + `lastDate` (weekly on firstDate's
    weekday) with optional `skipDates` (holidays, non-teaching days).
    """
    explicit, problem = _date_list(data.get("dates"), "dates")
    if problem:
        return None, None, None, None, problem
    skip, problem = _date_list(data.get("skipDates"), "skipDates")
    if problem:
        return None, None, None, None, problem
    skip = set(skip)
    if explicit:
        dates = sorted(set(explicit) - skip)
        skipped = sorted(skip & set(explicit))
        if dates and len({d.weekday() for d in dates}) != 1:
            return None, None, None, None, "A weekly series has every session on the same weekday"
    else:
        first, last = _real_date(data.get("firstDate")), _real_date(data.get("lastDate"))
        if first is None or last is None:
            return None, None, None, None, "Give firstDate and lastDate as real YYYY-MM-DD dates, or a list of dates"
        if last < first:
            return None, None, None, None, "lastDate must be on or after firstDate"
        weekly, d = [], first
        while d <= last:
            weekly.append(d)
            d += timedelta(days=7)
        dates = [d for d in weekly if d not in skip]
        skipped = [d for d in weekly if d in skip]
    if not dates:
        return None, None, None, None, "This series has no sessions left after removing the skipped dates"
    if len(dates) > MAX_SESSIONS:
        return None, None, None, None, f"A series can have at most {MAX_SESSIONS} sessions"
    return dates[0], dates[-1], dates, skipped, None


def find_clash(scope_tasks, dates, start, end, ignore_series_id=None):
    """The first set-time task that overlaps a new session, or None.

    scope_tasks: the caller's tasks (already scoped and not cancelled). Times are "HH:mm" text.
    Only set-time tasks (no duration) count; flexible work can move around a class.
    """
    clashes = (
        scope_tasks.filter(date__in=dates, duration_min__isnull=True, start_time__lt=end, end_time__gt=start)
        .order_by("date", "start_time")
    )
    if ignore_series_id is not None:
        clashes = clashes.exclude(series_id=ignore_series_id)
    return clashes.first()


def series_json(s, sessions):
    from .activities import to_json  # avoid an import loop
    return {
        "id": str(s.id),
        "name": s.name,
        "startTime": s.start_time.strftime("%H:%M") if hasattr(s.start_time, "strftime") else s.start_time,
        "endTime": s.end_time.strftime("%H:%M") if hasattr(s.end_time, "strftime") else s.end_time,
        "recurrence": s.recurrence,
        "firstDate": s.first_date.isoformat() if hasattr(s.first_date, "isoformat") else s.first_date,
        "lastDate": s.last_date.isoformat() if hasattr(s.last_date, "isoformat") else s.last_date,
        "demand": s.demand,
        "importance": s.importance,
        "urgency": s.urgency,
        "commitment": s.commitment,
        "source": s.source,
        "sessions": [to_json(a) for a in sessions],
    }
