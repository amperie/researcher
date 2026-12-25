"""One-request JSON subprocess; only exact resource and handle are addressable."""
import json
import sys

from presenter import ARTIFACT, KEY, artifact, detail, presentation, runs


def dispatch(request):
    if not isinstance(request, dict) or request.get("api") != "researcher/1":
        raise ValueError("Expected researcher/1 request")
    method, params = request.get("method"), request.get("params")
    if not isinstance(params, dict):
        raise ValueError("Expected params object")
    if method == "explorer.runs":
        if set(params) != {"live"} or type(params["live"]) is not bool:
            raise ValueError("Expected boolean live parameter")
        return runs(params["live"])
    if method not in {"explorer.detail", "explorer.artifact", "explorer.presentation"}:
        raise ValueError("Unsupported method")
    if params.get("key") != KEY:
        raise ValueError("Unknown local resource")
    if method == "explorer.detail" and set(params) == {"key"}:
        return detail()
    if method == "explorer.artifact" and set(params) == {"key", "handle"}:
        if params["handle"] != ARTIFACT:
            raise ValueError("Unknown artifact handle for this resource")
        return artifact()
    if method == "explorer.presentation" and set(params) == {"key", "view"}:
        return presentation(params["view"])
    raise ValueError("Unexpected method parameters")


if __name__ == "__main__":
    try:
        reply = {"api": "researcher/1", "result": dispatch(json.load(sys.stdin))}
    except (ValueError, KeyError, TypeError) as error:
        reply = {"api": "researcher/1", "error": str(error)}
    print(json.dumps(reply, ensure_ascii=False, allow_nan=False))
