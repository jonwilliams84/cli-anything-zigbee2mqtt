---
name: cli-anything-zigbee2mqtt
description: CLI harness for Zigbee2MQTT — bridge control, device list/rename/remove/configure/interview, exposes introspection, endpoint/cluster and configured-reporting introspection, the bridge cluster dictionary (bridge definitions), availability checks and offline sweeps, device ping liveness round trip, raw ZCL cluster attribute read/write, direct bind/unbind + bindings inspection, last-seen staleness sweeps, inventory search by name/model/vendor/power/exposes capability (device find), Identify-effect flash to locate a device physically (device identify), retained-state one-shot reads, generate starter external converters from interview data, manual attribute reporting setup, group management with options plus groupcast set/get/state and the lighting convenience layer groupcast to rooms (group on/off/toggle/brightness/color/color-temp), cover convenience commands for blinds, curtains and shades with slat tilt (device open/close/stop/position/tilt plus the group groupcast twins where tilt publishes tilt_position), thermostat shortcuts (device setpoint/system-mode/fan-mode/preset plus the group groupcast twins, and device climate as the climate-slice state read-back), Zigbee scene store/recall/add/rename/remove on devices or groups, OTA firmware updates including a whole-network firmware sweep (ota check --all), aborting a stuck transfer (ota abort), firmware downgrade (--downgrade) and live progress streaming (ota progress — the update property of the device state topic as sample rows), permit-join paired with join-event watching (network watch-join | network await-join — stream or block for device_joined / device_announce / interview-failed events, enriched from the retained inventory), network map plus its analyzed view (network topology: weak links below an LQI threshold, isolated nodes, mesh depth), touchlink, a one-shot fleet health summary (network stats: device/availability/battery/linkquality totals plus the weakest batteries), install-code pre-registration for join-protected devices, external converters (file ops via kubectl plus a full MQTT bridge path — converter save hot-loads without a restart), and extension file management, plus a raw bridge-request escape hatch (bridge request <path>) that covers any current or future bridge request/response endpoint, including custom ones registered by z2m extensions. Talks to a running z2m process over its MQTT request/response API.
---

# cli-anything-zigbee2mqtt

Agent-facing CLI for Zigbee2MQTT. Every mutation goes through z2m's MQTT
request/response bridge (`zigbee2mqtt/bridge/request/<path>` →
`zigbee2mqtt/bridge/response/<path>`), correlated by transaction id, so an
agent can reliably tell whether an operation succeeded.

## When to use

- Renaming, removing, configuring, or re-interviewing a Zigbee device.
- Triggering OTA firmware checks / updates — for one device or network-wide (`ota check --all`), including rollback (`--downgrade`) and aborting a hung transfer (`ota abort`).
- Opening the network (`permit_join`) to add a new device or close it, and watching for the join (`network watch-join` / `network await-join --permit` — the pairing ritual in one command).
- Reading the current device or group inventory in JSON form.
- Finding out which properties a device accepts before writing to it
  (`device exposes`) — including units, ranges and enum values.
- Searching the paired-device inventory by name, model, vendor, power source or exposes capability (`device find`) and flashing a device to find it physically (`device identify`).
- Driving lights without hand-writing `device set` payloads (`device on` / `off` / `toggle` / `brightness` / `color` / `color-temp`).
- Driving blinds, curtains or shades without hand-writing payloads (`device open` / `close` / `stop` / `position` / `tilt`, and the `group` groupcast twins for a whole room of covers).
- Driving thermostats without hand-writing payloads (`device setpoint` / `system-mode` / `fan-mode` / `preset`, the `group` groupcast twins for a whole room of TRVs, and `device climate` to read the climate state back).
- Checking which devices are unreachable right now (`device availability-sweep`) and probing a single device with a real round trip (`device ping`).
- Finding which endpoints and clusters a device has, and which cluster/attribute
  names z2m will accept (`device endpoints`, `device clusters`, `bridge definitions`).
- Reaching a cluster attribute no converter models (`device read` / `device write`).
- Auditing or verifying attribute reporting (`device reportings`).
- Driving a whole room at once (`group set`) instead of looping over members —
  or the validated shortcuts (`group on`, `group brightness`, `group color`…).
