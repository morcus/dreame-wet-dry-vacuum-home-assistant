# Project guide

Home Assistant custom integration for Dreame wet & dry stick vacuums (domain `dreame_wet_dry_vacuum`), distributed through HACS. Code in `custom_components/dreame_wet_dry_vacuum/`, unit tests in `tests/` (no Home Assistant install needed).

## Checks before pushing

- `pytest`
- `uvx ruff@0.17.6 check .`: always use the Ruff version pinned in `.github/workflows/validate.yml`. Other versions report different rules; a local Ruff of another version is not a valid check.
- CI (`Validate`) runs HACS, hassfest, Ruff and pytest on Python 3.12 and 3.13. Keep it green on `main`.

## Code conventions

- Model-specific behaviour goes through the profiles in `models.py` (`h14_pro`, `h14_dual`, `h15_pro_heat`, `h15_mix`, `h15_foamwash`, `t16_pro_heat`, `t16_pro_steam`, `generic`). A new model gets a profile and a row in the README's Supported models table.
- Keep existing installations stable: never change an entity's unique ID, the option values of a select or enum sensor (they are its states, used in automations) or the storage keys (`h15_settings`, `t16_settings`).
- When an entity is removed or disabled, clean it up on existing installations once: match it by domain and unique ID in the entity registry, and record a flag in the config entry data so it runs only once (see the H14 and H15 cleanups in `__init__.py`). Never disable again an entity the user re-enabled.
- Never write a value the vacuum did not report: leave an unknown companion setting out of the batch, or refuse the change. A guessed default overwrites the user's own setting (HACS review of 2026-12-28).
- Add tests for every change, including the registry cleanup and the models it must not touch.
- User-facing strings go in `strings.json` and every file in `translations/`.
- Diagnostics are attached to public issues: every value goes through `redact()`, and property `1.5` (serial number) is masked, also in logs.

## Adding a model

- Ask for diagnostics downloaded right after the user changed settings one by one in the Dreamehome app, noting the order. `prop_changes` (last 10 distinct values of each property since Home Assistant started) and `mqtt_history` (last 100 MQTT messages) show which property each setting uses; debug logging is not needed.
- The `scan` section reads every property in `DIAGNOSTICS_SCAN_KEYS` once, from the cloud cache and from the vacuum: `refused` lists what the model does not have. The cache can be stale: when the two differ, trust `device`. The vacuum answers irregularly (0 to 20 of 90 properties on an H14 Pro on 2026-12-29, asleep, idle or cleaning): `no_answer` does not mean unsupported, and answers add up over several downloads (`earlier_props`) until Home Assistant restarts. The download must stay under 20 seconds (Android gives up after that), so the scan goes on in the background for up to 90 seconds: `still running` means that a second download has more.
- Changing the profile option or restarting Home Assistant clears these histories: the user changes the profile first, then the settings, then downloads.
- If `mqtt_history` stays empty, the `mqtt` section (broker's answer to the subscription, messages received, structure of ignored messages) tells whether nothing arrives or the format is not understood. MQTT push is not confirmed on every model: the fallback is two downloads with one setting changed in between, then `scan` → `device` → `changed_since_last_download` in the second. In `props`, only keys in the profile's live read list are read from the device; others come from the cloud cache.
- Controls (switches, selects, buttons) need a test on the real device before a stable release, unless they match the Dreamehome app's own code for that model and the model is marked **Experimental** in the README, in the release notes and with `tested=False` in its profile. Remove the mark once a user has confirmed the controls. Read-only sensors can come from diagnostics alone.

## Commits

- Short imperative subject, optionally prefixed with the model or area: `H15: …`, `H14: …`, `Docs: …`, `Tests: …`.
- Push to `main` directly; this is a single-maintainer repository.

## Releases

1. Bump `version` in `custom_components/dreame_wet_dry_vacuum/manifest.json`.
2. Commit `Release x.y.z`, tag `vx.y.z`, push `main` and the tag.
3. Wait until `Validate` is green on `main` and on the tag.
4. Build the file HACS installs, from the tag and with the component's files at the root of the archive: `git -c core.autocrlf=false archive --format=zip -o dreame_wet_dry_vacuum.zip vx.y.z:custom_components/dreame_wet_dry_vacuum`.
5. Only then create the GitHub release with that file: `gh release create vx.y.z dreame_wet_dry_vacuum.zip --verify-tag`. HACS requires the release to come after successful validation. A release without this file cannot be installed (`zip_release` in `hacs.json`), so never add it afterwards. GitHub counts its downloads.

Versioning: minor for a new model or feature, patch for fixes and documentation. Release title `vx.y.z — <short summary>`. Notes in English: what changed for users, which models are affected (say explicitly when one is not), any action users must take, and thanks to contributors.

## Contributor pull requests

- Review locally in a separate worktree: read the full diff, check every place that branches on the model profile, run pytest and Ruff 0.17.6.
- Merge with squash, pinned to the reviewed head commit (`gh pr merge N --squash --match-head-commit <sha>`), then thank the contributor on the PR.
- First-time contributors' CI waits for approval; it also runs on `main` after the merge.

## README

English, generic and user-facing: supported models first, features by category, one collapsible `<details>` section per model with its exact entities (checked against the code). No maintainer-only content (HACS checklist, CI details, release process).

## HACS default store

The repository is in the HACS default store since 2026-12-29 ([hacs/default#16411](https://github.com/hacs/default/pull/16411), merged). Keep it eligible: public, same name, MIT license (an open source license is required), description and topics set, issues enabled, HACS and hassfest passing with no ignored checks, at least one GitHub release.
