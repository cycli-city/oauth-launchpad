"""The evidence model: sources, citations, claims and how far each can be trusted.

Everything a guide states is a `Claim`. A claim is only as strong as what backs it, and that
strength is computed by code (see `verification.py`), never asserted by a model.
"""

from __future__ import annotations

from datetime import datetime
from enum import IntEnum, StrEnum

from pydantic import BaseModel, ConfigDict, Field


class SourceTier(IntEnum):
    """Lower is more authoritative. Only tiers 1 and 2 may establish provider policy."""

    OFFICIAL = 1
    OFFICIAL_SECONDARY = 2
    REPUTABLE = 3
    COMMUNITY = 4


class SourceKind(StrEnum):
    DOCUMENTATION = "documentation"
    SUPPORT = "support"
    POLICY = "policy"
    PORTAL = "portal"
    BLOG = "blog"
    REPOSITORY = "repository"
    THIRD_PARTY = "third_party"
    COMMUNITY = "community"
    # Something this system observed itself by calling the provider.
    PROBE = "probe"
    # A named person's account of doing the setup. Valuable, but still one person's experience.
    FIRST_HAND = "first_hand"


class Topic(StrEnum):
    OAUTH_SUPPORT = "oauth_support"
    DEVELOPER_ACCOUNT = "developer_account"
    REGISTRATION = "registration"
    REDIRECT_URI = "redirect_uri"
    CLIENT_AUTH = "client_auth"
    AUTHORIZATION_ENDPOINT = "authorization_endpoint"
    TOKEN_ENDPOINT = "token_endpoint"
    REVOCATION = "revocation"
    GRANT_TYPES = "grant_types"
    PKCE = "pkce"
    SCOPES = "scopes"
    SCOPE_SENSITIVITY = "scope_sensitivity"
    TOKEN_LIFETIME = "token_lifetime"
    REFRESH_TOKEN = "refresh_token"
    TESTING_MODE = "testing_mode"
    USER_CAP = "user_cap"
    REVIEW_REQUIREMENT = "review_requirement"
    REVIEW_PROCESS = "review_process"
    REVIEW_DURATION = "review_duration"
    REJECTION_REASON = "rejection_reason"
    SECURITY_ASSESSMENT = "security_assessment"
    BUSINESS_VERIFICATION = "business_verification"
    LEGAL_PAGES = "legal_pages"
    BRANDING = "branding"
    DOMAIN_VERIFICATION = "domain_verification"
    MARKETPLACE = "marketplace"
    ORG_APPROVAL = "org_approval"
    RATE_LIMIT = "rate_limit"
    WEBHOOKS = "webhooks"
    COST = "cost"
    DYNAMIC_REGISTRATION = "dynamic_registration"
    OTHER = "other"


# Topics where a provider has exactly one right answer, so two different values are a conflict.
SINGLE_VALUED_TOPICS = frozenset({Topic.AUTHORIZATION_ENDPOINT, Topic.TOKEN_ENDPOINT})


class Modality(StrEnum):
    """What kind of statement this is. Keeps policy apart from advice."""

    REQUIRED = "required"
    CONDITIONAL = "conditional"
    PROHIBITED = "prohibited"
    RECOMMENDED = "recommended"
    INFORMATIONAL = "informational"


POLICY_MODALITIES = frozenset({Modality.REQUIRED, Modality.CONDITIONAL, Modality.PROHIBITED})


class ClaimStatus(StrEnum):
    # Quote found in an official source, and an independent check agreed that it supports the claim.
    VERIFIED = "verified"
    # Seen directly by calling the provider (metadata document, endpoint response).
    OBSERVED = "observed"
    # Backed only by third-party, community or first-hand material. True for someone; not policy.
    REPORTED = "reported"
    # Our reading of the evidence rather than something a source states.
    INFERRED = "inferred"
    # Sources disagree.
    DISPUTED = "disputed"
    # Recorded but not checked yet, or the checker could not run.
    UNVERIFIED = "unverified"
    # Failed verification. Kept for the audit trail and never shown as guidance.
    REJECTED = "rejected"


USABLE_STATUSES = frozenset(
    {
        ClaimStatus.VERIFIED,
        ClaimStatus.OBSERVED,
        ClaimStatus.REPORTED,
        ClaimStatus.INFERRED,
        ClaimStatus.UNVERIFIED,
        ClaimStatus.DISPUTED,
    }
)
# Strong enough to drive a score or be stated as fact.
STRONG_STATUSES = frozenset({ClaimStatus.VERIFIED, ClaimStatus.OBSERVED})


class Confidence(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Source(Strict):
    """A document we retrieved, or an observation we made. `id` is local to one guide or run."""

    id: str
    url: str
    title: str
    kind: SourceKind
    tier: SourceTier
    retrieved_at: datetime
    # The provider's own "last updated" date, when the page declares one.
    updated_hint: str | None = None
    # How the text was obtained: direct, reader, probe, first_hand.
    via: str = "direct"
    content_hash: str | None = None


class QuoteMatch(StrEnum):
    EXACT = "exact"
    # Same characters once whitespace, quotes and markup are normalised.
    NORMALIZED = "normalized"
    # The model's quote was slightly off; the stored quote is the document's own text.
    REPAIRED = "repaired"
    NOT_FOUND = "not_found"
    # Not a retrieved document (a probe result or a first-hand account).
    NOT_APPLICABLE = "not_applicable"


class Citation(Strict):
    source_id: str
    quote: str
    match: QuoteMatch = QuoteMatch.NOT_APPLICABLE


class Check(Strict):
    """One verification gate's outcome, kept so a reader can see why a claim has its status."""

    gate: str
    passed: bool
    detail: str


class Claim(Strict):
    id: str
    topic: Topic
    statement: str
    modality: Modality = Modality.INFORMATIONAL
    citations: list[Citation] = Field(default_factory=list)
    status: ClaimStatus = ClaimStatus.UNVERIFIED
    confidence: Confidence = Confidence.LOW
    checks: list[Check] = Field(default_factory=list)
    # Machine value for topics such as endpoints, so conflicts and probes don't parse prose.
    value: str | None = None
    # Set when a claim only holds for one flow or environment ("sandbox", "EU region"), so two
    # endpoints for two environments are not mistaken for a contradiction.
    applies_to: str | None = None
    recorded_by: str = "curator"

    @property
    def usable(self) -> bool:
        return self.status in USABLE_STATUSES

    @property
    def strong(self) -> bool:
        return self.status in STRONG_STATUSES
