"""Stable identity for newly scoped results; historical record IDs are unchanged."""
import hashlib
import json


def scoped_result_key(profile: str, origin: str, experiment_id: str) -> str:
    """A logical trial belongs to one original invocation, across its resumes."""
    return "experiment_result:" + hashlib.sha256(
        json.dumps([profile, origin, experiment_id], separators=(",", ":")).encode()
    ).hexdigest()


def result_scope(state: dict, result: dict | None = None) -> dict[str, str]:
    result = result or {}
    origin = str(state.get("checkpoint_origin_run_id") or state.get("checkpoint_run_id") or "")
    if not origin:
        return {}
    # A result may already have been durably written by an earlier revision of
    # this same run. Do not let a provider supply a different origin.
    # Only an accepted canonical result may retain an earlier revision. This
    # function is also called by pure builders before a result is committed.
    key = scoped_result_key(str(state.get("profile_name") or ""), origin, str(result.get("experiment_id") or result.get("proposal_name") or "unknown"))
    previous = result.get("checkpoint_run_id") if (
        result.get("checkpoint_origin_run_id") == origin and result.get("canonical_record_id") == key
        and (result.get("mongo_document_id") or result.get("local_result_id"))) else None
    return {"checkpoint_origin_run_id": origin,
            "checkpoint_run_id": str(previous or state.get("checkpoint_run_id") or origin)}
