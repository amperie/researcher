"""Store results step - persist experiment records plus canonical memory.

Reads:
    state['experiment_results']
    state['models']
    state['evaluation_summary']
    state['proposals']
    state['research_direction']

Writes:
    state['stored_result_ids']
"""
from __future__ import annotations

from datetime import datetime, timezone

from researcher.storage import FileStore

from core.results import ExperimentStore, LocalExperimentStore, TrackingStore, tracking_target
from core.result_identity import result_scope

from configs.config import get_config
from core.graph.state import ResearchState
from core.graph.nodes.memory import build_memory_records_for_state
from core.memory import MemoryService
from core.utils.logger import get_logger

log = get_logger(__name__)


def store_results_node(state: ResearchState, profile: dict) -> dict:
    experiment_results = state.get("experiment_results") or []
    models = state.get("models") or []
    evaluation_summary = state.get("evaluation_summary") or {}
    direction = state.get("research_direction", "")
    root_run_family_id = str(state.get("root_run_family_id") or "")
    root_research_direction = str(state.get("root_research_direction") or direction or "")
    campaign_id = str(state.get("campaign_id") or "")
    campaign_title = str(state.get("campaign_title") or "")
    campaign_variant_id = str(state.get("campaign_variant_id") or "")
    campaign_variant_title = str(state.get("campaign_variant_title") or "")
    campaign_variant_index = int(state.get("campaign_variant_index") or 0)
    campaign_size = int(state.get("campaign_size") or 0)

    if not experiment_results:
        log.warning("store_results_node | Nothing to store")
        return {"stored_result_ids": []}

    storage_cfg = profile.get("storage") or {}
    mlflow_experiment = storage_cfg.get("mlflow_experiment", "researcher_experiments")
    local = storage_cfg.get("local_results_dir")
    cfg = get_config()
    stored_ids: list[str] = []
    errors = list(state.get("errors") or [])

    model_by_exp = {m.get("experiment_id"): m for m in models}

    normalized_results: list[dict] = []
    accepted_results: list[dict] = []

    trial_manifests = {item["index"]: item["manifest"] for item in state.get("trial_reproducibility") or []
                       if isinstance(item, dict) and "index" in item and "manifest" in item}
    for trial_index, raw_result in enumerate(experiment_results):
        result = dict(raw_result or {})
        normalized_results.append(result)
        proposal_name = str(result.get("proposal_name", "unknown") or "unknown")
        experiment_id = str(result.get("experiment_id") or proposal_name)
        result["experiment_id"] = experiment_id
        metrics = result.get("metrics") or {}

        inserted_at = datetime.now(timezone.utc).isoformat()

        scope = result_scope(state)
        result.update(scope)
        if scope:
            # Canonical ownership is framework-owned, not a provider patch.
            result.pop("canonical_record_id", None)
            result.pop("canonical_inserted_at", None)
            result.pop("mongo_document_id", None)
            result.pop("local_result_id", None)
            result["canonical_persistence"] = "pending"
        doc = {
            **scope,
            **({"tracking_target": tracking_target(cfg.mlflow_uri, mlflow_experiment)} if scope else {}),
            "experiment_id": experiment_id,
            "proposal_name": proposal_name,
            "profile": profile.get("name", ""),
            "research_direction": direction,
            "root_run_family_id": root_run_family_id,
            "root_research_direction": root_research_direction,
            "campaign_id": campaign_id,
            "campaign_title": campaign_title,
            "campaign_variant_id": campaign_variant_id,
            "campaign_variant_title": campaign_variant_title,
            "campaign_variant_index": campaign_variant_index,
            "campaign_size": campaign_size,
            "proposal": result.get("proposal") if isinstance(result.get("proposal"), dict) else {},
            "metrics": metrics,
            "model": model_by_exp.get(experiment_id),
            "evaluation_summary": evaluation_summary,
            "artifacts": result.get("artifacts") if isinstance(result.get("artifacts"), dict) else {},
            "execution_config": result.get("execution_config") if isinstance(result.get("execution_config"), dict) else {},
            "variant_results": result.get("variant_results") if isinstance(result.get("variant_results"), list) else [],
            "report": str(result.get("report") or ""),
            "mlflow_run_id": result.get("mlflow_run_id") or "",
            "inserted_at": inserted_at,
            "evidence_status": result.get("evidence_status"),
            "missing_evidence": result.get("missing_evidence", []),
            "provenance": result.get("provenance", {}),
            **({"reproducibility": result["reproducibility"]} if "reproducibility" in result else {}),
            **({"framework_reproducibility": trial_manifests[trial_index]} if trial_index in trial_manifests else {}),
            "mode": result.get("mode"),
            "dataset": result.get("dataset"),
            "artifact_records": result.get("artifact_records", []),
            "error": result.get("error"),
            "persistence_errors": result.get("persistence_errors", []),
        }
        if scope:
            transport = {"canonical_record_id", "canonical_inserted_at", "canonical_persistence", "mongo_document_id",
                         "local_result_id", "checkpoint_run_id", "checkpoint_origin_run_id",
                         "tracking_projection", "mlflow_run_id"}
            provider_payload = {k: v for k, v in result.items() if k not in transport}
            if local:
                # The exact legacy result view is a projection of this stored
                # canonical payload, rather than an unverified replay's input.
                doc["raw_result"] = provider_payload
            else:
                doc["provider_extra"] = {k: v for k, v in provider_payload.items() if k not in doc}
        # New managed graph runs write canonical evidence and a tracking
        # intention atomically, BEFORE creating an external tracking run.
        if scope:
            try:
                store = LocalExperimentStore(profile, local) if local else ExperimentStore(profile)
                document_id, saved = store.save_scoped(doc)
                result["local_result_id" if local else "mongo_document_id"] = document_id
                result["checkpoint_run_id"] = saved["checkpoint_run_id"]
                result["canonical_record_id"] = saved["record_id"]
                result["canonical_inserted_at"] = saved["inserted_at"]
                result["canonical_persistence"] = "completed"
                stored_ids.append(experiment_id)
                accepted_results.append(result)
            except Exception as exc:
                result["canonical_persistence"] = "rejected"
                log.warning("store_results_node | Canonical write failed: %s", exc)
                errors.append(f"store_results: canonical persistence failed for {proposal_name}: {exc}")
                continue
            try:
                run_id = saved.get("mlflow_run_id") or ""
                status = saved["tracking_projection"]["status"]
                target = doc["tracking_target"]
                if saved["tracking_projection"].get("target") != target:
                    result["tracking_projection"] = {"status": "unknown", "reason": "tracking destination changed"}
                    errors.append(f"store_results: tracking destination changed for {proposal_name}")
                    continue
                token = store.claim_tracking(document_id, target=target) if status == "pending" else None
                if token:
                    try:
                        run_id = TrackingStore.publish(
                            cfg.mlflow_uri, mlflow_experiment, proposal_name, experiment_id, direction,
                            metrics, model_by_exp.get(experiment_id), profile.get("name", ""),
                            scope_key=saved["record_id"])
                        if not run_id:
                            raise RuntimeError("Tracking did not return a run ID")
                    except Exception as exc:
                        # A lost response can mean the external run exists.
                        store.finish_tracking(document_id, token, error=type(exc).__name__)
                        errors.append(f"store_results: MLflow uncertain for {proposal_name}: {type(exc).__name__}")
                    else:
                        store.finish_tracking(document_id, token, run_id=run_id)
                tracking = store.scoped_tracking(document_id) or {}
                result["tracking_projection"] = tracking.get("tracking_projection", {})
                if tracking.get("mlflow_run_id"):
                    result["mlflow_run_id"] = tracking["mlflow_run_id"]
                if result["tracking_projection"].get("status") != "completed":
                    errors.append(f"store_results: tracking projection not verified for {proposal_name}")
                if local and not store.export_legacy(document_id):
                    errors.append(f"store_results: local JSONL projection pending for {proposal_name}")
            except Exception as exc:
                log.warning("store_results_node | Tracking status unavailable: %s", type(exc).__name__)
                errors.append(f"store_results: tracking status unavailable for {proposal_name}")
            continue

        accepted_results.append(result)
        # --- MLflow ---
        mlflow_run_id = result.get("mlflow_run_id") or ""
        if mlflow_run_id:
            log.info("store_results_node | Reusing existing MLflow run - %s", mlflow_run_id)
        else:
            try:
                mlflow_run_id = TrackingStore.publish(
                    cfg.mlflow_uri, mlflow_experiment, proposal_name, experiment_id, direction,
                    metrics, model_by_exp.get(experiment_id), profile.get("name", ""))
                log.info("store_results_node | MLflow run logged - %s", mlflow_run_id)
            except Exception as exc:
                log.warning("store_results_node | MLflow failed: %s", exc)
                errors.append(f"store_results: MLflow failed for {proposal_name}: {exc}")
        if mlflow_run_id:
            result["mlflow_run_id"] = mlflow_run_id

        if local:
            FileStore.append_result(local, dict(campaign_id=campaign_id, inserted_at=inserted_at,
                                                direction=direction, result=result))
            stored_ids.append(experiment_id)
            continue

        # Legacy direct calls preserve their existing raw Mongo IDs and tracking API.
        try:
            doc["mlflow_run_id"] = mlflow_run_id
            mongo_document_id = ExperimentStore(profile).save(doc, replace=bool(profile.get("scientific_research")))
            if mongo_document_id:
                result["mongo_document_id"] = mongo_document_id
            stored_ids.append(experiment_id)
            log.info("store_results_node | MongoDB insert - %s", experiment_id)
        except Exception as exc:
            log.warning("store_results_node | MongoDB failed: %s", exc)
            errors.append(f"store_results: MongoDB failed for {proposal_name}: {exc}")


    if local:
        return {"stored_result_ids": stored_ids, "errors": errors, "experiment_results": normalized_results}

    try:
        memory_service = MemoryService.for_profile(profile)
        records = build_memory_records_for_state(profile, {**state, "experiment_results": accepted_results})
        memory_service.persist_records(records)
    except Exception as exc:
        log.warning("store_results_node | Memory persistence failed: %s", exc)
        errors.append(f"store_results: memory persistence failed: {exc}")

    return {"stored_result_ids": stored_ids, "errors": errors, "experiment_results": normalized_results}
