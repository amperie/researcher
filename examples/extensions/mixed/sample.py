"""Deterministic standalone provider; standard library only."""
import json
import random
import sys

request = json.load(sys.stdin)
if request.get("api") != "researcher/1" or request.get("method") != "sample":
    raise ValueError("Unsupported request")
seed = request["params"]["config"]["seed"]
rng = random.Random(seed)
values = [round(rng.random(), 6) for _ in range(8)]
print(json.dumps({"api": "researcher/1", "result": {"values": values}}))
