# Zero-Duration Events in Sands Briefings

## The problem

An event with `start == end` (for example `"12:45"` → `"12:45"`) has zero duration. It is almost always an import where the end time was never set. The `span_minutes()` helper has a midnight-crossing guard:

```python
def span_minutes(start_hhmm, end_hhmm):
    s = to_min(start_hhmm)
    e = to_min(end_hhmm)
    if e <= s:          # 12:45 -> 12:45 triggers this
        e += 1440       # expands to a 24-hour span (765 -> 2205)
    return s, e
```

For a zero-duration event the guard makes a **24-hour busy span**, which:

1. overlaps every later event and reports conflicts that don't exist;
2. fills the whole day in `calc_free_hours`.

## The fix

Leave zero-duration events out of BOTH conflict detection and free-hours math **before** calling `span_minutes`. Flag them as `zero_duration` warnings in the report instead.

```python
# at parse time
zero_duration = is_timed and (start_hhmm == end_hhmm)

# conflict detection: only compare events that have a duration
durational_events = [e for e in timed_events if not e.get('zero_duration')]

# free hours: skip zero-duration events
if ev.get('zero_duration'):
    continue
```

Both `templates/sands_briefing_morning.py` and `templates/sands_briefing_evening.py` do this.

## Related rules for the briefing math

- **A location alone is not a prep signal.** It counts only when the venue is new in the last 30 days or a travel block was inserted. Solo personal activity and repeated titles with no other attendees are exempt. See `references/preparation_signals.md`.
- **An empty history reads as "everything is new."** `datetime.fromisoformat(bare_date)` has no timezone, so `utcoffset()` is `None` and the history query fails. Attach the timezone: `.replace(tzinfo=LOCAL_TZ)`.
- **Venue strings vary.** The same place appears with and without a ZIP code, with a trailing `, USA`, and with the venue name on a line of its own (`Example Hall\n1 Example Street, Exampleton`). `_norm_loc()` splits on commas and newlines and compares the first two parts.
- **A venue last visited outside the window is new by definition.** Before you change a detection rule, look up when the flagged venue really last appeared. Widening the window is a policy change, not a bug fix.
- **Discover calendars, don't list them.** A fixed list goes out of date and the brief still looks complete.
- **Test behaviour, not source text.** Same-time events on different calendars must give `conflicts_detected == 0` and `cross_calendar_overlaps > 0`. `tests/test_scripts.py` runs both templates on made-up events to check this.
- **After a fix, compare the output of an unaffected day before and after.** It should be identical.

## Saving a brief

The briefing templates only generate. After one runs, save the result with the shipped script:

```bash
python3 scripts/persist_brief.py --mode evening --payload-file /tmp/sands_evening_briefing.json
```

It writes the dated brief, one record each in `evidence.jsonl` and `action.jsonl`, and `last_evening_brief` in `config.json`, and checks all four. The same script takes `--mode morning`.

A refused approval is a stop. Scheduled runs use only the scripts that ship with this skill; if one isn't enough, write nothing, record `degraded: approval_required` and tell the user.
