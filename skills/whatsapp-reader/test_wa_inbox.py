import json
from datetime import datetime
from pathlib import Path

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
