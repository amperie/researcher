"""Pure read adapter and semantic mapping for one synthetic calibration study."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

KEY = "pm25-calibration-holdout"
TITLE = "PM2.5 sensor calibration — synthetic held-out comparison"
PROFILE = "Synthetic air quality"
KIND = "study"
ARTIFACT = "paired-pm25-readings"
ARTIFACT_LABEL = "Six paired PM2.5 readings (JSON)"
VIEWS = ("overview", "workflow", "evidence", "diagnostics")
SOURCE = json.loads(Path(__file__).with_name("fixture.json").read_text(encoding="utf-8"))
UNIT = SOURCE["unit"]
OBSERVATIONS = SOURCE["observations"]
N = len(OBSERVATIONS)
REVISION = "sha256-" + hashlib.sha256(
    json.dumps(SOURCE, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()
).hexdigest()
PROTOCOL = SOURCE["protocol_id"]
SCOPE = "Same six paired held-out synthetic PM2.5 observations; same reference concentrations."
AGGREGATION = "Arithmetic mean of absolute errors against the synthetic reference concentrations."
LIMITATIONS = SOURCE["limitations"]
SOURCE_LABEL = SOURCE["source"]
FINDING = "The fixed-offset calibration reduces mean absolute error on this six-row synthetic sample."
DECISION = "Proposed: test the fixed-offset calibration on independent real-world sensor/reference pairs before any deployment."


def error(column: str) -> list[int]:
    return [abs(row[column] - row["reference"]) for row in OBSERVATIONS]


def mae(column: str) -> float:
    return sum(error(column)) / N


def comparator(aggregation: str = AGGREGATION) -> dict:
    return {"status": "comparable", "protocol_id": PROTOCOL, "scope": SCOPE,
            "sample_size": N, "aggregation": aggregation}


def artifact() -> dict:
    """The single catalog artifact: source rows, method and recalculable summaries."""
    rows = [{
        **row,
        "baseline_absolute_error": abs(row["raw"] - row["reference"]),
        "candidate_absolute_error": abs(row["calibrated"] - row["reference"]),
    } for row in OBSERVATIONS]
    return {
        **SOURCE, "resource_id": KEY, "revision": REVISION, "observations": rows,
        "summary": {
            "sample_size": N, "unit": UNIT, "objective": "minimize", "aggregation": AGGREGATION,
            "baseline_mae": mae("raw"), "candidate_mae": mae("calibrated"),
        },
    }


def runs(live: bool) -> dict:
    # The fixture is recorded evidence, never a live/ongoing job.
    return {"runs": [] if live else [{
        "id": KEY, "title": TITLE, "profile": PROFILE, "kind": "Study",
        "status": "recorded", "last": SOURCE["recorded_at"], "count": 1,
    }], "alerts": []}


def detail() -> dict:
    """Legacy Explorer representation: same facts, scoped artifact, no native dependency."""
    step = {
        "title": "Held-out mean absolute error", "stage": "evaluate", "status": "recorded",
        "summary": f"{FINDING} {LIMITATIONS[0]} {DECISION}",
        "date": SOURCE["recorded_at"], "source": SOURCE_LABEL,
        "state": {"dataset_id": SOURCE["dataset_id"], "protocol_id": PROTOCOL,
                  "sample_size": N, "revision": REVISION,
                  "baseline": SOURCE["baseline_rule"], "candidate": SOURCE["candidate_rule"],
                  "limitations": LIMITATIONS},
        "output": {"decision": {"status": "proposed", "text": DECISION}},
        "metrics": {"candidate": mae("calibrated"), "baseline": mae("raw")},
        "presentation": {
            "phase": "evaluate", "title": "Mean absolute error",
            "guide": "Lower is better. Both methods use the same six fixed held-out pairs; the uncorrected raw sensor is the baseline.",
            "unit": " " + UNIT,
            "columns": {
                "candidate": {"label": "Fixed-offset calibration", "description": SOURCE["candidate_rule"],
                              "series": "pm25-fixed-offset-mae", "file": ARTIFACT_LABEL},
                "baseline": {"label": "Uncorrected sensor (baseline)", "description": SOURCE["baseline_rule"],
                             "series": "pm25-raw-mae", "file": ARTIFACT_LABEL},
            },
        },
        "files": [{"name": ARTIFACT_LABEL, "description": "Source rows and paired absolute errors.",
                   "kind": "json", "handle": ARTIFACT}],
    }
    return {"id": KEY, "title": TITLE, "profile": PROFILE,
            "loops": [{"title": "Paired synthetic evaluation", "steps": [step]}]}


def metric() -> dict:
    return {
        "id": "pm25-mae", "type": "metric_comparison", "metric_id": "pm25.mean-absolute-error",
        "label": "Mean absolute error", "unit": UNIT,
        "format": {"kind": "decimal", "precision": 2}, "objective": {"kind": "minimize"},
        "value": mae("calibrated"),
        "baseline": {"label": "Uncorrected sensor", "value": mae("raw")},
        "comparison": comparator(),
        "description": "Candidate: fixed 5 µg/m³ offset correction. Lower error is better. No uncertainty estimate is available.",
        "evidence_refs": [ARTIFACT],
    }


def error_table() -> dict:
    """Two methods, not a misleading ranking of the individual observations."""
    return {
        "id": "method-errors", "type": "comparison_table",
        "description": "Both summaries use the six paired errors. Lower is better for both columns; max is descriptive only.",
        "columns": [
            {"id": "mae", "label": "Mean absolute error", "unit": UNIT,
             "format": {"kind": "decimal", "precision": 2}, "objective": {"kind": "minimize"}},
            {"id": "max-ae", "label": "Maximum absolute error", "unit": UNIT,
             "format": {"kind": "decimal", "precision": 2}, "objective": {"kind": "minimize"}},
        ],
        "rows": [
            {"id": name, "label": label, "values": [
                {"column_id": "mae", "value": mae(column)},
                {"column_id": "max-ae", "value": max(error(column))},
            ], "evidence_refs": [ARTIFACT]}
            for name, label, column in [
                ("raw", "Uncorrected sensor", "raw"),
                ("calibrated", "Fixed-offset calibration", "calibrated")]
        ],
        "comparison": comparator("Mean and maximum of the six absolute errors, separately by method."),
        "evidence_refs": [ARTIFACT],
    }


def presentation(view: str) -> dict:
    if view not in VIEWS:
        raise ValueError("Unsupported presentation view")
    models, sections = [], []

    def add(model: dict, intent: str, priority: str = "context", disclosure: str = "default") -> None:
        models.append(model)
        sections.append({"id": "section-" + model["id"], "intent": intent,
                         "model_ref": model["id"], "priority": priority, "disclosure": disclosure})

    if view == "overview":
        add({"id": "objective", "type": "objective",
             "text": "Does a fixed-offset PM2.5 sensor calibration reduce error on the same six held-out observations?",
             "context": "Compare corrected and uncorrected concentrations against the same synthetic reference readings.",
             "success_criteria": ["Lower paired mean absolute error than the raw baseline within this fixture."]},
            "understand_objective", "primary")
        add({"id": "finding", "type": "finding", "text": FINDING, "status": "observed",
             "authorship": "Deterministic arithmetic on a hand-authored fixture", "limitations": LIMITATIONS,
             "evidence_refs": [ARTIFACT]}, "understand_finding", "primary")
        add(metric(), "compare_outcomes", "primary")
        add({"id": "decision", "type": "decision", "status": "proposed", "text": DECISION,
             "rationale": "The paired fixture shows lower error but cannot establish field performance.",
             "next_step": "Collect independent collocated real sensor/reference pairs under varied conditions.",
             "prerequisites": ["Independent field data and a predefined evaluation protocol."],
             "evidence_refs": [ARTIFACT]}, "understand_decision", "context")
    elif view == "workflow":
        add({"id": "calibration-workflow", "type": "timeline",
             "description": "Recorded fixture and derived summaries, not a history of real measurements or model training.",
             "events": [
                 {"id": "record-fixture", "label": "Record six synthetic paired readings", "status": "recorded",
                  "observed": True, "ref": ARTIFACT},
                 {"id": "apply-offset", "label": "Record fixed-offset candidate readings", "status": "recorded",
                  "observed": True, "detail": SOURCE["candidate_rule"], "ref": ARTIFACT},
                 {"id": "calculate-errors", "label": "Summarize paired absolute errors", "status": "recorded",
                  "observed": True, "detail": AGGREGATION, "ref": ARTIFACT},
                 {"id": "field-validation", "label": "Independent real-world validation",
                  "status": "proposed", "observed": False, "detail": "Not executed."},
             ], "evidence_refs": [ARTIFACT]}, "track_workflow", "primary")
    elif view == "evidence":
        add(error_table(), "compare_trials", "primary")
    elif view == "diagnostics":
        add({"id": "fixture-diagnostics", "type": "diagnostics", "items": [
            {"label": "Source provenance", "value": SOURCE_LABEL},
            {"label": "Dataset and protocol", "value": {"dataset_id": SOURCE["dataset_id"], "protocol_id": PROTOCOL}},
            {"label": "Source revision (SHA-256)", "value": REVISION},
            {"label": "Reference and split", "value": {"reference": SOURCE["target"], "split": SOURCE["split"]}},
            {"label": "Calibration and baseline definitions", "value": {
                "candidate": SOURCE["candidate_rule"], "baseline": SOURCE["baseline_rule"]}},
            {"label": "Uncertainty and limitations", "value": LIMITATIONS},
            {"label": ARTIFACT_LABEL, "ref": ARTIFACT},
        ]}, "inspect_diagnostics", "primary")

    # Every view declares the evidence it references; no arbitrary path or action.
    add({"id": "artifacts", "type": "artifact_list", "items": [{
        "ref": ARTIFACT, "label": ARTIFACT_LABEL, "kind": "json", "handle": ARTIFACT,
        "availability": "available", "source": SOURCE_LABEL, "revision": REVISION,
        "description": "Original paired synthetic concentrations, fixed offset, absolute errors and protocol.",
    }]}, "inspect_artifacts", "primary" if view == "evidence" else "context")

    return {"api": "researcher.presentation/1", "resource": {"kind": KIND, "id": KEY, "revision": REVISION},
            "view": view, "title": TITLE, "state": "ready", "models": models, "sections": sections, "actions": []}
