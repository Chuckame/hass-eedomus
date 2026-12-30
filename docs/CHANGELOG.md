# Changelog

Historical release notes are preserved in the [docs/](docs/) folder. This page is the version index.

## [Unreleased]

- The names of the devices and entities no longer end with the eedomus room,
  which the box adds to every name of its API: `Spots Kitchen` is now `Spots`,
  and `Spots Kitchen 2` is `Spots 2`. The area of the device already tells the
  room. The entity IDs and the names given in Home Assistant do not change.
  The mapping rules still match the full name of the box
- New button platform. The actuators with the usage 90, "Ouverture (Contact
  bref)", such as a gate, are buttons instead of sensors: pressing one sends
  100 to the box. The former sensor becomes the button, with its object ID
  and customizations, but **its history is lost**. The camera triggers
  (usage 127), already mapped to a button, now get their entity too.
  `button` can be chosen in the mapping rules
- The names follow the box without a reload: a peripheral renamed on the
  box renames its device and all its entities at the next refresh. A name
  given in Home Assistant stays, and resetting it brings the current name of
  the box back. The entities now use the Home Assistant naming (device name,
  then entity name), so renaming a device no longer gives its entities a
  custom name. The entity IDs do not change. An entity
  renamed by Home Assistant along with its device, before this release, has
  a custom name: reset it once to follow the box again
- Opening and motion detectors with other values than 0 and 100, such as 50
  for a vibration or 60 for a tilt: such a value no longer reads as open or as a motion, the
  state stays what it was. New attribute `eedomus_value` on the binary
  sensors: the text of the box (`Vibration`), to trigger automations. The
  opening detectors with such values, and the Z-Wave notification sensors
  (generic type 7) with 0 and 100, are now binary sensors too: their former
  sensor moves as below, and **its history is lost**. A detector whose
  values were deleted on the box stays a binary sensor
- The setup and **Reconfigure** have a new step, after the connection, to
  choose the Home Assistant area of each eedomus room (option
  `room_areas`). A mapped room always goes to its area, even with
  `create_areas` off; an empty room follows `create_areas`. Changing the
  area of a room moves its devices, except those the user placed in
  another area; emptying a room moves nothing
- New option `create_areas` (on by default, as before): when it is off, a
  new device gets no area and no area is created from the eedomus rooms.
  The devices already placed keep their area
- Door and window opening detectors are binary sensors (on when open)
  instead of sensors showing 0 or 100: a sensor whose Z-Wave identity is a
  binary sensor (generic type 20 or class 48) and whose values are exactly
  0 and 100 becomes a `binary_sensor`. Actuators, usages already mapped
  (motion, smoke, flood...) and explicit YAML mappings are left alone. The
  device class comes from the eedomus usage, otherwise from **Show as** in
  the entity settings. New option `force_binary_sensor` for any other
  sensor (on whenever the value is not 0). The former sensor becomes the
  binary sensor, and back, with its object ID and customizations, but
  **its history is lost**; automations on `100` must use `on`
- New option `included_peripherals`, before `ignored_peripherals`: when not
  empty, only the selected peripherals are in Home Assistant, with their
  children (a module and its channels, an RGBW light and its colors); every
  other one is handled like an ignored peripheral, and `ignored_peripherals`
  still applies on top. Saving the options removes everything not selected
  (entities, device, history import state); its history in Home Assistant
  starts again if it comes back. A peripheral added later on the box is not
  included, unless it is the child of a selected one. Empty (the default):
  every peripheral, as before
- On/off lighting relays can be exposed as switches: new options
  `relays_as_switch` (off by default; dimmers and RGBW lights stay lights),
  `force_light` and `force_switch` (per peripheral, whatever is detected).
  The existing entity follows, with its object ID and its customizations,
  when the options are saved. Automations, scripts and dashboards are not
  rewritten: calls to `light.*` services must become `switch.*`
- Entity IDs based on the eedomus API code: new entities are named
  `<domain>.eedomus_<API code>` (plus `_battery`, `_history` or
  `_history_progress` for the derived sensors), so renaming a peripheral
  on the box no longer matters. The displayed name does not change, and
  neither do the IDs of the entities already registered
- New action in the options form to rename the existing entity IDs the
  same way. History and statistics follow; automations, scripts and
  dashboards are not rewritten. An entity is skipped, with a warning in
  the log, when its new ID is taken or already has statistics (old
  releases imported the history to a fictitious `sensor.eedomus_<API code>`)
- Reconfigure: the address of the box, the API credentials and the
  connection modes can be changed from the menu of the integration, without
  removing it. Entities, their IDs and their history are kept; the new
  settings are tested first, and those of another box are refused
- Re-authentication: when the box rejects the API credentials, Home
  Assistant asks for new ones instead of retrying forever. Timeouts and
  connection errors are still retried
- Peripherals deleted on the box disappear from Home Assistant, once they
  have been missing for 15 minutes: entities, device and history import state. One
  way only, nothing is ever deleted on the box, and nothing is removed when
  the list of peripherals could not be read or when more than 30% of them
  are missing at once. The new option `auto_cleanup`, on by default, turns
  it off
