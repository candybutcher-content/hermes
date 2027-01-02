import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import claude_inbox as ci

A, B = "A" * 20, "B" * 20


def test_gateway_packages_do_not_leak_into_uv(monkeypatch):
    for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "HERMES_AUTO_IDS"):
        monkeypatch.setenv(name, "gateway")
    monkeypatch.setattr(ci.subprocess, "run", lambda cmd, **kwargs: kwargs["env"])
    env = ci.run(["uv", "run", "wa_inbox.py"], 10)
    assert not {"PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"}.intersection(env)
    assert env["HERMES_AUTO_IDS"] == "gateway"
    assert env["PYTHONIOENCODING"] == "utf-8"


def test_repeat_only_never_calls_reader(calls, monkeypatch):
    def fake(cmd, timeout, **kwargs):
        if "--batch" in cmd:
            Path(cmd[-1]).write_text(json.dumps({A: None}))
        return SimpleNamespace(stdout="", stderr="", returncode=0)
    monkeypatch.setattr(ci, "run", fake)
    monkeypatch.setattr(ci, "ask", lambda *args: pytest.fail("duplicate sent to AI"))
    ci.work()
    assert "1 repeats" in calls[0]

LISTING = f"\n{A} | 2026-12-29 03:33\n  one\n\n{B} | 2026-12-29 03:34\n  {'C' * 20} | not a message\n\nDone.\n"


