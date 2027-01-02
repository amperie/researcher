"""Local, explicitly enrolled sources for the read-only publication service."""

import argparse
import hashlib
import json
from pathlib import Path

from .publication_contract import _json, _key
from .publication_store import scientific_collection
from .publications import Publisher, record
from .sdk import journal_steps
from .storage import FileStore


def _identity(*parts):
    return hashlib.sha256(_json(parts).encode()).hexdigest()


def _link(kind, id, relation="part_of"):
    return {"kind": kind, "id": id, "relation": relation}


def _measurements(values, definitions, state, **context):
    if not isinstance(values, dict):
        raise TypeError("Invalid metric source")
    for name, definition in definitions.items():
        if name not in values:
            continue
        if definition.keys() - {"unit", "split", "protocol", "dataset_revision"}:
            raise ValueError("Unsupported metric definition")
        key = _identity(state, name)
        yield record(
            "measurement",
            key,
            {"metric": name, "value": values[name], **definition, **context},
            locator=key,
            links=[_link("state", state)],
        )


def journal_records(path, campaign, run, metrics, *, attempt="1", configuration_digest=None):
    """Publish committed step identities and approved numeric observations only."""
    _key(campaign)
    _key(run)
    yield record("campaign", campaign, {"title": campaign}, locator=campaign)
    fields = {"campaign": campaign, "attempt": _key(attempt)}
    if configuration_digest:
        fields["configuration_digest"] = configuration_digest
    yield record("run", run, fields, locator=run, links=[_link("campaign", campaign)])
    for step, data in journal_steps(path):
        state = _identity(run, attempt, step)
        yield record(
            "state",
            state,
            {"phase": "committed", "campaign": campaign, "run": run, "step": step},
            locator=state,
            links=[_link("run", run)],
        )
        # Only provider-declared numbers explicitly enrolled by the owner cross this boundary.
        values = (data.get("_view") or {}).get("metrics", {})
        yield from _measurements(values, metrics, state, step=step, run=run)


def scientific_records(collection, tracker, metrics, *, profile=None, dedicated=False):
    """Map a trusted scientific-state collection. No request can select a collection."""
    _key(tracker)
    if "." in tracker or (profile is None and dedicated is not True):
        raise ValueError("Require a profile or a dedicated collection")
    query = {} if profile is None else {"profile": _key(profile)}
    projection = {"phase": 1, "campaign": 1, "mlflow." + tracker: 1, "metrics": 1}
    campaigns = set()
    runs = {}
    for row in collection.find(query, projection):
        native = row["_id"]
        state = _identity(type(native).__name__, str(native))
        fields = {"phase": _key(row["phase"])}
        links = []
        campaign = row.get("campaign")
        if campaign is not None:
            fields["campaign"] = _key(campaign)
            links.append(_link("campaign", campaign))
            if campaign not in campaigns:
                campaigns.add(campaign)
                yield record("campaign", campaign, {"title": campaign}, locator=campaign)
        context = {}
        run_id = (row.get("mlflow") or {}).get(tracker)
        if run_id is not None:
            run = _identity(tracker, _key(run_id))
            fields["run"] = run
            context = {"tracker": tracker, "run_id": run_id, "run": run}
            if run in runs and runs[run] != campaign:
                raise ValueError("Inconsistent run lineage")
            if run not in runs:
                runs[run] = campaign
                run_fields = {"tracker": tracker, "run_id": run_id}
                if campaign:
                    run_fields["campaign"] = campaign
                yield record("run", run, run_fields, locator=run, links=links)
            links.append(_link("run", run))
        yield record("state", state, fields, locator=_key(str(native)), links=links)
        yield from _measurements(row.get("metrics") or {}, metrics, state, **context)


def inventory(source):
    source = dict(source)
    kind = source.pop("kind")
    if kind == "journal":
        yield from journal_records(**source)
    elif kind == "scientific":
        with scientific_collection(source) as collection:
            yield from scientific_records(collection, **source)
    elif kind == "curated":
        rows = FileStore.load(source["path"])
        if not isinstance(rows, list):
            raise ValueError("Expected publication list")
        yield from rows
    else:
        raise ValueError("Unsupported source")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", type=Path)
    parser.add_argument(
        "--complete", action="store_true", help="Withdraw omitted records after a verified full inventory"
    )
    args = parser.parse_args()
    config = FileStore.load(args.config)
    source = config.pop("source")
    writer = Publisher(**config)
    changed = writer.publish(inventory(source), replace=args.complete, expected=writer.watermark())
    print(json.dumps({"changed": changed, "watermark": writer.watermark()}))


if __name__ == "__main__":
    main()