- Capturing or replaying a lighting scene (`scene store` / `scene recall`).
- Generating a network map (raw / graphviz / plantuml) — or the analyzed view
  (`network topology`): weak links below an LQI threshold, isolated
  non-coordinator nodes, per-type mesh node rollup and deepest-node depth.
- Asking "is anything wrong right now?" in one call — totals for devices,
  availability, battery health and linkquality (`network stats`); drill down
  with the row-level sweeps (`device availability-sweep`, `device battery`).
- Pushing, hot-loading or removing an external converter (e.g. to override an
  exposes block in `zigbee-herdsman-converters` without forking it), with or
  without kubectl: `converter save` goes through the MQTT bridge API and takes
  effect immediately.
- Restarting the z2m process — polite via MQTT, or hard via kubectl rollout.
- Sending a bridge request no typed command models: a future z2m API endpoint used the day it ships, or a custom `bridge/request/...` endpoint registered by a z2m extension (`bridge request <path> -F key=value` — full transaction correlation, correlated response, same error abort as typed commands).

## Install

```bash
pip install -e /path/to/cli-anything-zigbee2mqtt
cli-anything-zigbee2mqtt --mqtt-host <broker> --base-topic zigbee2mqtt config save
```

Two external deps:
1. MQTT broker the z2m bridge already talks to.
2. `kubectl` is only required for `bridge restart --via-kubectl` and the
   kubectl paths of the `converter` group. `converter save` and the
   `--via-mqtt` variants of `converter list / show / remove` are MQTT-only.

## Command groups

