## [2.6.0] - 2026-12-28

### Added
- The connector reads a calendar that is already on the computer. `mac` reads the Calendar app's store with the calendars of every account, and `db` reads a SQLite database with one row per event. Neither needs a Google sign-in.
- It says who comes and what you answered, such as "Robin (declined)" and "waiting for your answer". In someone else's calendar the answer is shown as theirs.
- "Next" and "last" in a search put the right date first. Other searches put what lies ahead first, soonest first.
- `time_zone` sets the zone that times are given in.
- `days_back` and `days_ahead` take `"all"`.
- It tells Chronicle to go by date and to show one result per title, how far back it reaches, and how many events it leaves out. Chronicle 5.17.0 and older ignore this.

### Changed
- Times are in words: "Tuesday 2027-01-05, 9:00 AM to 10:00 AM". An event from another time zone has both times. Record ids and the `when` field stay as they were. Chronicle embeds the changed texts again by itself.
- A file of events is read back to its first event. It used to stop at 540 days. Google keeps 540 days, and so do suggested facts everywhere.
- The connector asks Google only for what changed since the last read, and reads everything once a day.
- It refuses a misspelt option. A name in `skip_calendars` that matches no calendar shows up in `health`, and capital letters no longer matter there.
- It keeps up to 30,000 characters of an event's description. The limit was 4,000.

## [2.5.1] - 2026-12-27

### Changed
- **A refused approval is a stop.** Scheduled runs use only the scripts that ship with Sands. The notes no longer describe other ways to run code when approval is refused.
- **A refused sign-in is a stop too.** Sands asks you to sign in again. It tries a second account only if you set `OCAS_AGENT_EMAIL`.
- **Background jobs are your choice.** `sands.init` lists them and registers only the ones you want.
- **The Chronicle sync is off until you turn it on.** It uses `scripts/sands_connector.py`, so Chronicle holds each suggestion for review. Medical appointments are left out unless you ask for them.
- `travel_check.py` reads its Google key from `GOOGLE_PLACES_API_KEY` or `config.json`, and nowhere else.
- The scripts find their folders through `SANDS_DATA_DIR` and `HERMES_HOME`.
- The conflict scan treats an event with any other attendee as fixed. It asks the optional JEV service only if you set `SANDS_JEV_DIR`.
- `append_jsonl.py` takes a record on standard input when you pass `-`.
- The description and README say which services Sands uses and what it sends them.
- The reference notes are shorter.

### Added
- `tests/test_scripts.py` checks the briefings, the travel check and the persistence script on made-up events, with no network.

### Removed
- The nightly update job. Sands updates only when you ask.
- `briefing_morning_regression.py` and `travel_check_first_leg_regression.py`, which needed a live calendar. The new tests take their place.

## [2.5.0] - 2026-12-27

### Added
- **`scripts/sands_connector.py`** reads calendar events from any agent, from a file of events or live from Google Calendar. It cannot create, move or delete one. It follows version 1 of the connector interface that Chronicle 5.13.0 reads, and can suggest trips and personal events for memory. Medical appointments are left out unless you turn them on. Tests with made-up events run on every push.

### Changed
- `travel_check.py` signs in with `OCAS_OPERATOR_EMAIL`, then `OCAS_AGENT_EMAIL`, or else the sign-in helper's own account.
- `briefing_morning_regression.py` reads both calendar settings from the environment and stops with a clear message without them.
- `travel_check_first_leg_regression.py` looks for its captured day in Sands' data folder. If you use that script, make the capture again with the command in the file.

### Removed
- Old examples in the notes, templates and test data. New ones, made up, take their place.

## [2.1.4] - 2026-04-12

## [2.3.0] - 2026-09-16

### Changed
- **Activation & fallback declarations** — added `metadata.activation.requires_tools: ["workspace_mcp"]` and `fallback_for_tools: ["google_api_fallback"]` to SKILL.md frontmatter per `spec-ocas-skill-improvements.md`.


### Added
- Briefing time window definitions: morning scope = today, evening scope = tomorrow (timeMin/timeMax)
- OAuth staleness note: re-authenticate on auth error rather than suppressing

## [2026-04-04] Spec Compliance Update

### Changes
- Added missing SKILL.md sections per ocas-skill-authoring-rules.md
- Updated skill.json with required metadata fields
- Ensured all storage layouts and journal paths are properly declared
- Aligned ontology and background task declarations with spec-ocas-ontology.md

### Validation
- ✓ All required SKILL.md sections present
- ✓ All skill.json fields complete
- ✓ Storage layout properly declared
- ✓ Journal output paths configured
- ✓ Version: 2.0.0 → 2.0.1

# CHANGELOG

## [2.4.0] - 2026-09-27

