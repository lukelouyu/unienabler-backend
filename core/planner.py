"""The "Plan my day" planner.

A port of the app's apps/mobile/src/scheduler.ts (explained in the app repo's
startingkit/PLANNER_ALGORITHM.md). tests/test_planner_parity.py checks that both give exactly
the same plans, so keep them in step: change both, then regenerate the cases with
tools/make_parity_cases.mjs.

Times are minutes after midnight (540 = 09:00).
A task is a dict: id, name, start, end (its window), fixed, and optionally duration, done,
energy, sensory, urgency, importance, commitment, score.

The rules are the same as scheduler.ts. Only the bookkeeping differs, to be fast enough in Python:
- a slot is a tuple (start, end, info), where info holds the task and its precomputed numbers;
- the discomfort penalty doesn't depend on order (it's tired points + 10 per pair of loud slots
  less than 30 min apart + the energy-budget penalty), so the fixed events' share is worked out once.
"""
import math
from bisect import bisect_right

DEFAULTS = {"start": 480, "end": 1200, "buffer": 15, "cap": 15, "peak": 540, "peakEnd": 720}
INF = math.inf


def _or3(v):
    return 3 if v is None else v


def priority(t):
    if t.get("score") is not None:
        return t["score"]
    return _or3(t.get("urgency")) ** 2 * (_or3(t.get("importance")) + _or3(t.get("commitment")))


def minute(s):
    return int(s[:2]) * 60 + int(s[3:])


def time(m):
    return f"{m // 60:02d}:{m % 60:02d}"


class _Info:
    """A task plus the numbers the planner keeps asking for."""
    __slots__ = ("task", "id", "start", "end", "duration", "loud", "energy", "tiring", "priority")

    def __init__(self, t):
        self.task = t
        self.id = t["id"]
        self.start, self.end = t["start"], t["end"]
        self.duration = t.get("duration")
        self.loud = _or3(t.get("sensory")) >= 4
        self.energy = _or3(t.get("energy"))
        self.tiring = self.energy >= 4
        self.priority = priority(t)


def _gap(a, b):
    return max(a[0] - b[1], b[0] - a[1])


