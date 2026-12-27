# Direct Calendar Access

The scripts that ship with this skill read Google Calendar themselves, through the `google_auth.py` helper, with the account that the user signed in with. Use them when the MCP calendar tools can't do the job.

## When to use it

- The MCP server can't be reached (wait about 40 seconds and retry once first).
- A query needs a parameter that the MCP tools don't take, such as `orderBy` or `showDeleted`.

## When not to use it

- **After an auth refusal.** On 401, 403 or `invalid_grant`, stop and ask the user to sign in again. Going around the refusal with another tool or another account is not a fix.
- **After a refused approval.** A refused approval is a stop. Scheduled runs use only the scripts that ship with this skill; if one isn't enough, write nothing, record `degraded: approval_required` and tell the user.

| Need | Script |
|---|---|
| Today's or tomorrow's events | `templates/sands_briefing_morning.py --dry-run`, `templates/sands_briefing_evening.py --dry-run` |
| The next 7 days, with overlaps | `scripts/conflict_scan_template.py` |
| One day's events, with travel times | `scripts/travel_check.py --target YYYY-MM-DD` |
| Search, or one event by id | `scripts/sands_connector.py` |

## MCP tools require `user_google_email`

Every `mcp_google_workspace_*` tool needs a `user_google_email` parameter. Omitting it gives a Pydantic validation error. Use the account that the user configured.

## Prerequisites

- `<hermes-home>/scripts/google_auth.py`, the central sign-in helper
- `<gworkspace-creds>/credentials/<email>.json`, the credential file
- Python packages: `google-auth`, `google-api-python-client`

`get_calendar_service(account)` returns a Calendar v3 service. `get_service(api, version, scopes, account)` takes any scope. Ask for `calendar.readonly` when you only read.

## Query pattern

For someone changing the shipped scripts:

```python
import os, sys
sys.path.insert(0, os.path.expanduser(os.environ.get('HERMES_HOME', '~/.hermes')) + '/scripts')
from google_auth import get_calendar_service

calendar = get_calendar_service('<user-google-email>')
result = calendar.events().list(
    calendarId='<user-google-email>',
    timeMin='2031-06-04T00:00:00-07:00',  # the offset of the target date
    timeMax='2031-06-05T00:00:00-07:00',
    singleEvents=True,
    orderBy='startTime',
    showDeleted=False
).execute()
events = result.get('items', [])
```

## Multi-calendar merge

Loop over the calendars. Tag each event with `_source_calendar`. Handle failures per calendar: a 404 on one should not block the others.

## Deduplication

When the same event appears on two calendars, match `summary` + `start.dateTime` + `location` and keep the primary calendar's copy.

## Parsing event times

The API returns `start.dateTime` in the event's own timezone, often UTC (`Z`). Convert before you show it:

```python
from zoneinfo import ZoneInfo

raw = ev['start']['dateTime']  # '2031-06-10T01:00:00Z' or '2031-06-09T18:00:00-07:00'
dt = datetime.fromisoformat(raw.replace('Z', '+00:00'))
hhmm = dt.astimezone(ZoneInfo('America/Los_Angeles')).strftime('%H:%M')  # "18:00"
```

All-day events have `start.date` and no `dateTime`, and need no conversion. If an evening event shows as `01:00`, the conversion was skipped. See `references/timezone_handling.md` for offsets.

## Error Handling

| Error | Meaning | Action |
|---|---|---|
| `404 Not Found` | The calendar doesn't exist, or this account can't see it | Log in `degraded`, skip it, tell the user |
| `401/403` | Sign-in expired, or not allowed | Stop. Log `degraded: google_calendar_api` and ask the user to sign in again |
| `invalid_grant`, or 400 from the token address | Sign-in revoked or expired | Stop. Log `degraded: oauth_stale` and ask the user to sign in again |
| `HttpError` (other) | Transient or unknown | Retry once after 5s, then log `degraded` |

## Multi-Account Fallback

Some people give their agent a Google account of its own and share their calendars with it. If the user has set that up, they name the account in `OCAS_AGENT_EMAIL`, and the shipped scripts try it after `OCAS_OPERATOR_EMAIL`. If `OCAS_AGENT_EMAIL` is empty, there is no fallback. Never look through the credential folder for another account that happens to work.

A run that used the second account says so (`auth_fallback_used`), so that the user knows the first one needs a new sign-in.
