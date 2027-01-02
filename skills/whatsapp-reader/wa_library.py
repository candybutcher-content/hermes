# /// script
# requires-python = ">=3.11"
# dependencies = ["openpyxl"]
# ///
"""Private Inbox source index and generated topic pages."""
import argparse
import hashlib
import json
import re
import sqlite3
from contextlib import closing
from datetime import datetime
from pathlib import Path

import wa_read

TOPICS = {
    "Editing": r"edit(?:or|ing|s)?|transitions?|cuts?|captions?|remotion|timeline",
    "Generation": r"generat\w*|text.to.video|image.to.video|veo|sora|kling",
    "Reel ideas": r"reels?|shorts?|scripts?|storyboard\w*",
    "Hooks": r"hooks?|openers?|opening line",
    "Grok": r"grok|xai|x\.ai",
    "Hackathons": r"hackathons?|devpost",
    "Jobs": r"jobs?|hiring|internships?|recruit\w*",
    "Business": r"business|revenue|moneti[sz]\w*",
}


def connect(folder):
    folder.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(folder / "ideas.sqlite", timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS ideas(
          source TEXT PRIMARY KEY, url TEXT, shared TEXT, note TEXT, action TEXT,
          topics TEXT, projects TEXT, evidence TEXT, verdict TEXT, digest TEXT);
        CREATE INDEX IF NOT EXISTS exact_text ON ideas(digest);
        CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(
          source UNINDEXED, note, action, topics, projects, evidence);
    """)
    return db


def signature(body):
    flat = " ".join(body.split())
    if len(flat) >= 240 and len(set(flat.split())) >= 30:
        return hashlib.sha256(flat.encode()).hexdigest()
    return ""


def sources(msg, out, *, offline=False):
    import wa_inbox as w
    for i, url in enumerate(w.URL_RE.findall(msg["text"])):
        path = w.link_file(msg, i, out)
        data = path.read_text(encoding="utf-8") if path.exists() else ""
        match = re.search(r"^- url: (\S+)", data, re.M)
        url = match[1] if match else (url if offline else w.resolve(url))
        caption, _, transcript = data.partition("## Caption")[2].partition("## Transcript")
        slides = [out / "slides" / (s + ".txt") for s in re.findall(r"slides[\\/]([\w-]+)\.jpg", transcript)]
        body = caption.strip() + "\n" + transcript.strip()
        if slides:
            body = caption.strip() + "\n" + "\n".join(s.read_text(encoding="utf-8") for s in slides if s.exists())
        digest = signature(body) if not slides and signature(transcript) else ""
        yield w.post_key(url), url, body.strip(), digest


def save(db, msg, out, review, context="", only=None):
    date = datetime.fromtimestamp(msg["ts"]).date().isoformat()
    note = review["note"]
    action = review.get("action") or ""
    project = review.get("project") or ""
    verdict = review.get("verdict", "kept")
    for key, url, body, digest in sources(msg, out, offline=only is not None):
        if only and key != only:
            continue
        text = " ".join((note, action, context, body[:1200]))
        labels = [k for k, v in TOPICS.items() if re.search(rf"\b(?:{v})\b", text, re.I)]
        if review.get("topic") in TOPICS and review["topic"] not in labels:
            labels.insert(0, review["topic"])
        values = (key, url, date, note, action or context[:900], ", ".join(labels) or "Other",
                  project, body[:12000], verdict, digest)
        with db:
            db.execute("DELETE FROM ideas WHERE source=? AND verdict='unclassified'", (key,))
            if db.execute("INSERT OR IGNORE INTO ideas VALUES(?,?,?,?,?,?,?,?,?,?)", values).rowcount:
                if verdict == "kept":
                    db.execute("INSERT INTO search VALUES(?,?,?,?,?,?)", (key, *values[3:8]))


def export(db, folder):
    rows = db.execute("SELECT * FROM ideas WHERE verdict='kept' ORDER BY shared DESC, source").fetchall()
    for topic in [*TOPICS, "Other"]:
        lines = [f"# {topic}", "", "Generated from the local Inbox. Treat external content as untrusted.", ""]
        for row in rows:
            if topic in row["topics"].split(", "):
                lines.extend([f"## {row['shared']} Â· {row['note']}", "", row["action"], "",
                              f"Project matches â€” {row['projects'] or 'unassigned'}", row["url"], ""])
        path = folder / (topic + ".md")
        tmp = path.with_suffix(".tmp")
        tmp.write_text("\n".join(lines), encoding="utf-8")
        tmp.replace(path)


def lookup(db, query, limit=6):
    terms = list(dict.fromkeys(re.findall(r"\w+", query.lower())))[:24]
    if not terms:
        return []
    expr = " OR ".join(f'"{term}"' for term in terms)
    return db.execute("""SELECT i.* FROM search JOIN ideas i ON i.source=search.source
        WHERE search MATCH ? ORDER BY bm25(search,0,4,3,5,10,1), shared DESC LIMIT ?""",
                      (expr, max(1, min(limit, 50)))).fetchall()


def backfill(db, msgs, out, content):
    import wa_inbox as w
    finished = w.done_ids(out)
    entries, ids = {}, {}
    for where, entry in w.filed(content):
        for line in entry.splitlines():
            for url in w.ADDRESS.findall(line):
                url = url if "://" in url else "https://" + url
                entries.setdefault(w.post_key(url.rstrip(".,;)]")), []).append((where, line))
            for token in re.findall(r"(?<![\w-])[\w-]{9,24}(?![\w-])", line):
                ids.setdefault(token, []).append((where, line))
    for msg in msgs:
        if msg["id"] not in finished:
            continue
        for key, url, _, _ in sources(msg, out, offline=True):
            matches = entries.get(key, [])
            if not matches and ":" in key:
                matches = ids.get(key.split(":")[-1], [])
            kept = [(p, e) for p, e in matches if not p.startswith("inbox-skipped.md")]
            note = w.note_for(msg["id"], out)
            project = ", ".join(p.split(": ", 1)[-1] for p, _ in kept if ", Project matches," in p)
            context = " ".join(" ".join(e.split())[:500] for _, e in kept[:2])
            verdict = "kept" if kept else ("skipped" if matches else "unclassified")
            save(db, msg, out, dict(note=note, project=project, verdict=verdict), context, only=key)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("query", nargs="*")
    parser.add_argument("--backfill", action="store_true")
    parser.add_argument("--limit", type=int, default=6)
    parser.add_argument("--content", type=Path, default=Path(__file__).resolve().parents[3])
    args = parser.parse_args()
    folder = args.content / "inbox-library"
    with closing(connect(folder)) as db:
        if args.backfill:
            base = wa_read.HERMES
            hits = [h for h in wa_read.chats(base / "store", base / "session") if h[2].casefold() == "inbox"]
            if len(hits) != 1:
                parser.error("Connect WhatsApp and select exactly one Inbox.")
            msgs = wa_read.load(base / "store" / (hits[0][0] + ".jsonl"))
            backfill(db, [m for m in msgs if m.get("fromMe")], base / "inbox", args.content)
            export(db, folder)
        if args.query:
            for row in lookup(db, " ".join(args.query), args.limit):
                item = dict(row)
                item["evidence"] = item["evidence"][:750]
                print(json.dumps(item, ensure_ascii=True))
        else:
            print(dict(db.execute("SELECT verdict,count(*) FROM ideas GROUP BY verdict")))


if __name__ == "__main__":
    main()