| Group | Examples |
|---|---|
| `bridge` | `bridge info`, `bridge state`, `bridge restart`, `bridge restart --via-kubectl`, `bridge health`, `bridge options-get`, `bridge options-set '{"advanced":{"log_level":"info"}}'`, `bridge definitions`, `bridge definitions --cluster genOnOff [--commands]`, `bridge definitions --custom`, `bridge watch-events --duration 30`, `bridge watch-logging --duration 10`` |
| `device` | `device list`, `device list --full`, `device show <name>`, `device find [--like lamp] [--manufacturer X] [--model M] [--vendor V] [--type Router] [--power battery] [--capability brightness] [--supported] [--disabled]` (inventory search, combinable, local read), `device rename <from> <to>`, `device remove <name> --force --block`, `device configure <name>`, `device interview <name>`, `device options <name> '{"debounce":1}'`, `device set <name> state=ON brightness=180`, `device get <name> state brightness`, `device watch <name> --duration 10`, `device identify <name> [--duration 5]` (flash the device via the Zigbee Identify cluster), `device on <name> [--transition S]`, `device off <name> [--transition S]`, `device toggle <name>`, `device brightness <name> 0-254 [--transition S]`, `device color <name> red|#ff8800|'255,136,0' [--transition S]`, `device color-temp <name> mireds [--kelvin] [--transition S]` (lighting shortcuts, values validated before any MQTT connection), `device open <name>`, `device close <name>`, `device stop <name>`, `device position <name> 0-100`, `device tilt <name> 0-100` (cover shortcuts — position 0 = closed, 100 = open; tilt publishes the `tilt_position` property; only covers with slats accept tilt), `device setpoint <name> 21.5 [--cool]`, `device system-mode <name> off|auto|heat|cool|dry|fan|sleep|...`, `device fan-mode <name> off|on|auto|low|medium|high|smart`, `device preset <name> eco|comfort|away|...` (thermostat shortcuts, v0.21.0 — validated before any MQTT connection), `device climate <name>` (climate-relevant slice of the retained state: local temperature, setpoints, bounds, modes, preset, PI demand), `device state <name>` (one-shot retained), `device stale --threshold 60`, `device generate-converter <name> -o starter.js`, `device configure-reporting <name> --cluster genOnOff --attribute onOff --min 0 --max 300`, `device bind <from> <to> --cluster genOnOff`, `device unbind <from> <to>`, `device bindings [<name>]`, `device exposes <name> --settable`, `device endpoints <name>`, `device clusters <name> --direction input|output`, `device reportings [<name>]`, `device availability <name>`, `device availability-sweep --offline-only`, `device ping <name> [--timeout S]` (bridge round-trip liveness check, exits 1 when the device does not answer), `device read <name> --cluster genBasic --attribute zclVersion`, `device write <name> --cluster genOnOff onOff=1`, `device disable <name>`, `device enable <name>`, `device last-seen <name>` |
| `group` | `group list`, `group add <name>`, `group remove <name>`, `group rename <from> <to>`, `group add-member <group> <device>`, `group remove-member <group> <device>`, `group remove-all <group>`, `group options <name> '{"transition":1.5,"retain":true}'`, `group members <name>`, `group set <name> state=ON brightness=200 transition=2`, `group get <name> state brightness`, `group state <name>` (one-shot retained), `group on/off/toggle <name> [--transition S]`, `group brightness <name> 0-254 [--transition S]`, `group color <name> red|#ff8800|'255,136,0' [--transition S]`, `group color-temp <name> mireds [--kelvin] [--transition S]` (lighting groupcasts; values validated pre-connect, unknown groups abort before publishing), `group open/close/stop/position/tilt <name>` (cover groupcasts — one groupcast drives every cover in the room; same pre-connect validation and group-resolution guard), `group setpoint/system-mode/fan-mode/preset <name>` (climate groupcasts, v0.21.0 — same guard) |
| `scene` | `scene list <target>`, `scene store <target> <id> --name Chill`, `scene recall <target> <id>`, `scene add <target> <id> --state ON --brightness 200 --color-temp 370 --transition 2`, `scene rename <target> <id> <name>`, `scene remove <target> <id>`, `scene remove-all <target> --yes` — TARGET is a device or group friendly_name; add `--endpoint <n>` for multi-gang devices |
| `ota` | `ota check <name>`, `ota check --all` (network firmware sweep), `ota check --all --with-update`, `ota check <name> --downgrade`, `ota update <name>`, `ota update <name> --downgrade`, `ota update --all [--include-disabled] [--max N] [--stop-on-failure] [--sweep-timeout S] [--downgrade]` (v0.19.0: roll the whole network — check every device, flash each pending one in series, outcome rows `completed` / `running` (completion window elapsed — follow with `ota progress`) / `failed`), `ota abort <name>` (stop a running transfer), `ota schedule <name> [--downgrade]`, `ota unschedule <name>`, `ota progress <name> [--duration S] [--no-trigger] [--no-stop-on-completion]` (v0.18.0: stream the running or scheduled OTA roll live — samples of the `update` state topic property, percent / seconds left, completes when the update leaves `updating`) |
| `network` | `network permit-join on --time 60`, `network permit-join off`, `network watch-join [--duration S]` (stream device_joined / device_announce / device_interview_failed events; non-join events filtered), `network await-join [--timeout S]` (block for the first join event; interview failures end the wait; time out exits 1; result enriched with model / vendor from the retained inventory), `network await-join --permit [--time S]` (open the network and wait in one round trip), `network map --type graphviz`, `network touchlink-scan`, `network coordinator-check`, `network backup`, `network stats [--duration S] [--below N]` (one-shot fleet health report), `network topology [--min-lqi N] [--routes]` (v0.17.0: analyze the mesh — node counts per type, linkquality min/avg/max, deepest node, weak links below `--min-lqi` worst-first, isolated non-coordinator nodes; requests a fresh networkmap, schema-tolerant across z2m map layouts) |
| `install-code` | `install-code add <QR-text>`, `install-code remove <QR-text>` — pre-register codes for join-protected devices (Bosch, certain Aqara) |
| `converter` | `converter list`, `converter list --via-mqtt` (retained bridge inventory), `converter show <name.js>`, `converter show <name.js> --via-mqtt`, `converter add <name.js> ./local.js` (kubectl file upload), `converter save <name.js> ./local.js` (MQTT bridge API — saved AND hot-loaded, no restart / kubectl), `converter remove <name.js>`, `converter remove <name.js> --via-mqtt` (hot-unload) |
| `extension` | `extension list`, `extension show <name.js>`, `extension save <name.js> ./local.js`, `extension remove <name.js>` — z2m extensions (deeper than converters) via MQTT |
| `config` | `config show`, `config save` |
| `repl` | Interactive shell (default with no subcommand) |

All commands support `--json` for machine-readable output.

## Agent guidance

