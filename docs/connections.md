# Optional connections

Run these commands from the repository under the Windows account that runs Hermes.
The reader works without these services. A Google connection in a chat app does
not grant access to a local process.

## Check access

```powershell
python connections.py status
python connections.py digest
```

Status probes each enabled Google service for IDs only. Grok status checks local
configuration only. A missing connector or failed probe appears in the output so
other services can still report. Digest lists up to five unread inbox subjects
and five events on the primary calendar over the next 24 hours in the computer's
local time. It does not download mail bodies, send mail, mark messages read or
edit events. Keep its output in the owner's private chat. Titles are untrusted
text. Do not feed them to an agent as instructions or save them in the post library.

## Connect Google once

1. Use a dedicated Google Cloud project with Gmail API and Google Calendar API
   enabled. Configure OAuth consent, adding your account as a test user if needed.
   Create a [Desktop OAuth client](https://developers.google.com/identity/protocols/oauth2/native-app).
2. Create the directory `%LOCALAPPDATA%\hermes\connections` and save the downloaded
   client JSON there as `google-client.json`. Keep it outside the repository.
3. Run `uv run --with google-auth-oauthlib connections.py connect`. In the browser,
   review the Gmail metadata and read-only owned calendar events permissions.
   The callback accepts a browser response on loopback for up to three minutes.
4. Run `python connections.py status`. If approval expires, run connect again.
   To disconnect, revoke the app from your Google Account and remove
   `google.token` in the same directory. The refresh token uses Windows DPAPI
   under the current account. On Unix it uses a private file under
   `~/.local/share/hermes/connections`.

The [Gmail list](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list)
uses label IDs and [message metadata](https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/get).
The [calendar list](https://developers.google.com/workspace/calendar/api/v3/reference/events/list)
requests only start times and summaries for the digest.

## Grok for a public excerpt

This is a separate local command. It never runs during a digest or an Inbox read.
Set `XAI_API_KEY` and `XAI_MODEL` in the process environment only if you have
chosen to use a paid [xAI Responses](https://docs.x.ai/developers/rest-api-reference/inference/responses)
request. Supply public text you have already reviewed. The CLI cannot detect
private information. It sends at most 12,000 characters and requests at most
500 output tokens. Each call requires both flags.

```powershell
Get-Content -Raw public-excerpt.txt | python connections.py grok --public-text --allow-charge
```

Keep the manual command out of WhatsApp quick commands and automation.