- The device of a peripheral that is no longer on the box can be deleted
  from its page in Home Assistant
- New option `ignored_peripherals`: peripherals, selected one by one, to keep
  out of Home Assistant. They get no entity and no history import, and what
  already exists is removed when the options are saved; unselecting them
  brings them back. Nothing is deleted on the box, and the entities of the
  other peripherals do not change, except for an RGBW light, which loses its
  color when one of its channels is ignored
- A peripheral without a value on the box is `unknown`, and one the box
  reports as unreachable (`unreachable`, `Non joignable`, `-9999`) is
  `unavailable`. Such a light was shown on at full brightness, a switch off
  and a shutter closed at 0%, and thermostats and selects without a value
  were unavailable
- Thermostats and selects become unavailable when the box is down, like the
  other entities
- An RGBW light turned on from the box no longer stays off in Home
  Assistant, and one whose level is not a number no longer prevents the
  lights from being created
- Faster states: a poll is now a single request that reads every value,
  sensors included, instead of three. `scan_interval` goes down to 5
  seconds (less is refused). The rest (names, rooms, value lists,
  batteries, new and deleted peripherals) is read about every 10 minutes,
  at startup and by the `eedomus.refresh` service; the timing and volume
  sensors of the box follow these full refreshes, and the charts of the
  Supervision tab record one poll per minute at most
- A poll that fails no longer makes every entity unavailable: the polls
  have to fail for 30 seconds. An outage is logged when it starts and when
  it ends instead of at each poll, and new credentials are only asked when
  a full refresh is rejected
- New webhook, one per box, that a rule of the box calls when a peripheral
  changes: `GET` or `POST`, with `periph_id` and an optional `value`. Its
  URL, which holds a secret, is shown in the options form. Local calls
  only, and from the address of the box unless the new option
  `webhook_box_only` is turned off
- The options of a select, the rooms and the battery levels follow the box:
  a full refresh used to drop them
- Thermostats follow the box: their state was only read at startup and
  after a command. Their mode comes from the text of the value on the box
  ("Arrêt", "Marche", "Confort"...) and is left alone when that text does
  not tell it; only the value of a temperature setpoint (usage 15) is taken
  as a target temperature
- The refreshes requested through `/api/eedomus/webhook` show up at once
  instead of at the next poll
- Fixed the errors logged at each refresh when every peripheral is ignored
- Fixed a logging error when a full refresh found a new peripheral
- The webhook and the API proxy follow a change of address of the box and
  of their options without restarting Home Assistant, and accept every
  configured box (only the first one was)
- Push-only mode (API Eedomus disabled) no longer fails to set the
  platforms up; enabling the API again brings the same entities back
