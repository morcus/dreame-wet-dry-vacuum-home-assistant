# Project guide

Home Assistant custom integration for Dreame wet & dry stick vacuums (domain `dreame_wet_dry_vacuum`), distributed through HACS. Code in `custom_components/dreame_wet_dry_vacuum/`, unit tests in `tests/` (no Home Assistant install needed).

## Checks before pushing

- `pytest`
- `uvx ruff@0.17.6 check .`: always use the Ruff version pinned in `.github/workflows/validate.yml`. Other versions report different rules; a local Ruff of another version is not a valid check.
- CI (`Validate`) runs HACS, hassfest, Ruff and pytest on Python 3.12 and 3.13. Keep it green on `main`.

## Code conventions

- Model-specific behaviour goes through the profiles in `models.py` (`h14_pro`, `h14_dual`, `h15_pro_heat`, `generic`). A new model gets a profile and a row in the README's Supported models table.
- When an entity is removed or disabled, clean it up on existing installations once: match it by domain and unique ID in the entity registry, and record a flag in the config entry data so it runs only once (see the H14 and H15 cleanups in `__init__.py`). Never disable again an entity the user re-enabled.
- Add tests for every change, including the registry cleanup and the models it must not touch.
- User-facing strings go in `strings.json` and every file in `translations/`.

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

The inclusion request is [hacs/default#15867](https://github.com/hacs/default/pull/15867). While it waits for review:

- Do not comment on it, open a new one, ask others to comment, or update its branch (unless a maintainer asks to resolve a conflict).
- If a reviewer marks it as draft: fix the issues in this repository, then mark it "Ready for review".
- Keep the repository eligible: public, same name, description and topics set, issues enabled, HACS and hassfest passing with no ignored checks, at least one GitHub release.
