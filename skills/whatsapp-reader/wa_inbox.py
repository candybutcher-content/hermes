# /// script
# requires-python = ">=3.11"
# dependencies = ["yt-dlp", "faster-whisper", "av<19", "openpyxl", "rapidocr", "onnxruntime"]
# ///
import argparse
import json
import math
import os
from contextlib import closing
import re
import sys
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import wa_read
import wa_tracker
import wa_library
import wa_extract

URL_RE = re.compile(r"https?://\S+")
POST_RE = re.compile(r"(instagram)\.com/(?:[\w.]+/)?(?:p|reels?|tv)/([\w-]+)|(threads)\.(?:com|net)/@[\w.]+/post/([\w-]+)"
                     r"|(youtu)(?:\.be/|be\.com/(?:shorts/|live/|watch\?(?:\S*&)?v=))([\w-]+)"
                     r"|\b(?:x|twitter)\.com/\w+/(status)/(\d+)|(linkedin)\.com/\S*?(?:share|activity|ugcPost)[-:](\d+)")
SHARE_RE = re.compile(r"(?:instagram|threads)\.(?:com|net)/share/")
TRACKING = re.compile(r"utm_\w+|fbclid|gclid|igsh|si|rcm")
LISTS = ["inbox-other.md", "inbox-skipped.md", "projects.md", "inbox-projects/*.md", "reel-studio/reels/ideas.md",
         "reel-studio/auto-reels/*.md", "reel-studio/shared/**/*.md", "reel-studio/youtube/*.md"]
COMMON = set("about also back been best claude code comment day does don't each even every find first follow for free from get give "
             "good have here http https i'll into it's just know like link look made make makes more most much need nothing one only "
             "open other over people picture post read reel same send share slides some take than that their them then there these "
             "they thing things this time tool tools turn used user using video videos want what when where which will with without "
             "work would you're your".split())
ALIKE = 0.15  # In the 60 posts of December 2026 the two real repeats scored 0.20 and 0.27, and three related pairs 0.15 to 0.19.
MIN_WORDS = 8
PICTURES = {".jpg", ".jpeg", ".png", ".webp"}
ADDRESS = re.compile(r"(?:https?://)?(?:[\w-]+\.)+[a-z]{2,}(?:/[^\s)\]>,|`\"]*)?", re.I)
AUDIO = {".ogg", ".opus", ".mpeg", ".mp3", ".mp4a", ".m4a", ".aac", ".wav"}


def link_file(m, i, out):
    return out / f"{datetime.fromtimestamp(m['ts']):%Y%m%d}-{m['id']}-{i}.md"


def resolve(url):
    if urllib.parse.urlsplit(url).hostname in {"instagram.com", "www.instagram.com", "threads.net", "www.threads.net"} and SHARE_RE.search(url):
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                return r.geturl()
        except OSError:
            pass
    return url


def post_key(url):
    u = urllib.parse.urlsplit(url)
    host = (u.hostname or "").lower().removeprefix("www.").removeprefix("mobile.")
    if m := POST_RE.match(host + u.path + ("?" + u.query if host == "youtube.com" else "")):
        return ":".join(g for g in m.groups() if g)
    query = [(k, v) for k, v in urllib.parse.parse_qsl(u.query, keep_blank_values=True) if not TRACKING.fullmatch(k)]
    return u.netloc.lower().removeprefix("www.") + u.path.rstrip("/") + "?" + urllib.parse.urlencode(query)


def repeats(msgs, finished, out):
    first, found = {}, {}
    for m in sorted(msgs, key=lambda m: (m["id"] not in finished, m["ts"])):
        for i, url in enumerate(URL_RE.findall(m["text"])):
            f = link_file(m, i, out)
            saved = re.search(r"^- url: (\S+)", f.read_text(encoding="utf-8"), re.M) if f.exists() else None
            key = post_key(saved[1] if saved else resolve(url))
            if key not in first:
                first[key] = m, f
            elif m["id"] not in finished:
                found[m["id"], i] = first[key]
    return found


def words(text):
    text = re.sub(r"\S*[\\/]slides[\\/]\S*|https?://\S+|#\w+", " ", text.lower())
    return Counter(w for w in re.findall(r"[^\W\d_][\w'-]{3,}", text) if w not in COMMON)


