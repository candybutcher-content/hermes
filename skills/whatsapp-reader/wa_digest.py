import json
import sys
import time
from pathlib import Path

import wa_read


def digest(lines, now):
    week = [n for n in map(json.loads, lines) if now - n["ts"] < 7 * 86400]
    if not week:
        return ""
    best = [n["note"] for n in week if n["best"]]
    out = [f"Your inbox this week: {len(week)} saved", ""] + [f"- {n['note']}" for n in week]
    return "\n".join(out + (["", f"Make next: {best[-1]}"] if best else []))


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    f = wa_read.HERMES / "inbox" / "notes.jsonl"
    print(digest(f.read_text(encoding="utf-8").splitlines() if f.exists() else [], time.time()))
