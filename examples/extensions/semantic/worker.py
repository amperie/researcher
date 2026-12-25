"""Unchanged researcher/1 envelope; optional read-only semantic method."""
import json
import sys
from presenter import KEY, TITLE, ARTIFACT, detail, artifact, presentation


def dispatch(request):
    if request.get("api") != "researcher/1":
        raise ValueError("Unsupported wire API")
    method, params = request["method"], request["params"]
    if method == "explorer.runs":
        return {"runs": [] if params.get("live") else [{"id": KEY, "title": TITLE, "profile": "Transit fixture", "status": "recorded",
                "last": "2026-01-01T12:00:00+00:00", "kind": "Study", "count": 1}]}
    if params.get("key") != KEY:
        raise ValueError("Unknown local resource")
    if method == "explorer.detail":
        return detail()
    if method == "explorer.artifact" and params.get("handle") == ARTIFACT:
        return artifact()
    if method == "explorer.presentation":
        return presentation(params["view"])
    raise ValueError("Unsupported method or artifact")


if __name__ == "__main__":
    try:
        reply = {"api": "researcher/1", "result": dispatch(json.load(sys.stdin))}
    except (ValueError, KeyError, TypeError):
        reply = {"api": "researcher/1", "error": "Unsupported request"}
    print(json.dumps(reply, allow_nan=False))