- Devices: the room of the eedomus peripheral becomes the suggested area of
  a new device (Home Assistant does not move the existing ones), and the
  manufacturer and model are the real ones of the Z-Wave or Zigbee module,
  instead of "Eedomus" and the usage. Z-Wave modules are named by a table
  derived from the [Z-Wave JS](https://github.com/zwave-js/zwave-js) device
  database (MIT); both fields stay empty for an unknown module or a virtual
  peripheral
- Sensors use the unit the box reports, with a device class that matches
  it: illuminance, pressure, CO2 and others had no unit, and every
  consumption meter (usage 26) was an energy in Wh even when the box
  measures a power in W. Home Assistant shows the new unit at once;
  imported statistics follow at the next import of their history
- One battery sensor per device instead of one per channel: the one of the
  parent peripheral, or else of its first child with a battery level. The
  redundant ones are removed: automations and dashboards that use them must
  be updated
- A failed first refresh no longer leaves a history import worker running
- No runtime requirement of our own any more: `aiohttp`, `requests` and
  `yarl` are gone from the manifest (Home Assistant supplies `aiohttp`,
  the other two are not imported by the integration), and the undeclared
  `async_timeout` import is replaced by the standard `asyncio.timeout`
- Development and test dependencies upgraded (pytest 9.2.0,
  pytest-asyncio 1.5.0, black 26.12.0, mkdocs-material 9.8.2,
  types-requests 2.33.0.20261030, setuptools 84.2.1, Home Assistant
  2026.12.1); `types-aiohttp`, which does not exist on PyPI, is removed
- CI runs on Python 3.14 (the version Home Assistant requires) and
  Node 24; the lint job uses the same black and isort versions as the
  pre-push hook
- Minimum Home Assistant version declared for HACS: 2026.9.0 (`hacs.json`)
- `manifest.json` limited to the keys Home Assistant knows
  (`integration_type: hub` added; `category`, `options_flow`, `icon`,
  `logo`, `render_icon` and `language` removed) and declaring the
  components the integration uses: `frontend`, `http`, `panel_custom`,
  `websocket_api`, plus `recorder` as an optional load-order dependency
- Fixed blocking disk access in the event loop: the manifest read of the
  panel setup and the mapping file existence checks run in the executor
- Options form: saving it no longer erases the options it does not manage,
  and it now shows the values really in effect - options first, then the
  values chosen at configuration time, then the integration default. The
  first save used to silently replace the configured scan interval, HTTP
  timeout, proxy mode... The displayed defaults are the runtime ones:
  HTTP timeout 10 s (was 30), 1 peripheral per history scan (was 5),
  history off (was on)
- Lights no longer all disappear when no peripheral has a light as its
  parent, and a peripheral whose parent is missing from the box or has no
  mapping no longer breaks the light, switch and cover platforms
- New test suite running the integration inside the real Home Assistant
  (`tests/ha/`, `requirements-test-ha.txt`), with a fictitious eedomus
  box, wired into CI

## 0.15.0 (unstable - in development)

- Multi-box support: per-instance entity/unique_id prefixing and service routing (PR #104, #105)
- Options flow fixed: submitting the form now correctly persists all options
  (previously raised `AttributeError` and options were never saved)
- Custom mapping rules (`custom_rules`) are now merged with default rules:
  same-name rules override, new rules are appended (previously custom rules were dropped)
- Dependabot dependency updates (setuptools, requirements)
- New "Cohérence" tab in the configuration panel: per-peripheral fused view
  (`eedomus/get_coherence` websocket command) joining the mapping registry,
  live HA state and raw API fields, with one chip per coherence signal
  (sans entité, douteux, règle active, en erreur)
- Coherence table: column sort with aria-sort cycle, instant search and
  a "Tout afficher" / "À vérifier" view toggle, result counts announced
  to screen readers
- Coherence detail surfaces: desktop popover and mobile expanded row share
  the same detail body (live state, mapping identity, raw API fields)
- Entity navigation: entity links in the coherence table open the standard
  Home Assistant more-info dialog (web and mobile)
- New test suites: 186 unit tests (mapping rules, API client, options flow,
  YAML merging, coherence), 20 E2E tests against a live instance
  (connectivity, refresh, set_value, options flow, coherence) and a
  Node-run JS suite for the coherence panel helpers, wired into CI

## 0.14.3

- YAML backup mechanism before version upgrades
- Configuration panel temporarily hidden
- Release notes: [release_notes_v0.14.2.md](release_notes_v0.14.2.md) and GitHub releases

## 0.14.2

- Options flow dynamic configuration (scan_interval configurable without reinstall)
- Entity cleanup feature (`eedomus.cleanup_unused_entities`)
- Release notes: [release_notes_v0.14.2.md](release_notes_v0.14.2.md)

## 0.14.0

- Major architecture upgrade, configurable API timeout
- Release notes: [RELEASE_NOTES_v0.14.0.md](RELEASE_NOTES_v0.14.0.md)

## 0.13.x

- YAML mapping system, RGBW detection, performance improvements
- Release notes: [RELEASE_NOTES_v0.13.0.md](RELEASE_NOTES_v0.13.0.md),
  [RELEASE_NOTES_v0.13.3.md](RELEASE_NOTES_v0.13.3.md),
  [TECHNICAL_RELEASE_NOTES_v0.13.3.md](TECHNICAL_RELEASE_NOTES_v0.13.3.md),
  [RELEASE_NOTES_v0.13.10-unstable_FR.md](RELEASE_NOTES_v0.13.10-unstable_FR.md)

## 0.12.0

- Configurable scan interval, immediate effect without restart
- Release notes: [RELEASE_NOTES_v0.12.0.md](RELEASE_NOTES_v0.12.0.md)

## Versioning policy

- **Stable releases**: even minor numbers (`0.14.0`), tagged from `main`
- **Unstable releases**: odd minor numbers (`0.15.0`), tagged from `unstable`
- **Release alignment policy** (0.15.6): every release cut also fast-forwards
  `main` to the tagged state — Dependabot alerts scan the default branch,
  and a stale `main` keeps security alerts red (and their badges lying)
  long after the fixes shipped. Sequencing: fix pins → tag the release →
  push `unstable:main` → check the alerts turn `fixed`.

## Branching model (0.15.6)

Trunk-based: `unstable` is the trunk, `main` is the release mirror (always
identical to the last tag). One developer, occasional external PRs — two
long-lived lines would be ceremony.

- **Trunk-first with a local barrier**: commit to `unstable` only after the
  unit suite, the JS harness and the pre-push format gate are green. The Pi
  follows `unstable` automatically (git-only deploy, AD-10): pushing IS
  deploying.
- **Short branches for risk only** (`feat/<slug>`, `fix/<slug>`, one
  session, deleted after merge): changes touching the panel module graph
  (the ticket-118 trap) or the coordinator earn the full local validation
  before reaching the trunk. Documentation, tests and small fixes go
  straight to the trunk.
- **External PRs target `unstable`**; accept with a local review merge
  (`git fetch origin pull/N/head` → read the diff → merge → suites →
  push), as PRs #133/#135/#137 were.
- **Hotfixes land on `unstable`** — `main` equals the last release and is
  its ancestor, so a fix there releases as a patch and the mirror follows.
- **Dependabot PRs**: apply the bump directly on `unstable` and close the
  PR as superseded (it opens against the default branch by design).
- **Release runbook** (mechanical): suites → tag `vX.Y.Z` → push the tag
  (HACS build) → patch the GitHub release body with
  `docs/release_notes_vX.md` → fast-forward `main`.
