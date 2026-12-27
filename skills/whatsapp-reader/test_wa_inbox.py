import json
from datetime import datetime
from pathlib import Path

import pytest
import wa_digest
import wa_inbox


def test_pending_finds_each_link_and_skips_saved(tmp_path: Path):
    msgs = [
        {"id": "a", "ts": 100, "text": "watch https://www.instagram.com/reel/X1/ and https://example.com/post"},
        {"id": "b", "ts": 200, "text": "no link here"},
    ]
    day = datetime.fromtimestamp(100).strftime("%Y%m%d")
    (tmp_path / f"{day}-a-0.md").write_text("done")

    todo = list(wa_inbox.pending(msgs, tmp_path))

    assert [(n, u) for n, _, u in todo] == [(f"{day}-a-1.md", "https://example.com/post")]


def test_done_messages_are_recorded_even_when_the_bridge_is_off_and_not_listed_again(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(wa_inbox.wa_read, "BRIDGE", "http://127.0.0.1:1")
    monkeypatch.setattr(wa_inbox.wa_read, "find_chat", lambda *a: [("box",)])
    rows = [{"id": i, "ts": 100, "chatId": "box", "sender": "me", "text": f"note {i}"} for i in "ab"]
    (tmp_path / "box.jsonl").write_text("\n".join(map(json.dumps, rows)))
    args = ["--store", str(tmp_path), "--out", str(tmp_path / "out")]

    assert wa_inbox.main(args + ["--done", "zzz"]) == 1
    assert wa_inbox.main(args + ["--done", "a"]) == 0
    capsys.readouterr()
    wa_inbox.main(args)

    out = capsys.readouterr().out
    assert "note b" in out and "note a" not in out


def test_voice_notes_wait_for_a_transcript_and_pictures_are_listed_as_files(tmp_path, capsys):
    (tmp_path / "media").mkdir()
    for name in ("v.ogg", "p.jpeg"):
        (tmp_path / "media" / name).write_bytes(b"x")
    msgs = [{"id": "v", "ts": 1, "text": "[audio]"}, {"id": "p", "ts": 2, "text": "[image]"}]
    assert [m["id"] for m, _ in wa_inbox.voice_notes(msgs, tmp_path)] == ["v"]

    (tmp_path / "voice-v.txt").write_text("an idea")
    assert not list(wa_inbox.voice_notes(msgs, tmp_path))
    wa_inbox.report(msgs, tmp_path)
    out = capsys.readouterr().out
    assert "voice note: an idea" in out and "p.jpeg" in out


def test_digest_covers_one_week_and_names_the_latest_best_idea():
    rows = [{"ts": 0, "note": "old", "best": True}, {"ts": 900_000, "note": "new", "best": True}, {"ts": 900_001, "note": "other", "best": False}]
    text = wa_digest.digest(map(json.dumps, rows), 900_002)
    assert "2 saved" in text and "old" not in text and text.endswith("Make next: new")
    assert wa_digest.digest([], 900_002) == ""


def test_carousel_saves_one_numbered_picture_per_slide_in_order(tmp_path):
    src = tmp_path / "a.jpg"
    src.write_bytes(b"pic")
    entry = {"formats": [], "thumbnails": [{"url": "http://127.0.0.1:9/small"}, {"url": src.as_uri()}]}
    text = wa_inbox.fetch_slides({"id": "X", "entries": [entry, entry]}, tmp_path)
    assert (tmp_path / "slides" / "X-02.jpg").read_bytes() == b"pic"
    assert text.index("X-01.jpg") < text.index("X-02.jpg")


@pytest.mark.parametrize("a, b, same", [
    ("https://www.instagram.com/reel/X_1-a/?igsh=abc", "https://instagram.com/someone/p/X_1-a/?img_index=3", True),
    ("https://www.instagram.com/reel/X1/", "https://www.instagram.com/reel/x1/", False),
    ("https://youtu.be/abc?si=1", "https://www.youtube.com/watch?t=5&v=abc", True),
    ("https://www.threads.com/@a.b/post/T1?xmt=2", "https://threads.net/@a.b/post/T1", True),
    ("https://github.com/a/b/?utm_source=x", "https://github.com/a/b", True),
    ("https://news.site/item?id=1", "https://news.site/item?id=2", False),
])
def test_post_key_ignores_tracking_but_not_the_post(a, b, same):
    assert (wa_inbox.post_key(a) == wa_inbox.post_key(b)) is same


def test_a_post_shared_again_is_not_fetched_and_shows_the_old_note(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(wa_inbox, "resolve", lambda u: u.replace("/share/zz", "/p/X1/"))
    monkeypatch.setattr(wa_inbox.wa_read, "find_chat", lambda *a: [("box",)])
    monkeypatch.setattr(wa_inbox, "fetch_all", lambda todo, *a: fetched.extend(m["id"] for _, m, _ in todo))
    fetched = []
    texts = {"old": "https://www.instagram.com/reel/X1/?igsh=1", "again": "https://www.instagram.com/share/zz for my site",
             "new": "https://www.instagram.com/p/X2/", "twin": "https://www.instagram.com/reel/X2/"}
    rows = [{"id": i, "ts": 100 + n, "chatId": "box", "sender": "me", "text": t} for n, (i, t) in enumerate(texts.items())]
    (tmp_path / "box.jsonl").write_text("\n".join(map(json.dumps, rows)))
    out = tmp_path / "out"
    out.mkdir()
    (out / "done.txt").write_text("old\n")
    (out / "notes.jsonl").write_text(json.dumps({"ts": 1, "ids": ["old"], "note": "flower, kept the hook", "best": False}) + "\n")

    wa_inbox.main(["--store", str(tmp_path), "--out", str(out)])

    text = capsys.readouterr().out
    assert fetched == ["new"]
    assert "for my site" in text and "already read" in text and "flower, kept the hook" in text
    assert "same post as new" in text
