# /// script
# requires-python = ">=3.11"
# dependencies = ["yt-dlp", "faster-whisper", "av<19"]
# ///
import argparse
import json
import re
import sys
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import wa_read

URL_RE = re.compile(r"https?://\S+")
POST_RE = re.compile(r"(instagram)\.com/(?:[\w.]+/)?(?:p|reels?|tv)/([\w-]+)|(threads)\.(?:com|net)/@[\w.]+/post/([\w-]+)"
                     r"|(youtu)(?:\.be/|be\.com/(?:shorts/|live/|watch\?(?:\S*&)?v=))([\w-]+)")
SHARE_RE = re.compile(r"(?:instagram|threads)\.(?:com|net)/share/")
TRACKING = re.compile(r"utm_\w+|fbclid|gclid|igsh|si")
AUDIO = {".ogg", ".opus", ".mpeg", ".mp3", ".mp4a", ".m4a", ".aac", ".wav"}


def link_file(m, i, out):
    return out / f"{datetime.fromtimestamp(m['ts']):%Y%m%d}-{m['id']}-{i}.md"


def resolve(url):
    if SHARE_RE.search(url):
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                return r.geturl()
        except OSError:
            pass
    return url


def post_key(url):
    if m := POST_RE.search(url):
        return ":".join(g for g in m.groups() if g)
    u = urllib.parse.urlsplit(url)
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


def mark_done(msgs, ids, out, note=None, best=False):
    known = {m["id"]: m for m in msgs}
    missing = [i for i in ids if i not in known]
    if missing:
        print(f"Not in the inbox: {', '.join(missing)}. Nothing marked.")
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


def report(msgs, out, seen=None, finished=()):
    for m in msgs:
        print(f"\n{m['id']} | {datetime.fromtimestamp(m['ts']):%Y-%m-%d %H:%M}\n  {m['text']}")
        voice, media = out / f"voice-{m['id']}.txt", media_file(m, out)
        if voice.exists():
            print(f"  voice note: {voice.read_text(encoding='utf-8')}")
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
        segments, meta = model.transcribe(path, vad_filter=True)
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


def fetch_all(todo, voices, out, model_name):
    from faster_whisper import WhisperModel
    from yt_dlp.utils import DownloadError
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    out.mkdir(parents=True, exist_ok=True)
    for m, path in voices:
        segments, _ = model.transcribe(str(path), vad_filter=True)
        text = " ".join(s.text.strip() for s in segments) or "(no speech heard)"
        (out / f"voice-{m['id']}.txt").write_text(text, encoding="utf-8")
    for name, m, url in todo:
        url = resolve(url)
        try:
            info, lang, text = fetch(url, model, out)
        except DownloadError as e:
            if "Unsupported URL" not in str(e):
                print(f"failed {url}: {str(e).splitlines()[0][:160]}")
                continue
            info, lang, text = {}, "-", ""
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
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--model", default="small")
    a = p.parse_args(argv)

    hits = wa_read.find_chat(a.chat, a.store, a.session)
    if len(hits) != 1:
        print(f"{len(hits)} saved chats match {a.chat!r}. Add the inbox group to the read list on the control page.")
        return 1
    msgs = wa_read.load(a.store / f"{hits[0][0]}.jsonl")
    if a.done:
        return mark_done(msgs, a.done, a.out, a.note, a.best)
    finished = done_ids(a.out)
    everything, msgs = msgs, [m for m in msgs if m["id"] not in finished]
    if not msgs:
        print("Inbox: nothing new.")
        return 0
    seen = repeats(everything, finished, a.out)
    todo = list(pending(msgs, a.out, seen))
    voices = list(voice_notes(msgs, a.out))
    if todo or voices:
        fetch_all(todo[:a.limit], voices, a.out, a.model)
    report(msgs, a.out, seen, finished)
    left = len(todo) - min(len(todo), a.limit)
    print(f"\n{left} links left. Run again to continue." if left else "\nDone.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
