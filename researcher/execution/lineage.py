"""Scope SDK submissions to the current graph invocation without leaking across runs."""
import os
from contextvars import ContextVar

campaign = ContextVar("campaign", default=None)


def current_campaign():
    return campaign.get() or os.getenv("RESEARCHER_CAMPAIGN_ID") or None
