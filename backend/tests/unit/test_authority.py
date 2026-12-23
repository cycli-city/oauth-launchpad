import pytest

from launchpad.domain.authority import classify, registrable_domain
from launchpad.domain.evidence import SourceKind, SourceTier

ACME = ["acme.com", "acme.dev"]


@pytest.mark.parametrize(
    ("url", "kind", "tier"),
    [
        ("https://docs.acme.com/oauth", SourceKind.DOCUMENTATION, SourceTier.OFFICIAL),
        ("https://api.acme.dev/x", SourceKind.DOCUMENTATION, SourceTier.OFFICIAL),
        ("https://support.acme.com/x", SourceKind.SUPPORT, SourceTier.OFFICIAL),
        ("https://acme.com/legal/terms", SourceKind.POLICY, SourceTier.OFFICIAL),
        ("https://acme.com/blog/x", SourceKind.BLOG, SourceTier.OFFICIAL_SECONDARY),
        ("https://community.acme.com/t/1", SourceKind.COMMUNITY, SourceTier.COMMUNITY),
        ("https://github.com/acme/docs", SourceKind.REPOSITORY, SourceTier.OFFICIAL_SECONDARY),
        ("https://stackoverflow.com/q/1", SourceKind.COMMUNITY, SourceTier.COMMUNITY),
        ("https://docs.composio.dev/x", SourceKind.THIRD_PARTY, SourceTier.REPUTABLE),
        # Lookalikes must not inherit the provider's authority.
        ("https://acme.com.evil.io/oauth", SourceKind.THIRD_PARTY, SourceTier.COMMUNITY),
        ("https://notacme.com/oauth", SourceKind.THIRD_PARTY, SourceTier.COMMUNITY),
        ("https://github.com/someone/acme", SourceKind.THIRD_PARTY, SourceTier.COMMUNITY),
    ],
)
def test_classify(url, kind, tier):
    assert classify(url, ACME, ["acme"]) == (kind, tier)


def test_registrable_domain():
    assert registrable_domain("docs.acme.co.uk") == "acme.co.uk"
    assert registrable_domain("acme.github.io") == "acme.github.io"
    assert registrable_domain("a.b.acme.com") == "acme.com"
