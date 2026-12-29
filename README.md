# Eedomus integration for Home Assistant

[![HACS Validated](https://img.shields.io/badge/HACS-Validated-green.svg)](https://github.com/hacs/integration)
[![Version](https://img.shields.io/badge/version-0.15.1-blue.svg)](https://github.com/Dan4Jer/hass-eedomus/releases)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](https://github.com/Dan4Jer/hass-eedomus/blob/main/LICENSE)
[![Release](https://img.shields.io/github/v/release/Dan4Jer/hass-eedomus?label=latest)](https://github.com/Dan4Jer/hass-eedomus/releases/latest)

**hass-eedomus** synchronizes your **eedomus** box with **Home Assistant**: eedomus peripherals (Z-Wave, Zigbee...) appear as native Home Assistant entities (sensors, lights, covers, climate...), without replacing the box. States and commands are synchronized through the eedomus API, with a YAML mapping system to adapt each peripheral to your needs.

[Version française](README.fr.md)

## Features

- **Native entities**: sensors, binary sensors, lights, covers, climate, selects, scenes
- **Multi-box support**: install the integration once per eedomus box (each instance is prefixed and routed independently)
- **Dual connection modes**: pull (eedomus API) and/or push (webhook proxy) - can be combined
- **YAML device mapping**: override default device mappings without touching code
- **History retrieval**: import historical values from the eedomus cloud (optional, rate-limited)
- **PHP fallback**: automatic retry mechanism for values rejected by the box
- **Diagnostic sensors**: API timing, data volume per endpoint, processing time
- **Services**: refresh, set_value, reload, climate temperature, entity cleanup
- **Full configuration from the UI**: config flow and options flow, no YAML required

## Architecture

```
+--------------------------+                    +----------------------+
|     Home Assistant       |                    |      Eedomus Box     |
|                          |                    |                      |
|   +-------------------+  |                    |   +--------------+   |
|   | Coordinator       |<-|----- HTTP ------>  |   | API Endpoint |   |
|   +-------------------+  |                    |   +--------------+   |
|   | Light Platform    |  |                    |   |  Devices     |   |
|   | Switch Platform   |  |                    |   |  States      |   |
|   | Sensor Platform   |  |                    |   +--------------+   |
|   | Binary Sensor     |  |                    +----------------------+
|   | Cover Platform    |  |
|   | Climate Platform  |  |
|   | Select Platform   |  |
|   | Battery Sensors   |  |
|   +-------------------+  |
+--------------------------+
```

```mermaid
flowchart LR
    subgraph HomeAssistant[Home Assistant]
        direction TB
        Coordinator[Coordinator] --> Light[Light Platform]
        Coordinator --> Switch[Switch Platform]
        Coordinator --> Sensor[Sensor Platform]
        Coordinator --> Binary[Binary Sensor Platform]
        Coordinator --> Cover[Cover Platform]
        Coordinator --> Climate[Climate Platform]
        Coordinator --> Select[Select Platform]
        Coordinator --> Battery[Battery Sensors]
    end

    subgraph Eedomus[Eedomus Box]
        direction TB
        API[API Endpoint] --> Devices[Devices]
        Devices --> States[States]
    end

    States -->|HTTP polling| Coordinator

    style HomeAssistant fill:#e8f4fd,stroke:#333
    style Eedomus fill:#e9f3e4,stroke:#333
    style Coordinator fill:#dbe9f9,stroke:#333
```

The coordinator groups API calls, applies the YAML mapping, and feeds
one platform per entity type; the box keeps owning its devices and
states.

## Installation

### Requirements

- Home Assistant **2026.9.0** or later (HACS enforces this minimum)
- An eedomus box reachable from Home Assistant

### Via HACS (recommended)

1. Install [HACS](https://hacs.xyz/docs/setup/download) if not already done, restart Home Assistant
2. In HACS, add a custom repository: `https://github.com/Dan4Jer/hass-eedomus`
3. Search "Eedomus" in **HACS** > **Integrations**, install, restart Home Assistant

To install from a fork, use the fork's URL in step 2. Keep only one Eedomus repository in HACS: they all install into `custom_components/eedomus/`.

### Manual

1. Download the latest [release](https://github.com/Dan4Jer/hass-eedomus/releases)
2. Extract into `custom_components/eedomus/`
3. Restart Home Assistant

## Configuration

**Settings** > **Devices & Services** > **Add Integration** > search "Eedomus":

| Field | Required | Description |
|-------|----------|-------------|
| `api_host` | yes | IP address of your eedomus box (e.g. `192.168.1.2`) |
| `api_user` | for API mode | eedomus API user (see eedomus box settings) |
| `api_secret` | for API mode | eedomus API secret |
| `api_eedomus` | yes | Enable pull mode (API) |
| `enable_api_proxy` | yes | Enable push mode (webhook) |

At least one of `api_eedomus` / `enable_api_proxy` must be enabled.

### Connection modes

#### API Eedomus (pull)

```
+---------------------+       HTTP        +---------------------+
|                     |  -------------->  |                     |
|   Home Assistant    |                   |   Eedomus Box       |
|                     |  <--------------  |                     |
+---------------------+                   +---------------------+
            Core                          API Endpoint
              |                                |
              v                                v
        Eedomus Client                    Devices Manager
                                             |
                                             v
                                        States Database
```

```mermaid
flowchart LR
    subgraph HomeAssistant[Home Assistant]
        direction TB
        HA[Core] --> Eedomus_client[Eedomus Client]
    end

    subgraph Eedomus[Eedomus Box]
        direction TB
        EedomusAPI[API Endpoint] --> Devices[Devices Manager]
        Devices --> States[States Database]
    end

    Eedomus_client -->|HTTP| EedomusAPI

    style HomeAssistant fill:#e8f4fd,stroke:#333
    style Eedomus fill:#e9f3e4,stroke:#333
```

Home Assistant polls the box periodically. Requires API credentials.
Full functionality, including history retrieval.

#### API Proxy (webhook, push)

```
+---------------------+       HTTP        +---------------------+
|                     |  <--------------  |                     |
|   Home Assistant    |                   |   Eedomus Box       |
|                     |                   |                     |
+---------------------+                   +---------------------+
        API Proxy                          API Endpoint
            |                                  |
            v                                  v
     Webhook Receiver                   Devices Manager
                                             |
                                             v
                                    HTTP Actioneur(s)
```

```mermaid
flowchart LR
    subgraph HomeAssistant[Home Assistant]
        direction TB
        APIProxy --> HA[Core]
    end

    subgraph Eedomus[Eedomus Box]
        direction TB
        EedomusAPI[API Endpoint] --> Devices[Devices Manager]
        Devices --> Act[HTTP Actioneur]
    end

    Act -->|HTTP push| APIProxy

    style HomeAssistant fill:#e8f4fd,stroke:#333
    style Eedomus fill:#e9f3e4,stroke:#333
```

The box pushes state changes to Home Assistant via webhooks in near
real time. No credentials needed for basic operation; no history.

#### Combined (recommended)

```
+---------------------+   HTTP pull       +---------------------+
|                     |  -------------->  |                     |
|   Home Assistant    |                   |   Eedomus Box       |
|                     |  <--------------  |                     |
+---------------------+   HTTP push       +---------------------+
            Core                          API Endpoint
              |                                |
              v                                v
        Eedomus Client                    Devices Manager
        Webhook Receiver                       |
                                             v
                                    HTTP Actioneur(s)
```

```mermaid
flowchart LR
    subgraph HomeAssistant[Home Assistant]
        direction TB
        HA[Core] --> Eedomus_client[Eedomus Client]
        APIProxy[API Proxy] --> HA
    end

    subgraph Eedomus[Eedomus Box]
        direction TB
        EedomusAPI[API Endpoint] --> Devices[Devices Manager]
        Devices --> Act[HTTP Actioneur]
    end

    Eedomus_client -->|HTTP pull| EedomusAPI
    Act -->|HTTP push| APIProxy

    style HomeAssistant fill:#e8f4fd,stroke:#333
    style Eedomus fill:#e9f3e4,stroke:#333
```

Both modes together: periodic polling for completeness, webhooks for
responsiveness, and redundancy if one path fails.

### Reconfigure / re-authenticate

To change the address of the box, the API credentials or the connection modes, **do not remove the integration**: **Settings** > **Devices & Services** > Eedomus > three-dot menu > **Reconfigure**. Leave the secret empty to keep the current one. The new settings are tested before being saved; entities, their IDs and their history are kept. A box that has none of the known peripherals is refused: add it as another instance (see [Multi-box](#multi-box)).

When the box rejects the credentials, Home Assistant asks for new ones: follow the notification in **Settings**.

## Options

**Settings** > **Devices & Services** > Eedomus > **Configure**:

| Option | Type | Default | Description |
|--------|------|---------|-------------|
| `api_eedomus` | boolean | `true` | Pull mode via eedomus API |
| `enable_api_proxy` | boolean | `false` | Push mode via webhook |
| `enable_webhook` | boolean | `true` | Register the webhook endpoints (needed by proxy mode) |
| `webhook_box_only` | boolean | `true` | Only accept the box's IP address on the webhook of the entry (see below) |
| `enable_history` | boolean | `false` | Import historical values from the eedomus cloud |
| `history_peripherals_per_scan` | integer | `5` | Peripherals processed per history scan (rate limiting) |
| `scan_interval` | integer | `300` | Polling interval in seconds, 5 at least (see below) |
| `enable_set_value_retry` | boolean | `true` | Retry values rejected by the box |
| `api_proxy_disable_security` | boolean | `false` | Disable IP validation of webhook calls (debug only, not recommended) |
| `php_fallback_enabled` | boolean | `false` | PHP script fallback for rejected values |
| `php_fallback_script_name` | string | `fallback.php` | Fallback script name on the box |
| `php_fallback_timeout` | integer | `5` | Fallback request timeout (seconds) |
| `http_request_timeout` | integer | `10` | Timeout for eedomus API requests (seconds) |
| `relays_as_switch` | boolean | `false` | Expose the lights that cannot dim as switches (see below) |
| `force_light` | list | - | Peripherals always exposed as lights |
| `force_switch` | list | - | Peripherals always exposed as switches |
| `force_binary_sensor` | list | - | Sensors always exposed as binary sensors (see below) |
| `included_peripherals` | list | - | Only these peripherals, with their children, in Home Assistant; empty: all of them (see below) |
| `ignored_peripherals` | list | - | Peripherals kept out of Home Assistant (see below) |
| `auto_cleanup` | boolean | `true` | Remove from Home Assistant the peripherals deleted on the box (see below) |
| `create_areas` | boolean | `true` | Put a new device in the area named after its eedomus room (see below) |
| `unavailable_after_battery` | integer | `0` | Hours without contact before a device on batteries is unavailable, `0`: never (see below) |
| `unavailable_after_mains` | integer | `0` | Same for the mains-powered devices |
| `rename_entity_ids` | action | - | Rename the existing entity IDs (see below); run once on submit, never stored |

### Faster states

#### Polling interval

Each poll is a single request to the box that reads the value of every peripheral, so `scan_interval` can go down to 5 seconds. What changes rarely (names, rooms, value lists, batteries, new and deleted peripherals) is read about every 10 minutes whatever the interval, at startup, and by the `eedomus.refresh` service.

Requests are at least 0.6 s apart, all boxes together: with several boxes, or a box that takes seconds to answer, prefer 10 to 30 seconds.

When the box answers with an error or cannot be reached, the entities keep their state for 30 seconds before they become unavailable: a single failed poll changes nothing. An answer that takes too long never makes them unavailable.

#### Webhook called by the box

The box can also tell Home Assistant that a peripheral has just changed. Each box has its own webhook, available in pull mode when `enable_webhook` is on; **Configure** shows its URL, such as `http://<HA address>:8123/api/webhook/<id>`.

In the eedomus interface, for each peripheral to follow:

1. Add an **HTTP actuator** whose URL is the one of the webhook followed by `?periph_id=<API code of the peripheral>`, with the GET method.
2. Add a **rule** that triggers when the peripheral changes, and whose action is this actuator.

```
http://<HA address>:8123/api/webhook/<id>?periph_id=1234567
```

Home Assistant answers at once, then reads the value of this peripheral from the box. Calls for the same peripheral in quick succession are merged.

To skip that read, add `&value=` with the raw value (`100`, not `On`). The eedomus documentation mentions no placeholder that would put the current value in an HTTP call, so it takes one rule per value, for instance:

```
...?periph_id=1234567&value=100    rule "becomes On"
...?periph_id=1234567&value=0      rule "becomes Off"
```

A value that the peripheral cannot have is ignored and read from the box instead. The parameters may also be sent by POST, as a form or as JSON. Keep polling on: it makes up for the calls that are lost.

**Security**: the id in the URL is a secret, do not publish it. It travels unencrypted if Home Assistant is in plain HTTP, so keep it on your local network: calls from the Internet are dropped. With `webhook_box_only` (on by default), only the address set in `api_host` is accepted; a host name is resolved by Home Assistant. Another address gets an error 403 and a warning in the log, which gives the address. Turn the option off if that address is the one of a reverse proxy, a Docker bridge or a router between the two.

### Lights and switches

The eedomus box has a single usage for lights, so all of them are `light` entities by default. Tick **Expose on/off lights as switches** to turn the plain relays into `switch` entities. A light stays a light when it is RGBW, or when it can dim: an intermediate value in its value list, or the Z-Wave class 38 (multilevel switch). Two lists fix the peripherals that are not told apart correctly.

An entity that changes keeps its object ID, name, area, icon, labels and other customizations: `light.eedomus_<API code>` becomes `switch.eedomus_<API code>`, and unticking the box brings it back. Its history starts again, and **automations, scripts and dashboards are not rewritten**: those calling `light.*` services must be changed to `switch.*`.

### Binary sensors

A door or window opening detector has a usage the mapping does not know, so it used to be a sensor showing `0` or `100`. It is now a `binary_sensor`, on when open, when its Z-Wave identity says it is a detector (generic type `20` or `7`, or class 48 among its supported classes) and its value list holds `0` and `100`, or is empty because you deleted its values on the box. A peripheral mapped by the usage (motion, smoke, flood...), an actuator, or a peripheral your YAML mapping maps explicitly stays what it is. **Always expose as binary sensors** turns any other sensor into a binary sensor, on whenever its value is not `0`; unselecting it brings the sensor back.

Some opening and motion detectors have other values, such as `50` for a vibration or a removal and `60` for a tilt. They say neither that the door is open nor that someone moves, so the state stays what it was. The `eedomus_value` attribute shows the text of the box (`Vibration`, or `50` if you renamed or deleted it): use it as the trigger of an automation. A sensor that is only forced is still on for any value but `0`.

The device class comes from the eedomus usage when it tells one; otherwise there is none: choose **Show as** (door, window, opening...) in the settings of the entity. Home Assistant keeps that choice across reloads, and when the entity goes back to a sensor and then to a binary sensor again.

The former sensor becomes the binary sensor, and back: it keeps its object ID, name, area, icon, labels and other customizations (`sensor.eedomus_<API code>` becomes `binary_sensor.eedomus_<API code>`). **Its history is lost**, as it belongs to the former entity, and automations, scripts and dashboards are not rewritten: a trigger on `100` must become one on `on`. When the box does not return the value lists at startup, a binary sensor stays one until the next reload.

### Entity IDs

New entities get an ID based on the eedomus API code of the peripheral, which survives a rename on the box:

| Entity | ID |
|--------|----|
| Main entity | `<domain>.eedomus_<API code>` |
| Battery level | `sensor.eedomus_<API code>_battery` |
| History | `sensor.eedomus_<API code>_history` |
| History import progress | `sensor.eedomus_<API code>_history_progress` |

The displayed name is still the eedomus one. Entities that already exist keep their ID. To rename them, tick **Rename existing entity IDs** in the options: their history and statistics follow, but **automations, scripts and dashboards that use the old IDs are not rewritten**. The log lists every rename (`custom_components.eedomus.entity_ids`, level `info`), and every entity that could not be renamed because its new ID is already taken.

### Devices, units and batteries

The integration uses the metadata the box returns:

- **Area**: a new device is placed in the area named after its eedomus room, which is created when Home Assistant does not have it. Devices that already exist are not moved. Turn the `create_areas` option off to place the devices yourself: new devices then get no area and no area is created, while the devices already placed keep theirs.
- **Areas of the rooms**: after the connection, the setup and **Reconfigure** show one field per eedomus room, to choose its Home Assistant area. A mapped room always goes to its area, even when `create_areas` is off; leave a room empty to follow `create_areas`. When you change the area of a room, its devices move to the new one, except those you placed in another area yourself. Emptying a room never takes its devices out of their area. The step is skipped when the box does not give its rooms (push-only mode).
- **Manufacturer and model**: those of the Z-Wave or Zigbee module; left empty for an unknown module or a virtual peripheral.
- **Unit**: the one set on the box (e.g. `W` or `kWh` for a consumption meter); the default one of the mapping when the box has none.
- **Battery**: one sensor per device, even if the module has several channels.

Z-Wave modules are named by a table derived from the device database of [Z-Wave JS](https://github.com/zwave-js/zwave-js), Copyright (c) 2018-2024 AlCalzone, [MIT license](custom_components/eedomus/zwave_models.LICENSE). `scripts/zwave/generate_zwave_models.py` updates it.

### Deleted peripherals

The box is the source of truth: a peripheral deleted on the box is removed from Home Assistant (entities, device, history import state) once it has been missing for 15 minutes. Nothing is ever deleted on the box. Each removal is logged (`custom_components.eedomus.peripheral_cleanup`, level `info`). A peripheral that comes back on the box is created again when the integration is reloaded.

As a safeguard, nothing is removed when the box does not answer properly, or when more than 30% of the peripherals are missing at once: a warning is logged instead. If you did delete that many, reload the integration, then delete their devices (or entities) from Home Assistant: the device page has a **Delete** button, which only works when none of its peripherals is on the box any more.

The `auto_cleanup` option turns this off.

### Peripherals without a value

| On the box | In Home Assistant |
|------------|-------------------|
| Empty value | `unknown` |
| Value or text that says the peripheral cannot be reached (`unreachable`, `Non joignable`, `-9999`) | `unavailable` |
| Last known value | That value |

The eedomus API does not tell that a peripheral stopped communicating: the box goes on reporting its last value and its last battery level, and so does Home Assistant, unless you set a delay as below.

### Last contact and silent devices

Each Z-Wave, Zigbee or battery-powered device has a diagnostic sensor **Last contact**. Its `power_source` attribute (`battery` or `mains`) tells which of these options applies to the device:

- `unavailable_after_battery`: the module reports a battery level, or declares that it runs on batteries;
- `unavailable_after_mains`: the other Z-Wave and Zigbee modules.

After that many hours without contact, all the entities of the device become unavailable, except **Last contact**. They come back with the next contact. `0`, the default, turns this off. The other peripherals (virtual, scripts, programs, HTTP...) are never concerned.

**This is not the `last_seen` of Zigbee2MQTT**: the eedomus API does not give the last radio communication. The last contact is the most recent value of any peripheral of the device, or the last call to the webhook (even with the same value). A device that communicates without any new value looks silent:

- on batteries, choose a delay longer than the longest normal silence: a temperature sensor changes every few hours, but a window may stay closed for weeks;
- on mains power, a light nobody uses becomes unavailable, and **Home Assistant cannot control an unavailable device**. Leave `0` unless all of these devices report values regularly (power metering...).

The dates of the webhook calls are lost when the integration restarts.

### Included peripherals

With many peripherals, selecting those you want is quicker than ignoring the others. Leave **Peripherals to include** empty to have them all, which is the default. Otherwise only the selected peripherals are in Home Assistant, with their children: a module comes with its channels, an RGBW light with its colors. Every other one is handled like an ignored peripheral (see below), and the ignored ones stay out even when selected or a child of a selected one, so that a channel can still be left out.

- When the options are saved, everything not selected is removed from Home Assistant: entities, device, history import state. Its history in Home Assistant starts again if it comes back. Nothing is deleted on the box.
- A peripheral added later on the box is not included while the list is not empty, unless it is the child of a selected one: select it in the form.
- A selected peripheral deleted from the box stays in the list until you unselect it.
- Empty the list to get every peripheral back.

### Ignored peripherals

Select in **Peripherals to ignore** those you do not want in Home Assistant: they get no entity (battery and history sensors included), their history is not imported, and what Home Assistant already had of them (entities, device, history import state) is removed when the options are saved. Nothing is deleted on the box. Unselect a peripheral to get it back.

The other peripherals stay what they are:

- The children of an ignored parent get a device of their own.
- An RGBW light loses its color when one of its color channels is ignored, as that is where the color is read and written; it can still be dimmed. Hide the channels in Home Assistant instead if you want to keep it.
- A thermostat does without the current temperature when its sensor is ignored, and an energy total no longer includes an ignored meter.

## Multi-box

You can install several instances of the integration, one per eedomus box (e.g. a house and a secondary residence). Each instance:

- gets its own config entry and its own API credentials
- prefixes its entities and unique IDs to avoid collisions
- has its own options (connection modes, scan interval, etc.)
- routes services (`set_value`, `refresh`...) to its own box

Services accept a target: pass the entity or config entry to select which box receives the command.

## YAML device mapping

### Mapping granularity

One eedomus peripheral maps to one Home Assistant device, with child
entities for its specific capabilities:

```
+-----------------------+       +----------------------+
|   Eedomus Device      |       |   HA Device          |
|                       |       |                      |
|   +---------------+   |       |   +--------------+   |
|   | Device 1077644|---|------>|   | RGBW Light   |   |
|   +---------------+   |       |   +--------------+   |
|   | Red Child     |   |       |   |Battery Entity|   |
|   | Green Child   |   |       |   +--------------+   |
|   | Battery Sensor|---|-------|-->|(Child Entity)|   |
|   +---------------+   |       +----------------------+
+-----------------------+
```

```mermaid
flowchart LR
    subgraph EedomusDevice[Eedomus Peripheral]
        A[Device 1077644] --> B[Red Child]
        A --> C[Green Child]
        A --> D[Battery Sensor]
    end

    subgraph HADevice[Home Assistant Device]
        E[RGBW Light] --> F[Battery Entity]
    end

    A -->|maps to| E
    D -->|maps to| F

    style EedomusDevice fill:#e9f3e4,stroke:#333
    style HADevice fill:#e8f4fd,stroke:#333
```

RGBW parents are detected by their children (a peripheral with 4+
children of usage `1`), and capabilities like battery become child
entities of the same device - see the rule grammar below.

Device mappings are defined in YAML and loaded at startup:

- `custom_components/eedomus/config/device_mapping.yaml` - default mapping (do not edit, updated by releases)
- `custom_components/eedomus/config/custom_mapping.yaml` - your overrides (preserved on updates)

Mapping priority: advanced rules (conditions on parent/children, usage IDs, names) > `usage_id_mappings` > `name_patterns` > `default_mapping`.

```yaml
# custom_mapping.yaml
custom_usage_id_mappings:
  99:
    ha_entity: sensor
    ha_subtype: custom
    icon: mdi:custom-icon
```

Custom rules override default rules with the same name; new rules are added. See [YAML_UI_MAPPING_GUIDE.md](docs/YAML_UI_MAPPING_GUIDE.md) for the complete rule grammar.

## Services

| Service | Description |
|---------|-------------|
| `eedomus.refresh` | Force a full refresh of all peripherals |
| `eedomus.set_value` | Set a peripheral value (`device_id`, `value`) |
| `eedomus.reload` | Reload the integration |
| `eedomus.set_climate_temperature` | Set a climate entity temperature |
| `eedomus.cleanup_unused_entities` | Remove disabled/orphaned eedomus entities |
| `eedomus.cleanup_unused_devices` | Remove orphaned eedomus devices |

## Tests

The test suite runs locally without a Home Assistant installation:

```bash
pip install -r requirements-test.txt

# Unit tests (396): mapping rules, API client, options flow, YAML
# merging, history backfill (dead window, seam probe), panel catalog
python3 -m pytest tests/unit/ -v

# E2E tests, two strates:
# - live-Pi (29): the real instance via REST/websocket - connectivity,
#   refresh, set_value, options flow, backfilled statistics
# - simulator (9): boots the local API simulator on the Pi, drives the
#   real config flow, multi-box and destructive backfill actions
# Requires HA_TOKEN in .env and a reachable HA instance
python3 -m pytest tests/e2e/ -v

# Panel JS pure helpers (strict, wired into CI)
node tests/js/test-coherence.js
```

The E2E suite is non-destructive: it toggles the test peripheral and restores its initial state.

## Troubleshooting

- **Integration fails to load**: check API credentials and box IP, then look at the logs (filter `custom_components.eedomus`)
- **Values not applied**: for dimmable peripherals, the box expects numeric values (`0` = off, `100` = on)
- **Entities missing**: run `eedomus.cleanup_unused_entities`, then reload; check the mapping table in the logs
- **History sensors unavailable**: enable the `enable_history` option and wait for the first scan cycle

## Documentation

- [README.fr.md](README.fr.md) - French documentation
- [CHANGELOG.md](docs/CHANGELOG.md) - Version history
- [configuration_documentation.md](docs/configuration_documentation.md) - Detailed configuration (EN)
- [configuration_documentation_fr.md](docs/configuration_documentation_fr.md) - Detailed configuration (FR)
- [OPTIONS_DOCUMENTATION.md](docs/OPTIONS_DOCUMENTATION.md) - Options reference
- [YAML_UI_MAPPING_GUIDE.md](docs/YAML_UI_MAPPING_GUIDE.md) - Mapping rule grammar

## License

MIT - see [LICENSE](LICENSE)

---

Created and maintained by [@Dan4Jer](https://github.com/Dan4Jer)
