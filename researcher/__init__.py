"""Researcher SDK. Only JSON crosses the provider boundary."""
from .sdk import Plugin, run, inspect_campaign, inspect_journal, journal_steps, validate_provider, journal_reproducibility
from .contracts import CampaignInfo, ContractError, JournalInfo, ProviderError, ProviderManifest, StepInfo, schema, validate_experiment_result, describe_capabilities, require_capabilities
from .presentation import VIEW_API, ProviderOutputError, validate_presentation, validate_view
from .journal import CampaignBusy, CampaignRecoveryRequired, CampaignJournal
from .reproducibility import ReproducibilityMismatch, validate_manifest, configuration_digest

__all__ = ["VIEW_API", "ProviderOutputError", "validate_presentation", "validate_view", "Plugin", "run", "inspect_campaign", "inspect_journal", "journal_steps", "validate_provider",
           "CampaignInfo", "ContractError", "JournalInfo", "ProviderError", "ProviderManifest", "StepInfo",
           "CampaignBusy", "CampaignRecoveryRequired", "CampaignJournal", "journal_reproducibility",
           "ReproducibilityMismatch", "validate_manifest", "configuration_digest", "schema", "validate_experiment_result", "describe_capabilities", "require_capabilities"]
