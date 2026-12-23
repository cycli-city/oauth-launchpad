"""The guide document. Curated and generated guides share this schema and the same checks."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Literal

from pydantic import Field

from .evidence import Claim, Source, Strict

SCHEMA_VERSION = 1


class OAuthSupport(StrEnum):
    YES = "yes"
    PARTIAL = "partial"
    NO = "no"
    UNKNOWN = "unknown"


class Category(StrEnum):
    DEVELOPER_TOOLS = "developer_tools"
    PRODUCTIVITY = "productivity"
    COMMUNICATION = "communication"
    CRM_SALES = "crm_sales"
    MARKETING_SOCIAL = "marketing_social"
    FINANCE = "finance"
    SUPPORT = "support"
    DATA_STORAGE = "data_storage"
    DESIGN_MEDIA = "design_media"
    COMMERCE = "commerce"
    HR = "hr"
    OTHER = "other"


class ProviderProfile(Strict):
    name: str
    slug: str
    domain: str
    official_domains: list[str]
    repo_owners: list[str] = Field(default_factory=list)
    aliases: list[str] = Field(default_factory=list)
    category: Category = Category.OTHER
    summary: str
    oauth_support: OAuthSupport = OAuthSupport.UNKNOWN
    portal_url: str | None = None
    docs_url: str | None = None


# ---- Facts that drive the score -----------------------------------------------------------------


class AccountAccess(StrEnum):
    SELF_SERVE = "self_serve"
    PAID_OR_ORG = "paid_or_org"
    GATED = "gated"


class Registration(StrEnum):
    INSTANT = "instant"
    MULTI_STEP = "multi_step"
    MANUAL_REQUEST = "manual_request"


class ScopeBurden(StrEnum):
    STANDARD = "standard"
    ELEVATED = "elevated"
    RESTRICTED = "restricted"


class Review(StrEnum):
    NONE = "none"
    LIGHTWEIGHT = "lightweight"
    FULL = "full"


class SecurityAssessment(StrEnum):
    NONE = "none"
    POSSIBLE = "possible"
    REQUIRED = "required"


class PreApprovalAccess(StrEnum):
    """What an unapproved app can already do."""

    UNRESTRICTED = "unrestricted"
    CAPPED_USERS = "capped_users"
    OWN_ACCOUNTS = "own_accounts"
    NOTHING = "nothing"


class Upkeep(StrEnum):
    NONE = "none"
    TOKEN_ROTATION = "token_rotation"
    PERIODIC_CHECKUP = "periodic_checkup"
    ANNUAL_AUDIT = "annual_audit"


class ReviewArtifact(StrEnum):
    PRIVACY_POLICY = "privacy_policy"
    TERMS_OF_SERVICE = "terms_of_service"
    DEMO_VIDEO = "demo_video"
    SCOPE_JUSTIFICATION = "scope_justification"
    REVIEWER_LOGIN = "reviewer_login"
    DOMAIN_OWNERSHIP = "domain_ownership"
    BUSINESS_IDENTITY = "business_identity"
    BRAND_ASSETS = "brand_assets"
    SECURITY_REPORT = "security_report"
    SUPPORT_CONTACT = "support_contact"
    DATA_HANDLING_ANSWERS = "data_handling_answers"


class Fact[T: StrEnum](Strict):
    """`value=None` means we do not know. An uncited value is treated the same way."""

    value: T | None = None
    claim_ids: list[str] = Field(default_factory=list)
    # The sources describe a situation where this holds, but none of them says it outright. The
    # usual case is "no review": providers document reviews they have, not ones they lack.
    implied: bool = False


class Artifacts(Strict):
    """What a reviewer asks to see. `known=False` means we could not establish the list."""

    known: bool = False
    items: list[ReviewArtifact] = Field(default_factory=list)
    claim_ids: list[str] = Field(default_factory=list)


class PathFacts(Strict):
    account_access: Fact[AccountAccess] = Field(default_factory=Fact[AccountAccess])
    registration: Fact[Registration] = Field(default_factory=Fact[Registration])
    scope_burden: Fact[ScopeBurden] = Field(default_factory=Fact[ScopeBurden])
    review: Fact[Review] = Field(default_factory=Fact[Review])
    review_artifacts: Artifacts = Field(default_factory=Artifacts)
    security_assessment: Fact[SecurityAssessment] = Field(default_factory=Fact[SecurityAssessment])
    pre_approval_access: Fact[PreApprovalAccess] = Field(default_factory=Fact[PreApprovalAccess])
    upkeep: Fact[Upkeep] = Field(default_factory=Fact[Upkeep])


# ---- Steps and time -----------------------------------------------------------------------------


class StepKind(StrEnum):
    CREATE_ACCOUNT = "create_account"
    REGISTER_APP = "register_app"
    CONFIGURE_REDIRECT = "configure_redirect"
    CONFIGURE_CONSENT = "configure_consent"
    CHOOSE_SCOPES = "choose_scopes"
    IMPLEMENT_FLOW = "implement_flow"
    TOKEN_LIFECYCLE = "token_lifecycle"
    WEBHOOKS = "webhooks"
    TEST_FLOW = "test_flow"
    LEGAL_PAGES = "legal_pages"
    VERIFY_DOMAIN = "verify_domain"
    BUSINESS_VERIFICATION = "business_verification"
    BRAND_ASSETS = "brand_assets"
    JUSTIFY_SCOPES = "justify_scopes"
    RECORD_DEMO = "record_demo"
    REVIEWER_ACCESS = "reviewer_access"
    SECURITY_ASSESSMENT = "security_assessment"
    SUBMIT_REVIEW = "submit_review"
    GO_LIVE = "go_live"
    CUSTOMER_ADMIN_APPROVAL = "customer_admin_approval"
    ONGOING_COMPLIANCE = "ongoing_compliance"


class Actor(StrEnum):
    AGENT = "agent"
    TOGETHER = "together"
    YOU = "you"


class WaitBasis(StrEnum):
    DOCUMENTED = "documented"
    FIRST_HAND = "first_hand"
    UNKNOWN = "unknown"


class Wait(Strict):
    """Time spent waiting on the provider. `unknown` carries no numbers, by construction."""

    label: str
    basis: WaitBasis = WaitBasis.UNKNOWN
    min_days: float | None = None
    max_days: float | None = None
    claim_ids: list[str] = Field(default_factory=list)


class MinuteRange(Strict):
    low: int
    high: int


class StepDraft(Strict):
    id: str
    kind: StepKind
    title: str
    detail: str
    done_when: str
    claim_ids: list[str] = Field(default_factory=list)
    url: str | None = None
    # A ready-to-paste instruction for the developer's own coding agent.
    agent_prompt: str | None = None
    wait: Wait | None = None


class Step(StepDraft):
    actor: Actor
    actor_reason: str
    effort: MinuteRange
    recurring: bool = False


class Dimension(Strict):
    key: str
    label: str
    weight: int
    # None when unknown; then it widens the range instead of moving the score.
    level: int | None
    value: str | None
    points: float
    reason: str
    implied: bool = False
    claim_ids: list[str] = Field(default_factory=list)


class Band(StrEnum):
    STRAIGHTFORWARD = "straightforward"
    MODERATE = "moderate"
    DEMANDING = "demanding"
    VERY_DEMANDING = "very_demanding"


class Assessment(Strict):
    score_low: int
    score_high: int
    band_low: Band
    band_high: Band
    confidence: Literal["high", "medium", "low"]
    confidence_reason: str
    dimensions: list[Dimension]


class Timeline(Strict):
    hands_on: MinuteRange
    # Known waiting time. `open_ended` says there is more waiting nobody has put a number on.
    wait_min_days: float
    wait_max_days: float
    open_ended: bool
    unknown_waits: list[str]
    elapsed_min_days: float
    elapsed_max_days: float
    # Same path if the reviewer sends it back once. None when there is no review to repeat.
    resubmit_elapsed_max_days: float | None
    basis: Literal["none", "documented", "first_hand", "mixed", "unknown"]


class PathDraft(Strict):
    key: str
    name: str
    choose_when: str
    outcome: str
    facts: PathFacts
    steps: list[StepDraft]


class GuidePath(Strict):
    key: str
    name: str
    choose_when: str
    outcome: str
    facts: PathFacts
    steps: list[Step]
    assessment: Assessment
    timeline: Timeline


# ---- OAuth reference, blockers, open questions --------------------------------------------------


class CitedText(Strict):
    text: str
    claim_ids: list[str] = Field(default_factory=list)


class OAuthReference(Strict):
    authorization_endpoint: CitedText | None = None
    token_endpoint: CitedText | None = None
    revocation_endpoint: CitedText | None = None
    pkce: CitedText | None = None
    client_authentication: CitedText | None = None
    redirect_rules: list[CitedText] = Field(default_factory=list)
    access_token_lifetime: CitedText | None = None
    refresh_tokens: CitedText | None = None


class ScopeSensitivity(StrEnum):
    STANDARD = "standard"
    ELEVATED = "elevated"
    RESTRICTED = "restricted"
    UNKNOWN = "unknown"


class ScopeInfo(Strict):
    name: str
    purpose: str
    sensitivity: ScopeSensitivity = ScopeSensitivity.UNKNOWN
    claim_ids: list[str] = Field(default_factory=list)


class Blocker(Strict):
    title: str
    symptom: str
    fix: str
    claim_ids: list[str] = Field(default_factory=list)
    path_keys: list[str] = Field(default_factory=list)


class OpenQuestion(Strict):
    question: str
    why_it_matters: str
    how_to_resolve: str


class Observation(Strict):
    """Something this system tried, and exactly what came back."""

    name: str
    request: str
    result: str
    meaning: str
    at: datetime
    ok: bool


class GuideDraft(Strict):
    """What the synthesis step may write. Scores, times, actors and status are not in here."""

    verdict: str
    default_path: str
    paths: list[PathDraft]
    oauth: OAuthReference
    scopes: list[ScopeInfo]
    blockers: list[Blocker]
    open_questions: list[OpenQuestion]


class Origin(StrEnum):
    CURATED = "curated"
    GENERATED = "generated"


class VerificationSummary(Strict):
    verified: int = 0
    observed: int = 0
    reported: int = 0
    inferred: int = 0
    disputed: int = 0
    unverified: int = 0
    rejected: int = 0


class Provenance(Strict):
    origin: Origin
    generated_at: datetime
    run_id: str | None = None
    model: str | None = None
    # False when a research step failed and the guide was built from what survived.
    complete: bool = True
    missing: list[str] = Field(default_factory=list)
    summary: VerificationSummary = Field(default_factory=VerificationSummary)
    notes: list[str] = Field(default_factory=list)


class Guide(Strict):
    schema_version: int = SCHEMA_VERSION
    provider: ProviderProfile
    verdict: str
    default_path: str
    paths: list[GuidePath]
    oauth: OAuthReference
    scopes: list[ScopeInfo]
    blockers: list[Blocker]
    open_questions: list[OpenQuestion]
    observations: list[Observation]
    claims: list[Claim]
    sources: list[Source]
    provenance: Provenance

    def path(self, key: str) -> GuidePath:
        return next(p for p in self.paths if p.key == key)
