"""Tries the setup for real, as far as it can go without an account.

Two stages, both plain code. `discover` reads the metadata documents providers publish for machines.
`probe` then calls the endpoints the research found, with an app id that cannot exist, and records
what comes back. Nothing is created, signed in to or agreed to, and each address is called once.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from ..domain.authority import host_of, is_official
from ..domain.evidence import Citation, Claim, ClaimStatus, Modality, Topic
from ..domain.guide import Observation
from ..net.extract import extract
from ..net.fetcher import FetchError
from .workspace import Workspace

FAKE_CLIENT = "oauth-launchpad-probe"
FAKE_REDIRECT = "https://example.com/callback"
OPENID = "OpenID Connect sign-in"
_WELL_KNOWN = (
    ("/.well-known/oauth-authorization-server", "OAuth server metadata"),
    ("/.well-known/openid-configuration", "OpenID Connect metadata"),
)


async def _claim(
    ws: Workspace,
    source_id: str,
    topic: Topic,
    statement: str,
    quote: str,
    *,
    value: str | None = None,
    applies_to: str | None = None,
) -> None:
    await ws.record(
        Claim(
            id="pending",
            topic=topic,
            statement=statement,
            modality=Modality.INFORMATIONAL,
            citations=[Citation(source_id=source_id, quote=quote)],
            status=ClaimStatus.OBSERVED,
            value=value,
            applies_to=applies_to,
            recorded_by="probe",
        )
    )


def _hosts(ws: Workspace) -> list[str]:
    assert ws.profile is not None
    profile = ws.profile
    hosts = [profile.domain, f"www.{profile.domain}", f"api.{profile.domain}"]
    hosts += [f"accounts.{profile.domain}", f"auth.{profile.domain}"]
    hosts += [host_of(u) for u in (profile.portal_url,) if u]
    return list(dict.fromkeys(h for h in hosts if h))[:6]


async def discover(ws: Workspace) -> dict[str, Any]:
    """Look for RFC 8414 and OpenID Connect metadata on the provider's likely hosts."""
    found: list[str] = []
    tried = 0
    for path, label in _WELL_KNOWN:
        for host in _hosts(ws):
            url = f"https://{host}{path}"
            tried += 1
            try:
                response, body, final = await ws.fetcher.request(url, accept="application/json")
                document = json.loads(body) if response.status_code == 200 else None
            except (FetchError, ValueError):
                continue
            if not isinstance(document, dict) or not document.get("authorization_endpoint"):
                continue
            assert ws.profile is not None
            if not is_official(final, ws.profile.official_domains):
                continue
            await _record_metadata(ws, label, final, document, openid="openid" in path)
            found.append(final)
            break
    if not found:
        await ws.emit("probe.done", {"name": "Metadata", "result": "None published", "ok": False})
    return {"found": found, "tried": tried}


async def _record_metadata(
    ws: Workspace, label: str, url: str, document: dict[str, Any], *, openid: bool
) -> None:
    body = json.dumps(document, indent=2)
    source = await ws.add_observation(
        Observation(
            name=label,
            request=f"GET {url}",
            result=f"200, {len(document)} fields",
            meaning="The provider publishes its OAuth configuration in a standard form.",
            at=datetime.now(UTC),
            ok=True,
        ),
        url=url,
        title=label,
        body=body,
    )
    # A provider's sign-in service can differ from the OAuth its API uses, so these are kept apart.
    applies = OPENID if openid else None
    suffix = " (published for OpenID Connect sign-in)" if openid else ""

    def quoted(key: str) -> str:
        return f'"{key}": {json.dumps(document[key])}'[:500]

    for key, topic, name in (
        ("authorization_endpoint", Topic.AUTHORIZATION_ENDPOINT, "authorization endpoint"),
        ("token_endpoint", Topic.TOKEN_ENDPOINT, "token endpoint"),
        ("revocation_endpoint", Topic.REVOCATION, "revocation endpoint"),
        ("registration_endpoint", Topic.DYNAMIC_REGISTRATION, "dynamic registration endpoint"),
    ):
        value = document.get(key)
        if isinstance(value, str):
            statement = f"The {name} is {value}{suffix}."
            await _claim(
                ws, source.id, topic, statement, quoted(key), value=value, applies_to=applies
            )
    for key, topic, name in (
        ("code_challenge_methods_supported", Topic.PKCE, "PKCE methods"),
        ("grant_types_supported", Topic.GRANT_TYPES, "grant types"),
        (
            "token_endpoint_auth_methods_supported",
            Topic.CLIENT_AUTH,
            "client authentication methods",
        ),
    ):
        value = document.get(key)
        if isinstance(value, list) and value:
            listed = ", ".join(map(str, value))
            await _claim(
                ws,
                source.id,
                topic,
                f"The server metadata lists these {name}: {listed}{suffix}.",
                quoted(key),
                applies_to=applies,
            )


