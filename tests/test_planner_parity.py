"""core/planner.py must plan every day exactly like the app's scheduler.ts.

The expected answers in planner_cases.json come from the TypeScript planner
(tools/make_parity_cases.mjs).
"""
import json
from pathlib import Path

import pytest

from core.planner import optimize_day

CASES = json.loads((Path(__file__).parent / "planner_cases.json").read_text(encoding="utf-8"))


def summary(r):
    return {
        "slots": [{"id": s["task"]["id"], "start": s["start"], "end": s["end"], "reason": s["reason"]} for s in r["slots"]],
        "missed": [{"id": m["task"]["id"], "reason": m["reason"]} for m in r["missed"]],
        "rounds": [{"id": x["task"]["id"], "start": x["start"], "len": x["len"], "pause": x["pause"]} for x in r["rounds"]],
        "energy": r["energy"], "score": r["score"], "penalty": r["penalty"], "close": r["close"],
    }


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_same_plan_as_the_app(case):
    assert summary(optimize_day(case["tasks"], case["now"], case["prefs"])) == case["expected"]


def test_cases_cover_both_search_paths_and_misses():
    work = [len([t for t in c["tasks"] if not t["fixed"] and not t.get("done")]) for c in CASES]
    assert any(n > 7 for n in work) and any(0 < n <= 7 for n in work)
    reasons = {m["reason"] for c in CASES for m in c["expected"]["missed"]}
    assert len(reasons) == 4
