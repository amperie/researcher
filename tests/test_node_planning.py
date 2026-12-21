import json
import pytest
from tests.test_node_workflows import workflow, plan


@pytest.mark.parametrize(
    "patch,expected",
    [
        (dict(proposal_name="different"), "in order"),
        (dict(class_name=""), "explicitly"),
        (dict(class_name="class"), "valid class"),
        (dict(class_name="Two"), "Duplicate"),
        (dict(method_steps=[" "]), "short"),
        (dict(imports_needed="module"), "list"),
        (dict(method_steps=None), "Missing"),
        (dict(description="x" * 500), "too long"),
    ],
)
def test_invalid_plan_stops_after_third_attempt(workflow, patch, expected):
    profile, model = workflow
    profile["planning"] = dict(required_fields=["imports_needed", "method_steps"], max_plan_chars=300)

    def make(name):
        return dict(proposal_name=name, class_name=name.title(), imports_needed=[], method_steps=["run"])

    model(plan, [dict(make("one"), **patch), make("two")])
    state = dict(
        proposals=[dict(name="one"), dict(name="two")],
        planning_attempt=2,
        planning_error="last",
        errors=["prior"],
    )
    result = plan.plan_implementation_node(state, profile)
    assert result["implementation_plans"] == []
    assert expected in result["planning_error"]
    assert result["errors"][0] == "prior" and expected in result["errors"][1]


def test_plan_context_and_normalization():
    proposals = [
        dict(name="first test", symbol="A", symbols="B", universe=("A", "C")),
        dict(name="second", symbols=("D",), universe="D"),
    ]
    context = json.loads(plan._proposal_execution_context(proposals))
    assert [p["expected_symbols"] for p in context["proposals"]] == [["A", "B", "C"], ["D"]]
    raw = [{}, "\x60\x60\x60json\n{}\n\x60\x60\x60", "bad", None]
    plans, errors = plan._normalize_implementation_plans(raw, proposals)
    assert [p["class_name"] for p in plans] == ["FirstTest", "Second"]
    assert len(errors) == 2
    assert "no valid" in plan._normalize_implementation_plans(["bad"], proposals)[1][-1]
    assert plan._default_class_name("!!!") == "GeneratedPlan"