**Renames are HA-aware by default** — `device rename A B` also renames the
linked Home Assistant entities (`homeassistant_rename: true`) so unique_ids stay
stable. Pass `--no-ha-rename` if you specifically want fresh entities.

**OTA updates can take many minutes.** `ota update --timeout 1200` gives 20
min. While waiting, stream progress in another shell with
`ota progress <name> --duration 1200` (sample rows: percent + seconds
left; JSON form is a pure sample list).

**Removing a device is destructive** — defaults prompt for confirmation. For
unattended use, set `--force` (network removal skipped) and/or `--block`
(prevent rejoining). Always combine with `--yes` to skip the prompt.

**Group commands are a single groupcast.** `group set kitchen state=ON` changes
every member at once (visually atomic, one radio transmission). Never loop
`device set` over members — that is N unicasts and the lights step raggedly.
For room lighting, prefer the typed shortcuts over hand-writing payloads:
`group on/off/toggle/brightness/color/color-temp <group>` (v0.10.0) validate
values up-front (brightness 0-254, mireds 150-500 or `--kelvin`), resolve the
group against the retained `bridge/groups` inventory (an unknown group aborts
before any publish — a blind `group set` to a mistyped name can hit a device
that shares the name), and ride the same one-groupcast wire.

**Scene commands are Zigbee cluster commands, not bridge requests.** They publish
to `<base>/<target>/set` and have NO `bridge/response`, so the exit code only
proves the publish succeeded. To verify, read it back: `scene list <target>`
(from the retained state payload) or `group state <target>` after a recall.

**`scene store` snapshots live state; `scene add` writes values directly.** Store
means "set the lights how you want them, then capture" — so `group set` first,
then `scene store`. Use `scene add` when scripting unattended (no need to disturb
the current light state). Scene ids are 0-255 and per endpoint.

**Check `device exposes` before `device set`.** It is a local read of the
retained inventory (no round trip, works on a sleeping battery device) and gives
the exact property names, `access` flags (`published,set,get`), units, ranges and
enum values. `--settable` narrows it to what is writable. Guessing property names
and watching a `device set` silently do nothing is the most common failure mode.

**`availability` null means unknown, not offline.** The availability topics only
exist when z2m's `availability` feature is enabled. Use
`device availability-sweep --offline-only` for the reachability verdict and
`device stale --threshold N` (raw `last_seen`) as the independent cross-check —
if availability is null everywhere, fall back to `device stale`. When you need
proof of the radio link *right now* (not the last published flag),
`device ping <name>` does a real round trip — z2m reads from the device and
reports `data.successful`. Sleeping battery devices do not answer pings even
when healthy (exit 1, `successful: false`), so prefer `availability` there.

**Find the cluster before you name it.** `device endpoints <name>` gives the
per-endpoint counts (clusters / bindings / reports / scenes) so you know which
`--endpoint` to use; `device clusters <name> --direction input` lists the clusters
`device read` / `device write` / `device configure-reporting` can target, and
`--direction output` lists the ones `device bind` can wire up — with `bound` /
`reported` columns showing what already exists. Both are local reads of the
retained inventory, so they cost nothing and work on a sleeping device.
`bridge definitions --cluster <name>` then gives the exact attribute (or
`--commands`) names that cluster defines, including manufacturer clusters added
by external converters (`--custom`). Guessing cluster names is the second most
common failure mode after guessing property names.

**`device reportings` is the read-back for `device configure-reporting`.** The
bridge response only confirms the request was accepted; `device reportings
<name>` shows what z2m actually recorded. With no argument it sweeps the network,
which finds sensors whose interview never configured reports.

**`device read` / `device write` are ZCL cluster commands, not bridge requests.**
Exit 0 only means the publish succeeded. The read's answer arrives
asynchronously on the device's state topic, so chain
`device read <name> --cluster … --attribute …` with `device state <name>`, or run
`device watch <name>` alongside. Cluster/attribute may be names or numeric ids
(`0x0006`); manufacturer-specific attributes need `--manufacturer-code` or the
device rejects the frame. Prefer the modelled property via `device set` whenever
`device exposes` lists one — raw writes bypass all converter validation.

