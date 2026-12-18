"""NUSMods import (Track D): read a share link, fetch the modules, and turn them into entries.

A share link looks like  https://nusmods.com/timetable/sem-1/share?CS2113=LEC:1,TUT:5&CS2040=LAB:3
The server fetches each module from the public NUSMods API, so the app only sends the link and
the preview is the same every time for the same data.

An "entry" is one thing the student can choose on the review screen:
- a class: one lesson slot (module, lesson type, class number, day, time) -> a weekly Series;
- an exam: one set-time task on the exam day.
Each entry has a stable id (its key), e.g. "CS2113|Tutorial|5|Monday|14:00" or "CS2113|Exam".
Re-import matches old and new entries on module code + lesson type (+ class number in the key).
"""
import json
import re
import urllib.error
import urllib.request
from datetime import date as Date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlparse

CALENDAR = json.loads((Path(__file__).parent / "data" / "academic_calendar.json").read_text(encoding="utf-8"))
ACADEMIC_YEAR = "2026-2027"  # the NUSMods API path for AY2026/27, matching the calendar above
MAX_MODULES = 12
SGT = timezone(timedelta(hours=8))
EXAM_DEFAULT_MIN = 120

# Short names in share links -> NUSMods lesson types.
LESSON_TYPES = {
    "LEC": "Lecture", "TUT": "Tutorial", "LAB": "Laboratory", "REC": "Recitation",
    "SEC": "Sectional Teaching", "SEM": "Seminar-Style Module Class", "PLEC": "Packaged Lecture",
    "PTUT": "Packaged Tutorial", "DLEC": "Design Lecture", "WS": "Workshop",
    "TUT2": "Tutorial Type 2", "TUT3": "Tutorial Type 3", "MINI": "Mini-Project",
}
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
_MODULE = re.compile(r"^[A-Z]{2,4}\d{4}[A-Z]{0,3}$")


