"""Static profile-scoped stage preflight from an optional graph checkout."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

# This is a checkout-only controller tool; provider executables never use it.
if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import yaml

from researcher.storage import FileStore
from researcher import ContractError, validate_provider
from core.graph.builder import pipeline_steps
from core.utils.profile_loader import _resolve_extension_paths


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path, help="Local YAML profile (no remote catalog discovery)")
    parser.add_argument("--require-method", action="append", default=[],
                        help="Additionally require a method on the declared subprocess domain adapter")
    args = parser.parse_args()
    try:
        path = args.profile.resolve(strict=True)
        profile = yaml.safe_load(FileStore.text(path))
        if not isinstance(profile, dict) or not {"name", "pipeline", "llm", "prompts"}.issubset(profile):
            raise ContractError("Profile needs name, pipeline, llm and prompts")
        if not isinstance(profile["name"], str) or not profile["name"].strip():
            raise ContractError("Profile name must be nonempty")
        if not isinstance(profile["llm"], dict) or not isinstance(profile["prompts"], dict):
            raise ContractError("llm and prompts must be objects")
        _resolve_extension_paths(profile, path.parent)
        adapter = profile.get("experiment_adapter")
        adapter_status = "not_declared"
        methods = []
        if isinstance(adapter, dict):
            manifest = adapter.get("manifest")
            if not isinstance(manifest, str) or not manifest:
                raise ContractError("experiment_adapter.manifest must be a nonempty path")
            validated = validate_provider(path.parent / manifest, required_methods=args.require_method)
            adapter_status = "manifest_valid"
            methods = list(validated.methods)
        elif isinstance(adapter, str):
            adapter_status = "legacy_module_not_imported"
        elif adapter is not None:
            raise ContractError("experiment_adapter must be a manifest object or legacy module name")
        if args.require_method and adapter_status != "manifest_valid":
            raise ContractError("--require-method requires a subprocess adapter manifest")
        steps = pipeline_steps(profile)
        print(json.dumps({"profile": profile["name"], "steps": steps, "adapter": adapter_status,
                          "adapter_methods": methods, "valid": True,
                          "scope": "static profile/stage manifests; no providers executed"}, indent=2))
    except (OSError, ValueError, TypeError, yaml.YAMLError) as exc:
        parser.exit(2, f"Profile check failed: {exc}\n")


if __name__ == "__main__":
    main()
