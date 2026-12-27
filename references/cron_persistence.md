# Persistence Patterns for Scheduled Runs (ocas-sands)

Scheduled runs save their work with the scripts that ship with this skill. A refused approval is a stop: write nothing, record `degraded: approval_required` and tell the user.

## Resolve the data directory before writing

Sands keeps its state in one folder: `$SANDS_DATA_DIR`, or `$HERMES_HOME/commons/data/ocas-sands` when that isn't set. The shipped scripts all use this rule. If an older copy of the folder exists somewhere else, such as in a git checkout, don't write to it. A copy tracked by git can look like the real one and isn't.

## Use `scripts/persist_brief.py` for a brief

A brief needs four writes: the dated artifact, an evidence record, an action journal record, and the config timestamp. Done by hand, one of them is easily missed, and the run still looks complete. The script does all four in one process, then reads each one back from disk and checks it. It exits non-zero if any check fails.

```bash
python3 scripts/persist_brief.py --mode morning --payload-file /tmp/sands_morning_briefing.json
```

- **`--supersede`** replaces a record that already exists for the same day and stamps `supersedes.timestamp`. Without it, a day that is already recorded stops with exit 1, which guards against writing it twice.
- **`--verify-only`** repeats the checks and appends nothing.
- **Older records** may carry `brief_type` with no `mode` or `target_date`. The script matches those too.

Don't fill gaps in the journal later. A record written afterwards describes a run that nobody can check any more.

## Check a claim before you make it

Never report a write that you haven't verified in the same run. Read the artifact back, check that the evidence count went up by one, and check the config field. `evidence.jsonl` shows whether an earlier run did anything. The scheduler's "ok" only shows that the process ended.

## Count records, not lines

Blank lines between records make `wc -l` count too many, and nested fields make a text search count twice. Decode the file:

```python
import json

def count_records(path):
    raw = open(path, encoding="utf-8").read()
    dec, i, n = json.JSONDecoder(), 0, 0
    while i < len(raw):
        while i < len(raw) and raw[i].isspace():
            i += 1
        if i >= len(raw):
            break
        _, i = dec.raw_decode(raw, i)
        n += 1
    return n
```

If a count changes and you don't know why, compare it with a file that the run did not write before you call it data loss.

## Titles with emoji or quotes

Event titles often contain emoji (for example `🏺 Pottery class`). JSON with emoji or nested quotes breaks easily when it is quoted for a shell. Give `append_jsonl.py` a `-` as the record and send the JSON on standard input:

```bash
python3 scripts/append_jsonl.py "$DATA_DIR/evidence.jsonl" - < record.json
```

## `config.json` is not the list of calendars a brief reads

The briefing templates ask Google which calendars the account can read, and query all of them except the US holidays calendar and the work calendar. `OCAS_CALENDAR_IDS` pins the list, and `OCAS_CALENDAR_EXCLUDE` drops ids from it. `primary_calendar_ids` in `config.json` is what the travel check and the conflict scan use. A calendar that a brief finds and the config doesn't list is normal. Do not add a fixed list to a template to "fix" an empty day.

## `travel_check.py` only prints

It writes no evidence, no journal entry and no `last_travel_check`. The run that calls it saves a short record with `append_jsonl.py`, updates the config, and checks both before it reports. Compare the scheduler's last run time with the newest travel record: a newer run time with no record means that the run saved nothing.

## An empty result needs a control

The travel check skips all-day events, so "nothing scheduled" and "the query is broken" both give `no_timed_events`. Before you report an empty day, run the same script with `--target` on a date that is known to have events, and confirm that it finds them.
