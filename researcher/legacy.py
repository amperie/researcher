"""Optional worker for trusted existing Python adapters, run in their original environment."""
import contextlib
import importlib
import json
import sys
from pathlib import Path


def main(module):
    request = json.load(sys.stdin)
    if request["api"] != "researcher/1":
        raise ValueError("Unknown API")
    method = request["method"]
    if method not in sys.argv[2:] or method.startswith("_"):
        raise ValueError("Method not enabled")
    sys.path.insert(0, str(Path.cwd()))
    with contextlib.redirect_stdout(sys.stderr):
        obj = importlib.import_module(module)
        if hasattr(obj, "get_adapter"):
            obj = obj.get_adapter()
        args = request["params"]
        result = getattr(obj, method)(*args["args"], **args["kwargs"])
    print(json.dumps({"api":request["api"], "result":result}, allow_nan=False))


if __name__ == "__main__":
    main(sys.argv[1])
