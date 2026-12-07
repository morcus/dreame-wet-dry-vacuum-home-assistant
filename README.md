# Dreame Wet & Dry Vacuum — Home Assistant integration

[![hacs_badge](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://github.com/hacs/integration)

A custom [Home Assistant](https://www.home-assistant.io/) integration for **Dreame wet & dry stick vacuums**, developed and tested against the **Dreame H14 Pro** (`dreame.hold.w2306e`), with support for the **Dreame H14 Dual** (`dreame.hold.w2318b`) and the **Dreame H15 Pro Heat** (`dreame.hold.w2449e` and `dreame.hold.w2449g`). See [Supported models](#supported-models).

It connects to the Dreame cloud, authenticates with your Dreame account, and exposes the device's status, statistics, consumables, alerts and settings as Home Assistant entities. Live state updates are delivered through the cloud **MQTT push** feed, with a periodic web poll as a fallback.

> ⚠️ This is an **unofficial** integration. It is not affiliated with, endorsed by, or supported by Dreame. Use at your own risk. The cloud API is undocumented and may change at any time.

---

## Features

This is a *wet & dry stick* vacuum (not a robot), so there is **no `vacuum` entity**. Instead the integration exposes the device through standard entity platforms. The lists below are for the **H14 Pro** and **H14 Dual**; the H15 Pro Heat has its own set, described [further down](#h15-pro-heat).

### Sensors
- **State** — current activity (mopping, drying, self-cleaning, charging, …)
- **Battery** level (%)
- **Washing / drying progress** levels (real-time, MQTT only)
- **Totals & history** — total run time, total clean count, last clean time and duration, history start, last self-clean / drying cycle durations (diagnostic)
- **Consumables** — front roller brush and filter (plus the back roller brush on the H14 Dual): hours remaining, with % and minutes as attributes
- **Detergent dosing mode** (diagnostic)
- **Warnings** and **error codes** (raw values, diagnostic)

### Binary sensors
- Online, charging

### Binary sensors (alerts)
- Clean-water tank empty
- Detergent empty
- Dirty-water tank full / missing / needs cleaning
- Self-cleaning recommended (dirty brush/tube)
- Auto-detergent state

### Switches
- Light, auto detergent mixing, automatic rinse, automatic drying, self-clean before scheduled drying, custom mode, electrolysis (custom mode)

### Numbers
- Voice volume (0 / 30 / 60), and custom-mode settings (suction power, water flow)

### Time
- Scheduled drying time (with `schedule_enabled` and `schedule_days` attributes)

### Selects
- Traction force (light / balanced / strong)
- Drying mode (ultra-fast / quiet)
- Self-cleaning mode (quick / deep / smart)

### Buttons
- Start self-cleaning
- Start self-drying

> The Dreame cloud does not keep the vacuum's settings: they are read directly from the vacuum at start-up and every 5 minutes, so changes made in the Dreamehome app show up in Home Assistant within 5 minutes.
>
> On upgrade, existing H14 Pro installations automatically have unsupported ghost entities removed and redundant diagnostic sensors disabled by default (they can be re-enabled at any time from the entity list).

Entity names are translated (English, French, German, Russian, Korean, Simplified Chinese, Hindi, Tamil, and partially Hebrew) and follow your Home Assistant UI language. Corrections from native speakers are welcome, especially for the Russian, Korean, Chinese, Hindi and Tamil translations.

---

### H14 Dual

The H14 Dual reports the same properties as the H14 Pro, so it gets every H14 Pro entity listed above. It also has a second roller brush, shown as the **Back roller brush** consumable. Its readings and controls were checked against the Dreamehome app on a real device; the tank alerts have not been seen on this model yet.

---

### H15 Pro Heat

The H15 Pro Heat uses a different property layout from the H14. The integration detects the model and adds the H15 controls, named as in the Dreamehome app:

- **Mopping:** cleaning mode, suction, water level, hot water, glidewheel traction, roller brush moisture sensitivity, cleaning solution ratio.
- **Washing and drying:** self-cleaning and drying modes, automatic wash & dry, smart drying, smart moisture protection, the wash & dry schedule and its days.
- **Device:** voice volume and language pack, firmware version (read-only update entity).
- **Cleaning record:** cleaning time today / 7 days / 30 days with the dirt-level split, sessions in the last 7 days, last cleaning.
- **Maintenance:** roller brush and filter remaining (percent and hours), water tank and detergent alerts.

The last known app settings are cached, so they survive Home Assistant restarts until the device reports them again. Mapping sources and confidence are documented in [H15_MAPPING.md](H15_MAPPING.md).

---

## Supported models

| Model | Dreame model ID | Support level |
|---|---|---|
| **H14 Pro** | `dreame.hold.w2306e` | Full (tested) |
| **H14 Dual** | `dreame.hold.w2318b` | Full (community-tested; H14 Pro features plus back roller brush) |
| **H15 Pro Heat** | `dreame.hold.w2449e`, `dreame.hold.w2449g` | Full (community-tested) |
| **Other models** | Any other `dreame.hold.*` | Read-only (battery, state, online, charging) |

Unlisted models start in **Generic (read-only)** mode so the integration never sends unchecked commands to an unknown vacuum. To help add support for your model, open a **New model support** GitHub issue with your diagnostics export (see [Troubleshooting](#troubleshooting)) and the matching values shown in the Dreamehome app. Adding write controls (switches, selects, buttons) also requires a quick test on a real device.

You can override the detected profile from the integration's **Configure → Device profile** option (for instance to test a closely related model). Existing installations of an unlisted model upgraded from an earlier version automatically keep the **H14 Pro** profile they had before; you can switch them back to **Automatic** or **Generic (read-only)** in the options at any time. This applies to an **H14 Dual** installed before version 0.5.0: set its profile back to **Automatic** to get the H14 Dual profile and its back roller brush. After a profile change, entities the new profile does not provide stay listed as unavailable; you can delete them from the entity list.

---

## Requirements

- Home Assistant **2025.1.0** or newer
- A **Dreame** account (the same one you use in the Dreamehome app) with your vacuum already added
- Network access from Home Assistant to the Dreame cloud (EU, US, China, Singapore, Russia, India, Korea, Taiwan and other Dreame servers; **Automatic** finds yours)

Python dependencies (`pycryptodome`, `paho-mqtt`) are installed automatically by Home Assistant from the integration's `manifest.json`.

---

## Installation

### Option A — HACS (recommended)

1. Make sure [HACS](https://hacs.xyz/) is installed.
2. In Home Assistant go to **HACS → Integrations → ⋮ (top-right) → Custom repositories**.
3. Add this repository:
   - **Repository:** `https://github.com/morcus/dreame-wet-dry-vacuum-home-assistant`
   - **Category:** `Integration`
4. Find **Dreame Wet & Dry Vacuum** in the HACS list and click **Download**.
5. **Restart Home Assistant.**

Once this repository is published to the [HACS default store](https://hacs.xyz/docs/publish/include), steps 2–3 will no longer be needed — it will be searchable directly in HACS.

### Option B — Manual

1. Copy the folder `custom_components/dreame_wet_dry_vacuum/` into your Home Assistant `config/custom_components/` directory.
2. **Restart Home Assistant.**

---

## Configuration

1. Go to **Settings → Devices & Services → Add Integration**.
2. Search for **Dreame Wet & Dry Vacuum**.
3. Enter your **Dreame account email** and **password**. Choose **Automatic** to find your Dreame server, or select a region manually. Automatic mode signs in once with the country set in Home Assistant and then checks the known Dreame servers with that session; your password is never sent to more than one server.
   Devices added before this option existed keep their region and keep signing in exactly as before; to use automatic discovery, remove and re-add the device.
4. If your account has more than one device, pick the vacuum you want to add.

The integration creates one device with all of its entities. State is updated in real time via MQTT, with a web poll every 5 minutes as a safety net.

---

## HACS compatibility — what's required & what's done

For reference, here is the checklist HACS uses to validate a custom **integration** repository, and how this project meets it.

| Requirement | Status | Notes |
|---|---|---|
| Integration lives in `custom_components/<domain>/` | ✅ | `custom_components/dreame_wet_dry_vacuum/` |
| `manifest.json` with `domain`, `name`, `version` | ✅ | required for custom integrations |
| `manifest.json` `documentation` URL | ✅ | points to this repository |
| `manifest.json` `issue_tracker` URL | ✅ | points to the GitHub issues page |
| `manifest.json` `codeowners` | ✅ | `["@morcus"]` |
| `hacs.json` in repository root | ✅ | `name`, `content_in_root: false`, `render_readme`, `homeassistant` |
| `README.md` in repository root | ✅ | this file (`render_readme: true`) |
| `LICENSE` in repository root | ✅ | The Unlicense (public domain) |
| CI validation (HACS Action + hassfest) | ✅ | `.github/workflows/validate.yml`, which also runs Ruff and the unit tests |
| Brand assets (`brand/icon.png`) | ✅ | local **placeholder** icon — see note below |
| Repository is **public** on GitHub | ✅ | set to *Public* |
| GitHub repository **description** is set | ✅ | set in the repo's *About* section |
| GitHub repository **topics** | ✅ | `home-assistant`, `hacs`, `dreame`, `vacuum`, … |
| At least one **release / tag** | ✅ | see the [latest release](https://github.com/morcus/dreame-wet-dry-vacuum-home-assistant/releases/latest) |

> **Brand icon note:** `custom_components/dreame_wet_dry_vacuum/brand/icon.png` is a neutral, generated **placeholder** (a generic water-drop glyph) so the HACS *brands* check passes. It is **not** the Dreame logo. Replace it with a logo you have the rights to use, or — the recommended route — register the integration in the [home-assistant/brands](https://github.com/home-assistant/brands) repository, which both Home Assistant and HACS pick up automatically.

### Optional: getting into the default HACS store

To make the integration installable without adding it as a custom repository, submit it to the [HACS default repositories](https://hacs.xyz/docs/publish/include):

1. Ensure all items above are satisfied (public repo, description, topics, a release, and a passing structure).
2. Make sure the [HACS Action](https://github.com/hacs/action) and [hassfest](https://developers.home-assistant.io/blog/2020/04/16/hassfest/) checks pass in CI (already set up, see below).
3. Open a PR against [`hacs/default`](https://github.com/hacs/default) adding your repository.

### Validation workflow

`.github/workflows/validate.yml` runs on every push and pull request, daily, and on demand:

- **HACS** — the HACS Action (`category: integration`);
- **hassfest** — Home Assistant's manifest and structure checks;
- **Ruff** — linting, with a pinned Ruff version (new releases enable new rules, so it is bumped deliberately);
- **Unit tests** — `pytest` on Python 3.12 and 3.13.

---

## Development

Unit tests (no Home Assistant install required) and linting:

```bash
pip install pytest aiohttp pycryptodome voluptuous "paho-mqtt>=2.0" "ruff==0.17.6"
pytest
ruff check .
```

Use Python 3.12 or newer (CI runs 3.12 and 3.13). Use the Ruff version pinned in `.github/workflows/validate.yml`, since other versions report different rules. Both checks run in CI on every push, alongside the HACS and hassfest validations.

---

## Versioning

The integration version lives in `custom_components/dreame_wet_dry_vacuum/manifest.json`. When you publish a new GitHub release, bump that version to match the release tag so HACS can track updates.

---

## Troubleshooting

- **`invalid_auth`** — wrong email/password, or wrong region. Make sure you can sign in to the Dreamehome app with the same credentials.
- **`cannot_connect`** — Home Assistant cannot reach the Dreame cloud; check connectivity and the selected region.
- **`no_devices`** — the account has no compatible device. Confirm the vacuum is added to that Dreame account.
- **Unsupported model or wrong values** — open *Settings → Devices & services → Dreame Wet & Dry Vacuum*, choose **Download diagnostics** in the ⋮ menu of your vacuum's entry and attach the file to a GitHub issue. Your email, password, device id, name and network details are removed from it; the model and property values are kept, since they are what is needed to add or fix a model. For best results on a new model:
  - Download the diagnostics **after** a bit of activity (waking the vacuum, running a short cycle, or changing a setting in the Dreamehome app) so the MQTT feed has pushed model-specific properties.
  - Include screenshots or note what the **Dreamehome app** displays at the same time (current status/mode, consumable levels, active settings) so raw property numbers can be matched to real values.
  - Note that read-only sensors can usually be built from diagnostics alone, while adding write controls (switches, selects, buttons) requires testing on an actual device to verify values and behaviour.
- Enable debug logging to investigate:

  ```yaml
  logger:
    default: warning
    logs:
      custom_components.dreame_wet_dry_vacuum: debug
  ```

---

## Disclaimer

This project is provided "as is", without warranty of any kind. It uses an unofficial, reverse-engineered cloud API and may break at any time if Dreame changes their service. Credentials are stored by Home Assistant and used only to talk to the Dreame cloud.

---

## License

Released into the **public domain** under [The Unlicense](LICENSE). Do whatever you want with it — copy, modify, publish, sell, fork — no attribution required.
