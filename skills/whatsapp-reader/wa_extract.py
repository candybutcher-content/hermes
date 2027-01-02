"""Bounded, anonymous text retrieval for public posts. No browser, cookies or model."""
import http.client
import ipaddress
import json
import re
import socket
import time
from html import escape
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit

MAX_BYTES = 2 * 1024 * 1024
MAX_TEXT = 16000
WALL = re.compile(
    r"sign (?:in|up) to (?:view|see|continue|read)|log in to (?:view|see|continue|read)|"
    r"join linkedin to view|access denied|verify (?:that )?you are human|just a moment\.\.\.|"
    r"enable javascript (?:and|to)|something went wrong|page not found|post is unavailable|"
    r"this (?:post|page|content) (?:isn.t|is not) available|^404\b|^authwall\b", re.I)


def _host(parts):
    if parts.scheme not in ("http", "https") or not parts.hostname or parts.username is not None:
        raise ValueError("expected a public web link")
    host = parts.hostname.encode("idna").decode().rstrip(".").lower()
    if not re.fullmatch(r"[a-z0-9.-]+", host) or "." not in host or host.endswith((".local", ".localhost")):
        raise ValueError("invalid host")
    if parts.port not in (None, 443 if parts.scheme == "https" else 80):
        raise ValueError("nonstandard port")
    return host


def _public_socket(address, timeout, source_address=None):
    # Connect to the checked numerical address itself. A second DNS lookup could differ.
    records = socket.getaddrinfo(*address, type=socket.SOCK_STREAM)
    for _, _, _, _, target in records:
        ip = ipaddress.ip_address(target[0])
        if (not ip.is_global or ip.is_multicast or ip.is_reserved
                or (ip.version == 6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo))):
            raise ValueError("non-public address")
    if not records:
        raise ValueError("no addresses")
    family, kind, proto, _, target = min(records, key=lambda r: r[0] != socket.AF_INET)
    sock = socket.socket(family, kind, proto)
    try:
        sock.settimeout(timeout)
        sock.connect(target)
        return sock
    except OSError:
        sock.close()
        raise


def _get(url, media, *, share=False):
    deadline = time.monotonic() + 12
    for _ in range(5):
        parts = urlsplit(url)
        host = _host(parts)
        if share:
            if host.removeprefix("www.") not in {"instagram.com", "threads.net", "threads.com"}:
                return ""
            if not parts.path.startswith("/share/"):
                return url if re.search(r"/(?:p|reels?|tv|post)/[\w-]+", parts.path) else ""
        if re.match(r"^/(authwall|login|signin|checkpoint|uas/login)(?:/|$)", parts.path, re.I):
            return ""
        cls = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return ""
        conn = cls(host, timeout=min(5, remaining))
        conn._create_connection = _public_socket
        try:
            path = quote(parts.path or "/", safe="/%:@!$&'()*+,;=-._~")
            if parts.query:
                path += "?" + quote(parts.query, safe="/?%:@!$&'()*+,;=-._~")
            conn.request("GET", path, headers={"User-Agent": "HermesInbox/1.0", "Accept": ", ".join(media)})
            with conn.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308) and response.getheader("Location"):
                    url = urljoin(url, response.getheader("Location"))
                    continue
                if share or response.status != 200 or response.headers.get_content_type() not in media:
                    return ""
                if response.getheader("Content-Encoding", "identity").lower() != "identity":
                    return ""
                if int(response.getheader("Content-Length", "0")) > MAX_BYTES:
                    return ""
                data = bytearray()
                while time.monotonic() < deadline:
                    chunk = response.read1(65536)
                    if not chunk:
                        text = data.decode(response.headers.get_content_charset() or "utf-8", errors="replace")
                        if response.headers.get_content_type() == "text/plain":
                            return "<body>" + escape(text) + "</body>"
                        return text
                    data.extend(chunk)
                    if len(data) > MAX_BYTES:
                        break
                return ""
        finally:
            conn.close()
    return ""


class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.meta = {}
        self.parts = {k: [] for k in ("title", "article", "main", "p", "body", "json")}
        self.active = set()
        self.ignore = set()

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and a.get("type") == "application/ld+json":
            self.active.add("json")
        if tag in {"script", "style", "noscript", "svg", "footer", "nav", "aside", "template"}:
            self.ignore.add(tag)
        if self.ignore:
            return
        if tag == "meta":
            key = (a.get("property") or a.get("name") or "").lower()
            if a.get("content"):
                self.meta.setdefault(key, a["content"])
        if tag in self.parts:
            self.active.add(tag)

    def handle_endtag(self, tag):
        if tag == "script":
            self.active.discard("json")
        self.ignore.discard(tag)
        self.active.discard(tag)

    def handle_data(self, data):
        if "json" in self.active:
            self.parts["json"].append(data)
        elif not self.ignore:
            for tag in self.active:
                self.parts[tag].append(data)


def _articles(item):
    if isinstance(item, list):
        for child in item:
            yield from _articles(child)
    elif isinstance(item, dict):
        if isinstance(item.get("articleBody"), str):
            yield item["articleBody"]
        yield from _articles(item.get("@graph"))


def _text(html, linkedin=False):
    page = _Page()
    page.feed(html)
    page.close()
    parts = {k: " ".join(" ".join(values).split()) for k, values in page.parts.items() if k != "json"}
    title = parts["title"] or page.meta.get("og:title", "")
    if WALL.search(title) or re.match(r"^(?:linkedin )?(?:sign in|login|log in|join now)\b", title, re.I):
        return ""
    if WALL.search(parts["body"][:512]) and not parts["article"]:
        return ""
    bodies = []
    for script in page.parts["json"]:
        try:
            bodies.extend(_articles(json.loads(script)))
        except ValueError:
            continue
    desc = page.meta.get("og:description") or page.meta.get("twitter:description") or page.meta.get("description", "")
    for value in [*bodies, parts["article"], *([desc] if linkedin else [parts["main"], parts["p"], desc, parts["body"]])]:
        value = " ".join(value.split())
        if len(value) >= 32 and not WALL.search(value[:512]):
            return ((title + "\n" if title and title not in value else "") + value)[:MAX_TEXT]
    return ""


def resolve_share(url):
    try:
        return _get(url, ("text/html",), share=True) or url
    except (OSError, ValueError, http.client.HTTPException):
        return url


def extract(url):
    """Return usable post text, or an empty string for unsupported or inaccessible links."""
    try:
        parts = urlsplit(url)
        host = _host(parts)
        domain = ".".join(host.split(".")[-2:])
        if domain in {"instagram.com", "youtube.com", "youtu.be"}:
            return ""
        if domain in {"twitter.com", "x.com"}:
            match = re.fullmatch(r"/(?:\w+|i/web)/status/(\d{1,22})(?:/.*)?", parts.path)
            if not match:
                return ""
            endpoint = "https://publish.twitter.com/oembed?omit_script=true&dnt=true&url=https://twitter.com/i/status/"
            embed = json.loads(_get(endpoint + match[1], ("application/json",)))
            if not isinstance(embed, dict) or not isinstance(embed.get("html"), str):
                return ""
            page = _Page()
            page.feed(embed["html"])
            value = " ".join(" ".join(page.parts["p"]).split())
            return value[:MAX_TEXT] if re.sub(r"https?://\S+", "", value).strip() and not WALL.search(value) else ""
        return _text(_get(url, ("text/html", "application/xhtml+xml", "text/plain")), domain == "linkedin.com")
    except (OSError, ValueError, LookupError, http.client.HTTPException, RecursionError, AssertionError):
        return ""
