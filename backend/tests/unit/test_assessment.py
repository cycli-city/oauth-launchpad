import pytest
from factories import NOW, claim, source, verified

from launchpad.domain.assemble import GuideProblem, assemble, problems_in, prune
from launchpad.domain.assessment import RULES, TOTAL_WEIGHT, assess
from launchpad.domain.catalog import STEP_PRICES
from launchpad.domain.evidence import ClaimStatus
from launchpad.domain.guide import (
    AccountAccess,
    Artifacts,
    Band,
    Blocker,
    CitedText,
    Fact,
    GuideDraft,
    OAuthReference,
    Origin,
    PathDraft,
    PathFacts,
    PreApprovalAccess,
    ProviderProfile,
    Registration,
    Review,
    ReviewArtifact,
    ScopeBurden,
    SecurityAssessment,
    StepDraft,
    StepKind,
    Upkeep,
    Wait,
    WaitBasis,
)
from launchpad.domain.markdown import to_markdown

CLAIMS = {"c1": verified("c1")}


def facts(**values):
    types = {
        "account_access": AccountAccess,
        "registration": Registration,
        "scope_burden": ScopeBurden,
        "review": Review,
        "security_assessment": SecurityAssessment,
        "pre_approval_access": PreApprovalAccess,
        "upkeep": Upkeep,
    }
    return PathFacts(**{k: Fact[types[k]](value=v, claim_ids=["c1"]) for k, v in values.items()})


EASY = {
    "account_access": "self_serve",
    "registration": "instant",
    "scope_burden": "standard",
    "review": "none",
    "security_assessment": "none",
    "pre_approval_access": "unrestricted",
    "upkeep": "none",
}


def test_weights_add_up_to_a_hundred():
    assert TOTAL_WEIGHT == 100


def test_every_fact_value_and_step_kind_is_priced():
    for rule in RULES:
        enum = type(next(iter(rule.levels)))
        assert set(rule.levels) == set(enum)
    assert set(STEP_PRICES) == set(StepKind)


def test_easy_path_scores_zero_with_high_confidence():
    result = assess(facts(**EASY), CLAIMS)
    assert (result.score_low, result.score_high) == (0, 0)
    assert result.band_low is Band.STRAIGHTFORWARD
    assert result.confidence == "high"


def test_hardest_path_scores_a_hundred():
    hard = facts(
        account_access="gated",
        registration="manual_request",
        scope_burden="restricted",
        review="full",
        security_assessment="required",
        pre_approval_access="nothing",
        upkeep="annual_audit",
    )
    hard.review_artifacts = Artifacts(known=True, items=list(ReviewArtifact)[:8], claim_ids=["c1"])
    result = assess(hard, CLAIMS)
    assert (result.score_low, result.score_high) == (100, 100)


def test_unknown_facts_widen_the_range_and_do_not_move_the_floor():
    result = assess(facts(account_access="self_serve"), CLAIMS)
    assert result.score_low == 0
    assert result.score_high == 90
    assert result.confidence == "low"


@pytest.mark.parametrize(
    "status", [ClaimStatus.REJECTED, ClaimStatus.UNVERIFIED, ClaimStatus.DISPUTED]
)
def test_a_fact_without_surviving_evidence_counts_as_unknown(status):
    claims = {"c1": claim("c1", status=status)}
    result = assess(facts(**EASY), claims)
    assert result.score_high == 100
    assert all(d.level is None for d in result.dimensions)


def test_an_implied_fact_counts_but_costs_confidence():
    stated = facts(**EASY)
    implied = facts(**EASY)
    implied.review.implied = True
    result = assess(implied, CLAIMS)
    assert result.score_high == assess(stated, CLAIMS).score_high
    assert result.confidence == "medium"
    assert "Implied" in next(d for d in result.dimensions if d.key == "review").reason


def test_one_minor_unknown_does_not_sink_confidence():
    known = {k: v for k, v in EASY.items() if k != "upkeep"}
    result = assess(facts(**known), CLAIMS)
    assert (result.score_low, result.score_high) == (0, 5)
    assert result.confidence == "medium"
    assert result.confidence_reason == "Not established: upkeep."


def test_a_wait_given_in_two_stages_may_be_added_up():
    text = "First feedback takes up to 10 business days. Full review takes up to 10 weeks."
    staged = {"c1": verified("c1", statement=text, quote=text)}
    wait = Wait(label="R", basis=WaitBasis.DOCUMENTED, min_days=0, max_days=84, claim_ids=["c1"])
    assert problems_in(draft([step(kind=StepKind.SUBMIT_REVIEW, wait=wait)]), staged) == []


def step(id="p-1", kind=StepKind.REGISTER_APP, **extra):
    return StepDraft(
        **{"id": id, "kind": kind, "title": "Do it", "detail": "Now.", "done_when": "Done", **extra}
    )


