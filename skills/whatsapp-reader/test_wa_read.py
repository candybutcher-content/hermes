import io
import json
import tempfile
from pathlib import Path

import wa_read


def test_read_dedupes_sorts_and_finds_by_name_and_phone(capsys):
    with tempfile.TemporaryDirectory() as d:
        store, session = Path(d, "store"), Path(d, "session")
        store.mkdir(); session.mkdir()
        cid = "100000000000001@lid"
        (session / "lid-mapping-100000000000001_reverse.json").write_text('"910000000001"')
        rows = [
            {"id": "b", "ts": 200, "chatId": cid, "sender": cid, "fromMe": False, "name": "Rahul", "text": "second"},
            {"id": "a", "ts": 100, "chatId": cid, "sender": "me", "fromMe": True, "name": "me", "text": "first"},
            {"id": "b", "ts": 200, "chatId": cid, "sender": cid, "fromMe": False, "name": "Rahul", "text": "second"},
        ]
        (store / f"{cid}.jsonl").write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")

        assert wa_read.main(["--store", str(store), "--session", str(session), "read", "rahul"]) == 0
        out = capsys.readouterr().out.splitlines()
        assert out[0] == "Rahul (2 of 2 messages)"
        assert out[1].endswith("me: first") and out[2].endswith("Rahul: second")

        assert wa_read.main(["--store", str(store), "--session", str(session), "read", "+910000000001", "--last", "1"]) == 0
        assert capsys.readouterr().out.splitlines()[1].endswith("Rahul: second")

        assert wa_read.main(["--store", str(store), "--session", str(session), "read", "nobody"]) == 1


def replies(monkeypatch, *items):
    items = list(items)

    def urlopen(*args, **kwargs):
        item = items.pop(0)
        if isinstance(item, Exception):
            raise item
        return io.BytesIO(json.dumps({"name": item}).encode())

    monkeypatch.setattr(wa_read.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(wa_read.time, "sleep", lambda s: None)


def test_group_name_survives_a_lost_connection_and_a_reconnect(monkeypatch):
    replies(monkeypatch, TimeoutError(), "123", "Inbox")
    assert wa_read.group_name("123@g.us") == "Inbox"


def test_group_name_reports_a_failed_lookup(monkeypatch, capsys):
    replies(monkeypatch, *[OSError()] * 4)
    assert wa_read.group_name("123@g.us") == ""
    assert "Could not look up" in capsys.readouterr().err
