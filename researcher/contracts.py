"""Public, dependency-free contracts. These types do not import graph or queue internals."""
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, NotRequired, Protocol, TypedDict, Required
import math
import re
from researcher.storage import FileStore
from importlib.resources import files

API_VERSION = "researcher/1"
SEMANTIC_PRESENTATION_API = "researcher.presentation/1"
_PRESENTATION_VERSION = re.compile(r"researcher\.presentation/[1-9][0-9]{0,5}\Z")
SCHEMA_NAMES = ("provider-v1", "campaign-v1", "request-v1", "response-v1", "experiment-result-v1", "stage-v1", "reproducibility-v1", "presentation-v1", "view-v1", "semantic-presentation-v1", "publication-v1")


class ContractError(ValueError):
    """A declared manifest/campaign/capability violates the public contract."""


class ProviderError(RuntimeError):
    """A provider returned an error or failed its declared protocol."""


@dataclass(frozen=True)
class ProviderManifest:
    """Validated invocation metadata. Unrecognized v1 fields remain in Plugin.spec."""
    path: Path
    command: tuple[str, ...]
    methods: tuple[str, ...]
    timeout: int
    recovery_policy: str = "legacy_retry"
    api: str = API_VERSION
    view_contract: str | None = None
    process_lifecycle: str = "legacy"
    presentation_versions: tuple[str, ...] = ()

    @classmethod
    def parse(cls, path: Path, spec: Any, *, strict=False) -> "ProviderManifest":
        def invalid(field: str, message: str):
            raise ContractError(f"{path}: {field}: {message}")
        if not isinstance(spec, dict):
            invalid("$", "Manifest must be an object")
        if spec.get("api") != API_VERSION:
            invalid("api", "Unsupported provider API; expected researcher/1")
        command = spec.get("command")
        methods = spec.get("methods")
        if not isinstance(command, list) or not command or not all(isinstance(x, str) and x for x in command):
            invalid("command", "Invalid provider command; expected nonempty array of strings")
        if not isinstance(methods, list) or not methods or not all(isinstance(x, str) and x for x in methods):
            invalid("methods", "Missing provider methods; expected nonempty array of strings")
        if len(set(methods)) != len(methods):
            invalid("methods", "Duplicate method")
        timeout = spec.get("timeout", 120)
        if type(timeout) is not int or timeout <= 0:
            invalid("timeout", "Invalid timeout; expected positive integer seconds")
        policy = spec.get("recovery_policy", "legacy_retry")
        if strict and policy not in ("reconcile", "legacy_retry"):
            invalid("recovery_policy", "expected reconcile or legacy_retry")
        if "view_contract" in spec and spec["view_contract"] != "researcher/view/1":
            invalid("view_contract", "expected researcher/view/1")
        lifecycle = spec.get("process_lifecycle", "legacy")
        if strict and lifecycle not in ("managed", "legacy"):
            invalid("process_lifecycle", "expected managed or legacy")
        # Capability is opt-in and additive. A malformed optional declaration
        # does not disable an existing provider's unrelated legacy methods.
        versions = spec.get("presentation_versions", [])
        valid_versions = (isinstance(versions, list) and 0 < len(versions) <= 16
                          and all(isinstance(v, str) and _PRESENTATION_VERSION.fullmatch(v) for v in versions)
                          and len(set(versions)) == len(versions))
        declared = "explorer.presentation" in methods
        if strict and "presentation_versions" in spec and not valid_versions:
            invalid("presentation_versions", "expected 1–16 unique researcher.presentation/<major> identifiers")
        if strict and (declared != ("presentation_versions" in spec)):
            invalid("presentation_versions", "declare both the version list and explorer.presentation method, or neither")
        return cls(path, tuple(command), tuple(methods), timeout, policy if isinstance(policy,str) else "legacy_retry",
                   view_contract=spec.get("view_contract"), process_lifecycle="managed" if lifecycle == "managed" else "legacy",
                   presentation_versions=tuple(versions) if valid_versions and declared else ())

    def supports(self, *methods: str) -> bool:
        return set(methods).issubset(self.methods)


