import json
import socket
from email.message import Message
from unittest.mock import MagicMock

import pytest

import wa_extract as w


def test_linkedin_saved_article_or_metadata(monkeypatch):
    url = "https://www.linkedin.com/posts/example_activity-123"
    body = "Applications for the design internship close this Friday."
    html = '<meta property="og:description" content="Short gist"><script type="application/ld+json">'
    html += json.dumps({"@graph": [{"articleBody": body}]}) + "</script>"
    monkeypatch.setattr(w, "_get", lambda *a: html)
    assert w.extract(url) == body
    html = f'<meta property="og:description" content="{body}">'
    assert w.extract(url) == body
    html += "<body>Sign in to view this profile</body>"
    assert w.extract(url) == ""


def test_x_sends_only_numeric_id_and_keeps_short_text(monkeypatch):
    get = MagicMock(return_value=json.dumps({"html": "<blockquote><p>Fish &amp; Chips</p>By Me</blockquote>"}))
    monkeypatch.setattr(w, "_get", get)
    assert w.extract("https://x.com/someone/status/392?tracking=private") == "Fish & Chips"
    assert get.call_args.args[0].endswith("/i/status/392")
    assert "private" not in get.call_args.args[0]
    get.return_value = '{"html":"<p>https://t.co/image</p>"}'
    assert not w.extract("https://twitter.com/i/web/status/392")


def test_public_article_removes_noise_and_caps_length(monkeypatch):
    html = "<title>Useful tricks</title><body><nav>NOISE</nav><article>How to edit your own "
    html += "<script>NOISE</script>footage with a phone" + "!" * 30000 + "</article></body>"
    monkeypatch.setattr(w, "_get", lambda *a: html)
    text = w.extract("https://example.org/story")
    assert text.startswith("Useful tricks\nHow to edit your own footage")
    assert "NOISE" not in text and len(text) == w.MAX_TEXT


@pytest.mark.parametrize("url", ["https://instagram.com/reel/test", "http://localhost/path", "file:///example",
                                 "https://user:pass@example.org/", "https://example.org:8123/", "https://[::1]/"])
def test_reject_before_fetch(monkeypatch, url):
    monkeypatch.setattr(w, "_get", lambda *a: pytest.fail("unexpected fetch"))
    assert not w.extract(url)


@pytest.mark.parametrize("address", ["127.0.0.1", "10.1.1.1", "169.254.169.254", "::1", "fd00::1", "224.0.0.1"])
def test_no_private_dns_answers(monkeypatch, address):
    def resolve(*args, **kwargs):
        return [(socket.AF_INET, 1, 6, "", (ip, 443)) for ip in ["1.1.1.1", address]]
    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    monkeypatch.setattr(socket, "socket", lambda *a: pytest.fail("unexpected connection"))
    assert not w.extract("https://example.org/")


def test_redirect_to_private_address(monkeypatch):
    conn = MagicMock()
    response = conn.getresponse.return_value.__enter__.return_value
    response.status = 302
    response.getheader.return_value = "http://127.0.0.1/health"
    monkeypatch.setattr(w.http.client, "HTTPSConnection", MagicMock(return_value=conn))
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: [(2, 1, 6, "", ("127.0.0.1", 80))])
    monkeypatch.setattr(socket, "socket", lambda *a: pytest.fail("unexpected connection"))
    assert not w.extract("https://example.org/")
    conn.close.assert_called_once()


def test_share_only_follows_platform_redirects(monkeypatch):
    conn = MagicMock()
    res = conn.getresponse.return_value.__enter__.return_value
    res.status = 302
    url = "https://www.instagram.com/share/abc"
    monkeypatch.setattr(w.http.client, "HTTPSConnection", MagicMock(return_value=conn))
    res.getheader.return_value = "https://unrelated.example/p/xyz"
    assert w.resolve_share(url) == url
    res.getheader.return_value = "/reel/xyz"
    assert w.resolve_share(url) == "https://www.instagram.com/reel/xyz"


def test_bounded_response_and_plain_text(monkeypatch):
    conn = MagicMock()
    res = conn.getresponse.return_value.__enter__.return_value
    res.status = 200
    res.headers = Message()
    res.headers["Content-Type"] = "text/plain"
    res.getheader.side_effect = res.headers.get
    text = "Use <article> tags to separate stories and references."
    res.read1.side_effect = [text.encode(), b"", b"x" * (w.MAX_BYTES + 1)]
    monkeypatch.setattr(w.http.client, "HTTPSConnection", MagicMock(return_value=conn))
    assert w.extract("https://example.org/") == text
    assert not w.extract("https://example.org/")
