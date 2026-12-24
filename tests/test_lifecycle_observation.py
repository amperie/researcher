import pytest
from researcher.execution.lifecycle import JobObservation, LifecycleState


@pytest.mark.parametrize("record,expected,terminal", [
    ({"status":"submitted"}, LifecycleState.QUEUED, False),
    ({"state":"queued","dependency_status":"blocked"}, LifecycleState.BLOCKED, False),
    ({"state":"cancelling"}, LifecycleState.CANCELLING, False),
    ({"status":"timed_out"}, LifecycleState.FAILED, True),
    ({"state":"failed"}, LifecycleState.FAILED, True),
    ({"status":"cancelled"}, LifecycleState.CANCELLED, True),
    ({"state":"succeeded"}, LifecycleState.SUCCEEDED, True),
    ({"status":"unrecognized"}, LifecycleState.UNKNOWN, False),
])
def test_lifecycle_keeps_wire_state(record, expected, terminal):
    original=dict(record)
    observation=JobObservation.from_record(record)
    assert observation.state is expected
    assert observation.state.terminal is terminal
    assert record==original


def test_explicit_status_key_preserves_legacy_provider_fields():
    assert JobObservation.from_record({"status":"succeeded","state":{"domain":"metadata"}},status_key="status").state is LifecycleState.SUCCEEDED
    assert JobObservation.from_record({"state":"running","status":"succeeded"},status_key="state").state is LifecycleState.RUNNING
