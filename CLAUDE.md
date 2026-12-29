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
- The `scan` section reads every property in `DIAGNOSTICS_SCAN_KEYS` once, from the cloud cache and from the vacuum: `refused` lists what the model does not have. The cache can be stale: when the two differ, trust `device`. The vacuum answers irregularly (0 to 20 of 90 properties on an H14 Pro on 2026-12-29, asleep, idle or cleaning): `no_answer` does not mean unsupported, and answers add up over several downloads (`earlier_props`) until Home Assistant restarts.
- Changing the profile option or restarting Home Assistant clears these histories: the user changes the profile first, then the settings, then downloads.
- If `mqtt_history` stays empty, the `mqtt` section (broker's answer to the subscription, messages received, structure of ignored messages) tells whether nothing arrives or the format is not understood. MQTT push is not confirmed on every model: the fallback is two downloads with one setting changed in between, then `scan` → `device` → `changed_since_last_download` in the second. In `props`, only keys in the profile's live read list are read from the device; others come from the cloud cache.
- Controls (switches, selects, buttons) need a test on the real device before release; read-only sensors can come from diagnostics alone.

## Commits

- Short imperative subject, optionally prefixed with the model or area: `H15: …`, `H14: …`, `Docs: …`, `Tests: …`.
- Push to `main` directly; this is a single-maintainer repository.

## Releases

1. Bump `version` in `custom_components/dreame_wet_dry_vacuum/manifest.json`.
2. Commit `Release x.y.z`, tag `vx.y.z`, push `main` and the tag.
3. Wait until `Validate` is green on `main` and on the tag.
4. Only then create the GitHub release (`gh release create vx.y.z --verify-tag`). HACS requires the release to come after successful validation.

Versioning: minor for a new model or feature, patch for fixes and documentation. Release title `vx.y.z — <short summary>`. Notes in English: what changed for users, which models are affected (say explicitly when one is not), any action users must take, and thanks to contributors.

## Contributor pull requests

- Review locally in a separate worktree: read the full diff, check every place that branches on the model profile, run pytest and Ruff 0.17.6.
- Merge with squash, pinned to the reviewed head commit (`gh pr merge N --squash --match-head-commit <sha>`), then thank the contributor on the PR.
- First-time contributors' CI waits for approval; it also runs on `main` after the merge.

## README

English, generic and user-facing: supported models first, features by category, one collapsible `<details>` section per model with its exact entities (checked against the code). No maintainer-only content (HACS checklist, CI details, release process).

## HACS default store submission

The inclusion request is [hacs/default#16411](https://github.com/hacs/default/pull/16411). The first one, hacs/default#15867, was closed because the license was not open source; the repository has been under MIT since v0.7.3. While it waits for review:

- Do not comment on it, open a new one, ask others to comment, or update its branch (unless a maintainer asks to resolve a conflict).
- Check its **reviews** as well as its comments (`gh pr view 16411 --repo hacs/default --json reviewDecision,latestReviews,comments`): a review is not listed among the comments.
- If a reviewer requests changes: fix them on `main` and in a new **stable** release, then re-request the review from that reviewer, without a comment. If they mark it as draft, mark it "Ready for review" after the fix.
- Keep the repository eligible: public, same name, MIT license (an open source license is required), description and topics set, issues enabled, HACS and hassfest passing with no ignored checks, at least one GitHub release.
