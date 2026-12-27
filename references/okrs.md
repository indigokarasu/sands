## OKRs

Universal OKRs from `spec-ocas-journal.md` apply to all runs. Skill-local OKRs are
declared in `references/schemas.md` and tracked over a 30-run window.

### Skill-local OKRs

| OKR | Metric | Direction | Target |
|---|---|---|---|
| `conflict_detection_accuracy` | fraction of real conflicts correctly identified and surfaced | maximize | 0.95 |
| `travel_time_api_success_rate` | fraction of `sands.logistics.travel` runs completing via Places/Routes API | maximize | 0.90 |
| `calendar_write_success_rate` | fraction of create/modify runs with no calendar API error | maximize | 0.98 |
| `schedule_adherence` | fraction of cron runs executing within 5 minutes of scheduled time | maximize | 0.95 |
| `data_integrity` | fraction of runs where evidence / decision / action records are consistent — no orphaned or missing entries | maximize | 0.99 |

### Measuring `data_integrity`

`scripts/persist_brief.py` writes all four records of a brief, reads each one back from
disk, and exits non-zero if a check fails. An incomplete run fails by itself instead of
waiting for an audit. See `references/cron_persistence.md`.