def negotiate_presentation(manifest: ProviderManifest, supported: tuple[str, ...] = (SEMANTIC_PRESENTATION_API,)) -> str | None:
    """Highest explicitly shared major; no execution or inferred capability."""
    if not isinstance(manifest, ProviderManifest) or not manifest.supports("explorer.presentation"):
        return None
    common = {v for v in manifest.presentation_versions if v in supported and _PRESENTATION_VERSION.fullmatch(v)}
    return max(common, key=lambda v: int(v.rsplit("/", 1)[1]), default=None)


@dataclass(frozen=True)
class StepInfo:
    provider: str
    method: str
    reducer: str | None = None


@dataclass(frozen=True)
class CampaignInfo:
    path: Path
    key: str
    providers: tuple[tuple[str, ProviderManifest], ...]
    steps: tuple[StepInfo, ...]
    batch: bool
    api: str = API_VERSION


@dataclass(frozen=True)
class JournalInfo:
    path: Path
    completed_steps: int
    state: dict[str, Any] | None
    pending: dict[str, Any] | None


class MetricDefinition(TypedDict):
    objective: Literal["maximize", "minimize", "target"]
    unit: str
    target: NotRequired[float]


class ArtifactReference(TypedDict, total=False):
    artifact_id: str
    artifact_name: str
    uri: Required[str]
    sha256: str


class Hypothesis(TypedDict, total=False):
    name: str
    description: str
    hypothesis: str
    success_criterion: str


class ExperimentResult(TypedDict, total=False):
    experiment_id: Required[str]
    proposal_name: Required[str]
    metrics: Required[dict[str, int | float]]
    artifacts: dict[str, Any]
    artifact_records: list[ArtifactReference]
    missing_evidence: list[str]
    error: str
    execution_config: dict[str, Any]
    evidence_status: str
    evaluation_split: str
    provenance: dict[str, Any]


class Trial(TypedDict, total=False):
    id: str
    index: int
    parameters: dict[str, Any]
    failure: str


class DirectorDecision(TypedDict, total=False):
    action: str
    reason: str
    direction: str
    changes: dict[str, Any]


@dataclass(frozen=True)
class RunContext:
    campaign_id: str | None = None
    run_id: str | None = None
    trial_id: str | None = None
    stage: str | None = None
    attempt_id: str | None = None


class Event(TypedDict, total=False):
    at: float
    state: str
    stage: str
    message: str
    worker: str | None


class ResearchContextProvider(Protocol):
    def build_context(self, profile: dict, state: dict) -> dict: ...
    def validate_environment(self, profile: dict, state: dict) -> dict: ...


class ExperimentPreparationProvider(Protocol):
    def prepare_experiment(self, profile: dict, state: dict) -> dict: ...


class ExperimentExecutionProvider(Protocol):
    def execute_experiment(self, profile: dict, state: dict) -> dict: ...


class SupervisionProvider(Protocol):
    def begin_loop(self, profile: dict, state: dict) -> dict: ...
    def stage_override(self, stage: str, state: dict, profile: dict) -> dict | None: ...
    def enrich_profile(self, profile: dict, state: dict) -> dict: ...
    def save_snapshot(self, profile: dict, state: dict, stage: str, **flags: Any) -> dict: ...


class MemoryProjectionProvider(Protocol):
    def build_memory_records(self, profile: dict, state: dict) -> list[dict]: ...


class ResearchSource(Protocol):
    def collect(self, direction: str, profile: dict, tool: str, state: dict) -> list[dict]: ...


class EnvironmentProvider(Protocol):
    def validate_environment(self, profile: dict, state: dict) -> dict: ...


class QueueProvider(Protocol):
    def plan(self, spec: dict) -> list[str]: ...
    def accepts(self, job: dict, host: str, info: dict) -> bool: ...
    def command(self, job: dict, info: dict) -> dict: ...
    def result(self, job: dict) -> dict: ...


