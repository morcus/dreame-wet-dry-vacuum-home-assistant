![Dreame Wet & Dry Vacuum, custom integration for Home Assistant](https://raw.githubusercontent.com/morcus/dreame-wet-dry-vacuum-home-assistant/main/images/banner.png)

# Dreame Wet & Dry Vacuum for Home Assistant

[![HACS Default](https://img.shields.io/badge/HACS-Default-41BDF5.svg)](https://github.com/hacs/integration)
[![Latest release](https://img.shields.io/github/v/release/morcus/dreame-wet-dry-vacuum-home-assistant)](https://github.com/morcus/dreame-wet-dry-vacuum-home-assistant/releases/latest)

A custom [Home Assistant](https://www.home-assistant.io/) integration for **Dreame wet & dry stick vacuums**. It signs in to your Dreame account and brings the vacuum's status, cleaning history, consumables, alerts and settings into Home Assistant, with real-time updates.

> ⚠️ This is an **unofficial** integration, not affiliated with or supported by Dreame. It relies on an undocumented cloud API that may change at any time.

---

## Supported models

| Model | Model ID | Status |
|---|---|---|
| **H14 Pro** | `w2306e`, `w2306f` | ✅ Supported |
| **H14 Dual** | `w2318b`, `w2318e` | ✅ Supported |
| **H15 Mix** | `w2506`, `w2506f` | ✅ Supported |
| **H15 Pro** | `w2448e` | 🧪 Experimental |
| **H15 Pro FoamWash** | `w2515e` | ✅ Supported |
| **H15 Pro Heat** | `w2449e`, `w2449g` | ✅ Supported |
| **H15 Pro Heat** | `w2449n` | 🧪 Experimental |
| **T16 Pro Heat** | `w2625l` | ✅ Supported |
| **T16 Pro Steam** | `w2619e` | 🧪 Experimental |
| **Any other model** | – | 👁️ Read-only |

The model is detected automatically. What you can see and control depends on it: see [Features](#features).

The full model ID starts with `dreame.hold.`, for example `dreame.hold.w2306e`.

**Experimental** means that the model is supported, but some controls are not confirmed on a real vacuum yet. Stay next to the vacuum when you start a cycle from Home Assistant for the first time, and open an issue if a control does not work.

**Read-only** means that only the state, battery, online and charging are shown: the integration never sends untested commands to a vacuum it does not know.

**Your model is not listed?** Open a [New model support](https://github.com/morcus/dreame-wet-dry-vacuum-home-assistant/issues/new/choose) issue with a diagnostics export (see [Troubleshooting](#troubleshooting)). Read-only sensors can usually be added from the diagnostics alone; controls also need a quick test on a real device.

---

## Features

These are stick vacuums, not robots, so there is **no `vacuum` entity**. The vacuum appears as one device with these entities:

- **Status** — current activity (vacuuming, mopping, self-cleaning, drying, charging, …), battery, online and charging.
- **Cleaning history** — total runtime and clean count, last clean and its duration, self-cleaning and drying progress.
- **Consumables** — roller brush(es) and filter, with the time left.
- **Alerts** — clean water tank empty, dirty water tank full or missing, detergent empty, self-cleaning recommended, and more.
- **Settings** — the settings of the Dreamehome app: cleaning, self-cleaning, drying, voice and schedule.
- **Actions** — start self-cleaning or drying and, depending on the model, stop or resume them and reset the life of a replaced part.

Some raw or duplicate values are created as **diagnostic** entities, disabled by default. You can enable them from the entity list.

The exact entities depend on the model:

<details>
<summary><strong>H14 Pro and H14 Dual</strong></summary>

- **Sensors:** state, battery, washing and drying progress, total runtime, total clean count, last clean and its duration, detergent dosing mode, warnings and error codes.
- **Consumables:** front roller brush and filter (hours left, with % and minutes as attributes). The **H14 Dual** also has the **back roller brush**.
- **Binary sensors:** online, charging, auto detergent, and the alerts: clean water tank empty, detergent empty, dirty water tank full, missing or needing cleaning, self-cleaning recommended.
- **Switches:** light, auto detergent mixing, auto rinse, auto drying, self-clean before scheduled drying, custom mode, electrolysis (custom mode).
- **Numbers:** voice volume (0 / 30 / 60), custom-mode suction power and water flow.
- **Selects:** traction force, drying mode, self-cleaning mode.
- **Time:** scheduled drying time, with the schedule state and days as attributes.
- **Buttons:** start self-cleaning, start self-drying.

On the H14 Dual, the tank alerts have not been confirmed on a real device yet.

</details>

<details>
<summary><strong>H15 Pro Heat</strong></summary>

Controls are named as in the Dreamehome app.

- **Status:** work state, battery, online, charging, self-cleaning and drying progress and duration.
- **Mopping:** custom cleaning, cleaning mode, suction, water level, hot water mode, GlideWheel traction, roller brush moisture sensitivity, cleaning solution ratio (not on `w2449n`).
- **Washing and drying:** self-cleaning and drying modes, return to automatic wash & dry, auto roller brush drying, timed drying after cleaning, smart drying, smart moisture protection, the wash & dry schedule (time, repeat and days).
- **Device:** lifting arm modes (Smart, Hot Water, Suction, Custom), voice volume, voice language pack, firmware version (read-only update entity).
- **Cleaning record:** cleaning time today, over 7 days and over 30 days, cleaning sessions over 7 days, last cleaning, clean count.
- **Maintenance:** roller brush and filter remaining (% and hours), with reset buttons; rear brush, if the vacuum reports it (its reset button is disabled by default); dirty water tank status; warnings and errors, with an alert binary sensor for each common one.
- **Buttons:** start, resume and stop self-cleaning; start and stop drying; move forward or backward briefly.

The last known app settings are cached, so they survive Home Assistant restarts until the vacuum reports them again.

</details>

<details>
<summary><strong>H15 Pro</strong></summary>

Experimental. The settings are those of the Dreamehome app for this model, but the controls are not confirmed on a real vacuum through Home Assistant yet.

- **Status:** work state, battery, online, charging, self-cleaning and drying progress, duration of the last self-cleaning and drying.
- **Cleaning:** custom mode, cleaning mode (Quiet, Personalized), suction (Gentle, Standard, Strong), water level (Standard, High).
- **Washing and drying:** self-cleaning mode (Smart, Standard, Deep), drying mode (High-speed, Super-speed), auto rinse on return, auto drying, the wash & dry schedule (time, repeat and days).
- **Device:** lifting arm modes (Smart, Turbo, Suction, Custom), voice volume, voice language, firmware version (read-only update entity).
- **Buttons:** start, resume and stop self-cleaning; start and stop drying. Starting needs the vacuum on its dock and no reported fault; self-cleaning also needs 20% battery.
- **Cleaning record:** cleaning time today, over 7 days and over 30 days, cleaning sessions over 7 days, last cleaning, total runtime, total clean count, history start.
- **Maintenance:** roller brush and filter remaining (% and hours), with reset buttons; warnings and errors, with an alert binary sensor for each common one.

The app also shows a traction setting, left out here because a vacuum of this model refused it.

</details>

<details>
<summary><strong>H15 Pro FoamWash</strong></summary>

- **Cleaning:** custom mode, cleaning mode (Quiet, Personalized), suction, water level, detergent ratio, cleaning solution injection (foam).
- **Washing and drying:** self-cleaning mode (Smart, Standard, Deep), drying mode (High-speed, Super-speed), auto rinse on return, auto drying, smart drying, smart moisture protection, roller brush moisture sensitivity, the wash & dry schedule (time, repeat and days).
- **Device:** lifting arm modes (Smart, Turbo, Suction, Custom), voice volume, voice language.
- **Buttons:** start, resume and stop self-cleaning; start and stop drying. Starting needs the vacuum on its dock, enough battery and no reported fault. After replacing a part, you can also reset the roller brush or filter life (these two resets are not confirmed on a real vacuum yet).
- **Sensors** show activity, battery, washing and drying progress, total clean count, last clean and its duration.
- **Consumables** show hours left for the front roller brush and filter, and the detergent left (% and hours). Work mode and the raw minutes remaining are disabled by default.
- **Binary sensors** show online, charging and whether the automatic cleaning solution injection (foam) is on.
- **Alerts:** clean water tank empty, detergent empty, self-cleaning recommended, dirty water tank full, missing or needing cleaning.

</details>

<details>
<summary><strong>H15 Mix</strong></summary>

- **Sensors** show activity, battery, washing and drying progress, total clean count, last clean and its duration.
- **Consumables** show hours left for the front roller brush and filter. Work mode and the raw minutes remaining are disabled by default.
- **Binary sensors** show online, charging and dirty water tank full.
- **Start self-cleaning** is available when the vacuum is online, charging or fully charged on its station, and the reported tank status is clear.

Before starting, fill the clean water tank and empty and refit the dirty water tank. The vacuum may only report a full tank after the cycle starts. The button waits for sustained self-cleaning activity and reports a pause or full tank. After emptying the tank, it can take a few minutes for the alert to clear. See the [H15 Mix manual](https://global.dreametech.com/pages/h15-mix-user-manual-1).

</details>

<details>
<summary><strong>T16 Pro Heat</strong></summary>

Controls are named as in the Dreamehome app.

- **Status:** work state, battery, online, charging, self-cleaning and drying progress, duration of the last self-cleaning and drying.
- **Mopping & detergent:** custom cleaning enabled, cleaning mode (Eco Mode, Wood Floor Care Mode, Personalized Mode), suction (Gentle, Standard, Strong), water level (Standard, High), auto detergent mixing, cleaning solution ratio (Intelligent, High, Normal, Gentle).
- **Washing and drying:** self-cleaning and drying switches (start/stop, including stopping a paused cycle), resume self-cleaning button, drying mode (High-Speed / Super-Speed), auto self-clean on docking, auto roller brush drying, the wash & dry schedule (`HH:MM` time picker, repeat and weekday switches).
- **Device:** voice volume, voice language pack, firmware version (read-only update entity).
- **Cleaning record:** cleaning time today, over 7 days and over 30 days, cleaning sessions over 7 days, last cleaning, total runtime, total clean count, history start.
- **Maintenance:** roller brush and filter remaining (% and hours), with reset buttons; dirty water tank status; warnings and errors, with an alert binary sensor for each common one.

The last known app settings are cached across Home Assistant restarts until the vacuum reports them again.

</details>

<details>
<summary><strong>T16 Pro Steam</strong></summary>

Experimental. The same entities as the T16 Pro Heat, with these differences:

- **Cleaning mode** also has Turbo Mode.
- **Self-cleaning mode:** Smart or Steam. The self-cleaning switch starts the selected mode.
- **Traction force** (Light, Balanced, Strong) and **light** (brush head light).
- **Balance boost:** the vacuum reverses a short distance when it powers off.
- **Ambient light:** on/off, effect (Vibrant, Elegant, Tranquil) and brightness. As in the app, the effect and brightness can only be changed while the light is on.

Self-cleaning mode, traction force, light, balance boost and ambient light are not fully confirmed on this model yet and may not work. The vacuum does not announce a change of these, or of auto roller brush drying, made in the app: it can take about 5 minutes to appear, or longer while the vacuum sleeps. Most other changes appear within seconds.

</details>

Entity names are translated into English, French, German, Russian, Korean, Simplified Chinese, Hindi, Tamil and (partly) Hebrew, following your Home Assistant language.

---

## How it works

- The integration signs in to the **Dreame cloud** with your Dreame account, like the Dreamehome app.
- Live changes arrive through the cloud **MQTT push** feed. A web poll every 5 minutes acts as a safety net.
- The Dreame cloud does not keep the vacuum's settings, so they are also **read directly from the vacuum**: every 5 minutes on the H14 and T16, every 10 minutes on the H15 Pro Heat, H15 Pro and FoamWash. Depending on the model and the setting, a change made in the Dreamehome app shows up within seconds or at the next reading. The readings are less frequent while an H15 or T16 sleeps, and a sleeping vacuum may not answer: its settings then update once it wakes up. On the H14, the warnings and faults are read the same way, because the vacuum does not always announce that an alert is over.

---

## Requirements

- Home Assistant **2025.1.0** or newer.
- A **Dreame** account (the one you use in the Dreamehome app) with your vacuum already added.
- Internet access from Home Assistant to the Dreame cloud.

---

## Installation

### HACS (recommended)

1. In Home Assistant, open **HACS** and search for **Dreame Wet & Dry Vacuum**.
2. Open it and click **Download**.
3. Restart Home Assistant.

[![Open the integration in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=morcus&repository=dreame-wet-dry-vacuum-home-assistant&category=integration)

### Manual

1. Copy `custom_components/dreame_wet_dry_vacuum/` into the `custom_components/` folder of your Home Assistant configuration.
2. Restart Home Assistant.

---

## Configuration

1. Go to **Settings → Devices & services → Add integration** and search for **Dreame Wet & Dry Vacuum**.
2. Enter your Dreame account **email** and **password**.
3. Choose **Automatic** to find your Dreame server (Europe, United States, China, Singapore, South Korea or Russia), or pick it yourself. Automatic mode signs in once, with the country set in Home Assistant, and your password is never sent to more than one server.
4. If your account has several devices, pick the vacuum to add.

### Changing the account or the server

To use another Dreame account, password or server, open **Settings → Devices & services → Dreame Wet & Dry Vacuum**, then the **⋮** menu of your vacuum and **Reconfigure**. The vacuum keeps its entities, their history and your automations. Nothing is saved if the vacuum is not found with the new account and server.

Devices added before automatic server discovery existed keep their region: choose **Automatic** there to use it.

### Options: device profile

The model profile is chosen automatically. You can override it in the integration's **Configure → Device profile** option, for instance to try a closely related model, or switch to **Generic (read-only)**.

Installations made before version 0.5.0 were pinned to the **H14 Pro** profile, which takes precedence over automatic detection. If your vacuum is another supported model (an H14 Dual, for instance), set the profile back to **Automatic**. After a profile change, entities the new profile does not provide stay listed as unavailable; you can delete them from the entity list.

---

## Troubleshooting

- **Invalid email or password** — check that you can sign in to the Dreamehome app with the same account, and that the server and the country are right (see [Changing the account or the server](#changing-the-account-or-the-server)).
- **Cannot connect to Dreame cloud** — Home Assistant cannot reach the Dreame cloud: check its internet access and the selected server.
- **No devices found** — the vacuum is not added to this Dreame account.
- **Home Assistant asks you to sign in again** — Dreame no longer accepts the saved password, for instance because you changed it: enter the new one.

### Diagnostics

For a wrong value, an unsupported model or a bug report, download the diagnostics: open **Settings → Devices & services → Dreame Wet & Dry Vacuum**, then choose **Download diagnostics** in the ⋮ menu of your vacuum. Your email, password, device ID, name and network details are removed; the model and property values are kept.

The download asks the vacuum for all the values the Dreamehome app knows, so it can take about 20 seconds. Home Assistant then keeps asking in the background for up to 90 seconds. It only reads: nothing is changed on the vacuum. It also asks Dreame which settings the Dreamehome app shows for your model (the `app` section), which helps to support it.

To help support a new model:

- Download the diagnostics **after some activity** (run a short cycle or change a setting in the Dreamehome app), so the vacuum has reported its model-specific values.
- The vacuum does not always answer. If the `no_answer` list under `scan` is long, download again two minutes later, without restarting Home Assistant: the answers add up. Attach the last file.
- Note what the **Dreamehome app** shows at the same time (status, mode, consumable levels, settings), so the raw values can be matched to what they mean.
- To identify a setting, change it in the Dreamehome app (a few seconds between each change, noting the order), then download the diagnostics. They list the changes the vacuum sent since Home Assistant started, with their time, so debug logging is not needed.
- If a setting does not show up that way, download the diagnostics, change **only that setting** in the app, then download them again without restarting Home Assistant: the second file shows what changed since the first.

### Debug logging

```yaml
logger:
  default: warning
  logs:
    custom_components.dreame_wet_dry_vacuum: debug
```

---

## Contributing

Issues and pull requests are welcome, including translation fixes from native speakers. The project's conventions are in [CLAUDE.md](CLAUDE.md).

To run the checks locally (Python 3.12 or newer):

```bash
pip install pytest aiohttp pycryptodome voluptuous "paho-mqtt>=2.0" "ruff==0.17.6"
pytest
ruff check .
```

---

## Disclaimer

This project is provided "as is", without warranty of any kind. It uses an unofficial, reverse-engineered cloud API and may break at any time if Dreame changes its service. Your credentials are stored by Home Assistant and used only to talk to the Dreame cloud.

## License

Licensed under the [MIT License](LICENSE).
