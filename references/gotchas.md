# Sands Gotchas Reference

## Approvals

- **A refused approval is a stop.** Scheduled runs use only the scripts that ship with this skill. If one isn't enough, write nothing, record `degraded: approval_required` and tell the user. Do not write a new script, or run the same code through another tool, to get past the refusal.

## Verify persistence with a JSON decoder, never a substring count

Evidence records can carry a nested `supersedes.timestamp`, so counting the text `"timestamp"` counts some records twice and reports a failure that isn't there. The reflex after a false failure is to append again, which writes the record twice. Count records with `json.JSONDecoder().raw_decode`. See `cron_persistence.md`, "Count records, not lines".

## An exported variable silently turns off calendar discovery

`OCAS_CALENDAR_IDS` pins the calendars on purpose. If it was exported earlier in the same shell, the next run inherits it and keeps the old scope even after the template changed. When a check needs different settings from the run before it, start it with `env -u VAR ...`.

## Calendar Coverage

- **Never hardcode the calendar list in a briefing template.** Both templates call `calendarList()` and query every readable calendar. A fixed list drops events from any calendar added later, and the brief still looks complete. `OCAS_CALENDAR_IDS` pins the scope and skips discovery; `OCAS_CALENDAR_EXCLUDE` drops ids. The US holidays calendar is left out by default, because it holds only all-day events. A work calendar is left out automatically (overlay only).
- **A check that greps the template source proves nothing.** It shows that the text exists, not that the code runs. Assert behaviour on output: same-time events on different calendars must give `conflicts_detected == 0` with `cross_calendar_overlaps > 0`. `tests/test_scripts.py` does this with made-up events.

## JSONL Append Safety

- **⚠️ write_file OVERWRITES.** It replaces the entire file. NEVER call `write_file` on `evidence.jsonl`, `decisions.jsonl` or `events.jsonl` with only the new record, because that destroys all prior history. Use `scripts/append_jsonl.py`: `python3 <skill_dir>/scripts/append_jsonl.py <path> '<json_record>'`. It reads, appends, rewrites and checks the count. For titles with emoji or quotes, give it `-` as the record and the JSON on standard input.

## Calendar Boundaries

- **Overlap between different people's calendars is not a conflict by default.** Same-calendar overlap, or the operator expected at both, is a conflict. Everything else becomes `busy_context`, which the payload keeps so nothing is silently dropped. When a run finds that code contradicts a stated rule, report it as a defect; don't log it and call the run clean.
- **Never ship a redacted `<placeholder>` in a template's `CALENDAR_IDS`.** A placeholder reaches the API as a real id and answers 404, which reads like a passing network fault. Read ids from the environment (`OCAS_FAMILY_CALENDAR_ID`, `OCAS_OPERATOR_EMAIL`). Any `<angle-bracket>` value in a run path is a bug.
- **An empty result needs a control query before you report "no events".** Zero events from a working calendar looks the same as a broken query. Query a nearby date known to have events. If that is empty too, the query is broken, not the calendar. Record the control in the evidence `notes` field.
- **Work calendar is read-only.** Sands can overlay its busy blocks but must never write to `work_calendar_id`.
- **All-day events don't conflict with timed events** unless the user asks.
- **Cross-calendar duplicates are flagged.** When the same event appears on two calendars (matching summary, start time and location), flag it as a DUPLICATE. Normalize to local time before comparing. Recommend removing the copy on the non-canonical calendar.
- **Intra-calendar duplicates are flagged too.** Booking sites and calendar feeds sometimes add the same event twice to one calendar. Match `summary.lower()` + `start_local` within one `cal_id`. If one copy has a duration and the other has none, the one with none is almost certainly the artifact. See `references/conflict_detection.md`.
- **Zero-duration events are warnings, not conflicts.** Where `start == end`, the end time was usually not set. Flag `zero_duration` in the report and suggest a check. Look for a same-named event with a real duration at the same time before you suggest deleting it.
- **Events crossing midnight UTC may belong to the previous local day.** An event at `2031-06-07T01:00:00Z` is `2031-06-06T18:00:00-07:00`. Convert to the local timezone before assigning a date. `singleEvents=True` expands recurring events but does not normalize timezones.
- **Calendar ids can 404.** Log it in `degraded`, continue with the other calendars, and tell the user which id is broken so they can fix `config.json`.
- **Prefer explicit ids over `"primary"`** in `primary_calendar_ids`. `"primary"` means whichever account signed in.
- **`auth_status: STALE_OAUTH` in config does not always mean the sign-in is dead.** It records what an earlier run saw. Make the live call, and set the field back to `OK` when it succeeds.

## Travel & Logistics

