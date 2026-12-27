# Sands — Google API Key and OAuth Token Reference

Where Sands finds its Google sign-in and API key. No key or token is stored in this skill.

## Google Places API Key

`scripts/travel_check.py` reads the key from the `GOOGLE_PLACES_API_KEY` environment variable, then from `google_places_api_key` in `config.json`. It looks nowhere else. The key is used for:
- Travel time calculations between events
- Location resolution for departure/arrival points

The key goes only to Google, together with the addresses to look up. Without a key, Sands computes no travel time and asks for a manual estimate.

## OAuth Token Discovery Order

Sands tries these in order:

1. `<gworkspace-creds>/credentials/<user-google-email>.json` — the account in `OCAS_OPERATOR_EMAIL`
2. `<gworkspace-creds>/credentials/<agent-email>.json` — the account in `OCAS_AGENT_EMAIL`, only if the user has set one

If neither works, it stops and asks the user to sign in again. The central `google_auth` helper renews tokens by itself.

## Token Refresh Pattern

The OAuth credential files contain `client_id`, `client_secret`, `refresh_token`, and `token_uri`. Use the central `google_auth` helper at `<hermes-home>/scripts/google_auth.py` for automatic token refresh.
