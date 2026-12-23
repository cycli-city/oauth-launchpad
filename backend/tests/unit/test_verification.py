import pytest
from factories import claim, source

from launchpad.domain.evidence import (
    ClaimStatus,
    Confidence,
    Modality,
    SourceKind,
    SourceTier,
    Topic,
)
from launchpad.domain.verification import (
    Verdict,
    apply_verdict,
    detect_conflicts,
    finalize,
    narrow,
    structural_gates,
)

TEXT = "Apps must be reviewed before launch. Reviews usually take 5 days."
OFFICIAL = {"s1": source()}
FORUM = {"s1": source(tier=SourceTier.COMMUNITY, kind=SourceKind.COMMUNITY)}


def gate(item, sources=OFFICIAL, text=TEXT):
    return structural_gates(item, sources, {"s1": text})


def test_invented_source_is_rejected():
    result = gate(claim(source_id="s9"))
    assert result.status is ClaimStatus.REJECTED
    assert "never retrieved" in result.checks[-1].detail


def test_invented_quote_is_rejected():
    result = gate(claim(quote="Approval is instant for all applications."))
    assert result.status is ClaimStatus.REJECTED


def test_duration_missing_from_the_quote_is_rejected():
    result = gate(claim(statement="Review takes 2-4 weeks.", quote="Reviews usually take 5 days."))
    assert result.status is ClaimStatus.REJECTED
    assert "2 week" in result.checks[-1].detail


def test_forum_cannot_establish_policy():
    result = gate(claim(), FORUM)
    assert result.status is ClaimStatus.REPORTED
    assert result.modality is Modality.INFORMATIONAL
    assert "reduced" in result.checks[-1].detail


def test_supported_official_claim_is_verified_with_high_confidence():
    result = finalize(
        [apply_verdict(gate(claim()), Verdict.SUPPORTED, "says so", OFFICIAL)], OFFICIAL
    )
    assert result[0].status is ClaimStatus.VERIFIED
    assert result[0].confidence is Confidence.HIGH


@pytest.mark.parametrize("verdict", [Verdict.CONTRADICTED, Verdict.NOT_SUPPORTED])
def test_checker_can_reject(verdict):
    assert apply_verdict(gate(claim()), verdict, "no", OFFICIAL).status is ClaimStatus.REJECTED


def test_partial_support_becomes_an_inference():
    result = apply_verdict(gate(claim()), Verdict.PARTIAL, "drops a condition", OFFICIAL)
    assert result.status is ClaimStatus.INFERRED


PAGE = "Apps must be reviewed before launch. Private apps are exempt from review for 30 days."


def test_an_overstated_claim_is_reworded_with_the_condition_it_dropped():
    exact = narrow(
        gate(claim(), text=PAGE),
        "Apps must be reviewed before launch, except private apps.",
        "Private apps are exempt from review",
        "drops the exemption",
        {"s1": PAGE},
    )
    assert exact.status is ClaimStatus.VERIFIED
    assert exact.statement.endswith("except private apps.")
    assert len(exact.citations) == 2
    assert "Apps must be reviewed." in exact.checks[-1].detail


@pytest.mark.parametrize(
    ("statement", "quote"),
    [
        ("Private apps never need a review.", "Private apps skip review for good"),
        ("Private apps are exempt for 90 days.", "Private apps are exempt from review"),
        ("", ""),
    ],
)
def test_the_checkers_own_wording_has_to_pass_the_gates_too(statement, quote):
    assert narrow(gate(claim(), text=PAGE), statement, quote, "x", {"s1": PAGE}) is None


def test_agreement_does_not_lift_a_forum_post_to_verified():
    result = apply_verdict(gate(claim(), FORUM), Verdict.SUPPORTED, "says so", FORUM)
    assert result.status is ClaimStatus.REPORTED


def test_unread_claim_stays_unverified():
    result = apply_verdict(gate(claim()), None, "checker down", OFFICIAL)
    assert result.status is ClaimStatus.UNVERIFIED


def endpoint(id, value, source_id="s1", status=ClaimStatus.VERIFIED, applies_to=None):
    return claim(
        id,
        topic=Topic.TOKEN_ENDPOINT,
        value=value,
        source_id=source_id,
        status=status,
        applies_to=applies_to,
    )


def test_two_endpoints_of_equal_authority_are_both_disputed():
    result = detect_conflicts(
        [endpoint("c1", "https://a.acme.com/token"), endpoint("c2", "https://b.acme.com/token")],
        OFFICIAL,
    )
    assert {c.status for c in result} == {ClaimStatus.DISPUTED}


def test_better_source_wins_a_conflict():
    sources = {**OFFICIAL, "s2": source("s2", tier=SourceTier.COMMUNITY)}
    first, second = detect_conflicts(
        [
            endpoint("c1", "https://a.acme.com/token"),
            endpoint("c2", "https://old.acme.com/token", "s2", ClaimStatus.REPORTED),
        ],
        sources,
    )
    assert first.status is ClaimStatus.VERIFIED
    assert second.status is ClaimStatus.DISPUTED


def test_same_endpoint_or_another_environment_is_no_conflict():
    result = detect_conflicts(
        [
            endpoint("c1", "https://acme.com/token/"),
            endpoint("c2", "https://ACME.com/token"),
            endpoint("c3", "https://sandbox.acme.com/token", applies_to="Sandbox"),
        ],
        OFFICIAL,
    )
    assert {c.status for c in result} == {ClaimStatus.VERIFIED}
