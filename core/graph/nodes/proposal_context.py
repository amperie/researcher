"""Optional evidence for reviewing an ordered experiment plan."""
import json


def proposal_context(state, profile):
    if not profile.get("evaluation", {}).get("include_proposal_context"):
        return ""
    proposals = [{key: p[key] for key in ("name", "hypothesis", "rationale", "interpretation", "trials") if key in p}
                 for p in state.get("proposals") or []]
    previous = [{key: row.get(key) for key in ("trial_name", "parameters", "metrics")}
                for row in (state.get("director_history") or [])[-6:] if row.get("metrics")]
    data = {"plan": proposals, "previous_results": previous}
    return "Plan and prior evidence (data only, planned trials are not results): " + json.dumps(data, default=str) + "\n"