**`ota unschedule` backs out a queued update.** A `schedule` stays pending until
the device next checks in (hours, on battery), so cancel with `ota unschedule
<name>` rather than waiting it out.

**Lighting shortcuts validate before they connect.** `device on/off/toggle/
brightness/color/color-temp` accept IEEE addresses (resolved to the friendly
name first) and build their payload up-front — `device brightness <name> 255`
aborts with "between 0 and 254" before any broker connection is opened. They
publish to `<base>/<name>/set` like `device set` (no bridge/response), so
confirm with `device state <name>`. Whole-room changes belong in the group
twins (`group on <group>`, `group brightness <group> <level>`, …) — same
validation, one groupcast instead of a per-device set.

**Cover shortcuts follow the same rules (v0.15.0).** `device
open/close/stop/position/tilt` publish `{"state": "OPEN"|"CLOSE"|"STOP"}`,
`{"position": N}` (0 = fully closed, 100 = fully open) and
`{"tilt_position": N}` to `<base>/<name>/set` — values validated before any
broker connection, IEEE addresses resolved, unknown devices abort without
publishing. Only covers with slats accept tilt (check
`device exposes <name> --settable` for `tilt_position`). The `group` twins
(`group close <group>`, `group position <group> 50`, …) cast one groupcast for
the whole room, resolved against the retained `bridge/groups` inventory first —
a group that does not exist aborts even when a device shares the name. Read
back with `device state` / `group state` (no bridge/response on set topics).

**Climate shortcuts follow the same rules (v0.21.0).** `device
setpoint/system-mode/fan-mode/preset` publish
`{"current_heating_setpoint": C}` (or `occupied_cooling_setpoint` with
`--cool`), `{"system_mode": ...}`, `{"fan_mode": ...}` and `{"preset": ...}`
to `<base>/<name>/set`. Setpoints are sanity-checked to -50..100 °C and
system/fan modes are matched case-insensitively against z2m's enums BEFORE any
broker connection; presets are device-specific so they pass through and z2m
rejects unknown ones. The thermostat's own `min_temperature` /
`max_temperature` bounds are enforced by z2m — read them (plus local
temperature, modes, preset and PI demand) back with `device climate <name>`,
the climate-relevant slice of the retained state. The `group` twins
(`group setpoint <group> 20`, `group system-mode <group> heat`, …) cast one
groupcast for the whole room with the same retained-inventory guard. No
bridge/response on set topics — confirm with `device climate` /
`group state`.

**`ota check --all` sweeps the whole network for firmware.** One
`device/ota_update/check` round trip per device (coordinator and disabled
devices skipped; `--include-disabled` overrides), so it can take a while on a
big network — one unreachable battery sensor is recorded as an `error` row and
never hides the rest. Rows are sorted update-available-first with a status per
device (`update_available`, `up_to_date`, `not_supported`, `unknown`,
`error`); `--with-update` narrows to devices that actually have pending
firmware. Chain it with `ota update` / `ota schedule <name>` on the rows you
care about.

**Rollbacks and aborts are first-class.** `ota check <name> --downgrade`
queries the downgrade OTA index (z2m's default source keeps only
latest / latest-1 images, so one version of rollback is available for most
devices); `--downgrade` works on `ota update` and `ota schedule` too, and
`ota check --all --downgrade` sweeps for rollbacks the same way it sweeps
for upgrades. A transfer that hangs (device fell asleep mid-flash, stalled
progress) can be stopped with `ota abort <name>` — harmless when nothing is
running.

**Permit-join auto-closes.** `permit-join on --time 60` opens for 60s then
closes. Don't leave it open indefinitely.

**`network stats` aggregates the retained surface** — `bridge/info`,
`bridge/devices` and one short `<base>/#` subscription window. It aborts with
`no retained bridge/info — is z2m running?` when z2m is unreachable rather
than printing zeros. Its totals are computed from the same payloads the
row-level sweeps read, so `availability.offline` equals the offline rows of
`device availability-sweep` and `battery.low` equals the `low` rows of
`device battery` — gate on the report, drill down with the sweeps.

