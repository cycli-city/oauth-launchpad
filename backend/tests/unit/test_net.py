import httpx
import pytest

from launchpad.net.extract import extract, passages
from launchpad.net.fetcher import Fetcher, FetchError
from launchpad.net.url_guard import BlockedUrl, UrlGuard, is_public_address, normalize_url


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost/admin",
        "https://127.0.0.1/",
        "https://[::1]/",
        "https://169.254.169.254/latest/meta-data",
        "https://2130706433/",
        "https://0x7f.1/",
        "https://metadata.google.internal/",
        "https://printer.local/",
        "https://intranet/",
        "https://user:pw@acme.com/",
        "https://acme.com:8080/",
        "file:///etc/passwd",
        "gopher://acme.com/",
        "https://acme.com\\@evil.com/",
        "https://acme.com/\nHost: evil",
        "https://" + "a" * 3000 + ".com",
    ],
)
def test_unsafe_urls_are_blocked(url):
    with pytest.raises(BlockedUrl):
        normalize_url(url)


def test_normalize_upgrades_and_strips():
    assert normalize_url("Acme.com") == "https://acme.com/"
    assert normalize_url("http://acme.com/a?b=1#frag") == "https://acme.com/a?b=1"


@pytest.mark.parametrize(
    ("address", "public"),
    [
        ("93.184.215.14", True),
        ("10.0.0.1", False),
        ("100.64.0.1", False),
        ("169.254.169.254", False),
        ("::ffff:127.0.0.1", False),
        ("64:ff9b::7f00:1", False),
        ("2002:7f00:1::", False),
        ("fd00::1", False),
        ("2606:4700::1111", True),
        ("nonsense", False),
    ],
)
def test_public_addresses(address, public):
    assert is_public_address(address) is public


async def test_guard_rejects_a_name_with_any_private_answer():
    async def resolver(_):
        return ["93.184.215.14", "10.0.0.5"]

    with pytest.raises(BlockedUrl, match="non-public"):
        await UrlGuard(resolver).check("https://rebind.acme.com")


def fetcher(handler, reader=None):
    async def resolver(host):
        return ["10.0.0.1"] if host.startswith("private") else ["93.184.215.14"]

    return Fetcher(UrlGuard(resolver), transport=httpx.MockTransport(handler), reader=reader)


async def test_redirect_to_a_private_host_is_blocked():
    def handler(request):
        return httpx.Response(302, headers={"location": "https://private.acme.com/secrets"})

    with pytest.raises(FetchError, match="non-public"):
        await fetcher(handler).fetch("https://acme.com")


async def test_redirect_loops_end():
    with pytest.raises(FetchError, match="too many redirects"):
        await fetcher(lambda r: httpx.Response(302, headers={"location": "/again"})).fetch(
            "https://acme.com"
        )


async def test_oversized_and_binary_pages_are_refused():
    big = fetcher(lambda r: httpx.Response(200, content=b"x" * 5_000_000))
    with pytest.raises(FetchError, match="larger"):
        await big.fetch("https://acme.com")
    pdf = fetcher(
        lambda r: httpx.Response(200, content=b"%PDF", headers={"content-type": "application/pdf"})
    )
    with pytest.raises(FetchError, match="unsupported content type"):
        await pdf.fetch("https://acme.com")


class Reader:
    def __init__(self):
        self.urls = []

    async def read(self, url):
        self.urls.append(url)
        return "Rendered", "Rendered text " * 50


async def test_script_only_pages_fall_back_to_the_reader():
    reader = Reader()
    shell = "<html><body><div id=root></div></body></html>"
    page = await fetcher(lambda r: httpx.Response(200, html=shell), reader).fetch(
        "https://acme.com/docs"
    )
    assert page.via == "reader"
    assert page.page.title == "Rendered"


async def test_the_reader_is_not_a_way_around_the_guard():
    reader = Reader()
    with pytest.raises(FetchError, match="blocked"):
        await fetcher(lambda r: httpx.Response(200), reader).fetch("https://private.acme.com")
    assert reader.urls == []


HTML = (
    """<html><head><title>OAuth | Acme</title>
<meta property="article:modified_time" content="2026-03-04T00:00:00Z"></head><body>
<nav>Home Pricing</nav><main><h2>Redirect <em>URIs</em></h2>
<p>Must use <code>https</code>. See <a href="/scopes#x">scopes</a>.</p>
<table><tr><th>Scope</th><th>Use</th></tr><tr><td>read</td><td>Read data</td></tr></table>
<pre>GET /authorize
  ?client_id=1</pre><script>alert(1)</script></main>"""
    + "<p>pad</p>" * 200
)


def test_extract_html():
    page = extract(
        HTML.replace("</main>", "<p>" + "Filler text. " * 40 + "</p></main>"),
        content_type="text/html",
        url="https://acme.com/docs/oauth",
    )
    assert page.title == "OAuth | Acme"
    assert page.updated == "2026-03-04"
    assert "## Redirect URIs" in page.text
    assert "Must use https. See scopes." in page.text
    assert "read | Read data" in page.text
    assert "\n  ?client_id=1" in page.text or "\n?client_id=1" in page.text
    assert "alert" not in page.text
    assert "Pricing" not in page.text
    assert page.links == (("scopes", "https://acme.com/scopes"),)


def test_passages_keep_the_matching_section_and_its_heading():
    filler = "\n\n".join(f"## Part {i}\n\n{'Unrelated words here. ' * 40}" for i in range(40))
    text = f"{filler}\n\n## Restricted scopes\n\nAn annual security assessment is required."
    result = passages(text, "security assessment", limit=3000)
    assert "An annual security assessment is required." in result
    assert "## Restricted scopes" in result
    assert len(result) < 6000
