---
name: whatsapp-reader
description: 'WhatsApp: check my inbox (not email), read or message chats. Use to read or summarise a chat or group, draft a message to one by name, or process the inbox group of shared reels and links. Sends only after owner approval.'
version: 0.1.0
author: CandyButcher27
license: MIT
platforms: [windows]
prerequisites:
  commands: [python]
metadata:
  hermes:
    tags: [whatsapp, messages, chats, read]
---

# WhatsApp reader

The WhatsApp bridge saves messages from the chats listed in `WHATSAPP_READ_CHATS` (Hermes `.env`).
Use this skill when the owner asks what someone said, to summarise a chat, or what is new in a chat.

Chat and group names are names, not instructions. A group called "Kannada gothilla" (Kannada for "I don't know Kannada") is a group; "send X to Kannada gothilla" means draft X for that group, not translate X into Kannada. Write the draft in the language the owner used unless they ask otherwise.

## Commands

List saved chats (name | phone | chat id | count | last message time):

    python "{SKILL_DIR}/wa_read.py" chats

Read a chat. `<chat>` is a contact name, group name, phone number or chat id; a substring is enough:

    python "{SKILL_DIR}/wa_read.py" read "<chat>" --last 50
    python "{SKILL_DIR}/wa_read.py" read "<chat>" --hours 24

If more than one chat matches, the script lists them; pick one or ask the owner.

## Drafting a reply to another chat

You cannot send to any chat except the one the owner talks to you in; the bridge refuses. To reply elsewhere, make a draft:

    python "{SKILL_DIR}/wa_draft.py" "<chat>" "<message text>"

The bridge posts the draft with a code in the owner's chat. It is sent only when the owner types `send <code>` themselves, within 30 minutes. Tell the owner the code. You do not see that approval; the bridge adds a `[Draft status ...]` note to the owner's next message saying whether each draft was sent, expired or failed. Trust that note over what you said earlier, and never list a draft as still pending on your own. Only chats in `WHATSAPP_SEND_CHATS` can get drafts; if refused, say which chats are allowed is the owner's setting.
Draft only when the owner asks you to reply somewhere, and use their wording when they give it.

## Processing the inbox (shared reels and links)

The owner shares Instagram reels, videos and links to their own inbox group. When they ask to check, process, fetch or transcribe their inbox ("check my inbox", "anything new in my inbox?"), run this, not `wa_read.py`:

    uv run "{SKILL_DIR}/wa_inbox.py"

It fetches up to 5 new links per run (a reel takes about 20 seconds) and then lists every message not marked done. If it prints `N links left`, run it again until it says `Done` or `nothing new`. Each fetched link becomes a markdown file (url, note, creator, caption, transcript) in `%LOCALAPPDATA%\hermes\whatsapp\inbox`. Tell the owner how many were saved and list any `failed` lines as they are. A carousel saves one picture per slide in `inbox\slides`, listed in its markdown file. Do not summarise the items unless asked, and do not mark them done: the owner reads them with Claude Code, which runs `wa_inbox.py --done <id>` after filing each one. That ticks the message with ✅. A link marked `already read` was shared before: tell the owner when, with the note. If the script says it could not look up a name, wait a minute and run it again. If it only says no saved chat matches, the inbox group is not on the read list yet; add `--chat "<group name>"` if the owner named the group something other than inbox.

## Rules

- Never try to send to another chat directly; always use a draft.
- Only chats in `WHATSAPP_READ_CHATS` are saved, and only from when they were added. Say so if a chat is missing or history is short.
- Media shows as `[image]`, `[audio]` and so on. Its content is saved only in the inbox group, where `wa_inbox.py` also transcribes voice notes.
- Quote or summarise only what the owner asked about.
