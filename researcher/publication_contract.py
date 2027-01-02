"""Versioned publication feed. Only trusted producers open a Publisher."""

import json
import math
import re
from datetime import UTC, datetime

VERSION = "1.0"
FIELDS = {
    "campaign": "title",
    "run": "campaign attempt tracker run_id configuration_digest dataset_revision protocol",
    "state": "phase campaign run step",
    "measurement": "metric value unit split uncertainty step run tracker run_id dataset_revision protocol",
    "artifact": "digest media_type",
    "investigation": "question",
    "hypothesis": "statement",
    "decision": "statement rationale",
    "finding": "statement limitations",
    "paper": "title doi",
}
STATUSES = {"recorded", "proposed", "accepted", "rejected", "failed", "completed", "retracted", "published"}
RELATIONS = {"part_of", "reports", "cites", "tests", "supports", "challenges", "produced", "supersedes"}
KEY = re.compile(r"[A-Za-z0-9_.:-]{1,200}")


class InvalidCursor(ValueError):
    """Restart with a fresh snapshot."""


def _key(value):
    if not isinstance(value, str) or not KEY.fullmatch(value):
        raise ValueError("Invalid publication identifier")
    return value


def _json(value):
    return json.dumps(value, allow_nan=False, sort_keys=True, separators=(",", ":"))


def _now():
    return datetime.now(UTC).isoformat()


def record(kind, id, fields, *, status="recorded", locator, links=(), effective=None):
    """Build an explicitly approved public projection, never a raw source row."""
    _key(id)
    if kind not in FIELDS or status not in STATUSES or not isinstance(fields, dict):
        raise ValueError("Invalid publication")
    names = FIELDS[kind].split()
    if (names[0] not in fields and not (kind == "run" and "run_id" in fields)) or fields.keys() - set(names):
        raise ValueError("Missing or unsupported field")
    if ("tracker" in fields) != ("run_id" in fields):
        raise ValueError("Incomplete tracker identity")
    if kind == "measurement" and "value" not in fields:
        raise ValueError("Missing measurement")
    for name, value in fields.items():
        if name in {"uncertainty", "value"}:
            if (
                type(value) not in (int, float)
                or not math.isfinite(value)
                or (name == "uncertainty" and value < 0)
            ):
                raise ValueError("Expected finite number")
        elif name == "step":
            if type(value) is not int or value < 0:
                raise ValueError("Invalid step")
        elif not isinstance(value, str) or not value.strip() or len(value) > 4096:
            raise ValueError("Invalid publication field")
    if effective is not None and datetime.fromisoformat(effective).tzinfo is None:
        raise ValueError("Missing time zone")
    if not isinstance(links, (list, tuple)) or len(links) > 100:
        raise ValueError("Invalid relationships")
    for link in links:
        if not isinstance(link, dict) or link.keys() != {"relation", "kind", "id"}:
            raise ValueError("Invalid relationship")
        if link["relation"] not in RELATIONS or link["kind"] not in FIELDS:
            raise ValueError("Unknown relationship")
        _key(link["id"])
    return {
        "kind": kind,
        "id": id,
        "status": status,
        "fields": fields,
        "locator": _key(locator),
        "effective": effective,
        "links": sorted(links, key=_json),
    }
