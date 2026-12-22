"""Kokpit: reading the public Internet for the advisers (kokpit_tools.py). Public addresses only: nothing of this server
or of the home network can be reached, and what a page says is data."""
from __future__ import annotations

import http.client
import ipaddress
import json
import re
import socket
import ssl
from html import unescape
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote, urljoin, urlsplit
from xml.etree import ElementTree

from .browser.rules import ip_public

PAGE_CHARS = 12_000
MAX_BYTES = 900_000
TIMEOUT_S = 14
AGENT = "Mozilla/5.0 (X11; Linux x86_64) Kokpit"
SKIPPED = {"script", "style", "svg", "nav", "footer", "form", "noscript", "template"}
BLOCKS = {"p", "br", "li", "tr", "h1", "h2", "h3", "h4", "div", "section", "article", "pre"}
FAILURES = (OSError, ValueError, KeyError, TypeError, ElementTree.ParseError, http.client.HTTPException)


class _Text(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in SKIPPED:
            self.skip += 1
        if tag in BLOCKS:
            self.out.append("\n")
        if tag in {"td", "th"}:
            self.out.append(" | ")

    def handle_endtag(self, tag):
        if tag in SKIPPED and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.out.append(re.sub(r"\s+", " ", data))


def page_text(html: str) -> str:
    parser = _Text()
    parser.feed(html)
    return re.sub(r"\n\s*\n+", "\n", "".join(parser.out)).strip()


def public_address(host: str) -> str:
    found = {row[4][0] for row in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)}
    if not found or not all(ip_public(ipaddress.ip_address(a)) for a in found):
        raise PermissionError("Only public Internet addresses can be read")
    return sorted(found, key=lambda a: ":" in a)[0]


def fetch(url: str, hops: int = 4) -> tuple[str, str, str]:
    """(text, final address, content type). Every redirect is checked like the first address."""
    for _ in range(hops):
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username \
                or parts.port not in {None, 80, 443}:
            raise PermissionError("Only plain http(s) pages can be read")
        port = parts.port or (443 if parts.scheme == "https" else 80)
        link = http.client.HTTPConnection(parts.hostname, port, timeout=TIMEOUT_S)
        # connected to the address that was checked: a second DNS answer cannot move it to the home network
        link.sock = socket.create_connection((public_address(parts.hostname), port), timeout=TIMEOUT_S)
        try:
            if parts.scheme == "https":
                link.sock = ssl.create_default_context().wrap_socket(link.sock, server_hostname=parts.hostname)
            link.request("GET", quote(parts.path or "/", safe="/%:@!$&'()*+,;=~-._")
                         + (f"?{quote(parts.query, safe='/%:@!$&()*+,;=~-._?')}" if parts.query else ""),
                         headers={"Host": parts.netloc, "User-Agent": AGENT, "Accept-Language": "fr,en;q=0.8",
                                  "Accept-Encoding": "identity"})
            reply = link.getresponse()
            if reply.status in {301, 302, 303, 307, 308} and reply.getheader("Location"):
                url = urljoin(url, reply.getheader("Location"))
                continue
            if reply.status != 200:
                raise OSError(f"The page answers {reply.status}")
            kind = reply.getheader("Content-Type") or ""
            if not re.match(r"text/|application/(?:json|xml|rss|atom|xhtml)", kind):
                raise ValueError("This kind of page cannot be read")
            charset = re.search(r"charset=([\w-]+)", kind)
            raw = reply.read(MAX_BYTES)
            try:
                return raw.decode(charset[1] if charset else "utf-8", "replace"), url, kind
            except LookupError:
                return raw.decode("utf-8", "replace"), url, kind
        finally:
            link.close()
    raise OSError("Too many redirects")


def _plain(html: str) -> str:
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def web_rows(page: str) -> list[tuple[str, str, str]]:
    """The results of a DuckDuckGo lite page."""
    rows = []
    for m in re.finditer(r"<a[^>]+href=\"([^\"]+)\"[^>]*class=['\"]result-link['\"][^>]*>(.*?)</a>"
                         r"(.*?)(?=class=['\"]result-link|$)", page, re.S):
        link = unescape(m[1])
        target = parse_qs(urlsplit(link).query).get("uddg", [link])[0]
        if "duckduckgo.com/y.js" in target or not target.startswith("http"):
            continue                                 # an advert
        extract = re.search(r"class=['\"]result-snippet['\"][^>]*>(.*?)</td>", m[3], re.S)
        rows.append((_plain(m[2]), target, _plain(extract[1]) if extract else ""))
    return rows[:8]


def _web(query: str) -> list[tuple[str, str, str]]:
    return web_rows(fetch("https://lite.duckduckgo.com/lite/?q=" + quote(query))[0])


def _news(query: str) -> list[tuple[str, str, str]]:
    root = ElementTree.fromstring(fetch("https://news.google.com/rss/search?hl=fr&gl=FR&ceid=FR:fr&q=" + quote(query))[0])
    return [(i.findtext("title") or "", i.findtext("link") or "", (i.findtext("pubDate") or "")[:16])
            for i in root.iter("item")][:4]


def _wiki(query: str) -> list[tuple[str, str, str]]:
    rows = json.loads(fetch("https://fr.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=3&srsearch="
                            + quote(query))[0])["query"]["search"]
    return [(r["title"], "https://fr.wikipedia.org/wiki/" + quote(r["title"].replace(" ", "_")), _plain(r["snippet"]))
            for r in rows]


def search(query: str) -> str:
    """Titles, addresses and extracts. A search engine that refuses or asks for a check is left alone: the other
    sources answer instead."""
    query = query.strip()[:180]
    if not query:
        raise ValueError("What to search for is missing")
    found: list[tuple[str, str, str]] = []
    for source in (_web, _news, _wiki):
        try:
            found += source(query)
        except FAILURES:
            continue
        if len(found) >= 6:
            break
    lines: dict[str, str] = {}
    for title, link, extract in found:
        if link:
            lines.setdefault(link, f"- {title[:130]}\n  {link}\n  {extract[:300]}")
    if not lines:
        raise OSError("No source answers this search right now")
    return "\n".join(lines.values())


def read(url: str) -> str:
    page, final, kind = fetch(url.strip())
    text = page_text(page) if "html" in kind else page
    if len(text) < 80:
        raise ValueError("This page has no readable text")
    return f"Page: {final}\n{text[:PAGE_CHARS]}"