def read_pictures(msgs, out):
    """Save the text inside every slide and shared picture once, so that the duplicate check can see it."""
    todo = [(f, f.with_suffix(".txt")) for f in sorted((out / "slides").glob("*.jpg"))]
    todo += [(f, out / f"picture-{m['id']}.txt") for m in msgs if (f := media_file(m, out)) and f.suffix in PICTURES]
    todo = [(f, t) for f, t in todo if not t.exists()]
    if not todo:
        return
    from rapidocr import RapidOCR
    engine = RapidOCR(params={"Global.log_level": "error"})
    for f, t in todo:
        try:
            text = " ".join(engine(str(f)).txts or [])
        except Exception as e:  # One broken picture must not stop the read.
            print(f"no text read from {f.name}: {e}")
            continue
        t.write_text(text, encoding="utf-8")
    print(f"read the text of {len(todo)} pictures")


def saved_text(m, out):
    """What a message says: its own text, voice note and picture, and the title, caption, transcript and slides of its links."""
    parts = [URL_RE.sub(" ", m["text"])]
    files = [out / f"voice-{m['id']}.txt", out / f"picture-{m['id']}.txt"] + [link_file(m, i, out) for i, _ in enumerate(URL_RE.findall(m["text"]))]
    for f in files:
        if f.exists():
            head, _, body = f.read_text(encoding="utf-8").partition("## Caption")
            slides = [out / "slides" / f"{name}.txt" for name in re.findall(r"slides[\\/]([\w-]+)\.jpg", body)]
            parts += [s.read_text(encoding="utf-8") for s in slides if s.exists()]
            parts.append(head.split("\n")[0] + "\n" + body.replace("## Transcript", " ").replace("Not a video; open the url to read it.", " "))
    return "\n".join(parts)


def filed(content):
    """Every entry already in the idea lists of the content folder, as (where, text)."""
    for f in sorted({f for pattern in LISTS for f in content.glob(pattern)}):
        for entry in re.split(r"\n(?=- \*\*|#+ )", f.read_text(encoding="utf-8", errors="replace")):
            yield f"{f.relative_to(content).as_posix()}: {' '.join(entry.split())[:90]}", entry
    yield from wa_tracker.rows(content / wa_tracker.BOOK)


def alike(msgs, out, content, finished=()):
    """For each open message, the older messages and filed entries that talk about the same thing, closest first."""
    texts = {m["id"]: saved_text(m, out) for m in msgs}
    order = {m["id"]: (m["id"] not in finished, m["ts"]) for m in msgs}
    docs = [(m["id"], f"shared {datetime.fromtimestamp(m['ts']):%Y-%m-%d}: {note_for(m['id'], out)}" if m["id"] in finished
             else f"{m['id']} in this list", texts[m["id"]]) for m in msgs]
    docs += [(None, where, text) for where, text in filed(content)]
    docs = [(i, where, c) for i, where, text in docs if len(c := words(text)) >= MIN_WORDS]
    seen_in = Counter(w for _, _, c in docs for w in c)
    vectors = []
    for i, where, c in docs:
        v = {w: (1 + math.log(n)) * math.log(len(docs) / seen_in[w]) for w, n in c.items()}
        size = math.sqrt(sum(x * x for x in v.values())) or 1
        vectors.append((i, where, {w: x / size for w, x in v.items()}))
    found = {}
    for i, _, v in vectors:
        if i is None or i in finished:
            continue
        hits = [(sum(x * other.get(w, 0) for w, x in v.items()), where) for j, where, other in vectors
                if j is None or order[j] < order[i]]
        found[i] = sorted((h for h in hits if h[0] >= ALIKE), reverse=True)[:3]
    return found


def pending(msgs, out, skip=()):
    for m in msgs:
        for i, url in enumerate(URL_RE.findall(m["text"])):
            f = link_file(m, i, out)
            if (m["id"], i) not in skip and not f.exists():
                yield f.name, m, url


def media_file(m, out):
    return next((out / "media").glob(f"{m['id']}.*"), None)


def voice_notes(msgs, out):
    for m in msgs:
        f = media_file(m, out)
        is_audio = f and (f.suffix in AUDIO or m["text"] == "[audio]")
        if is_audio and not (out / f"voice-{m['id']}.txt").exists():
            yield m, f


