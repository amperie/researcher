"""Independent graph domain adapter and memory-record hook."""
import hashlib
import json
import sys

request = json.load(sys.stdin)
if request.get("api") != "researcher/1":
    raise ValueError("Unsupported API")
params, method = request["params"], request["method"]
if method == "catalog":
    result = {"profiles": ["domain_fixture"]}
elif method == "profile":
    name = params["config"]["name"]
    if name != "domain_fixture":
        raise ValueError("Unknown profile")
    result = {"name": name, "llm": {}, "prompts": {},
              "pipeline": {"steps": ["execute_experiment", "store_results"]},
              "evaluation": {"primary_metric": "score", "metrics": {"score": {"objective": "maximize", "unit": "ratio"}}}}
elif method == "execute_experiment":
    profile, state = params["args"]
    result = {"experiment_results": [{"experiment_id": "fixture-trial",
        "proposal_name": "fixture", "metrics": {"score": 0.75},
        "evidence_status": "complete", "synthetic": True,
        "provenance": {"provider_version": "1.0", "protocol": "deterministic_fixture"},
        "report": "Deterministic offline fixture", "artifacts": {}}]}
elif method == "build_memory_records":
    profile, state = params["args"]
    domain = profile["name"]
    # Namespace domain-owned evidence by stable run lineage and payload;
    # never reuse a checkpoint/experiment ID as an independent record key.
    lineage = state.get("checkpoint_origin_run_id", "offline-fixture")
    digest = hashlib.sha256(json.dumps([domain, lineage, "fixture-observation"]).encode()).hexdigest()
    result = [{"record_id": f"{domain}:observation:{digest}", "domain": domain,
               "kind": "observation", "object_type": "fixture_observation",
               "object_key": "fixture-observation", "object_role": "artifact",
               "schema_version": "1", "title": "Fixture observation",
               "summary": "Offline score was observed in a synthetic trial",
               "content": {"score": 0.75}, "metadata": {"source": "fixture"},
               "tags": [domain, "fixture"], "lineage": {"run_id": lineage}}]
else:
    raise ValueError("Unsupported method")
print(json.dumps({"api": "researcher/1", "result": result}))
