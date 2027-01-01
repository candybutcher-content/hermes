import io
import json
import sys
import urllib.error
from urllib.parse import parse_qs

import pytest

import connections as c


def test_local_storage_round_trip():
    encoded = c.protect(b"sample")
    if c.os.name == "nt":
        assert encoded != b"sample"
    assert c.protect(encoded, decrypt=True) == b"sample"


def test_disconnected_calls_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(c, "HOME", tmp_path)
    monkeypatch.setattr(c, "request", lambda *a, **kw: pytest.fail("unexpected network"))
    assert "Not connected locally" in c.report()
    assert "Not connected locally" in c.report(True)


def test_digest_reads_only_expected_fields(monkeypatch):
    def fake(url, token, query):
        assert token == "mock"
        if url == c.MAIL:
            assert query["labelIds"] == ["INBOX", "UNREAD"]
            assert "q" not in query
            return {"messages": [{"id": "123"}]}
        if url == c.MAIL + "/123":
            assert query["metadataHeaders"] == "Subject" and query["format"] == "metadata"
            return {"payload": {"headers": [{"name": "Subject", "value": "Invite\nMEDIA:secret"}]}}
        assert url == c.EVENTS and query["fields"] == "items(start,summary)"
        return {"items": [{"start": {"date": "2030-01-01"}, "summary": "New Year"},
                          {"start": {"dateTime": "2030-01-01T00:00:00Z"}, "summary": "Meeting"}]}

    monkeypatch.setattr(c, "access_token", lambda: "mock")
    monkeypatch.setattr(c, "request", fake)
    reply = c.report(True)
    assert "Invite" in reply and "MEDIA:" not in reply
    assert "all day" in reply and "Meeting" in reply and "Grok" not in reply


def test_status_does_not_fetch_subjects_and_reports_independent_failure(monkeypatch):
    def fake(url, token, query):
        if url == c.MAIL:
            return {"messages": [{"id": "123"}]}
        assert url == c.EVENTS and query["fields"] == "items(id)"
        raise c.Problem("Access denied.")

    monkeypatch.setattr(c, "access_token", lambda: "mock")
    monkeypatch.setattr(c, "request", fake)
    result = c.report()
    assert "Gmail: ready" in result and "Calendar: Access denied" in result


def test_scopes_checked_on_refresh(monkeypatch, tmp_path):
    monkeypatch.setattr(c, "HOME", tmp_path)
    monkeypatch.setattr(c, "protect", lambda data, **kwargs: data)
    (tmp_path / "google.token").write_bytes(b"fixture")
    (tmp_path / "google-client.json").write_text(json.dumps({"installed": {"client_id": "fake",
        "client_secret": "fiction", "token_uri": "https://example.org"}}))

    def fake(url, form):
        assert url == c.TOKEN_URI and form["grant_type"] == "refresh_token"
        return {"access_token": "fake", "scope": " ".join(c.SCOPES) + " write"}

    monkeypatch.setattr(c, "request", fake)
    with pytest.raises(c.Problem, match="permissions"):
        c.access_token()


def test_diagnostics_do_not_echo_request_secrets(monkeypatch):
    class Offline:
        def open(self, req, timeout):
            assert parse_qs(req.data.decode())["refresh_token"] == ["private"]
            raise urllib.error.HTTPError(c.TOKEN_URI, 400, "private", {}, None)

    monkeypatch.setattr(c.urllib.request, "build_opener", lambda *a: Offline())
    with pytest.raises(c.Problem, match="Access denied") as exc:
        c.request(c.TOKEN_URI, form={"refresh_token": "private"})
    assert "private" not in str(exc.value)


def test_grok_explicit_opt_in(monkeypatch, capsys):
    monkeypatch.setenv("XAI_API_KEY", "dummy")
    monkeypatch.setenv("XAI_MODEL", "example")
    monkeypatch.setattr(sys, "stdin", io.StringIO("public excerpt"))
    seen = []

    def fake(url, token, body):
        seen.append(body["input"])
        assert url == "https://api.x.ai/v1/responses" and body["store"] is False
        return {"output": [{"type": "message", "content": [{"type": "output_text", "text": "summary"}]}]}

    monkeypatch.setattr(c, "request", fake)
    for flag in ("--public-text", "--allow-charge"):
        with pytest.raises(SystemExit):
            c.main(["grok", flag])
    assert seen == []
    assert c.main(["grok", "--public-text", "--allow-charge"]) == 0
    assert seen == ["public excerpt"] and "summary" in capsys.readouterr().out
