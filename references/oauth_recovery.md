# OAuth Recovery Escalation Patterns

Reference for Sands cron runs when Google Calendar auth fails. Read this before retrying auth more than once.

## Error → Meaning → Action

| Error | Meaning | Action |
|---|---|---|
| `invalid_grant`, or `400 Bad Request` from the token address | The sign-in is **dead** (revoked or expired). Not fixable by retry, by another tool, or by another account the user hasn't set up. | Stop. Log `degraded: oauth_stale` in evidence. Set `auth_status: STALE_OAUTH` in config. Ask the user to sign in again. |
| `oauth_required`, `401` or `403` (via MCP) | The access token expired, or this account isn't allowed. | The server renews an expired token by itself. If the call still fails, stop and ask the user to sign in again. |
| `ClosedResourceError` / MCP unreachable | Google Workspace MCP server is not running. | Wait ~40s and retry once. Then use the shipped scripts, which read the calendar with the same signed-in account. If that sign-in fails too, log both faults. |
| `404 Not Found` (calendar) | The account can't see this calendar id. | Tell the user, and take it out of `primary_calendar_ids` if they agree. |

## Compound Failures

When multiple things fail simultaneously, log each one separately in evidence:

- **OAuth stale + MCP unreachable**: Log both `degraded: oauth_stale` AND `degraded: google_workspace_mcp`. The user needs to fix BOTH.
- **OAuth stale + service unreachable**: Wait ~40s cooldown, retry once. If retry also fails, log `degraded: google_calendar_unreachable` AND `degraded: oauth_stale`. Do NOT retry auth in a loop when the service is unreachable.

## Recovery Window

- `invalid_grant` requires user intervention — no automatic recovery is possible.
- `oauth_required` may clear by itself if the sign-in is still valid (it is renewed on the next successful MCP connection).
- MCP server issues are environmental — the user must start the server process.

## Last Known Good State

When auth fails, always record in evidence:
1. Which calendars failed and with what error
2. Whether the MCP server was reachable
3. Whether a shipped script was tried, and with which account
4. The `auth_status` value set in config.json

This helps the next run determine if the situation has changed (e.g., MCP server started working again).

## Stale `auth_status` in config.json

The `auth_status` field in `config.json` is written by previous runs and can be **wrong**. A value of `STALE_OAUTH` means a *previous run* failed — it does not prove the token is currently dead.

**Rule:** Ignore `auth_status` as a pre-flight check. Always attempt the live API call first. Only conclude the token is dead if the live call returns `invalid_grant`. On success, reset `auth_status` to `OK`.

Otherwise one early failure repeats itself: later runs see `STALE_OAUTH`, log `degraded` without making the call, and the calendar looks broken while the sign-in is fine.