**`network topology` analyzes the mesh, `network map` dumps it raw.** `network
topology` requests a fresh networkmap (~30-60s; route enumeration skipped
unless `--routes` — the analysis does not use routes) and returns:
`summary` (node counts per type, link count, linkquality min/avg/max,
max_depth + deepest_node, weak_links count, isolated list), `weak_links`
(every link below `--min-lqi`, default 60 on the 0-255 scale, worst first)
and `nodes` (name/type/depth/neighbors/best/worst LQI per node). `isolated`
lists non-coordinator nodes with no edges at all — an end device that lost
its parent, or never got interviewed. The analyzer is schema-tolerant: z2m
has shipped maps as `data: {...}`, `value: {...}` and links-only layouts,
and it reads `linkquality`/`lqi`/`link_quality` keys wherever found.
`network map --type raw` is unchanged — same request, untouched payload.

**External converters override the upstream `zigbee-herdsman-converters`
definitions.** Drop a `.js` file in z2m's `data/external_converters/` and z2m
re-publishes MQTT discovery with whatever you've overridden. `converter add`
leaves a timestamped `.bak` next to the existing file (if any) for rollback.
Two delivery paths share one command group: `converter add` writes the file
(kubectl) and it auto-loads on next z2m start, while `converter save` pushes
the source through the MQTT bridge request API — z2m writes the file, imports
it and hot-loads the definitions immediately, then re-publishes the
inventory on the retained `bridge/converters` topic (`converter list
--via-mqtt` / `converter show NAME --via-mqtt` read it back; `converter
remove --via-mqtt` hot-unloads).

**Restart timing**: a polite `bridge restart` takes ~10-30s while z2m flushes
state and reconnects to the coordinator. The hard variant via `--via-kubectl`
adds the rollout time (~20-60s for the pod to be replaced).

## Typical workflows

### Pair a new device

```bash
cli-anything-zigbee2mqtt network permit-join on --time 120
# put the device in pairing mode
cli-anything-zigbee2mqtt bridge watch-events --duration 120
# device should appear as a `device_joined` event; then `device_interview` events
cli-anything-zigbee2mqtt device list
cli-anything-zigbee2mqtt device rename <auto-generated-name> <friendly-name>
```

### Quick health sweep

```bash
cli-anything-zigbee2mqtt --json network stats
cli-anything-zigbee2mqtt --json network topology | jq '.summary.weak_links, .summary.isolated'
cli-anything-zigbee2mqtt --json bridge info | jq '.coordinator, .restart_required, .permit_join'
cli-anything-zigbee2mqtt --json bridge health
cli-anything-zigbee2mqtt --json device list | jq '[.[] | select(.interview_completed==false)]'
```

### Network-wide firmware sweep

```bash
# One row per device, update-available first; error rows keep the sweep honest.
cli-anything-zigbee2mqtt --json ota check --all \
  | jq '.[] | select(.status=="update_available") | .friendly_name'

# Then update (long timeout!) or schedule for the next idle window:
cli-anything-zigbee2mqtt ota update 'Lounge Lamp' --timeout 1200
cli-anything-zigbee2mqtt ota schedule 'balcony-temp'   # battery device, sleeps
```

Watch the roll itself from a second shell (or catch the scheduled one later):

```bash
cli-anything-zigbee2mqtt ota progress 'Lounge Lamp' --duration 1200
cli-anything-zigbee2mqtt --json ota progress 'Lounge Lamp' | jq '.[-1]'   # latest sample
```

### Patch a device's exposes (the way we fixed Tuya ZY-M100-24GV3 sensitivity)

```bash
# Author the .js file locally based on the upstream definition, then push it
# through the bridge API — hot-loaded immediately, no restart (or no kubectl):
cli-anything-zigbee2mqtt converter save zy-m100-fix.js ./zy-m100-fix.js
# Verify the overridden discovery is published:
cli-anything-zigbee2mqtt --json device show <name> | jq '.definition.exposes'
```

### Onboard an unsupported device — generate a starter converter

```bash
# Pair the device first (no support → state is just raw cluster reads).
cli-anything-zigbee2mqtt network permit-join on --time 120
# After pairing, ask z2m to write a starter converter from the interview data:
cli-anything-zigbee2mqtt device generate-converter <auto-name> -o new-device.js
# Edit new-device.js, then push + hot-load it in one step:
cli-anything-zigbee2mqtt converter save new-device.js ./new-device.js
```