class _Day:
    def __init__(self, fixed, p):
        self.p = p
        self.fixed = fixed
        self.peak, self.peak_end = p["peak"], p["peakEnd"]
        self.fixed_loud = [s for s in fixed if s[2].loud]
        self.fixed_energy = sum(s[2].energy for s in fixed)
        self.fixed_points = self._points(fixed, [])

    def _points(self, slots, louds_before):
        """Tired points for slots, plus 10 per close loud pair among slots and with louds_before."""
        total = 0
        louds = []
        for s in slots:
            info = s[2]
            if info.tiring and not (s[0] >= self.peak and s[1] <= self.peak_end):
                total += 3
            if info.loud:
                for b in louds_before:
                    if max(s[0] - b[1], b[0] - s[1]) < 30:
                        total += 10
                for b in louds:
                    if max(s[0] - b[1], b[0] - s[1]) < 30:
                        total += 10
                louds.append(s)
        return total

    def comfort(self, slots):
        """Same as scheduler.ts comfort([...fixed, ...slots])."""
        points = self.fixed_points + self._points(slots, self.fixed_loud)
        energy = self.fixed_energy + sum(s[2].energy for s in slots)
        return points + 5 * max(0, energy - self.p["cap"])

    def layout(self, input_slots):
        """Lays the slots out with focus-round breaks; None if they don't fit. Same as scheduler.ts layout()."""
        return self._lay(sorted(input_slots, key=lambda s: s[0]), 0, -INF, [])

    def prefix_states(self, laid):
        """For a list that layout() already accepted: the (count, prev) state before each slot, and at the end."""
        buffer = self.p["buffer"]
        states = []
        count, prev = 0, -INF
        for _, end, info in laid:
            states.append((count, prev))
            d = info.duration
            count += d // 25
            prev = end + max(15 if d % 25 == 0 and count % 4 == 0 else 5, buffer)
        states.append((count, prev))
        return states

    def insert(self, laid, starts, states, slot):
        """Same as layout([*laid, slot]) when laid came from layout(): the slots before the new one
        don't change, so only the new slot and the ones after it are laid out again."""
        k = bisect_right(starts, slot[0])  # a sort by start keeps the new slot after equal starts
        count, prev = states[k]
        return self._lay([slot, *laid[k:]], count, prev, laid[:k])

    def _lay(self, slots, count, prev, out):
        p_end, buffer = self.p["end"], self.p["buffer"]
        for start, _, info in slots:
            d = info.duration
            blocks = -(-d // 25) - 1
            long = (count + blocks) // 4 - count // 4
            end = start + d + blocks * 5 + long * 10
            if end > min(p_end, info.end) or start < prev:
                return None
            count += d // 25
            rest = 15 if d % 25 == 0 and count % 4 == 0 else 5
            after = max(rest, buffer)
            for fs, fe, _ in self.fixed:
                if max(start - fe, fs - end) < (after if fs >= end else buffer):
                    return None
            prev = end + after
            out.append((start, end, info))
        return out


def rounds(slots):
    """Splits each planned task into 25-minute focus rounds with 5-minute breaks (15 after every 4th)."""
    count = 0
    result = []
    for s in sorted(slots, key=lambda s: s["start"]):
        left, start = s["task"]["duration"], s["start"]
        while left > 0:
            length = min(left, 25)
            if length == 25:
                count += 1
                pause = 15 if count % 4 == 0 else 5
            else:
                pause = 5
            result.append({"task": s["task"], "start": start, "len": length, "pause": pause})
            start += length + pause
            left -= length
    return result


def _is_whole(d):
    return isinstance(d, int) and not isinstance(d, bool) and d > 0


def optimize_day(tasks, now=0, p=None):
    p = {**DEFAULTS, **(p or {})}
    infos = [_Info(t) for t in tasks]
    fixed = [(i.start, i.end, i) for i in infos if i.task.get("fixed")]
    work = [i for i in infos if not i.task.get("fixed") and not i.task.get("done")]
    day = _Day(fixed, p)

    def first(i):
        return math.ceil(max(i.start, p["start"], now) / 15) * 15

    candidates = {}
    for i in work:
        options = []
        if _is_whole(i.duration):
            start = first(i)
            while start + i.duration <= min(i.end, p["end"]):
                slot = (start, start + i.duration, i)
                if day.layout([slot]):
                    options.append(slot)
                start += 15
        candidates[i] = options

    def place(i, chosen):
        # chosen always comes from layout(), so day.insert gives the same answer as day.layout([*chosen, s])
        best_layout, least = None, INF
        starts = [s[0] for s in chosen]
        states = day.prefix_states(chosen)
        for s in candidates[i]:
            now_layout = day.insert(chosen, starts, states, s)
            if not now_layout:
                continue
            penalty = day.comfort(now_layout)
            if penalty < least:
                best_layout, least = now_layout, penalty
        return best_layout

    state = {"best": [], "score": 0, "penalty": INF, "weighted": INF, "ids": ""}

    def evaluate(slots):
        total = sum(s[2].priority for s in slots)
        if total < state["score"] or (total == state["score"] and len(slots) < len(state["best"])):
            return
        c = day.comfort(slots)
        w = sum(s[0] * s[2].priority for s in slots)
        key = "|".join(sorted(s[2].id for s in slots))
        if (total > state["score"] or len(slots) > len(state["best"]) or c < state["penalty"]
                or (c == state["penalty"] and (w < state["weighted"] or (w == state["weighted"] and key < state["ids"])))):
            state.update(best=slots, score=total, penalty=c, weighted=w, ids=key)

    def by_priority(i):
        return (-i.priority, i.id)

    seen = set()

    def search(todo, chosen):
        key = tuple((s[2].id, s[0]) for s in chosen)
        if key in seen:
            return
        seen.add(key)
        evaluate(chosen)
        for i in todo:
            nxt = place(i, chosen)
            if nxt:
                search([b for b in todo if b is not i], nxt)

    feasible = sorted([i for i in work if candidates[i]], key=by_priority)
    if len(work) <= 7:
        search(feasible, [])
    else:
        for order in (by_priority,
                      lambda i: i.end - i.start,
                      lambda i: -i.duration,
                      lambda i: i.start):
            chosen = []
            for i in sorted(feasible, key=order):
                chosen = place(i, chosen) or chosen
            evaluate(chosen)

    best = state["best"]
    busy = [*fixed, *best]
    energy = sum(s[2].energy for s in busy)
    slots = []
    for s in best:
        before = sorted((b for b in busy if b[1] <= s[0]), key=lambda b: -b[1])
        rest = f" · {s[0] - before[0][1]} min after {before[0][2].task['name']}" if before else ""
        peak = " · Peak hours" if s[0] >= p["peak"] and s[1] <= p["peakEnd"] else ""
        slots.append({"task": s[2].task, "start": s[0], "end": s[1], "reason": f"Priority {s[2].priority}{peak}{rest}"})

    planned = {s[2] for s in best}
    missed = []
    for i in work:
        if i in planned:
            continue
        d = i.duration
        if not d or d < 1:
            reason = "Enter a duration."
        elif first(i) + d > min(i.end, p["end"]):
            reason = "Not enough time left in this window."
        elif candidates[i]:
            reason = "Other tasks took the available time."
        else:
            reason = "No gap fits the focus rounds, breaks and buffer."
        missed.append({"task": i.task, "reason": reason})

    close = any(a[2].loud and any(b[2].loud and _gap(a, b) < 30 for b in busy[k + 1:]) for k, a in enumerate(busy))
    return {"slots": slots, "missed": missed, "energy": energy, "score": state["score"],
            "penalty": day.comfort(best), "rounds": rounds([{"task": s[2].task, "start": s[0]} for s in best]),
            "close": close}
