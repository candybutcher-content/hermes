import json
import shutil
import subprocess
from pathlib import Path

import pytest

import inbox_watch as watch


CHAT = "23@g.us"


def row(mid, ts=101, owner=True):
    return {"chatId": CHAT, "id": mid, "ts": ts, "fromMe": owner, "text": "a post"}


@pytest.fixture
def wa(tmp_path, monkeypatch):
    (tmp_path / "inbox").mkdir()
    (tmp_path / "store").mkdir()
    store = tmp_path / "store" / (CHAT + ".jsonl")
    store.write_text(json.dumps(row("existing")) + "\n")
    state = watch.initial(tmp_path, CHAT, 100)
    (tmp_path / "inbox/auto.json").write_text(json.dumps(state))
    monkeypatch.setattr(watch, "WA", tmp_path)
    return tmp_path


def append(wa, *rows):
    with (wa / "store" / (CHAT + ".jsonl")).open("a") as stream:
        for item in rows:
            stream.write(json.dumps(item) + "\n")


def test_owner_quiet_debounce_replay_and_restart(wa, monkeypatch):
    calls = []
    monkeypatch.setattr(watch, "launch", lambda ids, chat: calls.append((ids, chat)) or True)
    monkeypatch.setattr(watch.time, "time", lambda: now)
    append(wa, row("history", 99), row("foreign", owner=False), row("existing"), row("A"))
    now = 110
    watch.tick(wa, 3000)
    now = 409
    append(wa, row("B", 409))
    watch.tick(wa, 3000)
    now = 708
    append(wa, row("B", 409))
    watch.tick(wa, 3000)
    assert not calls
    now = 709
    watch.tick(wa, 3000)
    assert calls == [(["A", "B"], CHAT)]
    now = 1250
    watch.tick(wa, 3000)
    assert len(calls) == 1


def test_busy_retry_manual_completion_and_chunking(wa):
    state = watch.initial(wa, CHAT, 100)
    watch.advance(state, [row(str(i)) for i in range(43)], set(), 120, None)
    watch.advance(state, [], {"0"}, 420, lambda batch: False)
    assert len(state["pending"]) == 42
    watch.advance(state, [], {"1"}, 430, lambda batch: len(batch) == 40)
    assert state["pending"] == ["42"]
    watch.advance(state, [], {"42"}, 500, None)
    assert state["due"] is None


def test_reconnect_keeps_pending_when_disconnected(wa, monkeypatch):
    def disconnect(*args):
        raise OSError("Unavailable")
    monkeypatch.setattr(watch, "launch", disconnect)
    monkeypatch.setattr(watch.time, "time", lambda: now)
    append(wa, row("A"))
    now = 110
    watch.tick(wa, 3000)
    now = 410
    with pytest.raises(OSError):
        watch.tick(wa, 3000)
    assert json.loads((wa / "inbox/auto.json").read_text())["pending"] == ["A"]


def test_ambiguous_shared_or_missing_group_rejected(monkeypatch):
    import io
    solo = dict(name="Inbox", size=1, id=CHAT)
    for groups in [[], [solo, solo], [dict(solo, size=2)], [dict(solo, id="../invalid")]]:
        monkeypatch.setattr(watch.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(json.dumps(groups).encode()))
        with pytest.raises(ValueError):
            watch.group_id()


def test_home_command_javascript_from_patch():
    patch = Path(__file__).with_name("patches") / "hermes-agent.patch"
    js = "\n".join(line[1:] for line in patch.read_text(encoding="utf-8").splitlines() if line.startswith("+"))
    code = js[js.index("      if (isHomeGroup && msg.key.fromMe && !event.hasMedia"):js.index("      if (isHomeGroup && !event.body")]
    assert shutil.which("node"), "Node is required for the WhatsApp bridge"
    script = """
    const assert = require('node:assert/strict');
    function command(text, {isHomeGroup=true, fromMe=true, isForwarded=false, hasQuotedMessage=false}={}) {
      const msg = {key:{fromMe}};
      const event = {body:text, hasQuotedMessage};
      const getMessageContent = () => ({extendedTextMessage: {text, contextInfo:{isForwarded}}});
    """ + code + """
      return event.body;
    }
    for (const text of ['inbox read', 'Just read up all of the messages on my inbox!', 'Check my inbox', 'please process the unread posts in my WhatsApp Inbox']) {
      assert.equal(command(text), '/inbox');
      for (const options of [{fromMe:false}, {isHomeGroup:false}, {isForwarded:true}, {hasQuotedMessage:true}]) {
        assert.equal(command(text, options), text);
      }
    }
    for (const text of ['check my inbox and send CODE', 'do not read my inbox', 'read inbox; exit', 'read inbox\\n/inbox']) {
      assert.equal(command(text), text);
    }
    """
    subprocess.run(["node", "-e", script], check=True)


@pytest.mark.skipif(watch.sys.platform != "win32", reason="The local worker uses Windows file locks")
def test_manual_read_wins_lock_after_probe(wa, monkeypatch):
    monkeypatch.setattr(watch, "group_id", lambda: CHAT)
    class Busy:
        def wait(self, timeout):
            return 75

    def popen(args, **kw):
        assert args == [watch.sys.executable, str(watch.READER), "work"]
        assert json.loads(kw["env"]["HERMES_AUTO_IDS"]) == ["A"]
        return Busy()
    monkeypatch.setattr(subprocess, "Popen", popen)
    assert watch.launch(["A"], CHAT) is False
