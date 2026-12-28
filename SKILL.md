---
name: ocas-sands
license: MIT
description: 'Calendar management: view, query, create, modify, delete, and analyze Google Calendar events via natural language. Use for scheduling ("book a meeting Thursday 3pm"), conflict detection with flexibility classification, free-slot finding, travel-time blocks between appointments, recurring events, and daily schedule briefings. Works with Google Calendar through the account the user signed in with. Travel times send event addresses to Google Routes/Places, only if the user sets an API key. Optional and off until the user turns them on: scheduled briefs and checks, and suggesting calendar facts to Chronicle. Keywords: calendar, event, schedule, meeting, appointment, availability, free slot, conflict, booking, recurring, travel time, briefing. NOT for reminders without calendar context, to-do lists, general time/timezone questions, or when a dedicated calendar skill already owns the request.'
source: https://github.com/indigokarasu/sands
includes:
- references/**
- evals/**
- scripts/**
- templates/**
metadata:
  author: Indigo Karasu (indigokarasu)
  version: "2.6.0"
  activation:
    requires_tools: ["workspace_mcp"]
    fallback_for_tools: ["google_api_fallback"]
  hermes:
    category: productivity
    tags:
    - calendar
    - scheduling
    - events
    - OCAS-core
    config:
    - key: OCAS_OPERATOR_EMAIL
      description: Primary Google account email used for Calendar API access
      default: "<user-google-email>"
    - key: OCAS_AGENT_EMAIL
      description: Optional second Google account the user has shared the calendars with; leave empty for none
      default: ""
    - key: OCAS_FAMILY_CALENDAR_ID
      description: Shared family calendar id, queried alongside the personal calendar
      default: "<family-calendar-id>@group.calendar.google.com"
    - key: OCAS_TIMEZONE
      description: IANA timezone for target-date UTC offset computation in the briefing templates
      default: America/Los_Angeles
    - key: HERMES_HOME
      description: Hermes home; holds scripts/google_auth_mcp.py and, unless SANDS_DATA_DIR is set, commons/data/ocas-sands
      default: "~/.hermes"
required_environment_variables:
- name: OCAS_OPERATOR_EMAIL
  prompt: Google account email with Calendar access
  help_url: https://hermes-agent.nousresearch.com/docs
  required_for: optional
- name: OCAS_FAMILY_CALENDAR_ID
  prompt: Shared family calendar id (group calendar)
  help_url: https://hermes-agent.nousresearch.com/docs
  required_for: optional
triggers:
- calendar view
- calendar event
- create event
- modify calendar
- schedule meeting
- find free time
- check conflicts
- travel time between events
---
## Interactive Menu

When invoked interactively (via `/` command), present a two-level menu. See `references/interactive-menu.md` for the menu structure and response parsing logic.

# Sands

Sands manages calendar events through natural language — creating, querying, modifying, and deleting events across personal and shared calendars. It detects scheduling conflicts with flexibility classification, finds free time slots, works out travel time with Google's Routes and Places APIs, and prepares schedule briefs for Vesper.

## When to Use

- Calendar event creation, modification, and deletion
- Multi-calendar coordination (personal, shared, work overlay)
- Appointment scheduling with conflict detection
- Focus time and out-of-office management
- When any skill needs calendar operations

For example, when the user says "schedule a meeting with <operator> at 3pm tomorrow," Sands creates the event with conflict pre-check and smart duration defaults.

## When NOT to Use

- Email or message sending (use Dispatch)
- Content generation or research
- Booking non-calendar appointments (use Spot)
- Travel planning (use Voyage)

## Responsibility boundary

Sands owns calendar event management, conflict analysis, flexibility classification, travel time blocks, and emitting schedule signals to Vesper.

Sands does not own: communications (Dispatch), travel reservations (Voyage), general research (Sift), entity knowledge (Weave).

## Ontology types

Sands works with these types:

- **Place** — event locations resolved via Google Places API during `sands.logistics.travel`. Location data retained in `decisions.jsonl` as decision context only.
- **Event** (Concept subclass) — calendar events managed through Google Calendar, not Chronicle.

Sands queries entity context from:
- **Weave** (read-only) — attendee identity resolution during conflict classification
- **Chronicle** — current location context for travel departure resolution

## Commands

- `sands.calendar.query` — pull events for a time window; merged view with work busy overlay
- `sands.event.create` — create event from natural language with conflict pre-check and smart duration defaults
- `sands.event.modify` — update event with recurring scope control and post-modify conflict re-check
- `sands.event.delete` — cancel event with travel block cleanup and recurring scope control
- `sands.event.undo` — revert most recent calendar action (within 24 hours)
- `sands.schedule.free` — find available time slots for a given duration with constraints
- `sands.schedule.conflicts` — analyze time window for conflicts with flexibility classification. See `references/conflict-report-format.md` for output template.
- `sands.logistics.travel` — work out travel time between events and insert a block after the user agrees
- `sands.briefing.generate` — generate structured schedule summary for Vesper emission
- `sands.status` — skill health, configured calendars, API connectivity, current timezone
- `sands.journal` — write journal for the current run; called at end of every run
- `sands.update` — update the skill, only when the user asks. See `references/updating.md`
- `sands.chronicle.sync` — suggest trips and personal events to Chronicle for review. Off until the user turns it on; medical events are left out unless the user asks for them

See `references/briefing_windows.md` for morning/evening briefing time window definitions.
See `references/credential-files.md` for Google Places API key and OAuth token details, including token staleness handling.

## Run completion

For a briefing, do NOT hand-roll these writes. Run `scripts/persist_brief.py`, which
does all four in one process and then re-reads each off disk and asserts the claim,
exiting non-zero if any check fails:

```bash
python3 scripts/persist_brief.py --mode morning --payload-file /tmp/sands_morning_briefing.json
```

It writes the dated artifact, `evidence.jsonl` (+1), `journals/ocas-sands/action.jsonl` (+1),
and `config.json` `last_{mode}_brief`. Add `--supersede` to replace a record already present
for the same (target_date, mode) — it records `supersedes.timestamp` instead of duplicating.
**Do not add `--supersede` reflexively:** without it an already-recorded day aborts with
exit 1, which is the intended guard against a double-append. `briefing.generate` is an
Action Journal command; an evidence record alone does not satisfy this checklist.

After every Sands command:

- [ ] Persist event interactions to `events.jsonl` (event_id, calendar_id, title, start, end, action, recurrence_scope, previous_values)
- [ ] Log material decisions (conflict resolutions, travel insertions) to `decisions.jsonl`
- [ ] Write journal via `sands.journal` — Observation Journal for query/free/conflicts/status, Action Journal for create/modify/delete/travel/brief/undo

**Post-mutation verification**: After any create/modify/delete command, re-query the calendar for the affected event ID and confirm the change is reflected (correct title, time, calendar placement, or removal). If the event state does not match what was requested, log a `calendar_mismatch` entry in `evidence.jsonl` and alert the user — never silently assume the write succeeded.

### I/O examples

Append one run record (the only supported write path for a Sands JSONL — never `write_file` on one):

    python3 scripts/append_jsonl.py "$DATA_DIR/evidence.jsonl" \
      '{"timestamp":"2031-10-27T06:00:00-07:00","command":"sands.briefing.generate","status":"ok","not_activity_reason":null}'
# → prints: Appended. File now has N records.

Run the evening brief as a safe probe (queries calendars, writes nothing):

    python3 templates/sands_briefing_evening.py --dry-run
# → prints the human summary, then ---BRIEFING_PAYLOAD_JSON--- + the Vesper payload JSON
# → ends with "(dry-run) /tmp/sands_evening_briefing.json NOT written"

Query one target date's window (offset derived from the target date's zoneinfo offset, never hardcoded):

    mcp_google_workspace_get_events(
      user_google_email="<operator-email>",
      timeMin="2031-11-15T00:00:00-08:00",
      timeMax="2031-11-16T00:00:00-08:00",
      calendarId="<operator-email>")
# The offset is for the target date (PST -08:00 in November), not today's offset.


## Hard boundaries

Each of these is a hard stop rather than a default, because the failure mode is
silent and expensive:

- **Never write to `work_calendar_id`** — read/overlay as busy blocks only. It's another org's calendar; a write there fails silently or 403s, and Sands can't undo it.
- **All-day events do not trigger conflicts with timed events** unless explicitly asked. Per Google semantics an all-day event spans the whole day; treating it as busy would mark every day full.
- **Never auto-resolve conflicts** — present options, let the user choose. Which appointment moves is a human judgement, not a heuristic.
- **Overlap between DIFFERENT people's calendars is not a conflict by default.** Calendars can be shared in a household or a team. Two events at the same time on two people's calendars mean that each of them is busy somewhere, not that either is double-booked. Only report a conflict when (a) two events overlap on the SAME calendar, or (b) the operator is expected at both. Overlays of a second calendar are BUSY CONTEXT for feasibility, not conflict triggers. Ask before surfacing cross-calendar overlap as a conflict.
- **Never use a hardcoded home address or assume a fixed city for travel departure** — a wrong origin silently produces a wrong travel block, which is worse than no block because it looks authoritative.
- **Never silently fall back to distance heuristics if Google Places API is unavailable** — surface a warning and ask for a manual estimate. A guessed duration presented as a computed one is the exact failure this rule exists to prevent.
- **Undo window is 24 hours; recurring event scope changes cannot be undone** — an unbounded undo on a recurring series can silently rewrite a month of history.
- **A refused approval is a stop.** Scheduled runs use only the scripts that ship with this skill; if one isn't enough, write nothing, record `degraded: approval_required` and tell the user.
- **An auth refusal is a stop.** On 401, 403 or `invalid_grant`, ask the user to sign in again. Don't switch tools or accounts to get past it.
- **Scheduled runs only read the calendar.** They report conflicts and missing travel time; the user decides what changes.

## Recovery Behavior

- **Evidence**: Every scheduled run writes an evidence record to `{agent_root}/commons/data/ocas-sands/evidence.jsonl`, including no-op runs. The `not_activity_reason` field is mandatory when no side effects occur.
- **Gap detection**: On every wake, checks the evidence log. If gap exceeds cadence (24h for briefs, 24h for conflict-scan), logs `gap_detected`.
- **Degraded mode**: When Google Calendar API or Google Places API fail, logs `degraded: <api>` and continues with available data.
- **Log compaction**: Evidence and decision logs older than 30 days (no-op) or 90 days (error/gap) compacted. Last 7 days retained.

## Storage layout

See `references/schemas.md` for the full storage layout and default config.json.

## OKRs

Universal OKRs from spec-ocas-journal.md apply to all runs. See `references/okrs.md` for details.

## Optional skill cooperation

- Weave — attendee identity resolution and current location context
- Chronicle — current location or travel context; takes suggested facts for review, if the user turns that on
- Voyage — travel reservations detected in calendar surfaced for Voyage to manage
- Vesper — Vesper reads Sands schedule briefs at journal payload fields (see interfaces specification) during briefing generation (cooperative write; Sands pushes to Vesper (via journal briefing payload))

## Journal outputs

- Observation Journal — sands.calendar.query, sands.schedule.free, sands.schedule.conflicts, sands.status
- Action Journal — sands.event.create, sands.event.modify, sands.event.delete, sands.event.undo, sands.logistics.travel, sands.briefing.generate

## Initialization

On first invocation of any Sands command, run `sands.init`:

- [ ] Create `{agent_root}/commons/data/ocas-sands/` directory
- [ ] Write default `config.json` with ConfigBase fields if absent
- [ ] Create empty JSONL files: `decisions.jsonl`, `events.jsonl`, `evidence.jsonl`, `intents.jsonl`
- [ ] Create `{agent_root}/commons/journals/ocas-sands/` and ensure both journal files exist (create empty if absent): `action.jsonl`, `observation.jsonl`
- [ ] Show the user the background jobs listed below and ask which ones they want. Register only those. If nobody is there to answer, register none
- [ ] Log initialization as a DecisionRecord in `decisions.jsonl`

## Background tasks

None of these runs until the user asks for it. `sands.init` offers them once:

| Job name | Schedule | Command | Purpose |
|---|---|---|---|
| `sands:morning-brief` | `0 6 * * *` | `sands.briefing.generate` | Today's schedule brief for Vesper |
| `sands:evening-brief` | `0 20 * * *` | `sands.briefing.generate` | Tomorrow's schedule brief for Vesper |
| `sands:conflict-scan` | `0 7 * * *` | `sands.schedule.conflicts` | Daily conflict scan for upcoming 7 days |
| `sands:travel-check` | `0 7 * * *` | `sands.logistics.travel` | Report the next day's events with no travel time between them |
| `sands:chronicle-sync` | `0 8 * * 0` | `sands.chronicle.sync` | Weekly suggestions to Chronicle, held there for review. Offer it only if the user has turned the sync on |

Jobs use: `--session isolated --light-context --tz <OCAS_TIMEZONE>`.

Check the platform scheduling registry before registering a job, so none is added twice. To stop one, remove it there.

## Updating

Sands does not update itself. See `references/updating.md`.

## What Sands touches

- **Google Calendar** — reads with the account the user signed in with. Creates, changes and deletes events only through the event commands the user gives.
- **The Calendar app's store on a Mac, or a SQLite copy of a calendar**: read by `scripts/sands_connector.py` only if the user names it in the connector's options. Opened read-only.
- **Google Routes and Places** — gets the addresses of events and the departure point, to work out travel time. Used only if `GOOGLE_PLACES_API_KEY` or `google_places_api_key` is set. The departure point can come from the location noted in `$HERMES_HOME/memories/USER.md`.
- **Local files** — keeps its config, evidence and journals in `$SANDS_DATA_DIR` (or `$HERMES_HOME/commons/data/ocas-sands`) and `$HERMES_HOME/commons/journals/ocas-sands`, and writes a brief or a scan result to `/tmp` for the next step to read. They hold event titles, times and places.
- **Chronicle** — off by default. See `references/chronicle_sync.md`.
- **JEV** — off by default. If the user sets `SANDS_JEV_DIR` to a JEV client, `scripts/conflict_scan_template.py` sends the title, location and calendar name of overlapping events to that service to judge whether they can move.

## Visibility

public

## Gotchas

Full pitfall list: `references/gotchas.md`. The three that cause data loss or
silent wrong answers most often:

- **`write_file` OVERWRITES — never use it for a JSONL append.** Use `scripts/append_jsonl.py`; for titles with emoji, see the Unicode-safe pattern in `references/cron_persistence.md`.
- **Zero-duration and midnight-crossing events break naive overlap math.** Exclude `start == end` before calling `span_minutes`, and add 1440 when `end_min <= start_min`. See `references/zero_duration_briefing.md`.
- **A placeholder in the `location` field is not an address.** Clients write literal `null`, `none`, `n/a`, `tbd`, `-`. `travel_check.py` treats any member of `NULL_LOCATION_VALUES` as unlocated and leaves it out of anchor pairing. Route any new code path through `is_anchor()`, or a placeholder is sent to the Routes API as an address and hides the real leg between its neighbours.
- **Every MCP Google Workspace call needs `user_google_email`.** Omitting it yields a Pydantic error that never says "missing parameter." See `references/gotchas.md` → MCP Tool Quirks.

## Error Handling

| Failure | Symptom | Handling |
|---|---|---|
| `invalid_grant`, 401/403, or `400 Bad Request` from `oauth2.googleapis.com/token` | The sign-in was refused | Stop and ask the user to sign in again. Set `auth_status: STALE_OAUTH` and log `degraded: oauth_stale`. The scripts try `OCAS_AGENT_EMAIL` only if the user has set it |
| MCP server unreachable | `get_events` fails with a transport error | Wait ~40s (auto-retry cooldown) and retry once. If it is still down, the shipped scripts can read the calendar with the same signed-in account; see `references/direct_calendar_access.md`. Log `degraded: google_workspace_mcp` |
| Cron run, no user present to re-auth | Interactive OAuth consent cannot run | Log `degraded: cron_cannot_reauth` and tell the user. Leave `last_*` as it was, so the gap shows |
| A configured calendar id 404s | `list`/`get` returns 404 for one id | Log it in `degraded`, continue with remaining calendars, surface the broken id to the user |
| No Places API key | Travel check finds consecutive pairs it cannot service | Report the pairs and note `degraded`. Do not fabricate a distance |
| `FileNotFoundError` appending to a journal | Parent directory missing on first run | Run `sands.init`, which creates the folders, and retry |
| An approval is refused, or nobody is there to give it | The tool call is refused | A refused approval is a stop. Scheduled runs use only the scripts that ship with this skill; if one isn't enough, write nothing, record `degraded: approval_required` and tell the user. |
| Post-write re-query disagrees with the request | Event state does not match | Log `calendar_mismatch` in `evidence.jsonl` and alert the user — never assume the write succeeded |

## Cron Script Templates

- `templates/sands_briefing_morning.py` — Morning briefing script with dedup, conflict detection (zero-duration-safe), and prep-signal checking.
- `templates/sands_briefing_evening.py` — Evening counterpart: queries TOMORROW's events, omits prep-signal checks, emits `proposal_type: routine_prediction`, and excludes zero-duration events from conflict/free-hours math. Pure generator; the calling run persists evidence/action/config (see `references/zero_duration_briefing.md`).

## Support File Map

| File | When to read |
|------|-------------|
| `references/briefing_windows.md` | Before sands.briefing.generate |
| `references/calendar_config.md` | Before configuring calendars or timezone handling |
| `references/credential-files.md` | Before first OAuth setup or when handling token staleness |
| `references/timezone_handling.md` | Before constructing time_min/time_max for get_events |
| `references/google_calendar_api_quirks.md` | Before manage_event calls |
| `references/duration_defaults.md` | Before sands.event.create |
| `references/flexibility_rules.md` | Before sands.schedule.conflicts |
| `references/conflict_detection.md` | Before conflict analysis |
| `references/conflict-report-format.md` | Before generating conflict scan report output |
| `references/recurring_events.md` | Before creating/modifying/deleting recurring events |
| `references/preparation_signals.md` | Before sands.briefing.generate |
| `references/travel_time_logic.md` | Before sands.logistics.travel |
| `references/vesper_emit_format.md` | Before sands.briefing.generate; formatting payload for Vesper |
| `references/updating.md` | When the user asks to update Sands |
| `references/direct_calendar_access.md` | When the MCP calendar server is down, or a query needs a parameter it doesn't take; which shipped script to use |
| `scripts/conflict_scan_template.py` | Before sands.schedule.conflicts — the 7-day scan; run this instead of hand-writing a scan loop |
| `scripts/travel_check.py` | Before sands.logistics.travel — located-anchor pairing with Routes v2 (`X-Goog-FieldMask` required), no guessed distances |
| `templates/sands_briefing_morning.py` | Before sands.briefing.generate (morning) — generator only; the caller persists via scripts/persist_brief.py |
| `references/chronicle_sync.md` | Before turning on or running sands.chronicle.sync; what is suggested and what is left out |
| `references/gotchas.md` | Common pitfalls, OAuth quirks, MCP tool limitations, and scheduled-run limits |
| `references/cron_persistence.md` | Before saving a scheduled run: data folder, counting records, titles with emoji |
| `references/mcp_fallback_briefing.md` | When the morning briefing script raises a dependency or import error |
| `references/known-calendar-ids.md` | Before using a calendar id that isn't in config.json, or when a configured id returns 404 |
| `references/okrs.md` | When aligning a run's evidence record against the universal OKRs |
| `references/schemas.md` | Before writing any record to evidence/decision/event JSONL, or when adding a field |
| `references/google_calendar_api.md` | When a query needs a Calendar API parameter the MCP wrapper rejects (`orderBy`, `singleEvents`, `showDeleted`) |
| `references/oauth_recovery.md` | When a sign-in fails, before retrying or declaring degradation |
| `references/interactive-menu.md` | When invoked interactively via the `/` command, to render and parse the two-level menu |
| `references/zero_duration_briefing.md` | Before persisting a morning or evening brief, or when writing overlap/zero-duration math |
| `templates/sands_briefing_evening.py` | When generating the 20:00 evening brief for tomorrow |
| `scripts/append_jsonl.py` | Whenever appending a record to any Sands JSONL — never use `write_file` on one |
| `tests/test_scripts.py` | Before editing a briefing template or `scripts/travel_check.py` — checks them on made-up events, with no network |
| `scripts/persist_brief.py` | Whenever persisting a briefing run's completion — artifact + evidence + action + config in one verified step. Use `--verify-only` to re-check without appending. |