@pytest.fixture
def calls(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(ci, "READER", "claude")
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


def test_finds_go_to_the_workbook_and_a_failure_is_in_the_brief(calls, monkeypatch):
    sent = []

    def run(cmd, timeout, **kw):
        tracker = "wa_tracker.py" in cmd
        sent.extend([kw["input"]] if tracker else [])
        return SimpleNamespace(stdout="NOT added, jobs: x" if tracker else LISTING, stderr="", returncode=int(tracker))
    monkeypatch.setattr(ci, "run", run)
    monkeypatch.setattr(ci, "ask_claude", lambda listing: {"handled": [], "brief": "Brief", "jobs": [{"title": "T"}]})
    ci.work()
    assert '"title": "T"' in sent[0] and "NOT added" in calls[0]


def test_a_fresh_reader_can_save_a_skipped_post(calls, monkeypatch):
    seen, marked = [], []

    def ask(listing, prompt=ci.PROMPT):
        seen.append(listing)
        if prompt == ci.PROMPT:
            return {"handled": [{"id": A, "verdict": "kept", "note": "a"}, {"id": B, "verdict": "skipped", "note": "advert"}], "brief": "Brief"}
        return {"handled": [{"id": B, "verdict": "kept", "note": "sells leads"}], "brief": "Lead idea", "business": [{"idea": "Leads"}]}
    answer(monkeypatch, LISTING)
    monkeypatch.setattr(ci, "ask_claude", ask)
    monkeypatch.setattr(ci, "record", lambda a: marked.append(a["business"]) or "")
    monkeypatch.setattr(ci, "mark", lambda handled, ids: marked.append(handled) or set(ids))
    ci.work()
    assert A not in seen[1] and B in seen[1]
    assert marked[0] == [{"idea": "Leads"}] and [h["note"] for h in marked[1]] == ["a", "sells leads"]
    assert "Lead idea" in calls[0]


@pytest.mark.parametrize("out, code, expected", [("Inbox: nothing new.", 0, "nothing new"), ("0 saved chats match", 1, "failed: 0 saved chats")])
def test_nothing_new_and_failed_fetch(calls, monkeypatch, out, code, expected):
    answer(monkeypatch, out, code)
    ci.work()
    assert len(calls) == 1 and expected in calls[0]


def test_claude_limit_is_passed_on(calls, monkeypatch):
    answer(monkeypatch, '{"is_error": true, "result": "You have hit your limit"}')
    with pytest.raises(RuntimeError, match="hit your limit"):
        ci.ask_claude("x")


def test_a_slow_send_is_tried_again(monkeypatch):
    tries = []

    def run(cmd, timeout, **kw):
        tries.append(cmd)
        if len(tries) == 1:
            raise subprocess.TimeoutExpired("hermes", timeout)
        return SimpleNamespace(stdout="", stderr="", returncode=0)
    monkeypatch.setattr(ci, "run", run)
    monkeypatch.setattr(ci.time, "sleep", lambda s: None)
    ci.send("Brief")
    assert len(tries) == 2


def test_timeout_is_reported(calls, monkeypatch):
    def slow(*a, **k):
        raise subprocess.TimeoutExpired("uv", 1)
    monkeypatch.setattr(ci, "run", slow)
    ci.work()
    assert "over an hour" in calls[0]


@pytest.fixture
def codex(calls, monkeypatch, tmp_path):
    """A content folder, a saved post with one slide, and a Codex that does what the test says in its copy."""
    content, box = tmp_path / "content", tmp_path / "box"
    (box / "slides").mkdir(parents=True)
    content.mkdir()
    (content / "inbox-other.md").write_text("old\n", encoding="utf-8")
    (content / "projects.md").write_text("projects\n", encoding="utf-8")
    (box / "a-0.md").write_text(f"Slides:\n{box / 'slides' / 'x-01.jpg'}\n", encoding="utf-8")
    (box / "slides" / "x-01.jpg").write_bytes(b"picture")
    (box / "slides" / "x-01.txt").write_text("words", encoding="utf-8")
    (box / "notes.jsonl").write_text("old verdicts", encoding="utf-8")
    monkeypatch.setattr(ci, "READER", "codex")
    monkeypatch.setattr(ci, "CONTENT", content)
    monkeypatch.setattr(ci, "INBOX", box)
    monkeypatch.setattr(ci.shutil, "which", lambda name: name)

    def install(act):
        def run_codex(args, prompt, timeout):
            act(Path(args[args.index("-C") + 1]), prompt)
            Path(args[args.index("-o") + 1]).write_text(json.dumps(
                {"handled": [{"id": A, "verdict": "kept", "note": "x", "best": None}], "brief": "Brief", "jobs": [{"title": "T", "pay": None}]}), encoding="utf-8")
            return "log"
        monkeypatch.setattr(ci, "run_codex", run_codex)
        return content, f"\n{A} | 2026-12-29 03:33\n  link\n  link 0: {box / 'a-0.md'}\n\nDone.\n"
    return install


def test_the_reader_is_switchable(calls, monkeypatch):
    monkeypatch.setattr(ci, "ask_claude", lambda *a: "claude")
    monkeypatch.setattr(ci, "ask_codex", lambda *a: "codex")
    monkeypatch.setattr(ci.shutil, "which", lambda name: name)
    answer(monkeypatch, "Not logged in", 1)
    assert ci.ask("x") == "claude"
    monkeypatch.setattr(ci, "READER", "codex")
    assert ci.ask("x") == "codex"
    assert "codex login" in ci.start()
    answer(monkeypatch, "Logged in using ChatGPT")
    assert ci.start().startswith("Codex is reading") and calls == ["started"]


def test_codex_gets_the_posts_with_slides_but_no_earlier_verdicts(codex):
    def act(work, prompt):
        assert (work / "inbox/slides/x-01.jpg").exists() and (work / "inbox/slides/x-01.txt").exists()
        assert "inbox/slides/x-01.jpg" in (work / "inbox/a-0.md").read_text(encoding="utf-8")
        assert "link 0: inbox/a-0.md" in prompt
        assert not (work / "inbox/notes.jsonl").exists()
    _, listing = codex(act)
    ci.ask_codex(listing)


def test_only_idea_lists_come_back_from_codex(codex):
    def act(work, prompt):
        (work / "inbox-other.md").write_text("new\n", encoding="utf-8")
        (work / "projects.md").write_text("changed\n", encoding="utf-8")
        (work / "evil.py").write_text("x", encoding="utf-8")
        (work / "reel-studio/shared/repos").mkdir(parents=True)
        (work / "reel-studio/shared/repos/tool.md").write_text("tool", encoding="utf-8")
    content, listing = codex(act)
    ci.ask_codex(listing)
    assert (content / "inbox-other.md").read_text(encoding="utf-8") == "new\n"
    assert (content / "reel-studio/shared/repos/tool.md").exists()
    assert (content / "projects.md").read_text(encoding="utf-8") == "projects\n" and not (content / "evil.py").exists()


def test_a_list_that_changed_meanwhile_is_not_overwritten(codex):
    def act(work, prompt):
        (work / "inbox-other.md").write_text("new\n", encoding="utf-8")
        (ci.CONTENT / "inbox-other.md").write_text("typed by the user\n", encoding="utf-8")
    content, listing = codex(act)
    assert "not updated: inbox-other.md" in ci.ask_codex(listing)["brief"]
    assert (content / "inbox-other.md").read_text(encoding="utf-8") == "typed by the user\n"


def test_codex_schema_is_strict_and_nulls_are_dropped(codex):
    job = ci.strict(ci.SCHEMA)["properties"]["jobs"]["items"]
    assert set(job["required"]) == set(job["properties"]) and job["additionalProperties"] is False
    assert None in job["properties"]["fit"]["enum"] and job["properties"]["title"]["type"] == "string"
    _, listing = codex(lambda work, prompt: None)
    assert ci.ask_codex(listing) == {"handled": [{"id": A, "verdict": "kept", "note": "x"}], "brief": "Brief", "jobs": [{"title": "T"}]}


def test_codex_limit_is_passed_on_and_nothing_is_stored(codex, monkeypatch):
    content, listing = codex(lambda work, prompt: None)

    def limited(args, prompt, timeout):
        (Path(args[args.index("-C") + 1]) / "inbox-other.md").write_text("half\n", encoding="utf-8")
        return "x\nERROR: You've hit your usage limit. Try again at 15:56.\ntokens used\n"
    monkeypatch.setattr(ci, "run_codex", limited)
    with pytest.raises(RuntimeError, match="Codex: ERROR: You've hit your usage limit"):
        ci.ask_codex(listing)
    assert (content / "inbox-other.md").read_text(encoding="utf-8") == "old\n"


def test_the_scripts_are_started_in_their_folder(calls, monkeypatch):
    folders = []

    def run(cmd, timeout, **kw):
        folders.append(kw.get("cwd"))
        return SimpleNamespace(stdout=LISTING, stderr="", returncode=0)
    monkeypatch.setattr(ci, "run", run)
    monkeypatch.setattr(ci, "READER", "codex")
    monkeypatch.setattr(ci, "ask_codex", lambda *a: {"handled": [{"id": A, "note": "x"}], "brief": "Brief"})
    ci.work()
    assert len(folders) == 3 and all((f / "wa_inbox.py").exists() for f in folders)