def _endpoint(ws: Workspace, topic: Topic) -> str | None:
    """The best-supported endpoint, and only if it is on the provider's own domains."""
    assert ws.profile is not None
    options = [
        c
        for c in ws.claims.values()
        if c.topic is topic
        and c.value
        and c.usable
        and c.value.startswith("https://")
        and "{" not in c.value
        and is_official(c.value, ws.profile.official_domains)
    ]
    # The sign-in service comes last: it can be a different endpoint from the one apps use.
    options.sort(key=lambda c: (c.applies_to == OPENID, c.applies_to is not None, not c.strong))
    return options[0].value if options else None


async def probe(ws: Workspace) -> dict[str, Any]:
    done: list[str] = []
    authorize = _endpoint(ws, Topic.AUTHORIZATION_ENDPOINT)
    token = _endpoint(ws, Topic.TOKEN_ENDPOINT)
    if authorize:
        done.append(await _probe_authorize(ws, authorize))
    if token:
        done.append(await _probe_token(ws, token))
    assert ws.profile is not None
    if ws.profile.portal_url:
        done.append(await _probe_console(ws, ws.profile.portal_url))
    return {"probes": done, "authorization_endpoint": authorize, "token_endpoint": token}


async def _probe_authorize(ws: Workspace, endpoint: str) -> str:
    query = urlencode(
        {
            "response_type": "code",
            "client_id": FAKE_CLIENT,
            "redirect_uri": FAKE_REDIRECT,
            "state": "probe",
        }
    )
    url = f"{endpoint}{'&' if '?' in endpoint else '?'}{query}"
    request = f"GET {endpoint} with a client_id that does not exist"
    try:
        response, body, final = await ws.fetcher.request(url, accept="text/html")
    except FetchError as exc:
        return await _failed(ws, "Authorization endpoint", request, endpoint, exc)
    leaked = host_of(final) == "example.com"
    login = _is_login(final, body)
    blocked = _is_bot_wall(response.status_code, body)
    if leaked:
        meaning = "It redirected to an unregistered address, which a provider should never do."
    elif login:
        meaning = (
            "The endpoint is live. It asks for sign-in before it checks the app, so a wrong client "
            "id only shows up after your user logs in."
        )
    elif blocked:
        meaning = f"{_BLOCKED} Open the address in a browser to see it for yourself."
    elif response.status_code == 404:
        meaning = "It answers 404 for an unknown app, so a 404 here can mean a wrong client id."
    elif response.status_code >= 400:
        meaning = "The endpoint is live and rejects an unknown app straight away."
    else:
        meaning = "The endpoint is live. It shows a page instead of an error for an unknown app."
    result = _result(response.status_code, login=login, blocked=blocked)
    source = await ws.add_observation(
        Observation(
            name="Authorization endpoint",
            request=request,
            result=result,
            meaning=meaning,
            at=datetime.now(UTC),
            ok=not leaked,
        ),
        url=endpoint,
        title="Authorization endpoint check",
        body=f"{request}\n{result}",
    )
    statement = f"Opening the authorization endpoint with an unknown client id returned {result}."
    await _claim(ws, source.id, Topic.AUTHORIZATION_ENDPOINT, statement, result)
    return result


