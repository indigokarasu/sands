# Sands → Chronicle Sync

Sands can suggest facts from the calendar, such as a trip or a wedding, for [Chronicle](https://github.com/indigokarasu/chronicle-agent-context-and-memory) to remember.

**It is off by default.** Turn it on only after the user has agreed, and tell them what it does first: which calendars it reads, which kinds of events it suggests, and that Chronicle keeps what the user accepts. Medical events are left out unless the user asks for them by name. Turn it off when the user says so.

## How it works

`scripts/sands_connector.py` reads the events and suggests facts. Chronicle holds every suggestion for review, and nothing becomes a memory until it is accepted there. Sands never writes to Chronicle's database.

Set it up in one of two ways:

- **From Chronicle:** name the script as a connector in Chronicle's settings, with `propose: true`. Chronicle then asks for suggestions itself. The README shows the options.
- **By hand:** `sands.chronicle.sync` runs the script once and shows the user what it would suggest:

```bash
python3 scripts/sands_connector.py propose --options '{"google": {"credentials": "/path/to/google.json"}, "home": ["Exampleton"]}'
```

A weekly job (`sands:chronicle-sync`) is registered only if the user asks for it.

## What gets suggested

| Kind | Chronicle attribute | Event criteria | Default |
|---|---|---|---|
| `travel` | `traveling_to` | A location away from home, with a travel word (flight, hotel, trip, stay, vacation) or lasting several days | on |
| `personal` | `attended_event` | Birthday, anniversary, wedding, concert, show, graduation | on |
| `medical` | `had_appointment` | Appointments with a doctor, dentist, therapist or clinic | **off** |

To include medical events the user has to turn them on: `"propose": ["travel", "personal", "medical"]`.

**Never suggested:** recurring events, declined or cancelled events, and busy, blocked, focus or reminder entries. `skip_calendars` leaves whole calendars out, such as one that belongs to someone else in the household. `home` lists the places that are not a trip.

## Window

540 days back and 180 days ahead, unless `days_back` and `days_ahead` say otherwise.

## Value text

- **traveling_to:** `"Trip to Lisbon, 2031-07-01 to 2031-07-05: Birthday trip"`
- **attended_event:** `"Robin's wedding on 2031-07-06 at Example Hall"`
- **had_appointment:** `"Dentist appointment on 2031-04-15 at 1 Example St"`

## Classification pitfalls

1. **"Visit" is ambiguous.** Medical words win over travel words, so "Appointment: visit at Example Clinic" is not a trip.
2. **A title can sound medical without being so.** That is one reason why every suggestion waits for review.
3. **All-day birthdays add up.** Put a birthday calendar in `skip_calendars` if the list gets noisy.
4. **A trip with no location** is not suggested, because there is no place to name.

## Recording a run

After `sands.chronicle.sync`, set `last_chronicle_sync` in `config.json` and append an evidence record with the number of suggestions per kind. Don't copy event titles into it.
