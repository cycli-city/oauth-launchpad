"""Turns a documentation page into plain text an agent can read and quote."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser as HTMLParser
from selectolax.lexbor import LexborNode as Node

_DROP = "script,style,noscript,svg,iframe,template,nav,footer,aside,form,button,[aria-hidden=true]"
_BLOCK = {
    *("p", "div", "section", "article", "main", "header", "ul", "ol", "dl", "table", "tbody"),
    *("thead", "blockquote", "pre", "details", "summary", "figure", "br", "hr", "dd", "dt"),
}
_HEADING = {"h1", "h2", "h3", "h4", "h5", "h6"}
_MIN_USEFUL_CHARS = 400


@dataclass(frozen=True)
class Page:
    title: str
    text: str
    links: tuple[tuple[str, str], ...]
    updated: str | None

    @property
    def looks_empty(self) -> bool:
        """A shell that needs JavaScript, or a page with nothing worth quoting."""
        return len(self.text) < _MIN_USEFUL_CHARS


def extract(body: str, *, content_type: str, url: str) -> Page:
    if "json" in content_type:
        return _from_json(body, url)
    looks_html = "html" in content_type or body.lstrip()[:200].lower().startswith(
        ("<!doctype html", "<html")
    )
    return _from_html(body, url) if looks_html else _from_markdown(body, url)


def _from_json(body: str, url: str) -> Page:
    try:
        text = json.dumps(json.loads(body), indent=2, ensure_ascii=False)
    except ValueError:
        text = body
    return Page(title=urlsplit(url).path or url, text=text, links=(), updated=None)


_FRONT_MATTER = re.compile(r"\A---\n(.*?)\n---\n", re.DOTALL)
_MD_LINK = re.compile(r"\[([^\]]{1,160})\]\((\S+?)(?:\s+\"[^\"]*\")?\)")


def _from_markdown(body: str, url: str) -> Page:
    text = body.replace("\r\n", "\n")
    meta = _FRONT_MATTER.match(text)
    title = None
    if meta:
        found = re.search(r"^title:\s*['\"]?(.+?)['\"]?\s*$", meta.group(1), re.MULTILINE)
        title = found.group(1) if found else None
        text = text[meta.end() :]
    if title is None:
        heading = re.search(r"^#\s+(.+)$", text, re.MULTILINE)
        title = heading.group(1).strip() if heading else urlsplit(url).path or url
    links = _dedupe((label, urljoin(url, href)) for label, href in _MD_LINK.findall(text))
    return Page(title=title, text=_tidy(text), links=links, updated=None)


def _from_html(body: str, url: str) -> Page:
    tree = HTMLParser(body)
    title = _title(tree, url)
    updated = _updated(tree)
    root = tree.css_first("main, [role=main], article") or tree.body
    if root is None:
        return Page(title=title, text="", links=(), updated=updated)
    # A tiny <main> is often an app shell or a cookie notice; the body has the real content.
    if tree.body is not None and len(root.text(strip=True)) < _MIN_USEFUL_CHARS:
        root = tree.body
    links = _dedupe(
        (" ".join(a.text().split())[:160], urljoin(url, a.attributes.get("href") or ""))
        for a in root.css("a[href]")
    )
    for node in root.css(_DROP):
        node.decompose()
    parts: list[str] = []
    _walk(root, parts, pre=False)
    return Page(title=title, text=_tidy("".join(parts)), links=links, updated=updated)


def _walk(node: Node, out: list[str], *, pre: bool) -> None:
    for child in node.iter(include_text=True):
        tag = child.tag
        if tag == "-text":
            text = child.text(deep=False) or ""
            out.append(text if pre else re.sub(r"\s+", " ", text))
        elif tag in _HEADING:
            out.append(f"\n\n{'#' * int(tag[1])} {' '.join(child.text().split())}\n\n")
        elif tag == "li":
            out.append("\n- ")
            _walk(child, out, pre=pre)
        elif tag == "tr":
            cells = [" ".join(c.text().split()) for c in child.css("th,td")]
            out.append("\n" + " | ".join(cells) + "\n")
        elif tag == "pre":
            out.append("\n\n")
            _walk(child, out, pre=True)
            out.append("\n\n")
        elif tag in _BLOCK:
            out.append("\n")
            _walk(child, out, pre=pre)
            out.append("\n")
        else:
            _walk(child, out, pre=pre)


def _title(tree: HTMLParser, url: str) -> str:
    for selector, attr in (("meta[property='og:title']", "content"), ("title", None), ("h1", None)):
        node = tree.css_first(selector)
        if node is None:
            continue
        value = node.attributes.get(attr) if attr else node.text()
        if value and value.strip():
            return " ".join(value.split())[:300]
    return urlsplit(url).path or url


def _updated(tree: HTMLParser) -> str | None:
    for selector, attr in (
        ("meta[property='article:modified_time']", "content"),
        ("meta[name='last-modified']", "content"),
        ("time[datetime]", "datetime"),
    ):
        node = tree.css_first(selector)
        value = node.attributes.get(attr) if node else None
        if value and re.match(r"\d{4}-\d{2}-\d{2}", value):
            return value[:10]
    found = re.search(
        r"last (?:updated|modified)[^0-9A-Za-z]{0,5}(?:on )?(\d{4}-\d{2}-\d{2}"
        r"|[A-Z][a-z]+ \d{1,2},? \d{4})",
        tree.body.text(separator=" ")[-4000:] if tree.body else "",
        re.IGNORECASE,
    )
    return str(found.group(1)) if found else None


def _tidy(text: str) -> str:
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n[ \t]+(?=\S)", "\n", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def _dedupe(pairs: object) -> tuple[tuple[str, str], ...]:
    seen: dict[str, str] = {}
    for label, href in pairs:  # type: ignore[attr-defined]
        clean = href.split("#", 1)[0]
        if clean.startswith("http") and label.strip() and clean not in seen:
            seen[clean] = label.strip()
    return tuple((label, href) for href, label in seen.items())


_WORD = re.compile(r"[a-z0-9_.]{3,}")


def passages(text: str, query: str, *, limit: int = 14_000) -> str:
    """The parts of a long page that match `query`, in page order, plus its outline.

    Each block keeps its nearest heading, so a passage about "restricted scopes" still says which
    section it came from.
    """
    if len(text) <= limit:
        return text
    blocks = [b for b in re.split(r"\n\n+", text) if b.strip()]
    terms = set(_WORD.findall(query.lower()))
    heading = ""
    scored: list[tuple[float, int, str]] = []
    outline: list[str] = []
    for i, block in enumerate(blocks):
        if block.startswith("#"):
            heading = block
            outline.append(block.split("\n", 1)[0])
        words = _WORD.findall(f"{heading} {block}".lower())
        hits = sum(1 for w in words if w in terms)
        coverage = len(terms.intersection(words))
        scored.append((coverage * 3 + hits / (1 + len(words) / 80), i, block))
    keep: set[int] = set()
    used = 0
    for score, i, block in sorted(scored, key=lambda s: (-s[0], s[1])):
        if score <= 0 or used + len(block) > limit:
            continue
        keep.add(i)
        used += len(block)
    if not keep:
        return text[:limit]
    out: list[str] = []
    previous = -1
    for i in sorted(keep):
        if previous >= 0 and i != previous + 1:
            out.append("[...]")
        out.append(blocks[i])
        previous = i
    return "Outline:\n" + "\n".join(outline[:60]) + "\n\nMatching passages:\n\n" + "\n\n".join(out)