class ExplorerProvider(Protocol):
    def runs(self, live: bool) -> dict: ...
    def detail(self, key: str) -> dict: ...
    def artifact(self, key: str, handle: str) -> Any: ...


class JobRequest(TypedDict, total=False):
    task: Required[str]
    request_id: str
    mode: Literal["smoke", "full"]
    host: str
    priority: int
    retries: int
    campaign_id: str
    after: str


class JobResult(TypedDict, total=False):
    id: Required[str]
    state: Required[str]
    stage: Required[str]
    results: Required[dict[str, Any]]
    dependency_status: str
    blocked_reason: str


def schema(name: str) -> dict:
    """Read a versioned installed JSON Schema by exact public name."""
    if name not in SCHEMA_NAMES:
        raise ContractError(f"Unknown schema {name!r}; choose one of {SCHEMA_NAMES}")
    return FileStore.resource_json(files("researcher.schemas").joinpath(name + ".json"))


def validate_experiment_result(result: Any) -> ExperimentResult:
    """Opt-in strict evidence shape for new graph adapters; old adapters keep v1 normalization."""
    if not isinstance(result, dict):
        raise ContractError("result: expected object")
    for key in ("experiment_id", "proposal_name"):
        if not isinstance(result.get(key), str) or not result[key].strip():
            raise ContractError(f"result.{key}: expected nonempty string")
    metrics = result.get("metrics")
    if not isinstance(metrics, dict):
        raise ContractError("result.metrics: expected object")
    for key, value in metrics.items():
        if not isinstance(key, str) or not key or type(value) not in (int,float) or (type(value) is float and not math.isfinite(value)):
            raise ContractError(f"result.metrics.{key}: expected finite number with nonempty metric name")
    for key in ("artifacts", "provenance", "execution_config"):
        if key in result and not isinstance(result[key], dict):
            raise ContractError(f"result.{key}: expected object")
    for key in ("artifact_records", "missing_evidence"):
        if key in result and not isinstance(result[key], list):
            raise ContractError(f"result.{key}: expected array")
    return result


# Names are stable, and optional groups are inspected independently.
CAPABILITY_METHODS = {
    "research_source": ("collect",),
    "research_context": ("build_context",),
    "environment": ("validate_environment",),
    "prepare": ("prepare_experiment",),
    "execute": ("execute_experiment",),
    "supervision": ("begin_loop", "stage_override", "enrich_profile", "save_snapshot"),
    "memory": ("build_memory_records",),
    "queue": ("execution.catalog", "execution.plan", "execution.accepts", "execution.command", "execution.result"),
    "explorer": ("explorer.runs", "explorer.detail", "explorer.artifact"),
    "semantic_presentation": ("explorer.presentation",),
}


def describe_capabilities(adapter: Any) -> dict[str, tuple[str, ...]]:
    """List missing methods for each capability; no stage invokes a provider here."""
    manifest = adapter if isinstance(adapter, ProviderManifest) else getattr(adapter, "manifest", None)
    def available(method):
        if isinstance(manifest, ProviderManifest):
            return manifest.supports(method)
        return callable(getattr(adapter, method.rsplit(".", 1)[-1], None))
    report = {name: tuple(m for m in methods if not available(m)) for name, methods in CAPABILITY_METHODS.items()}
    # Native presentation requires explicit version discovery, not reflection.
    if not report["semantic_presentation"] and not negotiate_presentation(manifest):
        report["semantic_presentation"] = ("presentation_versions:" + SEMANTIC_PRESENTATION_API,)
    return report


def require_capabilities(adapter: Any, *capabilities: str) -> None:
    report = describe_capabilities(adapter)
    for capability in capabilities:
        if capability not in report:
            raise ContractError(f"Unknown capability {capability!r}")
        if report[capability]:
            raise ContractError(f"Capability {capability!r} missing methods {report[capability]}")