def done_ids(out):
    f = out / "done.txt"
    return set(f.read_text(encoding="utf-8").split()) if f.exists() else set()


def not_stored(m, out, content):
    """Links of a message that no list and no workbook row mentions. Empty when there are no lists to check."""
    if not (content / "inbox-other.md").exists():
        return []
    text = "\n".join(entry for _, entry in filed(content))
    stored = {post_key(a if "://" in a else f"https://{a}") for a in (x.rstrip(".;:") for x in ADDRESS.findall(text))}
    lost = []
    for i, url in enumerate(URL_RE.findall(m["text"])):
        f = link_file(m, i, out)
        saved = re.search(r"^- url: (\S+)", f.read_text(encoding="utf-8"), re.M) if f.exists() else None
        key = post_key(saved[1] if saved else resolve(url))
        # The hook lists name a post by its bare id, such as [DhYMIaRut4v].
        if key not in stored and not (":" in key and re.search(rf"\b{re.escape(key.split(':')[-1])}\b", text)):
            lost.append(url)
    return lost


def mark_done(msgs, ids, out, note=None, best=False, content=None, review=None):
    known = {m["id"]: m for m in msgs}
    missing = [i for i in ids if i not in known]
    if missing:
        print(f"Not in the inbox: {', '.join(missing)}. Nothing marked.")
        return 1
    lost = [f"{i}: {url}" for i in ids if content for url in not_stored(known[i], out, content)]
    if review and content:
        folder = content / "inbox-library"
        with closing(wa_library.connect(folder)) as db:
            if review.get("verdict") == "repeat":
                if all(known_source(db, s) for i in ids for s in wa_library.sources(known[i], out)):
                    lost = []
            if not lost:
                for i in ids:
                    wa_library.save(db, known[i], out, review)
                wa_library.export(db, folder)
    if lost:
        print("NOT marked, because these links are in no list and no workbook row. Write the link into the entry, or into "
              "inbox-skipped.md with the reason:\n" + "\n".join(lost))
        return 1
    done = done_ids(out)
    out.mkdir(parents=True, exist_ok=True)
    if note:
        with (out / "notes.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.time(), "ids": ids, "note": note, "best": best}, ensure_ascii=False) + "\n")
    for i in ids:
        if i not in done:
            with (out / "done.txt").open("a", encoding="utf-8") as f:
                f.write(i + "\n")
        body = {k: known[i][k] for k in ("chatId", "id", "sender")}
        req = urllib.request.Request(f"{wa_read.BRIDGE}/react", json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            urllib.request.urlopen(req, timeout=30).close()
            print(f"done {i}, ticked in WhatsApp")
        except urllib.error.HTTPError as e:
            print(f"done {i}, but no tick: {e.read().decode(errors='replace')}")
        except OSError as e:
            print(f"done {i}, but no tick: {e}")
    return 0


def note_for(msg_id, out):
    f = out / "notes.jsonl"
    rows = map(json.loads, f.read_text(encoding="utf-8").splitlines()) if f.exists() else []
    return next((r["note"] for r in rows if msg_id in r.get("ids", [])), "no note")


def report(msgs, out, seen=None, finished=(), near=None):
    for m in msgs:
        text = " ".join(m["text"].splitlines())
        print(f"\n{m['id']} | {datetime.fromtimestamp(m['ts']):%Y-%m-%d %H:%M}\n  {text}")
        voice, media = out / f"voice-{m['id']}.txt", media_file(m, out)
        if voice.exists():
            print("  voice note:", " ".join(voice.read_text(encoding="utf-8").splitlines()))
        elif media:
            print(f"  file: {media}")
        for i, _ in enumerate(URL_RE.findall(m["text"])):
            if seen and (m["id"], i) in seen:
                old, f = seen[m["id"], i]
                if old["id"] in finished:
                    print(f"  link {i}: already read, shared {datetime.fromtimestamp(old['ts']):%Y-%m-%d}: {note_for(old['id'], out)} | {f if f.exists() else 'no saved file'}")
                else:
                    print(f"  link {i}: same post as {old['id']} in this list")
                continue
            f = link_file(m, i, out)
            print(f"  link {i}: {f if f.exists() else 'not fetched, open it in the browser'}")
        for score, where in (near or {}).get(m["id"], []):
            print(f"  maybe seen before ({score:.0%} alike): {where}")


def save_slide(entry, path):
    if entry.get("formats"):
        # Text on video slides animates in, so the last second shows the finished slide.
        src = max(entry["formats"], key=lambda f: (f.get("vcodec") != "none", f.get("height") or 0))["url"]
        cmd = ["ffmpeg", "-v", "error", "-y", "-sseof", "-1", "-i", src, "-frames:v", "1", str(path)]
        subprocess.run(cmd, check=True, timeout=60)
    else:
        with urllib.request.urlopen(entry["thumbnails"][-1]["url"], timeout=30) as resp:
            path.write_bytes(resp.read())


def fetch_slides(info, out):
    entries = list(info.get("entries") or [info])
    folder = out / "slides"
    folder.mkdir(parents=True, exist_ok=True)
    paths = [folder / f"{info['id']}-{i:02}.jpg" for i in range(1, len(entries) + 1)]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(save_slide, entries, paths))
    return "Slides, open each picture:\n" + "\n".join(map(str, paths))


def fetch(url, model, out):
    import yt_dlp
    if "instagram.com" in url:
        opts = {"quiet": True, "no_warnings": True, "ignore_no_formats_error": True, "socket_timeout": 20}
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(url, download=False)
        if info.get("entries") or not info.get("formats"):
            return info, "-", fetch_slides(info, out)
    with tempfile.TemporaryDirectory() as d:
        opts = {"format": "bestaudio/best", "outtmpl": f"{d}/media.%(ext)s", "quiet": True, "no_warnings": True, "noprogress": True}
        with yt_dlp.YoutubeDL(opts) as y:
            info = y.extract_info(url, download=True)
            path = y.prepare_filename(info)
        segments, meta = model().transcribe(path, vad_filter=True)
        text = " ".join(s.text.strip() for s in segments)
    return info, meta.language, text


def render(m, url, info, lang, text):
    return "\n".join([
        f"# {info.get('title') or url}",
        "",
        f"- url: {url}",
        f"- shared: {datetime.fromtimestamp(m['ts']):%Y-%m-%d %H:%M}",
        f"- note: {URL_RE.sub('', m['text']).strip() or '-'}",
        f"- creator: {info.get('uploader') or info.get('channel') or '-'}",
        f"- duration: {info.get('duration') or '-'}s",
        f"- language: {lang}",
        "",
        "## Caption",
        "",
        info.get("description") or "-",
        "",
        "## Transcript",
        "",
        text or ("-" if info else "Not a video; open the url to read it."),
        "",
    ])


def known_source(db, source):
    key, _, _, digest = source
    return db.execute("""SELECT source FROM ideas WHERE verdict != 'unclassified'
                       AND (source=? OR (digest=? AND digest!='')) LIMIT 1""", (key, digest)).fetchone()


def split_batch(msgs, out, db):
    """Only collapse a bare single URL. Preserve user annotations and mixed messages."""
    fresh, copies, first = [], {}, {}
    for m in msgs:
        if not URL_RE.fullmatch(m["text"].strip()) or media_file(m, out):
            fresh.append(m)
            continue
        source = next(wa_library.sources(m, out))
        key, _, _, digest = source
        if known_source(db, source):
            copies[m["id"]] = None
        elif key in first or digest and digest in first:
            copies[m["id"]] = first.get(key) or first[digest]
        else:
            first[key] = m["id"]
            if digest:
                first[digest] = m["id"]
            fresh.append(m)
    return fresh, copies


def fetch_all(todo, voices, out, model_name):
    from functools import lru_cache
    from yt_dlp.utils import DownloadError

    @lru_cache
    def model():
        from faster_whisper import WhisperModel
        return WhisperModel(model_name, device="cpu", compute_type="int8")
    out.mkdir(parents=True, exist_ok=True)
    for m, path in voices:
        segments, _ = model().transcribe(str(path), vad_filter=True)
        text = " ".join(s.text.strip() for s in segments) or "(no speech heard)"
        (out / f"voice-{m['id']}.txt").write_text(text, encoding="utf-8")
    for name, m, url in todo:
        url = resolve(url)
        try:
            domain = ".".join((urllib.parse.urlsplit(url).hostname or "").split(".")[-2:])
            if domain in {"instagram.com", "youtube.com", "youtu.be"}:
                info, lang, text = fetch(url, model, out)
            elif text := wa_extract.extract(url):
                info, lang = {"title": "Public post"}, "-"
            else:
                continue
        except DownloadError as e:
            if "Unsupported URL" not in str(e):
                print(f"failed {url}: {str(e).splitlines()[0][:160]}")
                continue
            info, lang, text = {}, "-", ""
        except (OSError, ValueError, KeyError, subprocess.SubprocessError):
            print(f"failed {name}: unavailable media")
            continue
        except MemoryError:  # A talk of an hour needs more than 1 GiB. It must not stop the other posts.
            print(f"failed {url}: the recording is too long for the memory of this computer")
            continue
        (out / name).write_text(render(m, url, info, lang, text), encoding="utf-8")
        print(f"saved {name}: {info.get('title') or url}")


def main(argv=None):
    p = argparse.ArgumentParser(description="Fetch links shared to the WhatsApp inbox group and list every message not marked done.")
    p.add_argument("--note", help="with --done: one line for the weekly digest")
    p.add_argument("--best", action="store_true", help="with --note: this is the idea to make next")
    p.add_argument("--done", nargs="+", metavar="ID", help="mark messages as handled and tick them in WhatsApp")
    p.add_argument("--chat", default="inbox", help="inbox group name, substring is enough")
    p.add_argument("--store", type=Path, default=wa_read.HERMES / "store")
    p.add_argument("--session", type=Path, default=wa_read.HERMES / "session")
    p.add_argument("--out", type=Path, default=wa_read.HERMES / "inbox")
    p.add_argument("--content", type=Path, default=Path(__file__).resolve().parents[3], help="folder that holds inbox-other.md")
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--model", default="small")
    p.add_argument("--batch", type=Path)
    p.add_argument("--review", action="store_true")
    a = p.parse_args(argv)

    hits = wa_read.find_chat(a.chat, a.store, a.session)
    if a.batch or a.review:
        hits = [h for h in hits if h[2].strip().casefold() == "inbox"]
    if len(hits) != 1:
        print(f"{len(hits)} saved chats match {a.chat!r}. Add the inbox group to the read list on the control page.")
        return 1
    msgs = wa_read.load(a.store / f"{hits[0][0]}.jsonl")
    if a.batch or a.review:
        msgs = [m for m in msgs if m.get("fromMe") is True and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", m["id"])]
    if a.done:
        review = json.load(sys.stdin) if a.review else None
        return mark_done(msgs, a.done, a.out, a.note, a.best, a.content, review)
    finished = done_ids(a.out)
    everything, msgs = msgs, [m for m in msgs if m["id"] not in finished]
    if a.batch:
        if "HERMES_AUTO_IDS" in os.environ:
            allowed = set(json.loads(os.environ["HERMES_AUTO_IDS"]))
            msgs = [m for m in msgs if m["id"] in allowed]
        everything = [m for m in everything if m["id"] in finished] + msgs
        with closing(wa_library.connect(a.content / "inbox-library")) as db:
            msgs, copies = split_batch(msgs, a.out, db)
        a.batch.write_text(json.dumps(copies), encoding="utf-8")
    if not msgs:
        print("Inbox: nothing new.")
        return 0
    seen = repeats(everything, finished, a.out)
    todo = list(pending(msgs, a.out, seen))
    voices = list(voice_notes(msgs, a.out))
    if todo or voices:
        fetch_all(todo[:a.limit], voices, a.out, a.model)
    if a.batch:
        with closing(wa_library.connect(a.content / "inbox-library")) as db:
            msgs, more = split_batch(msgs, a.out, db)
        a.batch.write_text(json.dumps({**copies, **more}), encoding="utf-8")
    else:
        read_pictures(everything, a.out)
    report(msgs, a.out, seen, finished, alike(everything, a.out, a.content, finished))
    left = len(todo) - min(len(todo), a.limit)
    print(f"\n{left} links left. Run again to continue." if left else "\nDone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
