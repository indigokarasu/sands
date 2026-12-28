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

Facts are suggested from 540 days back to 180 days ahead, unless `days_back` and `days_ahead` say otherwise.

For search, a store on this computer (`events`, `mac`, `db`) is read back to its first event, and `google` 540 days back. `"days_back": "all"` reads everything everywhere, and `"days_ahead": "all"` everything ahead, except with `google`, where a repeating event has no end.

## What a record says

```
when: Tuesday 2027-01-05, 9:00 AM to 10:00 AM (3:00 PM to 4:00 PM Paris time)
where: Clay Hall
with: Robin (declined), Sam (no answer yet)
your answer: you accepted
calendar: mine
Bring the blue bowls
```

- The time is on the calendar's own clock, or on the clock of `time_zone`. The event's own zone follows when its clock shows another hour.
- "your answer" appears only in a calendar that is surely the user's: `primary` at Google, or one that a Mac says is theirs. In someone else's calendar the answer belongs to that person, who is then listed under "with".
- The dates of a series have one `group`, the id of the series.

## A calendar on a Mac

`"mac": true` reads the Calendar app's store. A path reads a copy of it. Repeating events come from the list of dates that macOS keeps for about two years on either side of today, and before that from the event's own repeat rule. An event that comes back every year without end, such as a birthday, is listed for those years only. An event from Google has the same id as with `google`, if the calendar has the same name.

Set `time_zone` on a computer that travels. Without it, every time is given on the computer's clock, and all records change when that clock does.

## A calendar in a database

`"db": "/path/to/events.db"` reads the table `events`. `{"path": ..., "table": ..., "columns": {"title": "subject"}}` names another table or view, and columns with other names. The connector finds these names without being told:

| Column | Usual names | What it holds |
|---|---|---|
| `id` | `event_id`, `id` | **required** |
| `title` | `summary`, `title` | **required** |
| `start` | `start` | **required**: `2027-01-05`, or `2027-01-05T09:00:00-05:00` |
| `end` | `end` | the same. For an all-day event the day after its last, as at Google |
| `all_day` | `all_day` | 0 or 1. Not needed when `start` is only a day |
| `calendar` | `calendar_name`, `calendar` | the name for `skip_calendars` |
| `where` | `location`, `place` | |
| `people` | `attendees`, `people`, `attendee_names` | names with commas between, or a JSON list of `{"name", "email", "response", "self"}` |
| `answer` | `answer` | what the user answered: `accepted`, `declined`, `tentative` or `needsAction` |
| `note` | `description`, `notes`, `note` | |
| `series` | `recurring_event_id`, `series` | the same for all dates of a repeating event |
| `time_zone` | `time_zone` | the event's own zone |
| `status` | `status` | `cancelled` leaves the event out |
| `link`, `updated` | `html_link` or `link`, `updated` | |

A time in UTC is given on the clock of `time_zone`. If that isn't set, the connector uses the event's own zone, and after that the computer's.

## Reading Google

The connector reads every calendar in full once a day. In between, a program that keeps running, such as Chronicle's server, asks Google only for what changed. Chronicle still gets the full list each time, so a deleted event, or a calendar you now leave out, is gone at the next refresh.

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
