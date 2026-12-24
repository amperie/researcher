"""Plan/reduce provider and deterministic CPU worker; stdlib only."""
import json
import random
import sys

if len(sys.argv) == 3 and sys.argv[1] == "job":
    value = random.Random(int(sys.argv[2])).random()
    print("Local CPU fixture")
    print(json.dumps({"value": value}))
else:
    request = json.load(sys.stdin)
    if request.get("api") != "researcher/1":
        raise ValueError("Unsupported protocol")
    params = request["params"]
    if request["method"] == "plan":
        result = {"jobs": {"fixture": {
            "host": "local", "device": "cpu",
            "argv": ["{python}", "worker.py", "job", str(params["config"]["seed"])],
            "timeout": 10, "retries": 0, "recovery_policy": "reconcile",
        }}}
    elif request["method"] == "collect":
        result = {"value": params["outputs"]["fixture"]["output"]["value"]}
    elif request["method"] == "summarize":
        result = {"_view": {"title": "CPU fixture", "metrics": {"value": params["state"]["value"]}}}
    else:
        raise ValueError("Unsupported method")
    print(json.dumps({"api": "researcher/1", "result": result}))