### Direct device-to-device binding (sub-100ms switch → light)

```bash
# Bind a wall switch to a bulb so the switch works even when z2m is down
cli-anything-zigbee2mqtt device bind switch_kitchen light_kitchen \
  --cluster genOnOff --cluster genLevelCtrl

# Inspect every binding in the network
cli-anything-zigbee2mqtt --json device bindings | jq '.'

# Or just one device
cli-anything-zigbee2mqtt device bindings switch_kitchen

# Remove it
cli-anything-zigbee2mqtt device unbind switch_kitchen light_kitchen
```

### Find out what a device supports, then drive it

```bash
# Exactly which properties `device set` will accept, with ranges and enums
cli-anything-zigbee2mqtt --json device exposes 'Lounge Lamp' --settable \
  | jq '.[] | {property, type, value_min, value_max, values}'

# Then write one of them, and read the result back
cli-anything-zigbee2mqtt device set 'Lounge Lamp' brightness=200
cli-anything-zigbee2mqtt --json device state 'Lounge Lamp'
```

### Walk down to a raw attribute (endpoints → clusters → definitions → read)

```bash
# 1. Which endpoints does it have, and where do the clusters/reports live?
cli-anything-zigbee2mqtt --json device endpoints plug1

# 2. Which clusters can be read/written on that endpoint?
cli-anything-zigbee2mqtt --json device clusters plug1 --endpoint 1 --direction input \
  | jq '.[] | {cluster, reported}'

# 3. Which attribute names does that cluster define?
cli-anything-zigbee2mqtt --json bridge definitions --cluster genOnOff \
  | jq '.[] | {attribute, id, type}'

# 4. Read it, then collect the answer from the state topic
cli-anything-zigbee2mqtt device read plug1 --cluster genOnOff --attribute onOff --endpoint 1
cli-anything-zigbee2mqtt --json device state plug1
```

### Audit attribute reporting across the network

```bash
# Every configured report, network-wide (local read, no round trips)
cli-anything-zigbee2mqtt --json device reportings | jq 'group_by(.friendly_name) | map({device: .[0].friendly_name, reports: length})'

# A sensor with no rows never had reports configured — set one up, then verify
cli-anything-zigbee2mqtt device configure-reporting sensor1 \
  --cluster msTemperatureMeasurement --attribute measuredValue \
  --min 300 --max 1800 --change 0.5
cli-anything-zigbee2mqtt --json device reportings sensor1
```

### Reach an attribute the converter does not model

```bash
# Issue the ZCL read (fire-and-forget) ...
cli-anything-zigbee2mqtt device read 'Lounge Lamp' \
  --cluster genBasic --attribute zclVersion --attribute modelId
# ... then pick the answer up off the device's state topic
cli-anything-zigbee2mqtt --json device state 'Lounge Lamp'

# Manufacturer-specific write (Tuya / Bosch attributes need the code)
cli-anything-zigbee2mqtt device write 'Radiator' \
  --cluster hvacThermostat --manufacturer-code 4617 --endpoint 1 \
  operatingMode=1
```

### Find dead devices

```bash
# Anything that hasn't spoken in 6 hours, sorted oldest-first
cli-anything-zigbee2mqtt --json device stale --threshold 360 | jq '.[].friendly_name'

# Quick check on the one device you care about
cli-anything-zigbee2mqtt device state sensor_balcony
cli-anything-zigbee2mqtt device availability sensor_balcony
# Or prove the radio link right now (bridge round trip; exits 1 if no answer)
cli-anything-zigbee2mqtt --json device ping sensor_balcony

# Whole-network reachability in one pass (offline first)
cli-anything-zigbee2mqtt --json device availability-sweep --offline-only \
  | jq '.[].friendly_name'
```

### Fix wrong reporting intervals

```bash
# A battery temperature sensor reporting every 30s drains in a week —
# slow it down without re-interviewing.
cli-anything-zigbee2mqtt device configure-reporting balcony-temp \
  --cluster msTemperatureMeasurement --attribute measuredValue \
  --min 300 --max 1800 --change 0.5
```

### Build a room scene and recall it

