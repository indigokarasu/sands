# ⚙️ Sands

  <img src="./assets/readme/hero.jpg" width="100%" alt="Sands">

Calendar management. Use for viewing, querying, creating, modifying, deleting, or analyzing calendar events. Handles natural-language scheduling, conflict detection with flexibility classification, free slot finding, travel time between appointments, recurring event management, and daily schedule briefings for Vesper. Do not use for reminders without calendar context, task management, or general time/timezone questions.

**Skill name:** `ocas-sands`
**Version:** 2.6.0
**Type:** 
**Layer:** productivity
**Author:** Indigo Karasu

---

## 📖 Overview

Calendar management. Use for viewing, querying, creating, modifying, deleting, or analyzing calendar events. Handles natural-language scheduling, conflict detection with flexibility classification, free slot finding, travel time between appointments, recurring event management, and daily schedule briefings for Vesper. Do not use for reminders without calendar context, task management, or general time/timezone questions.

---

## 🔧 Capabilities

- `sands.calendar.query` — pull events for a time window; merged view with work busy overlay
- `sands.event.create` — create event from natural language with conflict pre-check and smart duration defaults
- `sands.event.modify` — update event with recurring scope control and post-modify conflict re-check
- `sands.event.delete` — cancel event with travel block cleanup and recurring scope control
- `sands.event.undo` — revert most recent calendar action (within 24 hours)
- `sands.schedule.free` — find available time slots for a given duration with constraints
- `sands.schedule.conflicts` — analyze time window for conflicts with flexibility classification. See `references/conflict-report-format.md` for output template.
- `sands.logistics.travel` — work out travel time between events with Google's Routes API, and insert a block after you agree
- `sands.briefing.generate` — generate structured schedule summary for Vesper emission
- `sands.status` — skill health, configured calendars, API connectivity, current timezone
- `sands.journal` — write journal for the current run; called at end of every run
- `sands.update` — update the skill, only when you ask
- `sands.chronicle.sync` — suggest trips and personal events to Chronicle for review. Off until you turn it on
- `templates/` — the morning and evening briefing scripts

---

## 🔒 What it uses

- **Google Calendar**, with the account you signed in with. It changes events only when you ask.
- **The Calendar app's store on a Mac**, only if you set `mac` for the connector. Sands opens it read-only.
- **Google Routes and Places**, only if you set an API key. They get the addresses of your events and where you leave from.
- **Background jobs**: a morning and an evening brief, a conflict scan and a travel check. None runs until you say which ones you want, and they only read the calendar.
- **Chronicle**: off until you turn it on. Medical appointments are left out unless you ask for them.
- **JEV**, only if you set `SANDS_JEV_DIR`. The conflict scan then sends it the title, place and calendar name of overlapping events.
- **Its own records**, kept on your machine. They hold event titles, times and places.

Sands does not update itself, and it does not work around a refused approval or a refused sign-in. It stops and tells you.

---

## 🔌 Use it from any agent

Sands needs an agent with calendar tools to schedule things, but anything can read the calendar through it. This prints matching events as JSON and changes nothing:

```bash
python3 scripts/sands_connector.py search '{"query": "dentist"}' --options '{"events": "/path/to/events.json"}'
```

Each event comes with its time in words, such as "Tuesday 2027-01-05, 9:00 AM to 10:00 AM", and with who comes and what you answered. Ask for "next dentist" or "last haircut" and the right date comes first.

It reads one of these:

| Option | What it is |
|---|---|
| `events` | a file of Google Calendar events |
| `google` | your calendars at Google, live. Needs a sign-in file with `client_id`, `client_secret` and `refresh_token`. Read-only access to Calendar is enough |
| `mac` | the Calendar app's own store on a Mac, with the calendars of every account in it. No sign-in |
| `db` | a SQLite database with one row per event |

```json
{"google": {"credentials": "/path/to/google.json", "calendars": {"personal": "primary"}}, "home": ["Exampleton"]}
```

```json
{"mac": true, "time_zone": "Europe/Paris", "skip_calendars": ["Work"]}
```

`mac` needs Full Disk Access for the program that runs it. macOS asks for that in System Settings, under Privacy & Security. You can also give it the path of a copy of the store.

These work with all four:

- `skip_calendars` leaves calendars out of everything, by the name each source gives them. With `mac`, the name of an account leaves out all of its calendars.
- `days_back` and `days_ahead` say how much to read, in days or `"all"`. Without them it reads everything in the past and 180 days ahead. With `google` it reads 540 days back.
- `time_zone` is the zone that times are given in.
- `home` names the places that are not a trip.

The connector refuses a misspelt option, so a typo can't let a private calendar in. The columns for `db` and the details are in `references/chronicle_sync.md`.

The other methods are `get`, `changes`, `propose`, `health` and `describe`. They are the connector interface of [Chronicle](https://github.com/indigokarasu/chronicle-agent-context-and-memory/blob/main/docs/connectors.md), so Chronicle can search your calendar together with everything else it knows, from Hermes, Claude or any other agent. `propose` suggests trips and personal events for memory, and medical appointments only when you ask for them with `"propose": ["travel", "personal", "medical"]`. Chronicle keeps each suggestion for review. Sands works without Chronicle.

---

## 📊 Outputs

See `SKILL.md` for outputs, journals, and persistence rules.

---

## 📄 Files

| File | Purpose |
|---|---|
| `SKILL.md` | Skill definition |
| `references/` | Supporting documentation |
| `scripts/` | Helper scripts |


## Changelog

- [2.1.4] - 2026-04-12
- Added
- [2026-04-04] Spec Compliance Update
- Changes
- Validation
- [2.1.1] - 2026-04-08
- Storage Architecture Update
- [2.1.0] - 2026-04-08

---

## 📚 Documentation

Read `SKILL.md` for operational details, schemas, and validation rules.

Read `references/` for detailed specifications and examples.


---

## 📄 License

MIT License — see `LICENSE` for details.
