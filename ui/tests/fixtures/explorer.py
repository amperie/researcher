"""Deterministic existing/native provider protocol fixture, no remote calls."""
from copy import deepcopy
import json
import sys
from researcher.semantic import semantic_fixtures

MODE = sys.argv[1]
KEY = "heldout-trial" if MODE == "legacy" else "trial-12"
TITLES = {"legacy": "Historical weigh station observations", "catalog": "Synthetic semantic component gallery",
          "partial": "Moisture calibration — malformed optional section", "bad-root": "Legacy fallback — incompatible presentation",
          "missing": "Historical missing predictions artifact",
          "many": "Synthetic batch observations", "empty": "Synthetic empty evidence"}
TITLE = TITLES[MODE]


def row(key=KEY, title=TITLE):
    result = {"id": key, "title": title, "kind": "Study", "profile": f"{MODE} fixture", "status": "recorded", "last": "2026-01-02T12:00:00+00:00", "count": 1}
    if MODE == "legacy":
        result["external"] = [{"role": "review", "archive": "fixture-archive", "profile": "calibration-fixture"}]
    return result


def detail(key=KEY):
    if MODE == "empty":
        return {"id": key, "title": TITLE, "profile": "empty fixture", "loops": []}
    steps = [{"title": "Reference measurement", "stage": "reference", "status": "recorded", "date": "2026-01-01T12:00:00+00:00", "source": "Synthetic historical record",
              "summary": "Exact stored value; units and comparison protocol were not captured.", "metrics": {"weight": 8}, "presentation": {"trend": False}, "state": {"weight": 8, "revision": 1}, "output": {"measured": 8}},
             {"title": "Sample evaluation", "stage": "evaluate", "status": "recorded", "date": "2026-01-02T12:00:00+00:00", "source": "Synthetic historical record",
              "summary": "Two of three stored predictions were correct. No independent generalization claim.", "metrics": {"correct": 2}, "total": 3,
              "presentation": {"title": "Recorded count", "columns": {"correct": {"label": "Correct predictions", "description": "Two recorded correct out of three", "file": "Predictions"}}},
              "state": {"weight": 9, "revision": 2}, "output": {"evaluation": "Synthetic"},
              "files": [{"name": "Predictions", "kind": "predictions", "handle": "predictions"}]}]
    return {"id": key, "title": (f"Batch observation {key.split('-')[-1]}" if MODE == "many" else TITLE), "profile": f"{MODE} fixture", "loops": [{"title": "Saved measurements", "steps": steps}]}


def native(view):
    doc = deepcopy(semantic_fixtures()["valid"])
    doc["view"] = view
    doc["title"] = TITLE
    if MODE == "bad-root":
        doc["api"] = "researcher.presentation/99"
    if MODE == "partial":
        # Valid siblings must survive; this one declared model is unsupported.
        doc["models"][0]["type"] = "unknown_widget"
    return doc


def dispatch(req):
    method, params = req["method"], req["params"]
    if method == "explorer.runs":
        if params.get("live"):
            return {"runs": []}
        if MODE == "many":
            return {"runs": [row(f"batch-{i:03}", f"Batch observation {i:03}") for i in range(1, 81)]}
        return {"runs": [row()]}
    key = params.get("key")
    if key != KEY and not (MODE == "many" and isinstance(key, str) and key in {f"batch-{i:03}" for i in range(1, 81)}):
        raise ValueError("unknown fixture key")
    if method == "explorer.detail":
        return detail(key)
    if method == "explorer.presentation":
        return native(params["view"])
    if method == "explorer.artifact":
        if MODE == "missing":
            raise ValueError("fixture artifact unavailable")
        return [{"id": "1", "question": "What is 2 + 2?", "expected": "4", "generated": "4", "correct": True},
                {"id": "2", "question": "What is 3 + 3?", "expected": "6", "generated": "7", "correct": False},
                {"id": "3", "question": "What is 1 + 1?", "expected": "2", "generated": "2", "correct": True}]
    raise ValueError("unsupported fixture method")


if __name__ == "__main__":
    try:
        req = json.load(sys.stdin)
        assert req["api"] == "researcher/1"
        payload = {"api": "researcher/1", "result": dispatch(req)}
    except (ValueError, KeyError, TypeError, AssertionError):
        payload = {"api": "researcher/1", "error": "Fixture evidence unavailable"}
    print(json.dumps(payload, allow_nan=False))
