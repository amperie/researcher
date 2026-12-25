"""Check the subprocess adapter and memory hook through public SDK calls."""
from pathlib import Path
from researcher import Plugin, validate_provider, validate_experiment_result

path = Path(__file__).with_name("provider.json")
validate_provider(path, required_methods=["profile", "execute_experiment", "build_memory_records"])
adapter = Plugin(path)
assert adapter.call("catalog") == {"profiles": ["domain_fixture"]}
profile = adapter.call("profile", config={"name": "domain_fixture"})
state = {"checkpoint_origin_run_id": "offline-fixture"}
# Graph bridge positional values use args/kwargs, not SDK step state/config.
patch = adapter.call("execute_experiment", args=[profile, state], kwargs={}, config={})
trial = validate_experiment_result(patch["experiment_results"][0])
assert trial["metrics"]["score"] == 0.75
records = adapter.call("build_memory_records", args=[profile, {**state, **patch}], kwargs={}, config={})
assert len(records) == 1 and records[0]["domain"] == profile["name"]
assert records[0]["content"]["score"] == trial["metrics"]["score"]
print("Domain adapter and memory-record hook passed")