### Fixed
- **D9 (live hazard): briefing templates executed a full run on `--help`.** Neither `templates/sands_briefing_morning.py` nor `templates/sands_briefing_evening.py` had a `__main__` guard, so probing `--help` fell through to a live multi-account OAuth attempt and wrote `/tmp/sands_{morning,evening}_briefing.json`. Both now carry a pre-import `--help`/`-h` guard (exits 0, zero side effects) and a `--dry-run` flag that suppresses the JSON write.
- **Broken `sys.path` in the morning template.** It used the literal string `'os.path.expanduser("~/.hermes")/scripts'` — no expansion, so `google_auth_mcp` was never importable from the template. The evening template had a missing closing paren, `~/.hermes/scripts` (no `/scripts` segment). Both now use `os.path.expanduser(os.environ.get("HERMES_HOME", "~/.hermes")) + "/scripts"`.
- **Hardcoded `-07:00` query offsets in both templates.** The window was built with PDT always, so every PST target date (roughly Nov–Mar) was shifted an hour and returned no events or wrong-day events — the exact failure SKILL.md's own DST gotcha warns about. Both now derive the offset per TARGET date via `zoneinfo` from `OCAS_TIMEZONE`. Verified across PDT, PST, and both DST transition days (a midnight-of-transition-day window is still PST, since the switch is at 2am).

### Added
- `metadata.hermes.config` declaring the five env vars the scripts actually read, plus `required_environment_variables` for the two that need setup.
- `references/self-update-sands.md` — this was cited twice in SKILL.md and did not exist.
- Error Handling table (9 failure/symptom/handling rows) in SKILL.md; I/O examples for JSONL append, safe brief probe, and windowed query.
- "Why" rationale for each of the six Hard boundaries.
- Support File Map rows with When-to-read triggers for the 9 previously unmapped/undifferentiated files.
- `templates/**` to `includes:`.

### Changed
- Frontmatter: removed the non-standard `warning:` key (was a false-trigger-rate annotation, not a spec field — and YAML-parse-hostile), expanded `description` with keywords and a NOT clause, moved tags under `metadata.hermes` only, expanded triggers 5→8, version 2.3.0→2.4.0.
- Gotchas section collapsed from 34 inline lines to a 3-item summary + pointer; the genuinely unique items moved into `references/gotchas.md` under new Script Execution / Overlap & Edge Cases / State sections. The three "reference files are 0 bytes" claims were stale — those files are populated.

## [2.1.1] - 2026-04-08

### Storage Architecture Update

- Replaced $OCAS_DATA_ROOT variable with platform-native {agent_root}/commons/ convention
- Replaced intake directory pattern with journal payload convention
- Added errors/ as universal storage root alongside journals/
- Inter-skill communication now flows through typed journal payload fields
- No invented environment variables — skills ask the agent for its root directory


## [2.1.0] - 2026-04-08

### Multi-Platform Compatibility Migration

- Adopted agentskills.io open standard for skill packaging
- Replaced skill.json with YAML frontmatter in SKILL.md
- Replaced hardcoded ~/openclaw/ paths with {agent_root}/commons/ for platform portability
- Abstracted cron/heartbeat registration to declarative metadata pattern
- Added metadata.hermes and metadata.openclaw extension points
- Compatible with both OpenClaw and Hermes Agent


## [2.0.0] - 2026-04-02

### Changed
- SKILL.md rewritten to comply with OCAS architecture standards (528 → ~280 lines)
- Commands renamed to hierarchical dot-notation: sands.calendar.query, sands.event.create, sands.event.modify, sands.event.delete, sands.event.undo, sands.schedule.free, sands.schedule.conflicts, sands.logistics.travel, sands.briefing.generate
- Cron registration updated to use correct openclaw cron CLI syntax (--cron, --session isolated, --message, --light-context, --tz)
- Background task commands updated to match new hierarchical names
- Section ordering aligned with build template

### Added
- Frontmatter fields: source, install (were missing)
- Run completion, Hard boundaries, Self-update, Support file map sections
- sands.journal command
- requires.credentials in skill.json for GOOGLE_PLACES_API_KEY
- New reference files: calendar_config.md, recurring_events.md, conflict_detection.md

### Removed
- Inline detail sections from SKILL.md moved to references/

## [1.2.0] - 2026-04-02

### Added
- Background tasks: sands:morning-brief, sands:evening-brief, sands:conflict-scan, sands:travel-check, sands:update
- sands.init command for directory/config/cron setup on first run
- sands.update command for self-update from GitHub

### Fixed
- Missing scheduled_tasks in skill.json

## [1.1.1] - 2026-04-02

### Changed
- Fixed missing skill_type and filesystem fields in skill.json

## [1.1.0] - 2026-04-02

### Added
- sands.delete, sands.free, sands.undo commands
- Timezone awareness, recurring event handling, multi-mode travel
- Smart duration defaults, attendee management, morning brief day-at-a-glance

## [1.0.0] - 2026-03-31

### Added
- Initial release: query, create, modify, conflicts, travel, brief, status
- Work calendar busy overlay, Google Places integration, conflict classification