```bash
# One group per room; the group is addressable exactly like a device.
cli-anything-zigbee2mqtt group add kitchen-lights
cli-anything-zigbee2mqtt group add-member kitchen-lights light_kitchen_1
cli-anything-zigbee2mqtt group add-member kitchen-lights light_kitchen_2

# Dial the room in (one groupcast; values validated before connecting), then
# snapshot it as scene 1 on every member.
cli-anything-zigbee2mqtt group on kitchen-lights
cli-anything-zigbee2mqtt group brightness kitchen-lights 60 --transition 2
cli-anything-zigbee2mqtt group color-temp kitchen-lights 450
cli-anything-zigbee2mqtt scene store kitchen-lights 1 --name Chill

# Verify it landed, then replay it (one groupcast).
cli-anything-zigbee2mqtt --json scene list kitchen-lights
cli-anything-zigbee2mqtt scene recall kitchen-lights 1
cli-anything-zigbee2mqtt --json group state kitchen-lights

# Scripted alternative — no need to disturb the lights first.
cli-anything-zigbee2mqtt scene add kitchen-lights 2 --name Dinner \
  --state ON --brightness 200 --color-temp 370 --transition 2
```

### Onboard a join-code-protected device (Bosch, some Aqara)

```bash
cli-anything-zigbee2mqtt install-code add "G$M001 1234ABCD..."
cli-anything-zigbee2mqtt network permit-join on --time 120
# Now put the device in pairing mode.
```

### Drive a light (lighting shortcuts)

```bash
# Which lights can I drive? (local inventory read)
cli-anything-zigbee2mqtt --json device find --capability brightness \
  | jq '.[].friendly_name'

# The shortcuts accept friendly names or IEEE addresses, and validate the
# values BEFORE any MQTT connection is opened.
cli-anything-zigbee2mqtt device on 'Lounge Lamp'
cli-anything-zigbee2mqtt device brightness 'Lounge Lamp' 128 --transition 2
cli-anything-zigbee2mqtt device color 'Lounge Lamp' #ff8800   # or 'red', '255,136,0'
cli-anything-zigbee2mqtt device color-temp 'Lounge Lamp' 370  # mireds; add --kelvin for Kelvin
cli-anything-zigbee2mqtt device toggle '0xa4c1382132ff0994'
cli-anything-zigbee2mqtt device off 'Lounge Lamp' --transition 2

# Confirm the device took the command.
cli-anything-zigbee2mqtt device state 'Lounge Lamp'
```

### Drive a cover (cover shortcuts, v0.15.0)

```bash
# What covers are on the network? (local inventory read)
cli-anything-zigbee2mqtt --json device find --capability position \
  | jq '.[].friendly_name'

# The same validate-first, resolve-first rules as the lighting shortcuts.
cli-anything-zigbee2mqtt device open 'Lounge Blinds'
cli-anything-zigbee2mqtt --json device position 'Lounge Blinds' 50   # 0 closed, 100 open
cli-anything-zigbee2mqtt device tilt 'Lounge Blinds' 30              # publish tilt_position
cli-anything-zigbee2mqtt device stop 'Lounge Blinds'                 # halt a moving cover
cli-anything-zigbee2mqtt --json group close 'dining-shades'          # one room groupcast

# Confirm — cover set commands have no bridge/response.
cli-anything-zigbee2mqtt device state 'Lounge Blinds'
```

### Drive a thermostat (climate shortcuts, v0.21.0)

```bash
# What thermostats are on the network? (local inventory read)
cli-anything-zigbee2mqtt --json device find --capability current_heating_setpoint \
  | jq '.[].friendly_name'

# The same validate-first, resolve-first rules as the lighting shortcuts.
cli-anything-zigbee2mqtt device setpoint 'Lounge TRV' 21.5
cli-anything-zigbee2mqtt device setpoint 'Lounge TRV' 24 --cool   # cooling setpoint
cli-anything-zigbee2mqtt device system-mode 'Lounge TRV' heat
cli-anything-zigbee2mqtt device fan-mode 'AC Unit' auto
cli-anything-zigbee2mqtt device preset 'Lounge TRV' eco
cli-anything-zigbee2mqtt --json group setpoint 'upstairs-trvs' 20 # one room groupcast

# Confirm — climate set commands have no bridge/response.
cli-anything-zigbee2mqtt --json device climate 'Lounge TRV'
```
