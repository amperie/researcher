"""Deterministic metric comparison independent of an LLM or provider implementation."""
from dataclasses import dataclass
import math
import json

_MINIMIZE = frozenset({"loss", "val_loss", "train_loss", "test_loss", "mae", "mse", "rmse",
                       "mape", "perplexity", "ppl", "error_rate", "cross_entropy", "wer", "cer"})
_MAXIMIZE = frozenset({"accuracy", "auc", "roc_auc", "auroc", "f1", "f1_score", "precision",
                       "recall", "r2", "average_precision", "reward"})


def finite_number(value, *, legacy=False):
    """Missing, boolean, nonnumeric and nonfinite values cannot be ranked."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str) if legacy else (int, float)):
        return None
    try:
        number = float(value)
    except (ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def failed_evidence(result):
    return (not isinstance(result, dict) or bool(result.get("missing_evidence") or result.get("error"))
            or any(result.get(key) in ("failed", "partial", "incomplete", "unverified", "cancelled", "canceled", "blocked", "error", "timed_out") for key in ("evidence_status", "status")))


@dataclass(frozen=True)
class MetricPolicy:
    objective: str
    unit: str | None = None
    target: float | None = None
    assumption: str | None = None
    declared: bool = False

    @classmethod
    def from_config(cls, name, config):
        definitions = config.get("metric_definitions") or {}
        if not isinstance(definitions, dict):
            raise ValueError("evaluation.metric_definitions must be an object")
        definition = definitions.get(name)
        if definition is not None:
            if not isinstance(definition, dict):
                raise ValueError(f"Metric {name}: definition must be an object")
            unit = definition.get("unit")
            if not isinstance(unit, str) or not unit.strip():
                raise ValueError(f"Metric {name}: unit must be a non-empty string")
            objective = definition.get("objective")
            target = finite_number(definition.get("target"))
            if objective not in ("maximize", "minimize", "target") or (objective == "target" and target is None):
                raise ValueError(f"Metric {name}: objective must be maximize, minimize, or target with finite target")
            return cls(objective, unit, target, declared=True)
        configured = config.get("metric_direction")
        if configured is not None:
            if configured not in ("maximize", "minimize"):
                raise ValueError(f"Metric {name}: metric_direction must be maximize or minimize")
            return cls(configured)
        normalized = name.lower().replace("-", "_")
        if normalized in _MINIMIZE:
            return cls("minimize")
        if normalized in _MAXIMIZE:
            return cls("maximize")
        return cls("maximize", assumption="Unknown legacy metric direction; assumed maximize. Declare metric_definitions to remove this assumption.")

    def score(self, value):
        if self.objective == "target":
            return -abs(value - self.target)
        return -value if self.objective == "minimize" else value


def compare(results, name, config):
    policy = MetricPolicy.from_config(name, config)
    candidates = []
    conflicts = 0
    # Known different protocols/splits must not be collapsed into a global winner.
    # Unknown legacy evidence can be compared with other unknown legacy evidence.
    fields = ("evaluation_split", "dataset", "evaluation_protocol", "aggregation_group")
    for result in results:
        if failed_evidence(result):
            continue
        metrics = result.get("metrics")
        value = finite_number(metrics.get(name), legacy=not policy.declared) if isinstance(metrics, dict) else None
        if value is None:
            continue
        raw_provenance = result.get("provenance") or {}
        if not isinstance(raw_provenance, dict) or not isinstance(raw_provenance.get("config") or {}, dict):
            conflicts += 1
            continue
        provenance = raw_provenance.get("config") or {}
        merged = {}
        mismatch = False
        for key in (*fields, "seed", "metric_unit"):
            values = [x for x in (result.get(key), provenance.get(key),
                      provenance.get("protocol") if key == "evaluation_protocol" else None) if x is not None]
            if values and any(x != values[0] for x in values):
                mismatch = True
            merged[key] = values[0] if values else None
        if policy.unit and merged["metric_unit"] not in (None, policy.unit):
            mismatch = True
        if mismatch:
            conflicts += 1
            continue
        # An explicit aggregation group identifies comparable *already aggregated* values.
        # Raw observations without a group must have the same seed (including unknown).
        if merged["aggregation_group"] is not None:
            merged["seed"] = None
        group = merged
        candidates.append((result, value, json.dumps(group, sort_keys=True, default=str)))
    info = {"objective": policy.objective, "unit": policy.unit, "target": policy.target,
            "assumption": policy.assumption, "eligible_count": len(candidates),
            "excluded_count": len(results) - len(candidates), "conflicting_metadata_count": conflicts}
    if conflicts or len({c[2] for c in candidates}) > 1:
        return None, None, {**info, "status": "incomparable"}
    if not candidates:
        return None, None, {**info, "status": "no_valid_results"}
    best, value, _ = max(candidates, key=lambda c: policy.score(c[1]))
    return best, value, {**info, "status": "ranked"}
