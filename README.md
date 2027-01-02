<img src="docs/banner.png" alt="Hermes turns WhatsApp forwards into searchable ideas" width="100%">

Forward a reel or post to a private WhatsApp group. When you need the idea weeks later, search by project or technique and get the original link back.

[![Windows tests](https://img.shields.io/github/actions/workflow/status/candybutcher-content/hermes/inbox.yml?branch=feature%2Fwhatsapp-inbox&label=Windows%20tests)](https://github.com/candybutcher-content/hermes/actions/workflows/inbox.yml)
[![Last commit](https://img.shields.io/github/last-commit/candybutcher-content/hermes)](https://github.com/candybutcher-content/hermes/commits)
[![Stars](https://img.shields.io/github/stars/candybutcher-content/hermes?style=flat)](https://github.com/candybutcher-content/hermes)
[![Top language](https://img.shields.io/github/languages/top/candybutcher-content/hermes)](https://github.com/candybutcher-content/hermes)

## Try it without linking WhatsApp

What happens if you forward the same hackathon twice? [The example](test_inbox_flow.py) runs the five-minute timer with a simulated clock, a fake reviewer and a temporary workbook. It checks for **one review, one Excel row and two acknowledgements**, then finds the saved post by searching for `Robotics`.

On Windows with Git and [uv](https://docs.astral.sh/uv/) installed, run this in PowerShell. The Inbox changes are on [PR #6](https://github.com/candybutcher-content/hermes/pull/6).

```powershell
git clone --depth 1 --branch feature/whatsapp-inbox https://github.com/candybutcher-content/hermes.git
cd hermes
uv run --with pytest --with openpyxl python -m pytest -q test_inbox_flow.py
```

Output from a fresh checkout on Windows 11

```text
.                                                                        [100%]
1 passed in 2.06s
```

## Use two chats

This project extends [Hermes Agent](https://github.com/NousResearch/hermes-agent). You pair your existing WhatsApp account and create two groups with only you in them.

| Where | What you do | What happens |
| --- | --- | --- |
| **Inbox** | Forward an Instagram reel, carousel, X post, LinkedIn post or web page. | With automatic reading enabled, five quiet minutes start a batch. Each new post resets the timer. |
| **Hermes Agent** | Type `inbox read`, `check my inbox` or `/inbox`. | The reader checks the unread backlog immediately and returns a brief. Inaccessible posts stay unread. |
| **Hermes Agent** | Ask for saved ideas about a project. | The reader can search notes, project names and source text. |
| **Hermes Agent** | Ask for a reply to an allowed chat. | You get a draft. Type `send CODE` within 30 minutes to send it. |
| **Hermes Agent** | Type `/inboxstatus` or `/briefing`. | Check optional connections or see unread email subjects and upcoming events. [Google setup](docs/connections.md) requires separate consent. |

## Set up the live reader

The bridge patch was built against Hermes Agent v0.23.0 (`90d6b98`) on Windows 11. You need a paired WhatsApp gateway, Python 3.11 or newer and a signed-in Codex CLI for the default reviewer.

1. **Prepare a private workspace.** The reader expects the checkout inside a folder with your project descriptions and filing rules. See [the workspace template](docs/workspace.md). Keep private files outside the checkout.
2. **Check the patch.** Run `python hermes_sync.py status`. For a clean installation, run `python hermes_sync.py apply`. If you already use the older patch, follow the [upgrade instructions](docs/automation.md) first. Stop on a conflict.
3. **Configure the groups.** Use [env.example](env.example) as a reference for your local Hermes settings. Put your number on the owner list, the command group on the group allowlist and Inbox on the read list. Leave the send list empty unless you want drafts.
4. **Register the commands.** Copy the quick commands from [config.example.yaml](config.example.yaml) into your Hermes configuration. Replace the example paths. Restart the gateway and bridge.
5. **Enable the timer.** Once a message from Inbox is stored, run `python inbox_watch.py enable`. Use `/inbox` for older messages. Check the timer with `python inbox_watch.py status`, or turn it off with `python inbox_watch.py disable`.

Run `python control.py` to manage read and draft permissions at `http://127.0.0.1:8765`. Restart the bridge after changing those settings.

## Find an idea later

From the checkout, import already handled posts once and search the local index. Import needs the connected bridge to identify Inbox. Search works offline.

```powershell
uv run skills/whatsapp-reader/wa_library.py --backfill
uv run skills/whatsapp-reader/wa_library.py --limit 5 "editing transitions"
```

Each result includes a source URL, note, suggested action and any project matches. The private `inbox-library` folder contains the SQLite index and generated Markdown pages for topics such as editing, video generation, hooks and Grok. Edit the source lists because the topic pages are regenerated.

The tracker writes jobs, internships, hackathons, business ideas and project matches to `opportunities.xlsx`. If Excel locks the file, new rows wait in a local queue until the next tracker run.

## What gets read and what can fail

- **Duplicates.** A known bare link can skip the model entirely. The reader also compares substantial extracted text. A new note or several links in one message still warrant review.
- **Media.** Public text and metadata are fetched first where supported. Reels can require audio transcription. Carousels may require image review. Private pages, deleted posts and long recordings can fail.
- **Privacy.** Chat logs and the index are readable files on your PC. The configured AI reviewer receives material it reads, including relevant project context. Only add chats and documents you are comfortable sharing with that provider.
- **Availability.** The timer runs while your computer and gateway are on. It cannot recover arbitrary WhatsApp history. After a Hermes update, check the patch again before processing new posts.
- **Optional services.** Google access is read-only. Grok runs only through a separate manual command with explicit paid-call consent. See [connections and limits](docs/connections.md).