async def _probe_token(ws: Workspace, endpoint: str) -> str:
    request = f"POST {endpoint} with a client_id and code that do not exist"
    data = {
        "grant_type": "authorization_code",
        "code": "invalid",
        "client_id": FAKE_CLIENT,
        "client_secret": "invalid",
        "redirect_uri": FAKE_REDIRECT,
    }
    try:
        response, body, _ = await ws.fetcher.request(
            endpoint, method="POST", accept="application/json", data=data, follow=False
        )
    except FetchError as exc:
        return await _failed(ws, "Token endpoint", request, endpoint, exc)
    error = _oauth_error(body, response.headers.get("content-type", ""))
    result = f"HTTP {response.status_code}" + (f", error {error}" if error else "")
    if response.status_code == 200 and error:
        meaning = (
            "It reports errors with HTTP 200, so check the body for an error field; a status check "
            "alone will treat a failure as success."
        )
    elif error:
        meaning = "The endpoint is live and names the problem in the response body."
    elif response.status_code == 404:
        meaning = "The endpoint answers 404 for an unknown app, so a 404 can mean bad credentials."
    else:
        meaning = "The endpoint answered, without a standard OAuth error code."
    source = await ws.add_observation(
        Observation(
            name="Token endpoint",
            request=request,
            result=result,
            meaning=meaning,
            at=datetime.now(UTC),
            ok=response.status_code < 500,
        ),
        url=endpoint,
        title="Token endpoint check",
        body=f"{request}\n{result}",
    )
    statement = f"A token request with unknown credentials returned {result}."
    await _claim(ws, source.id, Topic.TOKEN_ENDPOINT, statement, result)
    return result


async def _probe_console(ws: Workspace, url: str) -> str:
    request = f"GET {url} without signing in"
    try:
        response, body, final = await ws.fetcher.request(url, accept="text/html")
    except FetchError as exc:
        return await _failed(ws, "App console", request, url, exc)
    login = _is_login(final, body)
    blocked = _is_bot_wall(response.status_code, body)
    result = _result(response.status_code, login=login, blocked=blocked)
    meaning = (
        "The console needs an account, so registering the app is a step you have to do."
        if login
        else _BLOCKED
        if blocked
        else "The page opened without an account."
        if response.status_code < 400
        else "The console did not open without an account."
    )
    source = await ws.add_observation(
        Observation(
            name="App console",
            request=request,
            result=result,
            meaning=meaning,
            at=datetime.now(UTC),
            ok=response.status_code < 500,
        ),
        url=url,
        title="App console check",
        body=f"{request}\n{result}",
    )
    if login:
        statement = "The app console asks for sign-in before it shows the registration form."
        await _claim(ws, source.id, Topic.REGISTRATION, statement, result)
    return result


async def _failed(ws: Workspace, name: str, request: str, url: str, exc: FetchError) -> str:
    result = f"No answer: {exc.reason}"
    await ws.add_observation(
        Observation(
            name=name,
            request=request,
            result=result,
            meaning="We could not reach it, which says nothing about whether it works for you.",
            at=datetime.now(UTC),
            ok=False,
        ),
        url=url,
        title=f"{name} check",
        body=f"{request}\n{result}",
    )
    return result


_BLOCKED = "A bot filter answered instead of the provider, so this says nothing about the page."
_BOT_WALL = re.compile(
    r"just a moment|access to this page has been denied|captcha|unusual traffic|are you a robot"
    r"|verify you are human|cf-chl",
    re.IGNORECASE,
)


def _is_bot_wall(status: int, body: bytes) -> bool:
    text = body[:20_000].decode("utf-8", "replace")
    return status in {403, 429, 503} and bool(_BOT_WALL.search(text))


def _result(status: int, *, login: bool, blocked: bool) -> str:
    """What came back, without passing off a bot filter's answer as the provider's."""
    if login and status >= 400:
        return "sent on to a sign-in page, which blocked our automated request"
    if blocked:
        return f"HTTP {status} from a bot filter"
    return f"HTTP {status}" + (" at a sign-in page" if login else "")


def _is_login(final_url: str, body: bytes) -> bool:
    path = urlsplit(final_url).path.lower()
    if re.search(r"(?:^|[/_-])(?:log-?in|sign-?in|sign_in|sso|session|identifier)", path):
        return True
    page = extract(body.decode("utf-8", "replace"), content_type="text/html", url=final_url)
    return bool(re.search(r"\b(?:log|sign) ?in\b", f"{page.title} {page.text[:400]}", re.I))


def _oauth_error(body: bytes, content_type: str) -> str | None:
    text = body[:4000].decode("utf-8", "replace")
    if "json" in content_type or text.lstrip().startswith("{"):
        try:
            value = json.loads(text).get("error")
        except (ValueError, AttributeError):
            return None
        if isinstance(value, dict):
            value = value.get("type") or value.get("code") or value.get("status")
        return str(value)[:80] if value else None
    values = parse_qs(text).get("error") if "=" in text and "<" not in text else None
    return values[0][:80] if values else None