- **Travel lookups go to Google.** Event addresses, and the departure point, are sent to Google's Routes or Places API. Nothing is sent when no key is set.
- **API failure is surfaced, not silently handled.** Sands does NOT fall back to distance heuristics. It warns and asks for a manual estimate.
- **No key means the travel check only reports.** `scripts/travel_check.py` reads the key from `GOOGLE_PLACES_API_KEY`, then from `google_places_api_key` in `config.json`. It looks nowhere else. Without one it lists the events, notes `google_places_api_key_not_set`, and computes nothing.
- **A key being present is not the same as the API working.** Read the error body: `REQUEST_DENIED` with "enable billing" means the key is valid and the project has no billing. Tell the user which project the error names; never print the key.
- **Routes v2 `computeRoutes` needs an `X-Goog-FieldMask` header.** Without it the answer is HTTP 400 "FieldMask is a required parameter". Send `X-Goog-FieldMask: routes.duration,routes.distanceMeters`. A 400 that names a missing parameter is about the request, not proof that the API is off.
- **Routes v2 `TRAFFIC_AWARE` rejects a past `departureTime`** with HTTP 400 "Timestamp must be set to a future time." The natural value is the end of the event before, which has passed when the check runs for today. `_future_departure()` in `scripts/travel_check.py` moves it to an hour from now.
- **Log the API's message, not only the exception type.** `HTTP Error 400: Bad Request` looks the same for a bad key, a bad body and a disabled API.
- **A duration of `0` min means both addresses resolved to the same point.** Check the two addresses before you record it as a measurement.
- **Located-anchor pairing cannot see the FIRST leg of the day.** `build_pairs()` pairs one located event with the next, so the trip to the first one has no origin. `first_leg()` reports it on its own, with `origin`, `origin_source` and `action`, and sets `first_leg_unresolved` when no origin is known. The origin comes from an earlier located event, then `SANDS_DEPARTURE_ORIGIN`, then the location snapshot in the agent's user notes (see `travel_time_logic.md`). Nothing is invented: with no origin the leg is reported, not routed. `no_located_events_to_pair` is an absence of anchors, not of travel.
- **An event on a shared calendar does not show that the operator is going.** Check `organizer.email` and `attendees` before you create a travel block. If attendance isn't clear, report the leg and let the operator choose.
- **Evidence records summarise; they do not embed tool output.** Every record carries `timestamp`, `command`, `status` and, when nothing was changed, `not_activity_reason`. A record without them is invisible to a run that filters by those fields.
- **Walking events in start order hides cross-city legs.** An event with no location between two located ones breaks the pair. Build pairs from located events only.
- **When the API is unavailable, still report the pair that needs a manual estimate**, with both endpoints and the slack between them, and say that no duration was computed.
- **Single event = no travel between events.** Still write evidence (`not_activity_reason: no_consecutive_events`, or `no_timed_events` when everything is all-day) and update `last_travel_check`.

## OAuth & Authentication

- **An auth refusal is a stop, not a reason to change tools.** On 401, 403 or `invalid_grant`, from the calendar tools or from the shipped scripts, stop using that sign-in, log `degraded: oauth_stale`, set `auth_status` to `STALE_OAUTH` and ask the user to sign in again. HTTP 400 from `https://oauth2.googleapis.com/token` means the same.
- **A second account is used only if the user set one.** The scripts try `OCAS_AGENT_EMAIL` after `OCAS_OPERATOR_EMAIL` when the user has filled it in and shared the calendars with that account. If it is empty, there is no second account to try.
- **The calendar tool server being down is different.** If the server can't be reached, the shipped scripts may read the calendar with the same signed-in account. See `references/direct_calendar_access.md`.
- **Scheduled runs cannot sign in again.** Log `degraded: oauth_stale` and `degraded: cron_cannot_reauth`, and tell the user. Do NOT report success.
- **Two faults at once are two entries.** If the server is down and the sign-in is dead, log both and say that both need fixing. Do not retry in a loop.
- **`get_service()` uses `account=` not `user_email=`.** Passing `user_email=` raises `TypeError`. `user_google_email` belongs to the MCP tools only.

## MCP Tool Quirks

- **The Google Workspace MCP server may be briefly unreachable.** Wait about 40 seconds and try once more before logging `degraded: google_workspace_mcp`.
- **MCP tools require `user_google_email` on every call.** Omitting it gives a Pydantic validation error that doesn't clearly say "missing parameter." Use the account the user configured.
- **MCP `get_events` rejects some valid Calendar API parameters**, such as `orderBy` and `singleEvents`. Leave them out for simple queries. The shipped scripts call the API themselves when they need them.

## Timezone

- **Timezone offsets change with daylight saving.** Pacific time is `-08:00` in winter and `-07:00` in summer. Use the offset of the TARGET date, not today's. The wrong one shifts the query window by an hour and can return no events or wrong-day events.
- **Update `last_evening_brief` after an evening brief.** Without it the evening cadence can't be tracked.

## Config Initialization

- **`created_at` must be the actual first-run timestamp, never estimated.** Compute it from `datetime.now(tz).isoformat()` at write time. Refresh `updated_at` on every config write, in the same format.

## Undo

- **Undo window is 24 hours and non-recurring.** Recurring event scope changes cannot be undone at all.

## Script Execution

- **`--help` and `--dry-run` on the briefing templates.** They have no `__main__` block and run on import, so both check for `--help` before anything else. `--dry-run` queries the calendar and writes nothing.
- **Derive the UTC offset per target date** via `zoneinfo` from `OCAS_TIMEZONE` (default `America/Los_Angeles`). Any new code that builds RFC3339 windows must do the same.
- **Sands commands are not shell commands.** `sands.logistics.travel` and friends are reached through the interactive `/` menu (see `references/interactive-menu.md`).

## Overlap & Edge Cases

- **Overlapping events = no travel block, but flag the conflict.** When event B starts before event A ends there is no gap to fill. Use `not_activity_reason: events_overlap_no_gap` and set `overlap_detected`.
- **Naive `HH:MM` math hides real midnight-crossing conflicts.** An event ending at `00:00` gives a negative overlap. Add 1440 whenever `end_min <= start_min`, after leaving out zero-duration events. `scripts/conflict_scan_template.py` compares full timestamps and is unaffected.