class ImportProblem(Exception):
    """A plain message the app shows as it is. status is the HTTP status to answer with."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


# ----- the link -----

def parse_link(link):
    """Gives (semester, {module: {lesson type: class no}}). Raises ImportProblem."""
    if not isinstance(link, str) or not link.strip() or len(link) > 2000:
        raise ImportProblem("Paste the share link from NUSMods (Share/Sync, then Copy).")
    url = urlparse(link.strip())
    host = (url.hostname or "").lower()
    if url.scheme not in ("http", "https") or host not in ("nusmods.com", "www.nusmods.com"):
        raise ImportProblem("This isn't a NUSMods link. It should start with https://nusmods.com/timetable/")
    match = re.match(r"^/timetable/sem-([12])/share/?$", url.path)
    if not match:
        if re.match(r"^/timetable/st-", url.path):
            raise ImportProblem("Only Semester 1 and Semester 2 timetables can be imported for now.")
        raise ImportProblem("This NUSMods link isn't a timetable share link. In NUSMods, tap Share/Sync, then Copy.")
    semester = next(s for s in CALENDAR["semesters"] if s["id"].endswith(f"s{match.group(1)}"))
    modules = {}
    for code, lessons in parse_qsl(url.query, keep_blank_values=True):
        code = code.strip().upper()
        if not _MODULE.match(code):
            continue  # NUSMods adds other settings (hidden, ta, ...) to the link
        chosen = {}
        for part in lessons.split(","):
            if ":" not in part:
                continue
            short, class_no = part.split(":", 1)
            lesson_type = LESSON_TYPES.get(short.strip().upper())
            if lesson_type and class_no.strip():
                chosen[lesson_type] = class_no.strip()
        modules[code] = chosen
    if not modules:
        raise ImportProblem("This link has no modules in it. Add your modules in NUSMods, then share again.")
    if len(modules) > MAX_MODULES:
        raise ImportProblem(f"A timetable can have at most {MAX_MODULES} modules.")
    return semester, modules


# ----- fetching (tests replace fetch_module) -----

def fetch_module(code):
    """The module's JSON from the NUSMods API. Raises ImportProblem when NUSMods can't be reached."""
    url = f"https://api.nusmods.com/v2/{ACADEMIC_YEAR}/modules/{code}.json"
    try:
        with urllib.request.urlopen(url, timeout=10) as response:  # noqa: S310 (fixed https host)
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise ImportProblem(f"NUSMods has no module {code} this year. Check the link.")
        raise ImportProblem("NUSMods isn't answering right now. Nothing was changed. Try again.", 502)
    except (urllib.error.URLError, TimeoutError, ValueError):
        raise ImportProblem("NUSMods isn't answering right now. Nothing was changed. Try again.", 502)


# ----- calendar -----

def _d(text):
    return Date.fromisoformat(text)


def holidays_in(semester):
    first = _d(semester["teachingWeeks"][0]["start"])
    last = _d(semester["teachingWeeks"][-1]["start"]) + timedelta(days=6)
    return {_d(h["date"]): h["name"] for h in CALENDAR.get("holidays", []) if first <= _d(h["date"]) <= last}


def non_teaching(semester):
    """Holidays and breaks the student should know about, for the review screen."""
    items = []
    for key, label in (("recess", "Recess week"), ("reading", "Reading week")):
        if semester.get(key):
            items.append({"start": semester[key]["start"], "end": semester[key]["end"], "label": label})
    for day, name in sorted(holidays_in(semester).items()):
        items.append({"start": day.isoformat(), "end": day.isoformat(), "label": name})
    return sorted(items, key=lambda i: i["start"])


def _weeks(raw):
    """NUSMods weeks: a list of week numbers, or {start, end, weekInterval?, weeks?} by date."""
    if isinstance(raw, list):
        return [w for w in raw if isinstance(w, int)], None
    if isinstance(raw, dict) and raw.get("start") and raw.get("end"):
        return None, raw
    return [], None


def lesson_dates(semester, lesson):
    """The real dates a lesson happens on, holidays left out."""
    weekday = DAYS.index(lesson["day"])
    numbers, by_date = _weeks(lesson.get("weeks"))
    holidays = holidays_in(semester)
    dates = []
    if numbers is not None:
        starts = {w["week"]: _d(w["start"]) for w in semester["teachingWeeks"]}
        dates = [starts[n] + timedelta(days=weekday) for n in numbers if n in starts]
    else:
        start, end = _d(by_date["start"][:10]), _d(by_date["end"][:10])
        step = 7 * int(by_date.get("weekInterval") or 1)
        d = start + timedelta(days=(weekday - start.weekday()) % 7)
        while d <= end:
            dates.append(d)
            d += timedelta(days=step)
    return sorted(d for d in set(dates) if d not in holidays)


def _hhmm(text):
    text = str(text)
    return f"{text[:2]}:{text[2:4]}"


# ----- entries -----

def build_entries(link, fetch=None):
    """Reads the link and fetches its modules. Gives (semester, entries). Raises ImportProblem."""
    fetch = fetch or fetch_module
    semester, modules = parse_link(link)
    sem_no = int(semester["id"][-1])
    entries = []
    for code, chosen in modules.items():
        data = fetch(code)
        sem_data = next((s for s in data.get("semesterData", []) if s.get("semester") == sem_no), None)
        if sem_data is None:
            raise ImportProblem(f"{code} isn't offered in {semester['name']}. Check the link.")
        for lesson_type, class_no in chosen.items():
            lessons = [
                x for x in sem_data.get("timetable", [])
                if x.get("lessonType") == lesson_type and str(x.get("classNo")) == class_no
            ]
            if not lessons:
                raise ImportProblem(f"{code} has no {lesson_type} {class_no} this semester. Check the link.")
            for x in lessons:
                if x.get("day") not in DAYS:
                    continue
                start, end = _hhmm(x["startTime"]), _hhmm(x["endTime"])
                dates = lesson_dates(semester, x)
                if not dates:
                    continue
                entries.append({
                    "id": f"{code}|{lesson_type}|{class_no}|{x['day']}|{start}",
                    "kind": "class",
                    "moduleCode": code,
                    "lessonType": lesson_type,
                    "classNo": class_no,
                    "day": x["day"],
                    "startTime": start,
                    "endTime": end,
                    "venue": x.get("venue") or "",
                    "dates": [d.isoformat() for d in dates],
                })
        exam = sem_data.get("examDate")
        if exam:
            at = datetime.fromisoformat(exam.replace("Z", "+00:00")).astimezone(SGT)
            ends = at + timedelta(minutes=int(sem_data.get("examDuration") or EXAM_DEFAULT_MIN))
            entries.append({
                "id": f"{code}|Exam",
                "kind": "exam",
                "moduleCode": code,
                "lessonType": "Exam",
                "classNo": "",
                "day": DAYS[at.weekday()],
                "startTime": at.strftime("%H:%M"),
                "endTime": ends.strftime("%H:%M") if ends.date() == at.date() else "23:59",
                "venue": "",
                "dates": [at.date().isoformat()],
            })
    entries.sort(key=lambda e: (e["kind"] != "class", e["moduleCode"], e["lessonType"], e["dates"][0], e["startTime"]))
    return semester, entries


def entry_name(entry):
    if entry["kind"] == "exam":
        return f"{entry['moduleCode']} Exam"
    return f"{entry['moduleCode']} {entry['lessonType']} {entry['classNo']}"[:120]


def counts(entries):
    return {
        "classes": sum(1 for e in entries if e["kind"] == "class"),
        "exams": sum(1 for e in entries if e["kind"] == "exam"),
        "sessions": sum(len(e["dates"]) for e in entries),
    }


def group_of(key):
    """Module code + lesson type: what re-import compares ("CS2113|Tutorial")."""
    parts = key.split("|")
    return "|".join(parts[:2])


def same(a, b):
    return all(a[k] == b[k] for k in ("id", "startTime", "endTime", "dates"))


def diff(old_entries, new_entries):
    """Compares an import's saved entries with a new link's entries, by module + lesson type.

    Gives {added, changed, removed, unchanged}. A tutorial-group switch is "changed": the old
    entries are replaced by the new ones. An exam that didn't move is unchanged, so it stays.
    """
    old_groups, new_groups = {}, {}
    for e in old_entries:
        old_groups.setdefault(group_of(e["id"]), []).append(e)
    for e in new_entries:
        new_groups.setdefault(group_of(e["id"]), []).append(e)
    added, changed, removed, unchanged = [], [], [], 0
    for g in sorted(set(old_groups) | set(new_groups)):
        before = sorted(old_groups.get(g, []), key=lambda e: e["id"])
        after = sorted(new_groups.get(g, []), key=lambda e: e["id"])
        if not before:
            added.extend(after)
        elif not after:
            removed.extend(before)
        elif len(before) == len(after) and all(same(a, b) for a, b in zip(before, after)):
            unchanged += len(after)
        else:
            changed.append({"group": g, "before": before, "after": after})
    return {"added": added, "changed": changed, "removed": removed, "unchanged": unchanged}
