"""Synthetic, deterministic read-only domain mapping; no application imports.

Each observation is explicit fixture data, not a claim about a real transit model.
Ordinary presentation changes require no framework or frontend source changes.
"""
from __future__ import annotations

from copy import deepcopy

KEY = "heldout-trial"
TITLE = "Transit arrival prediction: held-out comparison"
SOURCE = "Synthetic transit fixture"
REVISION = "fixture-1"
ARTIFACT = "arrival-errors"
OBSERVATIONS = [
    {"id": "stop-1", "actual_minutes": 10, "candidate_minutes": 11, "baseline_minutes": 14},
    {"id": "stop-2", "actual_minutes": 20, "candidate_minutes": 18, "baseline_minutes": 16},
    {"id": "stop-3", "actual_minutes": 15, "candidate_minutes": 16, "baseline_minutes": 20},
    {"id": "stop-4", "actual_minutes": 12, "candidate_minutes": 11, "baseline_minutes": 9},
]


def mean_absolute_error(column: str) -> float:
    return sum(abs(row[column] - row["actual_minutes"]) for row in OBSERVATIONS) / len(OBSERVATIONS)


def artifact() -> dict:
    return {"source": SOURCE, "observations": deepcopy(OBSERVATIONS)}


def detail() -> dict:
    """The old Explorer continues to receive precisely its v1 shape."""
    return {"id": KEY, "title": TITLE, "profile": "Transit fixture",
            "loops": [{"title": "Held-out evaluation", "steps": [{
                "title": "Held-out error", "stage": "evaluate", "status": "recorded",
                "summary": "Synthetic paired arrival errors; one small held-out sample.",
                "source": SOURCE, "date": "2026-01-01T12:00:00+00:00", "state": {"dataset": "synthetic-4"},
                "metrics": {"candidate": mean_absolute_error("candidate_minutes"),
                            "baseline": mean_absolute_error("baseline_minutes")},
                "presentation": {"unit": " minutes", "title": "Mean absolute error", "guide": "Lower error is better on the same held-out samples.",
                                 "columns": {"candidate": {"label": "Candidate", "file": "Held-out arrival errors"}, "baseline": {"label": "Constant reference"}}},
                "files": [{"name": "Held-out arrival errors", "handle": ARTIFACT, "kind": "json"}],
            }]}]}


def presentation(view: str) -> dict:
    """Use only approved intent/model pairs and declare scientific meaning."""
    if view not in {"overview", "workflow", "evidence", "diagnostics"}:
        raise ValueError("Unsupported view")
    models: list[dict] = []
    sections: list[dict] = []

    def add(model: dict, intent: str, *, priority: str = "context", disclosure: str = "default") -> None:
        models.append(model)
        sections.append({"id": "section-" + model["id"], "intent": intent, "model_ref": model["id"],
                         "priority": priority, "disclosure": disclosure})

    if view == "overview":
        add({"id": "objective", "type": "objective", "text": "Compare arrival prediction error on the same four held-out observations."},
            "understand_objective", priority="primary")
        add({"id": "finding", "type": "finding", "status": "observed", "text": "Candidate error was lower on this synthetic held-out sample.",
             "limitations": ["Four synthetic observations; not evidence of deployment performance."], "evidence_refs": [ARTIFACT],
             "authorship": "Deterministic fixture calculation"}, "understand_finding", priority="primary")
        add({"id": "mae", "type": "metric_comparison", "metric_id": "transit.mean-absolute-error", "label": "Mean absolute error",
             "unit": "minutes", "format": {"kind": "decimal", "precision": 2}, "objective": {"kind": "minimize"},
             "value": mean_absolute_error("candidate_minutes"), "baseline": {"label": "Constant reference", "value": mean_absolute_error("baseline_minutes")},
             "comparison": {"status": "comparable", "protocol_id": "synthetic-holdout-v1", "scope": "Same four held-out observations", "sample_size": len(OBSERVATIONS), "aggregation": "Arithmetic mean of absolute errors"},
             "evidence_refs": [ARTIFACT]}, "compare_outcomes", priority="primary")
        add({"id": "decision", "type": "decision", "status": "proposed", "text": "Validate with independent real-world observations before deployment.",
             "rationale": "The synthetic sample is not representative of route and seasonal variability.", "evidence_refs": [ARTIFACT]}, "understand_decision")
    if view == "workflow":
        add({"id": "workflow", "type": "timeline", "events": [
            {"id": "record-holdout", "label": "Record synthetic held-out observations", "status": "recorded", "observed": True},
            {"id": "compute-error", "label": "Compute paired errors", "status": "recorded", "observed": True},
        ]}, "track_workflow", priority="primary")
    if view == "diagnostics":
        add({"id": "original", "type": "diagnostics", "items": [{"label": "Fixture revision", "value": REVISION},
             {"label": "Dataset", "value": "synthetic-4"}]}, "inspect_diagnostics", priority="primary")
    add({"id": "artifacts", "type": "artifact_list", "items": [{"ref": ARTIFACT, "label": "Held-out arrival errors", "kind": "table", "handle": ARTIFACT,
          "source": SOURCE, "availability": "available"}]}, "inspect_artifacts", priority="primary" if view == "evidence" else "context")
    return {"api": "researcher.presentation/1", "resource": {"kind": "trial", "id": KEY, "revision": REVISION},
            "view": view, "title": TITLE, "state": "ready", "models": models, "sections": sections, "actions": []}
