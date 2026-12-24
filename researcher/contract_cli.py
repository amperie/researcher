"""Read-only authoring commands; no provider execution or journal mutation."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path

from .contracts import ContractError, describe_capabilities, require_capabilities, schema, SCHEMA_NAMES, negotiate_presentation
from .sdk import inspect_campaign, inspect_journal, journal_reproducibility, validate_provider
from .presentation import validate_view, validate_presentation
from .storage import FileStore


def main():
    parser = argparse.ArgumentParser(description="Inspect and validate Researcher extension contracts")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("schema", help="List or print an installed versioned JSON schema")
    p.add_argument("name", nargs="?")
    p = commands.add_parser("provider", help="Read-only manifest and capability preflight")
    p.add_argument("manifest", type=Path)
    p.add_argument("--require", action="append", default=[], metavar="METHOD")
    p.add_argument("--capability", action="append", default=[], metavar="CAPABILITY")
    p = commands.add_parser("campaign", help="Strict campaign references and method preflight")
    p.add_argument("campaign", type=Path)
    p = commands.add_parser("journal", help="Read a previously created campaign journal")
    p.add_argument("database", type=Path)
    p.add_argument("--state", action="store_true")
    p.add_argument("--reproducibility", action="store_true")
    p = commands.add_parser("view", help="Validate a new v1 evidence view or presentation hints JSON file")
    p.add_argument("file", type=Path)
    p.add_argument("--presentation-only", action="store_true")
    commands.add_parser("catalog", help="Print the versioned semantic component catalog (offline)")
    commands.add_parser("semantic-fixtures", help="Print the installed positive and negative component fixtures")
    p = commands.add_parser("semantic", help="Strictly validate researcher.presentation/1 JSON (offline)")
    p.add_argument("file", type=Path)
    p.add_argument("--resource-id", help="Assert the expected local resource identifier")
    p.add_argument("--view", help="Assert the requested view identifier")
    p.add_argument("--resource-kind", help="Assert the expected semantic resource kind")
    args = parser.parse_args()
    try:
        match args.command:
            case "schema":
                output = schema(args.name) if args.name else {"schemas": list(SCHEMA_NAMES)}
            case "provider":
                manifest = validate_provider(args.manifest, required_methods=args.require)
                require_capabilities(manifest, *args.capability)
                output = {"manifest": asdict(manifest), "missing_methods_by_capability": describe_capabilities(manifest),
                          "negotiated_presentation": negotiate_presentation(manifest)}
            case "campaign":
                output = asdict(inspect_campaign(args.campaign, strict=True))
            case "journal":
                # This command is the presentation boundary, not a database
                # adapter. Report read failures without importing storage drivers.
                try:
                    output = asdict(inspect_journal(args.database))
                    if not args.state:
                        output.pop("state", None)
                    if args.reproducibility:
                        output["reproducibility"] = journal_reproducibility(args.database)
                except Exception as exc:
                    raise RuntimeError(f"Unable to inspect journal: {exc}") from exc
            case "view":
                data = FileStore.load(args.file)
                (validate_presentation if args.presentation_only else validate_view)(data)
                output = {"valid":True}
            case "catalog":
                from .semantic import semantic_catalog
                output = semantic_catalog()
            case "semantic-fixtures":
                from .semantic import semantic_fixtures
                output = semantic_fixtures()
            case "semantic":
                from .semantic import validate_semantic
                validate_semantic(FileStore.load(args.file), resource_id=args.resource_id, view=args.view, resource_kind=args.resource_kind)
                output = {"valid": True}
        print(json.dumps(output, default=str, indent=2, ensure_ascii=True))
    except (OSError, ValueError, RuntimeError, TypeError) as exc:
        parser.exit(2, f"Contract check failed: {exc}\n")


if __name__ == "__main__":
    main()
