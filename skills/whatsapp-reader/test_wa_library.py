import wa_library as lib
import wa_inbox as inbox


def test_embedded_url_is_not_the_post():
    assert inbox.post_key("https://example.org/?target=https://x.com/i/status/42") != inbox.post_key("https://x.com/i/status/42")


def test_split_batch(tmp_path):
    db = lib.connect(tmp_path)
    a = {"id": "a", "ts": 100, "text": "https://instagram.com/reel/123"}
    b = dict(a, id="b", text="https://instagram.com/p/123?igsh=x")
    c = dict(a, id="c", text=a["text"] + " https://example.com")
    assert inbox.split_batch([a, b, c], tmp_path, db) == ([a, c], {"b": "a"})
    lib.save(db, a, tmp_path, dict(note="hook"))
    assert inbox.split_batch([b, c], tmp_path, db) == ([c], {"b": None})
    db.close()


def test_index(tmp_path):
    db = lib.connect(tmp_path)
    msg = {"id": "A", "ts": 100, "text": "https://www.instagram.com/p/A1/"}
    review = dict(note="Grok hooks", action="Edit the opening", project="Video")
    lib.save(db, msg, tmp_path, review)
    lib.save(db, dict(msg, text="https://instagram.com/reel/A1"), tmp_path, review)
    lib.save(db, dict(msg, text="https://example.org"), tmp_path, dict(review, verdict="skipped"))
    assert len(lib.lookup(db, 'Video "OR" Grok')) == 1
    assert db.execute("select count(*) from ideas").fetchone()[0] == 2
    lib.export(db, tmp_path)
    assert "opening" in (tmp_path / "Hooks.md").read_text(encoding="utf8")
    assert "example.org" not in (tmp_path / "Grok.md").read_text(encoding="utf8")
    db.close()


def test_history(tmp_path):
    (tmp_path / "done.txt").write_text("a")
    (tmp_path / "inbox-other.md").write_text("Try editing [ABC123456789]")
    db = lib.connect(tmp_path)
    msg = {"id": "a", "ts": 100, "text": "https://instagram.com/p/ABC123456789"}
    lib.backfill(db, [msg], tmp_path, tmp_path)
    assert lib.lookup(db, "editing")[0]["url"] == msg["text"]
    db.close()