def draft(steps, **extra):
    base = {
        "verdict": "You can ship.",
        "default_path": "p",
        "paths": [
            PathDraft(
                key="p",
                name="P",
                choose_when="Always",
                outcome="Live",
                facts=facts(**EASY),
                steps=steps,
            )
        ],
        "oauth": OAuthReference(),
        "scopes": [],
        "blockers": [],
        "open_questions": [],
    }
    return GuideDraft(**{**base, **extra})


def test_invented_duration_in_prose_is_reported():
    problems = problems_in(draft([step(detail="Approval takes 3 weeks.")]), CLAIMS)
    assert any("3 week" in p for p in problems)


def test_documented_wait_needs_a_claim_that_states_it():
    timed = {
        **CLAIMS,
        "c2": verified("c2", statement="Review takes 15-20 days.", quote="takes 15-20 days"),
    }

    def wait(low, high):
        return step(
            kind=StepKind.SUBMIT_REVIEW,
            wait=Wait(
                label="Review",
                basis=WaitBasis.DOCUMENTED,
                min_days=low,
                max_days=high,
                claim_ids=["c2"],
            ),
        )

    assert problems_in(draft([wait(15, 20)]), timed) == []
    assert problems_in(draft([wait(15, 30)]), timed)


def test_weeks_and_days_are_compared_as_time():
    timed = {"c1": verified("c1", statement="Review takes 2 weeks.", quote="takes 2 weeks")}
    wait = Wait(label="R", basis=WaitBasis.DOCUMENTED, min_days=14, max_days=14, claim_ids=["c1"])
    assert problems_in(draft([step(kind=StepKind.SUBMIT_REVIEW, wait=wait)]), timed) == []


def build(guide_draft, claims):
    return assemble(
        provider=ProviderProfile(
            name="Acme", slug="acme", domain="acme.com", official_domains=["acme.com"], summary="x"
        ),
        draft=guide_draft,
        claims=list(claims.values()),
        sources=[source()],
        observations=[],
        origin=Origin.GENERATED,
        generated_at=NOW,
    )


def test_time_comes_from_the_catalogue_and_unknown_waits_stay_open():
    guide = build(
        draft(
            [
                step("p-1"),
                step("p-2", StepKind.SUBMIT_REVIEW, wait=Wait(label="It can take months.")),
                step("p-3", StepKind.ONGOING_COMPLIANCE),
            ]
        ),
        CLAIMS,
    )
    # A wait written as a sentence must not end up as "months.," in the export.
    assert "Wait: It can take months, no published time" in to_markdown(guide)
    timeline = guide.paths[0].timeline
    register, submit = STEP_PRICES[StepKind.REGISTER_APP], STEP_PRICES[StepKind.SUBMIT_REVIEW]
    assert timeline.hands_on.low == register.low + submit.low
    assert timeline.open_ended
    assert timeline.wait_max_days == 0
    assert timeline.resubmit_elapsed_max_days is None


def test_an_unknown_wait_does_not_change_what_the_known_one_rests_on():
    timed = {"c1": verified("c1", statement="Takes 6 weeks.", quote="takes 6 weeks")}
    known = Wait(label="R", basis=WaitBasis.DOCUMENTED, min_days=42, max_days=42, claim_ids=["c1"])
    steps = [
        step("p-1", StepKind.SUBMIT_REVIEW, wait=known),
        step("p-2", StepKind.SECURITY_ASSESSMENT, wait=Wait(label="Assessor")),
    ]
    timeline = build(draft(steps), timed).paths[0].timeline
    assert timeline.basis == "documented"
    assert timeline.open_ended
    assert timeline.unknown_waits == ["Assessor"]


def test_a_rejection_costs_one_more_review():
    timed = {"c1": verified("c1", statement="Takes 15-20 days.", quote="takes 15-20 days")}
    wait = Wait(label="R", basis=WaitBasis.FIRST_HAND, min_days=15, max_days=20, claim_ids=["c1"])
    timeline = build(draft([step(kind=StepKind.SUBMIT_REVIEW, wait=wait)]), timed).paths[0].timeline
    assert timeline.resubmit_elapsed_max_days == pytest.approx(timeline.elapsed_max_days + 20)


def test_citing_a_rejected_claim_blocks_publication():
    bad = {"c1": claim("c1", status=ClaimStatus.REJECTED)}
    with pytest.raises(GuideProblem, match="failed verification"):
        build(draft([step()]), bad)


def test_prune_leaves_only_what_can_be_published():
    messy = draft(
        [step(detail="Fill the form. It takes 3 weeks.", claim_ids=["c1", "c404"])],
        verdict="Live in 2 days.",
        default_path="nope",
        blockers=[Blocker(title="x", symptom="waits 9 weeks", fix="y")],
        oauth=OAuthReference(pkce=CitedText(text="Required", claim_ids=["c404"])),
    )
    clean = prune(messy, CLAIMS)
    assert problems_in(clean, CLAIMS) == []
    guide = build(clean, CLAIMS)
    assert guide.default_path == "p"
    assert guide.paths[0].steps[0].detail == "Fill the form"
    assert guide.blockers == []
    assert guide.oauth.pkce is None
