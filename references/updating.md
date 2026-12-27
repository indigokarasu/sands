# Updating Sands (`sands.update`)

Sands never updates by itself, and no scheduled job does it. `sands.update` runs only when the user asks for it.

## Steps

1. Tell the user which version is installed and which one is available, and show the new entries in `CHANGELOG.md`.
2. After the user says yes, install the new version the same way Sands was installed: through the platform's own skill manager, or with `git pull --ff-only` in a git checkout.
3. Stop if the skill folder has local edits, and show them. Don't discard them.

This skill ships no update script.

## What survives an update

The skill folder holds code and docs. Everything Sands records lives outside it and is not touched:

| Path | Contents |
|---|---|
| `{agent_root}/commons/data/ocas-sands/config.json` | Calendar ids, timezone, `auth_status`, `last_*` timestamps |
| `{agent_root}/commons/data/ocas-sands/*.jsonl` | Evidence, decisions, events and intents |
| `{agent_root}/commons/journals/ocas-sands/` | Action and observation journals |

## Afterwards

- `python3 scripts/append_jsonl.py --help` exits 0
- Every path in the Support File Map in SKILL.md exists
