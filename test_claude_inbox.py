import subprocess
from types import SimpleNamespace

import pytest

import claude_inbox as ci

A, B = "A" * 20, "B" * 20
LISTING = f"\n{A} | 2026-12-29 03:33\n  one\n\n{B} | 2026-12-29 03:34\n  {'C' * 20} | not a message\n\nDone.\n"


@pytest.fixture
def calls(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(ci, "LOCK", tmp_path / "lock")
    monkeypatch.setattr(ci, "LOG", tmp_path / "log")
    monkeypatch.setattr(ci.time, "sleep", lambda s: None)
    monkeypatch.setattr(ci.subprocess, "Popen", lambda *a, **k: seen.append("started"))
    monkeypatch.setattr(ci, "send", lambda text: seen.append(text))
    return seen


def answer(monkeypatch, out, code=0):
    monkeypatch.setattr(ci, "run", lambda cmd, timeout, **kw: SimpleNamespace(stdout=out, stderr="", returncode=code))


def test_says_when_claude_is_not_connected(calls, monkeypatch):
    answer(monkeypatch, '{"loggedIn": false}', 1)
    assert "not connected" in ci.start()
    assert calls == []


def test_says_when_claude_is_missing(calls, monkeypatch):
    def missing(*a, **k):
        raise FileNotFoundError
    monkeypatch.setattr(ci, "run", missing)
    assert "not installed" in ci.start()


def test_starts_once(calls, monkeypatch):
    answer(monkeypatch, '{"loggedIn": true}')
    assert "is reading" in ci.start()
    assert calls == ["started"]
    lock = ci.take_lock()
    assert "already reading" in ci.start()
    lock.close()
    assert calls == ["started"]


def test_marks_only_listed_messages_and_reports_the_rest(calls, monkeypatch):
    answer(monkeypatch, LISTING)
    monkeypatch.setattr(ci, "ask_claude", lambda listing: {"handled": [{"id": A, "note": "x"}, {"id": "D" * 20, "note": "x"}], "brief": "Brief"})
    ci.work()
    assert calls == ["Brief\n\n1 of 2 messages stay unread in the Inbox."]


@pytest.mark.parametrize("out, code, expected", [("Inbox: nothing new.", 0, "nothing new"), ("0 saved chats match", 1, "failed: 0 saved chats")])
def test_nothing_new_and_failed_fetch(calls, monkeypatch, out, code, expected):
    answer(monkeypatch, out, code)
    ci.work()
    assert len(calls) == 1 and expected in calls[0]


def test_claude_limit_is_passed_on(calls, monkeypatch):
    answer(monkeypatch, '{"is_error": true, "result": "You have hit your limit"}')
    with pytest.raises(RuntimeError, match="hit your limit"):
        ci.ask_claude("x")


def test_timeout_is_reported(calls, monkeypatch):
    def slow(*a, **k):
        raise subprocess.TimeoutExpired("uv", 1)
    monkeypatch.setattr(ci, "run", slow)
    ci.work()
    assert "over an hour" in calls[0]
