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
