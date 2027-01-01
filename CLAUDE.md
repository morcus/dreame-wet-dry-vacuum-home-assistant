# Project guide

Home Assistant custom integration for Dreame wet & dry stick vacuums (domain `dreame_wet_dry_vacuum`), distributed through HACS. Code in `custom_components/dreame_wet_dry_vacuum/`, unit tests in `tests/` (no Home Assistant install needed), tests inside a real Home Assistant with a fake Dreame cloud in `tests_ha/`.

## Checks before pushing

- `pytest`
- `uvx ruff@0.17.6 check .`: always use the Ruff version pinned in `.github/workflows/validate.yml`. Other versions report different rules; a local Ruff of another version is not a valid check.
- `uvx --python 3.14 --with homeassistant --with pycryptodome --with paho-mqtt --with pytest-asyncio --with pytest-timeout pytest tests_ha`: also works on Windows.
- CI (`Validate`) runs HACS, hassfest, Ruff and pytest on Python 3.12 and 3.13. All of them must pass, with no ignored checks.
- CI (`Home Assistant`) runs `tests_ha` every night and on each push, on the oldest version allowed in `hacs.json`, the current one and the beta. A failure on the beta only announces a change to prepare for: it does not block a release.
- `tests_ha/published_entities.json` lists the entities of the last release. Never edit it to make a test pass: a missing entity or option breaks the users' automations. Only an intended removal, with its cleanup, is taken out of it. A new model gets a vacuum in `tests_ha/fake_cloud.py`.

## Code conventions

- Model-specific behaviour goes through the profiles in `models.py` (`h14_pro`, `h14_dual`, `h15_pro_heat`, `h15_pro`, `h15_mix`, `h15_foamwash`, `t16_pro_heat`, `t16_pro_steam`, `generic`). A new model gets a profile and a row in the README's Supported models table.
- Keep existing installations stable: never change an entity's unique ID, the option values of a select or enum sensor (they are its states, used in automations) or the storage keys (`h15_settings`, `t16_settings`).
- When an entity is removed or disabled, clean it up on existing installations once: match it by domain and unique ID in the entity registry, and record a flag in the config entry data so it runs only once (see the H14 and H15 cleanups in `__init__.py`). Never disable again an entity the user re-enabled.
- Never write a value the vacuum did not report: leave an unknown companion setting out of the batch, or refuse the change. A guessed default overwrites the user's own setting.
- A write can take 15 seconds and repeats settings the user did not change: a value the vacuum pushes for one of these meanwhile is the real one, never put the old one back (`_apply_written_values`).
- Never ask the vacuum for `1.47` and `1.64` (`LAST_CLEAN_KEYS`): outside a cleaning its answers seem to be its own clock and 0, and end up in the cloud cache. Read them from the cache only.
- Add tests for every change, including the registry cleanup and the models it must not touch.
- User-facing strings go in `strings.json` and every file in `translations/`. `he.json` is incomplete: add the new strings, the missing ones show in English.
- Diagnostics are attached to public issues: every value goes through `redact()`, and property `1.5` (serial number) is masked, also in logs.
- Logs and error messages are shared publicly too: never put a cloud reply, an account detail or the device ID in them, only the status and codes (`_describe_reply`, `_loggable_message` in `api.py`).
- The Dreamehome app's code is proprietary: use the values it sends, never copy or commit the code.

## Adding a model

- Ask for diagnostics downloaded right after the user changed settings one by one in the Dreamehome app, noting the order. `prop_changes` (last 10 distinct values of each property since Home Assistant started) and `mqtt_history` (last 100 MQTT messages) show which property each setting uses, and `write_history` (last 50 H15 / T16 writes) shows what Home Assistant sent and what was answered; debug logging is not needed.
- The `scan` section reads every property in `DIAGNOSTICS_SCAN_KEYS` once, from the cloud cache and from the vacuum (cache only for `LAST_CLEAN_KEYS`): `refused` lists what the model does not have. The cache can be stale: when the two differ, trust `device`, and see in `cache` → `updated` when the cloud saved each value. The vacuum answers irregularly (0 to 20 of 90 properties on an H14 Pro on 2026-12-29, asleep, idle or cleaning): `no_answer` does not mean unsupported, and answers add up over several downloads (`earlier_props`) until Home Assistant restarts. The download must stay under 20 seconds (Android gives up after that), so the scan goes on in the background for up to 90 seconds: `still running` means that a second download has more.
- The `app` section holds the settings file the Dreamehome app uses for the model (`get_app_settings`: hot water, lifting arm, light, ...), read with the user's own account, so it should also work for models of other regions (not confirmed yet). Models with the same `app_code` share the same app code. `still running`: a second download has it.
- Changing the profile option or restarting Home Assistant clears these histories: the user changes the profile first, then the settings, then downloads.
- If `mqtt_history` stays empty, the `mqtt` section (broker's answer to the subscription, messages received, structure of ignored messages) tells whether nothing arrives or the format is not understood. MQTT push is not confirmed on every model: the fallback is two downloads with one setting changed in between, then `scan` → `device` → `changed_since_last_download` in the second. In `props`, only keys in the profile's live read list are read from the device; others come from the cloud cache.
- Controls (switches, selects, buttons) need a test on the real device before a stable release, unless they match the Dreamehome app's own code for that model and the model is marked **Experimental** in the README, in the release notes and with `tested=False` in its profile. Remove the mark once a user has confirmed the main controls; a remaining or new control that matches the app's code may then stay unconfirmed if the README and the release notes say so. Read-only sensors can come from diagnostics alone.
- Property meanings live in `const.py`, `models.py` and the tests: do not add a separate mapping document, it goes out of date.

## Commits and pull requests

- Short imperative subject, optionally prefixed with the model or area: `H15: …`, `H14: …`, `Docs: …`, `Tests: …`.
- Do not change `version` in `manifest.json` in a pull request: the maintainer does it at release time.

## README

English, generic and user-facing: supported models first, features by category, one collapsible `<details>` section per model with its exact entities (checked against the code). The Supported models table only gives the model, its ID and its status (Supported, Experimental or Read-only), sorted by range: features go in the sections per model, and there is no mention of who tested what. No maintainer-only content (HACS checklist, CI details, release process).
