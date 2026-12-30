# Hisense Smart Devices (HisenseHA)
![Hisense](hisense-electronics.png)


[简体中文](README_zh-Hans.md)

Home Assistant custom integration for **Hisense** smart devices. It connects to **AIHome** in China and **HiSmart Life** in Europe. ConnectLife accounts use a different service.

## Requirements

- **Home Assistant** 2025.6 or newer (for older cores, see [releases](https://github.com/manymuch/HisenseHA/releases)).
- A **Hisense account** that can sign in to the official mobile app (same username and password).
- Pair the appliance in the app first. AIHome devices must belong to a **home**.

## Install the integration

### Option A: HACS

[![Open your Home Assistant instance and add this repository in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=manymuch&repository=HisenseHA&category=integration)

Click the button above, or manually:

1. Open **HACS** in Home Assistant.
2. Go to **Integrations** → menu (⋮) → **Custom repositories**.
3. Add repository `https://github.com/manymuch/HisenseHA`, category **Integration**.
4. On the **Hisense Smart Devices** card, click **Download**.
5. **Restart** Home Assistant when prompted.

### Option B: Manual install

1. Download a release archive from [Releases](https://github.com/manymuch/HisenseHA/releases), extract it, and copy the contents into your Home Assistant configuration directory:

   `config/custom_components/hisense/`

2. **Restart** Home Assistant.

## Add devices

1. Go to **Settings** → **Devices & services** → **Add integration**.
2. Search for **Hisense Smart Devices** (or **Hisense**) and select it.
3. Choose the cloud region and enter your **app username and password**.
4. For AIHome, choose the **home** that contains your device.
5. Select one or more **devices**, then finish the wizard.

Missing a device or seeing only a refresh button? See [Request device support](#request-device-support).

## China · AIHome

| Appliance | Available features |
| --- | --- |
| Air conditioner | Climate controls, display, auxiliary heat and energy data. Compatible units also report fresh air, vertical swing, power, compressor frequency and humidity. |
| Refrigerator | Temperatures, modes, drawer settings, door alarms and supported Hisense or Ronshen features. |
| Storage water heater | Power, mode, water temperature and setpoint on compatible models. |
| Washer and dryer | Read-only cycle state, phase, remaining time and completion events. |
| Room controller | Displays the app nickname and current room temperature (read-only). |
| TV | Media player with reported power, volume and source. The E3S Pro+ only supports a power-off command. |
| Range hood | Reported power, light and fan speed, including discovery for CXW-180-E5S. |
| Heat pump | Detects HSXC-FD01 controllers. Available readings vary by model and can include temperatures, operating mode and power status. |
| Unrecognized devices | Add by app nickname for read-only access to available readings such as connectivity, power, temperature and humidity. |

### Testing additional controls

Open **Settings → Devices & services → Hisense Smart Devices → Configure** and enable **experimental controls** for that entry. Leave this off for normal use. Commands can vary by model and need physical confirmation. Check one setting at a time in the app and on the appliance before building automations.

- **Refrigerator** shows humidity and soft-freeze drawer readings when reported. Enable experimental controls to change these two settings. Existing variable-temperature drawer controls remain available by default.
- **AC** adds fresh air, automatic ventilation, speed and vertical swing when the matching fields are available.
- **Range hood** adds power, light and fan speed where reported.
- **Heat pump** adds climate controls only when AIHome reports power, heating or cooling mode and a setpoint. Check the temperature limits against the appliance manual. Changes to the minimum and maximum sliders persist across reloads.
- **TV** adds power controls, volume steps, mute when reported and a remote on models other than E3S Pro+. Use `remote.send_command` with `up`, `down`, `left`, `right`, `ok`, `back`, `home`, `menu`, `settings`, `live`, `mute`, `volume_up` or `volume_down`.

The new TV, hood and heat-pump profiles have been checked with simulated responses and still need field testing.

### Laundry automations

Listen for `hisense_washer_complete` or `hisense_dryer_complete`. The event includes the AIHome `device_id` and the reported `program`, if available. It fires once after Home Assistant observes a running cycle followed by an explicit completion. A completed cycle seen at startup, a cancelled cycle or repeated completion reports do not trigger it. Polling can miss short phases. The integration does not decode separate WV50G drum reports from local network traffic.

## European HiSmart Life accounts

During setup, choose **Europe (HiSmart Life / Ayla)** for an account used by the
European HiSmart Life Android app. This uses Ayla's European user and device
services rather than the Chinese AIHome API. The default **China (HisenseHA)**
choice and existing entries without a region keep their original behavior.

In Europe, only selected split air conditioners are supported, including the Hisense TQ35XE0CG. Select your device directly after signing in. Read-only setup for unrecognized devices is available only with AIHome in China.

The European climate entity provides power, cool/heat/dry/fan-only/auto modes,
16–32 °C setpoints in whole degrees, room temperature and seven fan settings
(auto, quiet, super-low, low, medium, high and super-high). A separate switch
controls the display. Swing, timers and auxiliary heating are not exposed.
State is read from the cloud every 5 minutes by default. **Force refresh** reads it
immediately (for example after changes made in the app or with the remote). If the unit clears the fan field, the fan speed is shown as unknown.

The password is used only during European setup or reauthentication and is not
stored in the entry. Access and refresh tokens are stored in Home Assistant's
normal local config-entry storage and refreshed automatically. An expired login
opens a European reauthentication flow that checks the configured devices belong
to the account. Do not share credentials, config-entry storage or HTTP debug logs.

European login, device discovery, property reads and Home Assistant entry loading
were checked on a real account. Physical controls and live token renewal still
need field validation. Before enabling automations, compare the entity state with
the mobile app, then test and restore the display or one setting while observing
the appliance. Installing the integration does not send setting commands.

## Status sync

Use **Configure** to change the polling interval for each appliance group in an entry. Choose manual updates or an interval from 30 seconds to 15 minutes. Short intervals increase cloud requests.

| Appliance group | Default interval |
| --- | --- |
| AIHome AC, heat pump and room controller | Manual |
| AIHome TV and range hood | Manual |
| Unrecognized AIHome devices | Manual |
| Washer and dryer | 5 minutes |
| Refrigerator and water heater | 1 minute |
| European AC | 5 minutes |

The integration also reads state at startup and after commands. **Force refresh** requests an immediate cloud update, even after a failed read. For changes made with another app or remote, choose periodic updates or press this button. The cloud can lag behind the appliance.

## Request device support

Starting with v1.8.1, you can add unrecognized devices through AIHome in China. They refresh manually by default and stay read-only with experimental controls enabled.

1. **Device missing from setup?** Check that it appears in the AIHome app and that you selected the same home. If it is still missing, note the setup step and message. You can submit a report without diagnostics.
2. **Only a refresh button or missing readings?** While the appliance is running normally, open its device page in Home Assistant and press **Force refresh**. Compare the readings with the app and note what each shows.
3. **Optional diagnostics.** Go to **Settings → Devices & services → Hisense Smart Devices**. Open **⋮ → Download diagnostics** on the relevant entry. Review files and screenshots and remove account details, passwords, tokens, device IDs, serial numbers and household information. Keep raw logs and network captures private.

[Request device support](https://github.com/manymuch/HisenseHA/issues/new?template=device-support-en.yml) with the model, versions, observed behavior and features you need.
