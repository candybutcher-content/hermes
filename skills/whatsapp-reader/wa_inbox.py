# /// script
# requires-python = ">=3.11"
# dependencies = ["yt-dlp", "faster-whisper", "av<19"]
# ///
import argparse
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import wa_read

URL_RE = re.compile(r"https?://\S+")


def pending(msgs, out):
    for m in msgs:
        for i, url in enumerate(URL_RE.findall(m["text"])):
            name = f"{datetime.fromtimestamp(m['ts']):%Y%m%d}-{m['id']}-{i}.md"
            if not (out / name).exists():
                yield name, m, url


def fetch(url, model):
    import yt_dlp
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


def main(argv=None):
    p = argparse.ArgumentParser(description="Fetch and transcribe links shared to the WhatsApp inbox group.")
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
    todo = list(pending(wa_read.load(a.store / f"{hits[0][0]}.jsonl"), a.out))
    if not todo:
        print(f"Inbox: nothing new. Saved items are in {a.out}")
        return 0

    from faster_whisper import WhisperModel
    from yt_dlp.utils import DownloadError
    model = WhisperModel(a.model, device="cpu", compute_type="int8")
    a.out.mkdir(parents=True, exist_ok=True)
    for name, m, url in todo[:a.limit]:
        try:
            info, lang, text = fetch(url, model)
        except DownloadError as e:
            if "Unsupported URL" not in str(e):
                print(f"failed {url}: {str(e).splitlines()[0]}")
                continue
            info, lang, text = {}, "-", ""
        (a.out / name).write_text(render(m, url, info, lang, text), encoding="utf-8")
        print(f"saved {name}: {info.get('title') or url}")
    left = len(todo) - min(len(todo), a.limit)
    print(f"{left} left. Run again to continue." if left else f"Done. Saved items are in {a.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
