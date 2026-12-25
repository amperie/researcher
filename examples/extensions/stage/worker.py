"""Independent custom-stage worker; only declared namespaced values."""
import json
import random
import sys

request = json.load(sys.stdin)
if request.get("api") != "researcher/1":
    raise ValueError("Unsupported protocol")
params = request["params"]
state, config = params["state"], params["config"]
if request["method"] == "measure":
    value = random.Random(config["seed"]).random()
    result = {"score": value}
elif request["method"] == "report":
    value = state["extensions"]["domain_measure"]["score"]
    result = {"finding": f"Deterministic fixture measured {value:.6f}"}
else:
    raise ValueError("Unsupported method")
print(json.dumps({"api": "researcher/1", "result": result}))
