"""Five-minute quiet period for an explicitly enabled, owner-only WhatsApp Inbox."""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

READER = Path(__file__).resolve().with_name("claude_inbox.py")
HOME = Path(os.environ.get("LOCALAPPDATA", "")) / "hermes"
WA = HOME / "whatsapp"
PLUGIN = HOME / "hermes-agent/plugins/platforms/whatsapp/_inbox_watch.py"
QUIET = 300


def group_id():
    with urllib.request.urlopen("http://127.0.0.1:3000/groups", timeout=8) as response:
        groups = json.load(response)
    matches = [g for g in groups if g["name"].strip().casefold() == "inbox"]
    if len(matches) != 1 or matches[0]["size"] != 1 or not re.fullmatch(r"[0-9-]+@g\.us", matches[0]["id"]):
        raise ValueError("Expected one solo WhatsApp group named Inbox")
    return matches[0]["id"]


def messages(wa, chat):
    if not re.fullmatch(r"[0-9-]+@g\.us", chat):
        raise ValueError("Invalid Inbox group")
    with (wa / "store" / (chat + ".jsonl")).open(encoding="utf-8") as stream:
        for line in stream:
            try:
                m = json.loads(line)
            except json.JSONDecodeError:
                continue  # An append in progress will be seen on the next check.
            if m.get("chatId") == chat and m.get("fromMe") is True and re.fullmatch(r"[A-Za-z0-9_-]{1,128}", m.get("id") or ""):
                yield m


def initial(wa, chat, now):
    return {"chat": chat, "enabled": int(now), "seen": [m["id"] for m in messages(wa, chat)],
            "pending": [], "due": None, "last_run": None}


def advance(state, rows, done, now, launch):
    seen = set(state["seen"])
    for m in rows:
        if m["id"] in seen or m["ts"] < state["enabled"]:
            continue
        seen.add(m["id"])
        state["seen"].append(m["id"])
        state["pending"].append(m["id"])
        state["due"] = now + QUIET
    state["pending"] = [x for x in state["pending"] if x not in done]
    if not state["pending"]:
        state["due"] = None
    elif now >= state["due"]:
        batch = state["pending"][:40]
        if launch(batch):
            state["last_run"] = now
            state["pending"] = state["pending"][len(batch):]
            state["due"] = now + 30 if state["pending"] else None


def write(path, text):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def launch(ids, chat):
    import msvcrt
    if group_id() != chat or not READER.is_file():
        raise RuntimeError("Inbox changed or reader missing")
    if not (WA / "inbox/auto.json").exists():
        return False
    # Never pass post text or URLs to a shell. The worker takes its own lock as well.
    with (WA / "claude-inbox.lock").open("a+") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return False
    with (WA / "claude-inbox.log").open("a", encoding="utf-8") as log:
        proc = subprocess.Popen([sys.executable, str(READER), "work"], cwd=READER.parent,
                                env={**os.environ, "HERMES_AUTO_IDS": json.dumps(ids)},
                                stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP)
    try:
        return proc.wait(timeout=5) != 75  # A manual read won the lock after our probe.
    except subprocess.TimeoutExpired:
        return True


def tick(wa, port):
    if port != 3000 or wa.resolve() != WA.resolve():
        return
    path = wa / "inbox/auto.json"
    if not path.exists():
        return
    before = path.read_text(encoding="utf-8")
    state = json.loads(before)
    chat = state["chat"]
    if not re.fullmatch(r"[0-9-]+@g\.us", chat):
        raise ValueError("Invalid Inbox group")
    stat = (wa / "store" / (chat + ".jsonl")).stat()
    changed = [stat.st_size, stat.st_mtime_ns]
    if state.get("changed") == changed and (state["due"] is None or time.time() < state["due"]):
        return
    state["changed"] = changed
    done = path.with_name("done.txt")
    completed = set(done.read_text(encoding="utf-8").split()) if done.exists() else set()
    advance(state, messages(wa, state["chat"]), completed, time.time(),
            lambda ids: launch(ids, state["chat"]))
    after = json.dumps(state)
    if before != after and path.exists():
        write(path, after)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["enable", "disable", "status"])
    action = parser.parse_args().action
    path = WA / "inbox/auto.json"
    if action == "enable":
        chat = group_id()
        if not READER.is_file() or not PLUGIN.with_name("adapter.py").is_file():
            raise SystemExit("Run from the repository on the Hermes computer")
        if path.exists() and json.loads(path.read_text(encoding="utf-8"))["chat"] != chat:
            raise SystemExit("Inbox changed. Disable the old watcher first.")
        source = Path(__file__).read_text(encoding="utf-8")
        source = source.split("def main():")[0]
        write(PLUGIN, source + f"\nREADER = Path({str(READER)!r})\n")
        if not path.exists():
            path.parent.mkdir(exist_ok=True)
            write(path, json.dumps(initial(WA, chat, time.time())))
    elif action == "disable":
        path.unlink(missing_ok=True)
    if path.exists():
        state = json.loads(path.read_text(encoding="utf-8"))
        print("Auto Inbox enabled. Pending:", len(state["pending"]), "Last launch:", state["last_run"])
    else:
        print("Auto Inbox disabled.")


if __name__ == "__main__":
    main()
