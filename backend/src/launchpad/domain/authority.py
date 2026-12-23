"""Decides how authoritative a URL is for a given provider. Pure rules, no model."""

from __future__ import annotations

from collections.abc import Iterable
from urllib.parse import urlsplit

from .evidence import SourceKind, SourceTier

# Two-label public suffixes common enough to matter. A full public suffix list would be a large
# dependency for a small gain: a miss only makes the "same site" test stricter.
_TWO_LABEL_SUFFIXES = frozenset(
    {
        *("co.uk", "org.uk", "ac.uk", "co.in", "com.au", "net.au", "co.jp", "com.br"),
        *("co.nz", "co.za", "com.mx", "com.sg", "com.tr", "co.kr"),
    }
)
# Hosts where anyone can publish: a matching name in the path is not proof of ownership.
SHARED_HOSTS = frozenset(
    {
        "github.io",
        "gitbook.io",
        "readme.io",
        "notion.site",
        "vercel.app",
        "netlify.app",
        "pages.dev",
        "herokuapp.com",
        "medium.com",
        "substack.com",
        "blogspot.com",
        "wordpress.com",
        "web.app",
        "firebaseapp.com",
        "atlassian.net",
    }
)
COMMUNITY_HOSTS = frozenset(
    {
        "stackoverflow.com",
        "stackexchange.com",
        "reddit.com",
        "news.ycombinator.com",
        "medium.com",
        "dev.to",
        "quora.com",
        "x.com",
        "twitter.com",
        "youtube.com",
        "substack.com",
        "hashnode.dev",
        "facebook.com",
        "linkedin.com",
        "discord.com",
    }
)
REPUTABLE_HOSTS = frozenset(
    {
        "composio.dev",
        "nango.dev",
        "auth0.com",
        "okta.com",
        "oauth.net",
        "oauth.com",
        "rfc-editor.org",
        "ietf.org",
        "pipedream.com",
        "zapier.com",
        "postman.com",
        "cloudflare.com",
        "stytch.com",
        "workos.com",
        "microsoft.com",
        "mozilla.org",
    }
)
_COMMUNITY_LABELS = frozenset({"community", "forum", "forums", "discuss", "discussions", "answers"})
_SUPPORT_LABELS = frozenset({"support", "help", "helpcenter"})
_BLOG_LABELS = frozenset({"blog", "engineering", "changelog", "news"})


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().rstrip(".")


def registrable_domain(host: str) -> str:
    """`docs.github.com` -> `github.com`. Shared hosts keep their tenant label."""
    labels = host.lower().rstrip(".").split(".")
    if len(labels) <= 2:
        return ".".join(labels)
    tail = ".".join(labels[-2:])
    if tail in _TWO_LABEL_SUFFIXES or tail in SHARED_HOSTS:
        return ".".join(labels[-3:])
    return tail


def is_official(url: str, official_domains: Iterable[str]) -> bool:
    host = host_of(url)
    if not host:
        return False
    return any(host == d or host.endswith("." + d) for d in (o.lower() for o in official_domains))


def _official_repo(url: str, repo_owners: Iterable[str]) -> bool:
    parts = urlsplit(url)
    if host_of(url) not in {"github.com", "raw.githubusercontent.com", "gitlab.com"}:
        return False
    owner = parts.path.strip("/").split("/", 1)[0].lower()
    return owner != "" and owner in {o.lower() for o in repo_owners}


def classify(
    url: str, official_domains: Iterable[str], repo_owners: Iterable[str] = ()
) -> tuple[SourceKind, SourceTier]:
    """Kind and tier for `url`, judged against the provider being researched."""
    domains = list(official_domains)
    host = host_of(url)
    labels = set(host.split("."))
    segments = [s for s in urlsplit(url).path.lower().split("/") if s]
    first = segments[0] if segments else ""

    if _official_repo(url, repo_owners):
        return SourceKind.REPOSITORY, SourceTier.OFFICIAL_SECONDARY

    if is_official(url, domains):
        # An official forum is hosted by the provider and written by its users.
        if labels & _COMMUNITY_LABELS or first in _COMMUNITY_LABELS:
            return SourceKind.COMMUNITY, SourceTier.COMMUNITY
        if labels & _BLOG_LABELS or first in _BLOG_LABELS:
            return SourceKind.BLOG, SourceTier.OFFICIAL_SECONDARY
        if labels & _SUPPORT_LABELS or first in _SUPPORT_LABELS:
            return SourceKind.SUPPORT, SourceTier.OFFICIAL
        if any(s in {"terms", "legal", "policies", "policy", "tos"} for s in segments):
            return SourceKind.POLICY, SourceTier.OFFICIAL
        return SourceKind.DOCUMENTATION, SourceTier.OFFICIAL

    site = registrable_domain(host)
    if site in COMMUNITY_HOSTS or labels & _COMMUNITY_LABELS:
        return SourceKind.COMMUNITY, SourceTier.COMMUNITY
    if site in REPUTABLE_HOSTS:
        return SourceKind.THIRD_PARTY, SourceTier.REPUTABLE
    return SourceKind.THIRD_PARTY, SourceTier.COMMUNITY
