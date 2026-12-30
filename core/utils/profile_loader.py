"""Research profile loader.

Loads and validates research YAML from configured directories and sibling plugins.
The profile is the single source of truth for a research domain — it controls
pipeline steps, LLM models, prompts, datasets, base classes, and storage targets.
"""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

import yaml

from researcher.storage import FileStore

from core.tools.research_tool_catalog import ResearchToolCatalogError, resolve_research_tool_refs
from core.utils.logger import get_logger

log = get_logger(__name__)

_PROFILES_DIR = Path("configs/profiles")
_SIBLING_PROFILES = Path(__file__).resolve().parents[3] / "researcher-plugins" / "profiles"
_REQUIRED_KEYS = {"name", "pipeline", "llm", "prompts"}


def _profile_dirs():
    for directory in filter(None, os.getenv("RESEARCHER_PROFILES", "").split(os.pathsep)):
        yield Path(directory).expanduser()
    yield _PROFILES_DIR
    yield _SIBLING_PROFILES


def _resolve_extension_paths(profile, root):
    pipeline = profile.get("pipeline")
    extensions = pipeline.get("extensions") if isinstance(pipeline, dict) else None
    if isinstance(extensions, dict):
        for extension in extensions.values():
            if isinstance(extension, dict) and isinstance(extension.get("manifest"), str):
                extension["manifest"] = str((root / extension["manifest"]).resolve())


def load_profile(name: str) -> dict:
    """Load a research profile by name.

    Checks explicit profile directories, checkout profiles, then sibling plugins.

    Args:
        name: Profile name (e.g. 'example').

    Returns:
        Parsed profile dict.

    Raises:
        FileNotFoundError: If the profile file does not exist.
        ValueError: If required top-level keys are missing.
    """
    if not name or any(x in name for x in ("/", "\\", ":", "..")):
        raise ValueError("Invalid profile id")
    filename = f"{name}.yaml"
    path = next((d / filename for d in _profile_dirs() if (d / filename).is_file()), _PROFILES_DIR / filename)
    manifest = os.environ.get("RESEARCHER_PROVIDER")
    if manifest and not path.is_file():
        from researcher import Plugin
        plugin = Plugin(manifest)
        profile = plugin.call("profile", config={"name": name})
        if profile.get("name") != name or not _REQUIRED_KEYS.issubset(profile):
            raise ValueError("Invalid provider profile")
        profile["experiment_adapter"] = {"manifest":str(Path(manifest).resolve())}
        _resolve_extension_paths(profile, Path(manifest).resolve().parent)
        return profile
    if not path.exists():
        raise FileNotFoundError(
            f"Profile {name!r} not found at {path}. "
            f"Available profiles: {list_profiles()}"
        )

    with FileStore.stream(path, encoding="utf-8") as fh:
        profile = yaml.safe_load(fh) or {}

    adapter = profile.get("experiment_adapter")
    if isinstance(adapter, dict):
        adapter["manifest"] = str((path.parent / adapter["manifest"]).resolve())
    _resolve_extension_paths(profile, path.parent)
    if "context" in profile:
        from core.llm.context import build_context
        profile["_role_context"] = build_context(profile["context"], path)

    missing = _REQUIRED_KEYS - set(profile.keys())
    if missing:
        raise ValueError(
            f"Profile {name!r} is missing required keys: {sorted(missing)}"
        )

    try:
        research_cfg = dict(profile.get("research") or {})
        if research_cfg.get("tools"):
            research_cfg["tools"] = resolve_research_tool_refs(list(research_cfg.get("tools") or []), path_key="tool")
            profile["research"] = research_cfg
    except ResearchToolCatalogError as exc:
        raise ValueError(f"Profile {name!r} has invalid research tool config: {exc}") from exc

    log.info(
        "profile_loader | Loaded profile %r — steps=%s",
        name,
        profile.get("pipeline", {}).get("steps", []),
    )
    return profile


@lru_cache(maxsize=8)
def load_profile_cached(name: str) -> dict:
    """Cached version of load_profile for repeated calls within a run."""
    return load_profile(name)


def list_profiles() -> list[str]:
    """Return names of all available profiles (without .yaml extension)."""
    profiles = {p.stem for d in _profile_dirs() for p in FileStore.match(d, "*.yaml")}
    if manifest := os.environ.get("RESEARCHER_PROVIDER"):
        from researcher import Plugin
        profiles.update(Plugin(manifest).call("catalog")["profiles"])
    return sorted(profiles)


def get_prompt(profile: dict, step: str, key: str = "system") -> str:
    """Retrieve a prompt string from a profile.

    Args:
        profile: Loaded profile dict.
        step:    Step name (e.g. 'ideate', 'implement').
        key:     Prompt key within the step (default: 'system').

    Returns:
        The prompt string.

    Raises:
        KeyError: If the step or key is not defined in the profile.
    """
    prompts = profile.get("prompts") or {}
    step_prompts = prompts.get(step)
    if step_prompts is None:
        raise KeyError(
            f"No prompts defined for step {step!r} in profile {profile.get('name')!r}. "
            f"Available steps: {list(prompts.keys())}"
        )
    if key not in step_prompts:
        raise KeyError(
            f"No prompt key {key!r} for step {step!r} in profile {profile.get('name')!r}. "
            f"Available keys: {list(step_prompts.keys())}"
        )
    return step_prompts[key]


def get_step_datasets(profile: dict) -> list[dict]:
    """Return the dataset list from the profile."""
    return profile.get("datasets") or []


def get_primary_dataset(profile: dict) -> dict | None:
    """Return the first dataset in the profile, or None if empty."""
    datasets = get_step_datasets(profile)
    return datasets[0] if datasets else None
