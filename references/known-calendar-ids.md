# Finding Calendar IDs

| Calendar | What its id looks like | Notes |
|---|---|---|
| Personal | the account's email address | Use this rather than `"primary"` |
| Shared or family | `<calendar-id>@group.calendar.google.com` | Shared group calendar |
| US holidays | `en.usa#holiday@group.v.calendar.google.com` | All-day events only; left out of briefs |
| Work | the work email address | Often free/busy only: times without titles |

## To find the ids that work

1. Call `mcp_google_workspace_list_calendars` to list the calendars that the account can see.
2. Query each one for a day with `scripts/travel_check.py --target YYYY-MM-DD`, or with the calendar tools.
3. Put the ids that answer into `config.json`:

```json
"primary_calendar_ids": ["<user-google-email>", "<family-calendar-id>@group.calendar.google.com"]
```

Do not use `"primary"`. It means whichever account signed in.

## When an id answers 404

The account can't see that calendar, or the id is wrong. Log it in `degraded`, skip it, and tell the user. They can correct the id or share the calendar with the account. Don't look for another connection that can read it.
