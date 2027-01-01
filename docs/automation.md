# Automatic Inbox reading

The WhatsApp gateway checks the local Inbox store every ten seconds. Five quiet minutes after a new owner post, it launches the same worker as `/inbox`, restricted to the new IDs in groups of up to 40. Replays, previous history and posts already completed manually are ignored. If the bridge is disconnected, the worker is busy or the group no longer has exactly one member, queued work waits. A failed read stays available to retry with `/inbox`.

## Installation on Windows

For a previous installation with the original bridge patch, run these commands from the repository **once**, before installing the updated full patch. Stop if the first check fails. A clean upstream installation skips this step.

```powershell
git -C "$env:LOCALAPPDATA/hermes/hermes-agent" apply --check "$PWD/patches/inbox-upgrade.patch"
git -C "$env:LOCALAPPDATA/hermes/hermes-agent" apply "$PWD/patches/inbox-upgrade.patch"
```

Run `python hermes_sync.py apply`. Keep the existing `/inbox` quick command, configure exactly one solo group named Inbox in the read list, and restart the gateway and bridge. After the bridge connects on port 3000 and the group has at least one stored message, run `python inbox_watch.py enable` from this checkout. It installs a helper beside the WhatsApp adapter and records the existing IDs as history in the local WhatsApp directory. Re-run enable after moving this checkout or changing the helper. The timer survives a gateway restart. It runs only while the gateway and computer are on.

Use `python inbox_watch.py status` to check pending work. Use `python inbox_watch.py disable` to stop future automatic reads and clear the timer. This leaves all messages and saved posts intact. Already launched reads finish normally.

In the home group type `inbox read`, `just read up all of the messages on my inbox`, or `/inbox` for immediate processing of the full unread backlog. Only standalone text typed by the owner is converted to a shortcut. Forwarded or quoted posts are excluded from phrase matching.
