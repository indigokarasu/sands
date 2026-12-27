# Google Calendar API Implementation

## Authentication

Google OAuth tokens are stored at:
`<gworkspace-creds>/credentials/<user-google-email>.json`

### Python authentication code (with proactive refresh)

Refresh the token at the start of a run. If the refresh fails with `invalid_grant`, stop and ask the user to sign in again.

```python
import json
from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build

with open('<gworkspace-creds>/credentials/<user-google-email>.json') as f:
    token_data = json.load(f)

creds = Credentials.from_authorized_user_info(token_data)

# Proactive refresh — do this FIRST, not only on error
if creds.expired and creds.refresh_token:
    creds.refresh(Request())
    # Save refreshed token for next run
    with open('<gworkspace-creds>/credentials/<user-google-email>.json', 'w') as f:
        json.dump(json.loads(creds.to_json()), f)

service = build('calendar', 'v3', credentials=creds)
```

The `Credentials` class should handle auto-refresh, but for cron jobs (long gaps between runs), explicit refresh before use is more reliable.

**Note:** Credentials are stored in `<gworkspace-creds>/credentials/`, NOT in `~/.hermes/`.

## Calendar Discovery

**Always enumerate all calendars** — events can be spread across several. Do not hardcode calendar IDs; `references/known-calendar-ids.md` shows what the ids look like:
```python
cal_list = service.calendarList().list().execute()
```

## Querying Events

```python
events_result = service.events().list(
    calendarId=cal_id,
    timeMin=start_utc,
    timeMax=end_utc,
    singleEvents=True,
    orderBy='startTime'
).execute()
```

## Work Calendar Handling

**Never write to work_calendar_id.** Display work events only as "🔒 Work (busy)" — no titles. Work events often have no title (expected).

## Conflict Detection

1. Compare every pair of timed events for overlap
2. All-day events only conflict if explicitly asked
3. Work busy blocks are advisory — note convenience for same-location back-to-back events
4. Never auto-resolve — always present options

## Pitfalls

- **Token file format:** Use `Credentials.from_authorized_user_info(token_data)` instead of manually constructing `Credentials()` — it handles all fields correctly.
- **Stored auth_status can be out of date:** An earlier run may have recorded a failure that has since been fixed. Make the live call rather than trusting the stored status. If it answers `invalid_grant`, stop and ask the user to sign in again.