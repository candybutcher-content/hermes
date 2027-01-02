"""Exercise timer -> reader -> workbook -> index -> repeat without touching a real chat."""
import contextlib
import io
import json
from types import SimpleNamespace

import claude_inbox as ci
import inbox_watch as watch
import wa_inbox as reader
import wa_library as library
import wa_tracker as tracker


def test_quiet_batch_and_resend(tmp_path, monkeypatch):
    wa = tmp_path / "whatsapp"
    out = wa / "inbox"
    store = wa / "store"
    store.mkdir(parents=True)
    out.mkdir()
    chat = "23@g.us"
    rows = store / (chat + ".jsonl")
    rows.write_text("")
    state = watch.initial(wa, chat, 0)
    (tmp_path / "inbox-other.md").write_text("# Saved")
    url = "https://example.org/contest"
    sent, ticks, reviews = [], [], []
    monkeypatch.setattr(ci, "send", sent.append)
    monkeypatch.setattr(ci, "LOCK", wa / "lock")
    monkeypatch.setattr(ci.time, "sleep", lambda _: None)
    monkeypatch.setattr(reader.wa_read, "find_chat", lambda *a: [(chat, "", "Inbox")])
    monkeypatch.setattr(reader.urllib.request, "urlopen", lambda req, **kw: ticks.append(json.loads(req.data)["id"]) or io.BytesIO())

    def run(cmd, timeout, **kw):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            if "wa_tracker.py" in cmd:
                result = tracker.main(["-", "--book", str(tmp_path / tracker.BOOK)], io.StringIO(kw["input"]))
            else:
                with monkeypatch.context() as mp:
                    mp.setattr(reader.sys, "stdin", io.StringIO(kw.get("input", "")))
                    result = reader.main(cmd[3:] + ["--store", str(store), "--out", str(out), "--content", str(tmp_path)])
        return SimpleNamespace(stdout=buf.getvalue(), stderr="", returncode=result)

    def ask(listing):
        reviews.append(listing)
        assert "foreign" not in listing and "history" not in listing
        return dict(brief="Check the contest", handled=[dict(id="First_a", verdict="kept", note="Hackathon",
                    action="Review the theme", project="Robotics")],
                    hackathons=[dict(name="Test contest", link=url)])

    def launch(ids):
        monkeypatch.setenv("HERMES_AUTO_IDS", json.dumps(ids))
        return ci.work() is not False

    monkeypatch.setattr(ci, "run", run)
    monkeypatch.setattr(ci, "ask", ask)
    messages = []
    for n, mid in enumerate(("history", "foreign", "First_a", "Second-b")):
        m = dict(id=mid, chatId=chat, sender="me", fromMe=mid != "foreign", ts=1 + n * 400,
                 text=url + ("?utm_source=share" if n == 3 else ""))
        with rows.open("a") as f:
            f.write(json.dumps(m) + "\n")
        if n < 2:
            continue
        if n == 2:
            reader.link_file(m, 0, out).write_text("## Caption\nCompetition\n## Transcript\nBuild robots")
        messages.append(m)
        watch.advance(state, messages, reader.done_ids(out), m["ts"], launch)
        watch.advance(state, messages, reader.done_ids(out), m["ts"] + 300, launch)
    assert len(reviews) == 1
    assert ticks == ["First_a", "Second-b"]
    assert len(sent) == 2 and "repeat" in sent[1]
    assert len(list(tracker.rows(tmp_path / tracker.BOOK))) == 1
    with contextlib.closing(library.connect(tmp_path / "inbox-library")) as db:
        assert library.lookup(db, "Robotics")[0]["url"] == url
