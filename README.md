# cli-anything-zigbee2mqtt

A command-line + Python harness for [Zigbee2MQTT](https://www.zigbee2mqtt.io) —
bridge control, device management, OTA firmware updates, network admin, group
management, and external-converter management (file ops via kubectl, hot-
loading via the MQTT bridge API). Talks to a running z2m
process over its MQTT request/response API; no frontend dependency.

Sibling of [`cli-anything-homeassistant`](https://github.com/jonwilliams84/cli-anything-homeassistant)
in the same `cli-anything-*` family.

## Install

```bash
git clone https://github.com/jonwilliams84/cli-anything-zigbee2mqtt.git
cd cli-anything-zigbee2mqtt
pip install -e .
cli-anything-zigbee2mqtt --help
```

External deps:
- An MQTT broker the z2m bridge already publishes to (required for every command
  except the kubectl converter paths).
- `kubectl` (only needed for `bridge restart --via-kubectl` and the kubectl
  paths of the `converter` group — `converter save` and the `--via-mqtt`
  variants of `converter list / show / remove` are MQTT-only).

## First-time setup

```bash
cli-anything-zigbee2mqtt \
  --mqtt-host 10.32.100.5 --base-topic zigbee2mqtt \
  config save
```

Profile lives at `~/.config/cli-anything-zigbee2mqtt.json`. Per-key env
overrides also work: `CLI_Z2M_MQTT_HOST`, `CLI_Z2M_BASE_TOPIC`, etc.

## Command groups

| Group | Examples |
|---|---|
| `bridge` | `info / state / status / restart / health / options-get / options-set / definitions / log-level / watch-events / watch-logging` — plus `request PATH` (v0.14.0), the escape hatch that sends *any* bridge request (documented or future z2m API, extension-registered endpoints) with full request/response correlation |
| `device` | `list / find / show / rename / remove / configure / interview / options / set / get / watch / state / stale / battery / identify / on / off / toggle / brightness / color / color-temp / open / close / stop / position / tilt / setpoint / system-mode / fan-mode / preset / climate / exposes / endpoints / clusters / reportings / availability / availability-sweep / read / write / generate-converter / configure-reporting / bind / unbind / bindings / disable / enable / last-seen` — `open / close / stop / position / tilt` are the cover shortcuts (v0.15.0), `setpoint / system-mode / fan-mode / preset / climate` are the thermostat shortcuts (v0.21.0) |
| `group` | `list / members / add / remove / rename / add-member / remove-member / remove-all / options / set / get / state / on / off / toggle / brightness / color / color-temp / open / close / stop / position / tilt / setpoint / system-mode / fan-mode / preset` — the first six after `state` are lighting groupcasts (v0.10.0), the next five cover groupcasts (v0.15.0), the last four climate groupcasts (v0.21.0) |
| `scene` | `list / store / recall / add / rename / remove / remove-all` — Zigbee scenes on a device or group |
| `ota` | `check [name \| --all] / update [name \| --all] / abort / schedule / unschedule / progress` — `check --all` sweeps the whole network for pending firmware; `update --all` (v0.19.0) rolls every pending device in series; `--downgrade` works on `check` / `update` / `schedule` for firmware rollback, `abort` stops a running transfer, `progress` (v0.18.0) streams the running (or scheduled) update live |
| `network` | `permit-join on/off / map / topology / touchlink-* / coordinator-check / backup / stats / watch-join / await-join` — `stats` is the one-shot fleet health summary (v0.12.0); `topology` (v0.17.0) analyzes the mesh for weak links and isolated nodes; `watch-join` / `await-join` (v0.16.0) answer "did my new device join?" |
| `install-code` | `add / remove` — pre-register codes for join-protected devices (Bosch, certain Aqara) |
| `converter` | `list / show / add / remove / save` — `save` pushes a converter through the MQTT bridge API (saved **and** hot-loaded, no restart, no kubectl); `list / show / remove` also have `--via-mqtt` variants against the bridge's retained inventory |
| `extension` | `list / show / save / remove` — z2m extensions (deeper than converters); managed entirely over MQTT (same bridge API the `converter` save path uses) |
| `config` | `show / save` (local connection profile) |
| `mqtt` | `publish / read / watch / topics` — raw MQTT passthrough to the z2m message plane (v0.9.0) |
| `repl` | Interactive shell (default with no subcommand) |

All commands support `--json` for machine-readable output.

## Quick examples

```bash
# Bridge state + version
cli-anything-zigbee2mqtt bridge state
cli-anything-zigbee2mqtt bridge info

# Device inventory
cli-anything-zigbee2mqtt device list
cli-anything-zigbee2mqtt device show 'Lounge Lamp'

# Search the inventory by any combination of name / model / vendor /
# power source / exposes capability (local read, combinable)
cli-anything-zigbee2mqtt device find --power battery --capability temperature
cli-anything-zigbee2mqtt --json device find --vendor IKEA --type Router

# Find it physically (device flashes via the Zigbee Identify cluster)
cli-anything-zigbee2mqtt device identify 'Lounge Lamp' --duration 5

# Rename a device (keeps HA unique_id, no entity re-discovery needed)
cli-anything-zigbee2mqtt device rename 'Old Name' 'New Name'

# Send / read state
cli-anything-zigbee2mqtt device set 'Lounge Lamp' state=ON brightness=180
cli-anything-zigbee2mqtt device get 'Lounge Lamp' state brightness

# Lighting shortcuts (IEEE addresses work too; values are validated first)
cli-anything-zigbee2mqtt device on 'Lounge Lamp'
cli-anything-zigbee2mqtt device toggle 'Lounge Lamp'
cli-anything-zigbee2mqtt device brightness 'Lounge Lamp' 128 --transition 2
cli-anything-zigbee2mqtt device color 'Lounge Lamp' #ff8800        # or 'red' or '255,136,0'
cli-anything-zigbee2mqtt device color-temp 'Lounge Lamp' 370       # mireds (lower = cooler)
cli-anything-zigbee2mqtt device color-temp 'Lounge Lamp' 2700 --kelvin

# Cover shortcuts (blinds / curtains / shades; tilt publishes tilt_position)
cli-anything-zigbee2mqtt device open 'Lounge Blinds'
cli-anything-zigbee2mqtt --json device position 'Lounge Blinds' 50   # 0 = closed, 100 = open
cli-anything-zigbee2mqtt device tilt 'Lounge Blinds' 30
cli-anything-zigbee2mqtt device stop 'Lounge Blinds'                 # halt a moving cover
cli-anything-zigbee2mqtt --json group close 'dining-shades'          # one room groupcast

# Thermostat shortcuts (TRVs / wall thermostats / AC units)
cli-anything-zigbee2mqtt device setpoint 'Lounge TRV' 21.5            # heating setpoint (°C)
cli-anything-zigbee2mqtt device setpoint 'Lounge TRV' 24 --cool      # cooling setpoint instead
cli-anything-zigbee2mqtt device system-mode 'Lounge TRV' heat         # off/auto/heat/cool/...
cli-anything-zigbee2mqtt device fan-mode 'AC Unit' auto               # off/on/auto/low/.../smart
cli-anything-zigbee2mqtt device preset 'Lounge TRV' eco               # device-specific presets
cli-anything-zigbee2mqtt --json device climate 'Lounge TRV'           # climate state read-back
cli-anything-zigbee2mqtt --json group setpoint 'upstairs-trvs' 20     # one room groupcast

# OTA
cli-anything-zigbee2mqtt ota check 'Radiator - Master Bedroom'
cli-anything-zigbee2mqtt --json ota check --all          # whole-network firmware sweep
cli-anything-zigbee2mqtt --json ota check --all --with-update   # only pending updates
cli-anything-zigbee2mqtt ota update --all                       # flash every pending device, one by one
cli-anything-zigbee2mqtt --json ota update --all --max 2        # spread the roll over several runs
cli-anything-zigbee2mqtt ota update 'Radiator - Master Bedroom'
cli-anything-zigbee2mqtt ota schedule 'Radiator - Master Bedroom'
cli-anything-zigbee2mqtt ota unschedule 'Radiator - Master Bedroom'   # back out

# Firmware rollback: is a downgrade available, then flash it?
cli-anything-zigbee2mqtt ota check 'Radiator - Master Bedroom' --downgrade
cli-anything-zigbee2mqtt --json ota check --all --downgrade     # network-wide rollback sweep
cli-anything-zigbee2mqtt ota update 'Radiator - Master Bedroom' --downgrade
cli-anything-zigbee2mqtt ota schedule 'balcony-temp' --downgrade  # battery device, sleeps

# An update that hung mid-flash?
cli-anything-zigbee2mqtt ota abort 'Radiator - Master Bedroom'

# Watching a roll live (from a second shell, or after ota schedule):
cli-anything-zigbee2mqtt ota progress 'Radiator - Master Bedroom'        # stream % + seconds left
cli-anything-zigbee2mqtt --json ota progress 'Radiator - Master Bedroom'  # samples for scripts

# What can this device actually do? (local read of the retained inventory)
cli-anything-zigbee2mqtt device exposes 'Lounge Lamp'
cli-anything-zigbee2mqtt --json device exposes 'Lounge Lamp' --settable

# Is it reachable right now? (z2m availability feature)
cli-anything-zigbee2mqtt device availability 'Lounge Lamp'
cli-anything-zigbee2mqtt --json device availability-sweep --offline-only

# Is it actually answering? (bridge round trip — z2m reads from the device)
cli-anything-zigbee2mqtt device ping 'Lounge Lamp'
cli-anything-zigbee2mqtt --json device ping 'Sleepy Button' --timeout 10

# Which endpoints / clusters does it have? (local, no round trip)
cli-anything-zigbee2mqtt device endpoints 'Lounge Lamp'
cli-anything-zigbee2mqtt device clusters 'Lounge Lamp' --direction input
cli-anything-zigbee2mqtt --json device clusters wall_switch --direction output  # bind candidates
cli-anything-zigbee2mqtt --json device reportings          # every configured report, network-wide

# Which cluster / attribute names will z2m accept?
cli-anything-zigbee2mqtt bridge definitions
cli-anything-zigbee2mqtt bridge definitions --cluster genOnOff
cli-anything-zigbee2mqtt bridge definitions --cluster genOnOff --commands
cli-anything-zigbee2mqtt --json bridge definitions --custom   # manufacturer clusters

# Raw ZCL access for attributes no converter models
cli-anything-zigbee2mqtt device read 'Lounge Lamp' --cluster genBasic --attribute zclVersion
cli-anything-zigbee2mqtt device state 'Lounge Lamp'        # the answer lands here
cli-anything-zigbee2mqtt device write 'Lounge Lamp' --cluster genOnOff onOff=1 \
  --manufacturer-code 4107

# Open the network for 60 seconds (pair a new device)
cli-anything-zigbee2mqtt network permit-join on --time 60

# Open the network and wait for the new device — one command, one round trip
cli-anything-zigbee2mqtt --json network await-join --permit --timeout 120

# Whole-network health in one shot (devices, availability, battery, LQI)
cli-anything-zigbee2mqtt --json network stats

# Network map (graphviz DOT, ready for `dot -Tpng -o map.png`)
cli-anything-zigbee2mqtt --json network map --type graphviz

# External converter file management (uses kubectl)
cli-anything-zigbee2mqtt converter list
cli-anything-zigbee2mqtt converter add my-override.js ./my-override.js
cli-anything-zigbee2mqtt bridge restart --via-kubectl

# Or push a converter straight through the bridge API: saved AND hot-loaded,
# takes effect immediately, no restart, no kubectl (v0.13.0)
cli-anything-zigbee2mqtt --json converter save my-override.js ./my-override.js
cli-anything-zigbee2mqtt converter list --via-mqtt     # bridge's retained inventory

# v0.2.0 refine surface
cli-anything-zigbee2mqtt device state 'Lounge Lamp'         # one-shot retained
cli-anything-zigbee2mqtt --json device stale --threshold 360 # >6h silent
cli-anything-zigbee2mqtt --json device battery --low-only # who needs a cell
cli-anything-zigbee2mqtt device generate-converter <name> -o new-device.js
cli-anything-zigbee2mqtt device configure-reporting <name> \
  --cluster msTemperatureMeasurement --attribute measuredValue \
  --min 300 --max 1800 --change 0.5
cli-anything-zigbee2mqtt device bind switch_kitchen light_kitchen \
  --cluster genOnOff
cli-anything-zigbee2mqtt --json device bindings
cli-anything-zigbee2mqtt group options kitchen-lights \
  '{"transition":1.5,"retain":true}'
cli-anything-zigbee2mqtt install-code add "QR-CODE-TEXT-HERE"
cli-anything-zigbee2mqtt extension list
cli-anything-zigbee2mqtt extension save my-ext.js ./my-ext.js

# Groups as a single addressable light (one Zigbee groupcast, not N unicasts)
cli-anything-zigbee2mqtt group set kitchen-lights state=ON brightness=200 transition=2
cli-anything-zigbee2mqtt group get kitchen-lights state brightness
cli-anything-zigbee2mqtt --json group state kitchen-lights

# The same lighting shortcuts available for devices — but groupcast (v0.10.0)
cli-anything-zigbee2mqtt group on kitchen-lights
cli-anything-zigbee2mqtt group off kitchen-lights --transition 2
cli-anything-zigbee2mqtt group toggle kitchen-lights
cli-anything-zigbee2mqtt group brightness kitchen-lights 128 --transition 2
cli-anything-zigbee2mqtt group color kitchen-lights '#ff8800'
cli-anything-zigbee2mqtt group color-temp kitchen-lights 2700 --kelvin

# Scenes — store the room as it is now, recall it later
cli-anything-zigbee2mqtt group set kitchen-lights state=ON brightness=60
cli-anything-zigbee2mqtt scene store kitchen-lights 1 --name Chill
cli-anything-zigbee2mqtt --json scene list kitchen-lights
cli-anything-zigbee2mqtt scene recall kitchen-lights 1

# Or write a scene without touching the lights first
cli-anything-zigbee2mqtt scene add kitchen-lights 2 --name Dinner \
  --state ON --brightness 200 --color-temp 370 --transition 2
cli-anything-zigbee2mqtt scene rename kitchen-lights 2 'Dinner Party'
cli-anything-zigbee2mqtt scene remove kitchen-lights 2
cli-anything-zigbee2mqtt scene remove-all kitchen-lights --yes
```

### Scenes: what to know

Scenes are a Zigbee cluster feature, so they are published to the device/group
command topic (`<base>/<target>/set`) rather than the bridge request topic:
`scene_store` snapshots the target's **current** state, `scene_add` writes the
values explicitly, and `scene_recall` replays them. Store on a *group* so every
member keeps the same scene id — then one `scene recall` restores the whole room
in a single groupcast. Multi-gang devices keep scenes per endpoint, so pass
`--endpoint <n>`. Valid ids are 0-255. `scene list` reads back the `scenes`
array z2m publishes in the target's retained state (falling back to the retained
`bridge/groups` inventory) so you can verify a store actually landed.

### Group lighting: what to know

`group on/off/toggle/brightness/color/color-temp` (v0.10.0) mirror the device
lighting shortcuts, but address the room in ONE Zigbee groupcast — one radio
frame instead of `N` unicasts, and every member changes in the same instant.
GROUP is the group's friendly_name or numeric id, resolved against the retained
`bridge/groups` inventory before anything is sent: an unknown group aborts
without publishing (a group and a device can share a friendly name, so blind
writes would sometimes hit the wrong one). Argument validation — brightness
0-254, mireds 150-500 (or Kelvin 1000-20000 with `--kelvin`), named/hex/rgb
colors — happens before the MQTT connection, exactly like `device brightness`.
`--json` output carries `{"friendly_name", "id", "topic", "published", "rc"}`;
the group confirms by republishing its aggregate state, readable with
`group state <GROUP>`.

### Cover control: what to know (v0.15.0)

`device open / close / stop / position / tilt` mirror the lighting shortcuts for
covers. `open` / `close` / `stop` publish `{"state": "OPEN" | "CLOSE" | "STOP"}`
to `<base>/<name>/set`; `position <name> 0-100` publishes `{"position": N}`
(0 = fully closed, 100 = fully open) and `tilt <name> 0-100` publishes the
`tilt_position` property z2m's cover exposes list (only covers with slats —
blinds, shutters — accept tilt; `device exposes <name> --settable` tells you).
Position/tilt values are validated before any MQTT connection; unknown devices
abort instead of publishing to a nonexistent topic (IEEE addresses work). The
`group` twins (`group open/close/stop/position/tilt`) drive a whole room of
covers in ONE Zigbee groupcast, with the same group-vs-device name guard as the
lighting groupcasts: the group is resolved against the retained
`bridge/groups` inventory first, so `group open` to a mistyped or device-named
target aborts instead of publishing. Cover set commands have no
`bridge/response` — confirm with `device state <name>` / `group state <GROUP>`.

### Climate control: what to know (v0.21.0)

`device setpoint / system-mode / fan-mode / preset / climate` mirror the
lighting and cover shortcuts for thermostats — TRVs, wall thermostats, AC
units — which publish on the same `<base>/<name>/set` command topic:
`setpoint <name> 21.5` writes `{"current_heating_setpoint": 21.5}` and
`setpoint <name> 24 --cool` writes the `occupied_cooling_setpoint` key;
`system-mode` accepts z2m's system_mode enum case-insensitively (`off`,
`auto`, `heat`, `cool`, `dry`, `fan`, `sleep`, `emergency_heating`,
`precooling`, `fan_only`, plus the `heating`/`cooling` action modes);
`fan-mode` accepts the fan_mode enum (`off`, `on`, `auto`, `smart`, `low`,
`medium`, `high`). Presets are device-specific (eco / comfort / away /
boost / ...), so `preset <name> <PRESET>` passes the name through and lets
z2m reject unknown ones. Setpoints are sanity-checked to -50..100 °C before
any MQTT connection; the thermostat's own `min_temperature` /
`max_temperature` bounds are then enforced by z2m — read them back with
`device climate <name>`, a one-shot slice of the retained state that keeps
only the climate properties (local temperature, setpoints and bounds,
modes, preset, PI demand) and drops the rest. The `group` twins
(`group setpoint / system-mode / fan-mode / preset`) drive a whole room of
thermostats in ONE Zigbee groupcast with the same retained-inventory guard
the lighting and cover groupcasts use, and read back via
`group state <GROUP>`. Like covers, climate set commands have no
`bridge/response` — confirm with `device climate` / `group state`.

### Exposes, availability and raw ZCL: what to know

`device exposes` is a **local** read of the retained `bridge/devices` inventory —
no round trip, and it works on a sleeping battery device. It flattens z2m's
nested exposes tree (a `light` expose carries `state` / `brightness` / … as
features; a `composite` namespaces its children as `parent.child`) into one row
per property with the `access` bitmask decoded — `published,set,get`. Run it
before `device set` to get the exact property names, units and ranges;
`--settable` keeps only what is writable.

`device availability` / `device availability-sweep` read the retained
`<base>/<name>/availability` topics, which only exist when z2m's `availability`
feature is enabled — otherwise everything comes back `null` (unknown, not
offline). The sweep subscribes once to `<base>/#` rather than doing one blocking
read per device, so it stays fast on a large network, and it joins onto the
device inventory so devices that never published availability still show up.
Rows come back offline-first. `last_seen` (see `device stale`) is the
complementary signal: availability is z2m's verdict, `last_seen` is the raw
evidence.

`device ping` is the third, most active liveness view: it publishes a
`bridge/request/device/ping` and z2m performs a real Zigbee round trip (a read
on the device's basic cluster) and reports whether the device answered. It is
the only one of the three that proves the radio link works *right now* —
availability can be a stale retained flag, and a device that has never
published since boot shows `null`. The flip side: a sleeping battery device
will not answer a ping even when it is perfectly healthy, so `device ping`
exits 1 with `successful: false`; prefer `device availability` there. A
failed ping (bridge timeout or z2m error) is reported as
`successful: false` with an `error` field rather than a traceback, and the
command still emits JSON in `--json` mode.

`device battery` is the battery-flavoured sibling sweep: one `<base>/#`
subscription collects every retained device state and joins `battery`
(percent), `battery_low` and `voltage` (mV) onto the inventory. Rows are
sorted worst-first — `low` → `unknown` → `ok`, then percent ascending — so the
top row is the device that needs a fresh cell. `--below N` redefines "low"
(default 20%), `--low-only` drops the healthy devices. Battery devices that
have never published state (sleeping sensors) show as `unknown`: tap them to
wake them and re-run. Mains-powered devices are dropped entirely.

`device read` / `device write` reach attributes that no converter models, by
publishing `{"read": …}` / `{"write": …}` to the device command topic. Like
scenes they are Zigbee cluster commands with **no** `bridge/response`, so a zero
exit code only proves the publish succeeded — the value comes back
asynchronously on the device's own state topic. Read it with `device state
<name>` (retained) or capture it live with `device watch <name>`. Cluster and
attribute ids may be names (`genBasic`, `zclVersion`) or numbers (`0x0000`, `6`);
manufacturer-specific attributes need `--manufacturer-code`.

### Endpoints, clusters and the cluster dictionary

The raw commands above only help once you know *which* cluster to name, and that
information is already on the wire. `device endpoints` and `device clusters` are
**local** reads of the retained `bridge/devices` inventory (same source as
`device exposes`, so no round trip and no device wake-up):

* `device endpoints <name>` — one row per endpoint with cluster / binding /
  report / scene counts. Start here on a multi-gang switch or multi-outlet plug
  to work out which `--endpoint` to pass to `device read`, `device write` or
  `scene store`.
* `device clusters <name>` — one row per (endpoint, cluster). `--direction input`
  lists the clusters the device *implements* (what `device read` / `device write`
  / `device configure-reporting` can target); `--direction output` lists what it
  *sends* (what `device bind` can wire to a target). The `bound` and `reported`
  columns say whether a binding or an attribute report already exists for that
  cluster, so unbound outputs and unreported sensors are visible at a glance.
* `device reportings [<name>]` — the read-back for `device configure-reporting`.
  The bridge response only confirms the request was accepted; this shows what
  z2m actually recorded (intervals and reportable change included). With no
  argument it sweeps the whole network — the quick way to find sensors whose
  interview never set reports up.

`bridge definitions` reads the retained `bridge/definitions` topic (z2m 1.35+),
which is the zigbee-herdsman cluster dictionary the running bridge is using —
the authoritative list of names the ZCL commands accept, including manufacturer
clusters contributed by external converters. Bare, it lists every cluster with
its numeric id and definition counts; `--cluster genOnOff` (name, `6` or
`0x0006`) lists that cluster's attributes, `--commands` its commands instead, and
`--custom` lists the per-device custom clusters. Typical loop:

```bash
cli-anything-zigbee2mqtt device clusters plug1 --direction input   # genOnOff on ep 1
cli-anything-zigbee2mqtt bridge definitions --cluster genOnOff     # attribute: onOff
cli-anything-zigbee2mqtt device read plug1 --cluster genOnOff --attribute onOff --endpoint 1
cli-anything-zigbee2mqtt device state plug1                        # the answer lands here
```

### Network stats: one-shot fleet health (v0.12.0)

`device availability-sweep`, `device stale` and `device battery` answer one
question per device. When you want the *state of the network* — for a cron
digest, a monitoring gate or just "is anything wrong right now?" —
`network stats` aggregates the same sources in one pass:

```bash
cli-anything-zigbee2mqtt --json network stats
```

The report joins three things z2m already publishes:

* **retained `bridge/info`** — z2m version, coordinator type + firmware,
  permit-join state, and the network parameters (PAN id, extended PAN id,
  channel). No retained `bridge/info` means z2m is unreachable, so the
  command aborts with `error: no retained bridge/info — is z2m running?`
  instead of printing a report of zeros.
* **retained `bridge/devices`** — inventory totals: device count, count per
  device type (Router / EndDevice / Coordinator), and how many are
  unsupported (`supported: false`) or disabled.
* **one `<base>/#` subscription for `--duration` seconds (default 2)** —
  collected once, not one round trip per device: the retained
  `<name>/availability` messages give online / offline / unknown totals, and
  the retained `<name>` state payloads give battery health (`ok` / `low` /
  `unknown` / `mains`, reusing `device battery`'s classifier so the two
  commands always agree; `--below N` redefines "low", default 20%), plus
  min / max / avg linkquality. The five weakest reported batteries appear in
  `battery.lowest`, so the jump from summary to culprit is a single read.
  Coordinators are skipped everywhere (they are never "offline" and hold no
  battery).

Typical dashboard-then-drill-down loop:

```bash
cli-anything-zigbee2mqtt --json network stats          # totals
cli-anything-zigbee2mqtt --json device battery         | jq '.[] | select(.status=="low")'
cli-anything-zigbee2mqtt --json device availability-sweep --offline-only
```

Because the numbers are computed from the same retained payloads, `stats`
agrees with the row-level sweeps: `availability.offline` equals the number of
offline rows in `device availability-sweep`, and `battery.low` equals the
count of `status == "low"` rows in `device battery`. Gate scripts can check
one number and hand off to the row-level command for detail. As everywhere
else in this harness, `--json` emits the full report as JSON; plain mode
prints each top-level block as `key: value` / `key: {…}` lines.

### Mesh topology: weak links and isolated nodes (v0.17.0)

`network stats` tells you *how* your fleet is doing; `network topology`
tells you *why* devices drop out. z2m's network map has always been available
(`network map --type raw`) but as one untouched z2m payload — nodes,
neighbors, links in whatever layout the running z2m ships — that you decode
by hand (or with jq) before any of it is actionable, exactly the view the
z2m frontend draws as a graph. `network topology` requests a fresh network
map and collapses it into mesh-health facts:

```bash
cli-anything-zigbee2mqtt --json network topology
cli-anything-zigbee2mqtt --json network topology --min-lqi 80   # stricter
```

* **`summary`** — node counts per type (coordinator / router / end device /
  other), link count, linkquality min / avg / max, the deepest node (`max_depth`
  / `deepest_node`: each extra mesh hop is another battery-drawn, loss-prone
  link), and `isolated` — non-coordinator nodes with no mesh edges at all
  (a sleeping end device whose parent entry never arrived, or a node that
  fell off the mesh).
* **`weak_links`** — every link below `--min-lqi` (default 60 on the 0-255
  Zigbee scale), worst first, each as `{source, target, linkquality}`. LQI
  under ~50 usually means a flaky hop; this list is the drill-down target.
* **`nodes`** — one row per mesh member (`name`, `type`, `depth`, neighbor
  count, best/worst neighbor LQI), so the jump from "which hop is bad" to
  "how is this node doing overall" is the same output, no second round trip.

The analysis is schema-tolerant on purpose: z2m has shipped network maps as
a request/response envelope (`data: {nodes, links}`), a `value` wrapper, and
an older links-only layout — all reduce to the same report, and link LQI is
read from `linkquality` / `lqi` / `link_quality` wherever it appears. Route
enumeration is skipped by default (`--routes` adds it back): the analysis
reads neighbors/links only, so map generation is faster.

Because `network map` and `network topology` ride the same `networkmap`
request, the numbers always agree with the raw dump — and `network map`
itself is unchanged for existing scripts. Typical loop:

```bash
cli-anything-zigbee2mqtt --json network topology          # find the weak hop
cli-anything-zigbee2mqtt --json device show cellar_bulb   # who's on it
```

### Pairing workflow: watch-join / await-join (v0.16.0)

`network permit-join` opens the network, but until now the only way to learn
that a device actually joined was the raw `bridge watch-events` firehose.
The `network` group now carries the other half of the pairing workflow:

```bash
cli-anything-zigbee2mqtt network watch-join --duration 120      # stream join events
cli-anything-zigbee2mqtt --json network await-join --timeout 60 # block for the first one
cli-anything-zigbee2mqtt --json network await-join --permit     # open + wait in one round trip
```

* `network watch-join [--duration S]` — tails `bridge/event` and passes every
  join event straight to stdout as it arrives. Only pairing events are shown:
  `device_joined`, `device_announce` (a device re-announcing, e.g. after a
  reset or a second pairing attempt) and `device_interview_failed` (device too
  far away or not supported). OTA progress, removals and notifications are
  filtered out — use `bridge watch-events` for the full stream. `--duration`
  defaults to 60 s; the human path prints live, `--json` emits the collected
  rows as one JSON array (each row: `event`, `friendly_name`, `ieee_address`).
* `network await-join [--timeout S]` — blocks until the *first* join event,
  then exits. `device_interview_failed` also ends the wait: it *is* a pairing
  outcome, so a script never hangs to the whole timeout on a broken pair —
  branch on the returned `event` key instead. The result is enriched from the
  retained `bridge/devices` inventory (add `--json` to get `model` / `vendor`
  / `description` alongside the row), which costs no round trip and does not
  wake the device that is still mid-interview. Timeout exits 1 with
  `error: no device joined within N s (is permit-join open?)`.
* `network await-join --permit [--time S]` — the whole ritual in one command:
  `permit_join` is sent first, then the join wait happens on the same broker
  connection; the z2m `permit_join` response is echoed in the output
  (`permit_join` key under `--json`).

Both commands follow the harness contract: row filtering and normalization
(`JOIN_EVENT_TYPES`, `classify_join_event`, `summarize_joins`) is client-free
and unit-tested, `--json` is gate-scriptable, and the composition with the
existing surface is deliberate — `network permit-join` / `install-code add`,
then `await-join`, then `device show <ieee>` for exposes and controls.

### OTA progress: watch a firmware roll live (v0.18.0)

`ota update` blocks until the whole flash completes — up to ten minutes of
silence — and `ota schedule` runs the roll whenever the device next checks
in, which for a battery sensor can be hours. Either way the question "how is
that update actually going?" had no typed answer beyond the
`bridge watch-events` firehose. z2m publishes OTA progress as the `update`
property of the device's state topic (`updating` with percent and seconds
remaining, then a final state when the roll ends), and `ota progress` streams
it:

```bash
cli-anything-zigbee2mqtt ota progress 'Radiator - Master Bedroom' --duration 600
# [1] updating 2.3% 340s left
# [2] updating 18.9% 295s left
# [3] idle 100%
# 3 sample(s), last 'idle' 100%, update completed

# while an update runs elsewhere: JSON samples for gate scripts
cli-anything-zigbee2mqtt --json ota progress 'Radiator - Master Bedroom'
```

* Samples are plain rows (`state`, `progress`, `remaining`,
  `installed_version`, `latest_version`, `seq`) — ordinary state publishes
  (on/off, temperature) are filtered out, and both z2m payload layouts
  (the modern `update` object and the legacy flat `update_state` /
  `update_progress` keys) reduce to the same shape.
* A first reading is forced by publishing `{"update": ""}` to
  `<base>/<device>/get` (`--no-trigger` skips it); the watch then stays
  subscribed until the update leaves `updating` — completion or failure —
  or `--duration` elapses (default 300 s). `--no-stop-on-completion` keeps
  the full window open, e.g. to see a device re-announce afterwards.
* Text mode streams each sample live (`on_sample`), so a long transfer is
  visible without waiting for the command to exit; `--json` is a pure
  sample list. No update activity in the window prints a hint instead of
  failing, so a scheduled roll that has not started yet is not an error.

The composition is `ota check --all` (or `ota update --downgrade`) →
`ota update` in one shell → `ota progress` in another; and after
`ota schedule` the same `ota progress` window catches the roll whenever
the device wakes up. Core functions `extract_update` (dual-layout state
normalization), `summarize_progress` (client-free facts over recorded
samples) and `watch_update_progress` (the transport wrapper) live in
`core/ota.py` — all unit-tested without a broker.

### Fleet firmware roll: `ota update --all` (v0.19.0)

`ota check --all` tells you *who* needs a firmware update; `ota update` flashes
*one* device. A whole-network patch therefore meant shelling out — a jq filter
plus a loop, with no record of what succeeded. `ota update --all` closes that
gap: it sweeps the network (same sweep as `check --all`, so `--include-disabled`
and `--downgrade` behave identically), then flashes every device with a pending
update **one after another** — a Zigbee network stays usable during a flash,
but two concurrent OTA transfers would saturate it.

```bash
cli-anything-zigbee2mqtt ota update --all
# → flashing 'lamp1'…
# ✔ lamp1 — completed: 1.2 → 2.0
# → flashing 'sensor1'…
# ✘ sensor1 — failed: device went to sleep
# rolled 2 device(s): 1 completed, 0 running, 1 failed

# cap the blast radius / fail fast / inspect before you leap
cli-anything-zigbee2mqtt --json ota update --all --max 5
cli-anything-zigbee2mqtt --json ota update --all --stop-on-failure
cli-anything-zigbee2mqtt --json ota check --all --with-update   # the plan without the flash
```

* Per-device outcomes are machine-readable rows: `status` is
  `completed` (z2m acknowledged the roll), `running` (no completion response
  inside `--timeout` — the flash is likely still in progress; hand off to
  `ota progress <device>`), or `failed` (z2m refused explicitly). One broken
  battery device never aborts the rest of the fleet — unless
  `--stop-on-failure` says it must.
* `--include-disabled` extends the sweep to disabled devices;
  `--sweep-timeout` sizes the per-device check; `--max N` spreads a large
  roll over several runs. The `update --all --downgrade` variant sweeps the
  downgrade index and flashes latest-1, same flag semantics.
* Core functions `update_all` (sweep → serial flash, `on_device` hook for
  live text streaming) and `summarize_update_all` (client-free outcome
  counts) live in `core/ota.py` — all unit-tested without a broker.

### Raw bridge requests: the escape hatch (v0.14.0)

The typed groups above wrap every bridge request/response endpoint z2m exposed
when the harness was built — but z2m's bridge API grows every release, and a
z2m **extension** can register its own `bridge/request/...` endpoints at
runtime. `mqtt publish` can fire at those topics, but it gets nothing back:
no correlated response, no error-status detection. `bridge request` closes
that gap — it sends *any* request through the same `BridgeClient`
request/response machinery as the typed commands, so you get the transaction
id correlation, the 15s timeout, and the same `error: ...` abort on
`status: error` responses:

```bash
# a documented endpoint this harness never modeled:
cli-anything-zigbee2mqtt --json bridge request group/simulate/recall -F id=3 -F scene_id=1

# a custom endpoint registered by an extension:
cli-anything-zigbee2mqtt bridge request my_extension/do_thing -F value=1

# future z2m API, day one — no harness release needed:
cli-anything-zigbee2mqtt bridge request device/reset -F id='Lamp' -F force=true
```

Payload sources (choose one): repeatable `-F key=value` fields (values are
JSON-decoded, so `value=true` is a bool and `time=60` is an int), `--data
'{...}'` for a JSON object on the command line, or `--data-file payload.json`
(`-` reads stdin). An omitted payload sends an empty object. The path accepts
any form — bare (`permit_join`), prefixed (`bridge/request/permit_join`) or
fully qualified (`zigbee2mqtt/bridge/request/permit_join`) — and is normalized
before it hits the wire. Validation (payload-source conflicts, bad JSON,
missing path) happens locally, before any MQTT connection is opened.

## Raw MQTT passthrough (`mqtt` group, v0.9.0)

z2m's control surface *is* MQTT — bridge request/response topics, per-device
`<name>/set` and `<name>/get` writes, and retained state dumps. The typed
command groups above wrap the common paths; the `mqtt` group reaches
everything else — documented or not, current or future bridge API — without
leaving the CLI:

| Command | What it does |
|---|---|
| `mqtt publish <topic> [payload]` | Publish to `<base>/<topic>` (e.g. `mqtt publish 'lamp/set' '{"state":"ON"}'`). A payload that parses as JSON is sent as JSON; anything else goes out verbatim; an omitted payload publishes an empty message. `--retain` and `--qos 0-2` set the MQTT flags. |
| `mqtt read <topic> [--timeout S]` | One-shot read of a topic's retained message (e.g. `bridge/info`, `bridge/devices`, `bridge/groups`, a device's state topic). No retained message → `payload: null`, not an error. |
| `mqtt watch <filter> [--duration S]` | Collect every message matching an MQTT wildcard filter (e.g. `sensor1/#`, `bridge/logging`) for `--duration` seconds (default 15; Ctrl-C stops early). |
| `mqtt topics [--prefix P] [--duration S]` | Enumerate the topics under `<base>/#` that published during the window — retained dumps arrive on subscribe, so a short window (default 2s) enumerates the whole topic tree. Rows carry payload size and a truncated preview. |

Topics are resolved against the base topic: `lamp/set` means
`<base>/lamp/set`, and a topic that already starts with the base topic is
used verbatim. There is deliberately **no** bridge/response correlation here —
this is the raw plane; publish-and-verify with `mqtt read` / `mqtt watch`:

```bash
# Publish a groupcast to a group by name (same wire as `group set`)
cli-anything-zigbee2mqtt mqtt publish 'kitchen-lights/set' '{"state":"ON","brightness":128}'

# Read a device's retained state as JSON
cli-anything-zigbee2mqtt --json mqtt read 'lamp' | jq '.payload'

# Enumerate the bridge's topic tree, then dig into one topic
cli-anything-zigbee2mqtt --json mqtt topics | jq '.[].topic'
cli-anything-zigbee2mqtt --json mqtt read 'living-room-sensor'
```

## Architecture

```
cli_anything/zigbee2mqtt/
├── zigbee2mqtt_cli.py      # Click CLI + REPL
├── core/
│   ├── mqtt_client.py      # BridgeClient — MQTT request/response correlation
│   ├── bridge.py           # info/state/restart/health/options/watch
│   ├── devices.py          # list/show/rename/remove/configure/interview/set/get + on/off/toggle/brightness/color/color-temp
│   │                       # + state (retained one-shot) / stale / generate-converter
│   │                       # / configure-reporting / exposes (local introspection)
│   │                       # / availability + availability_sweep
│   │                       # / battery_sweep (network battery audit)
│   ├── attributes.py       # raw ZCL cluster read / write (device read|write)
│   ├── bindings.py         # device/bind, device/unbind, list_bindings (local)
│   ├── groups.py           # group CRUD + membership + options
│   │                       # + set_state / get_state / read_state (groupcast control)
│   ├── scenes.py           # scene store/recall/add/remove/remove_all/rename + list
│   ├── ota.py              # OTA check / update (single + --all roll) / abort / schedule / unschedule (+ downgrade)
│   │                       # + check_all (whole-network firmware sweep)
│   ├── admin.py            # permit-join / map / touchlink / coordinator / backup
│   ├── converters.py       # converters: file mgmt (kubectl) + MQTT save/remove (hot-load)
│   ├── extensions.py       # extension save/remove/list/show (MQTT)
│   ├── install_code.py     # install_code/add / remove
│   ├── mqtt_raw.py         # raw MQTT passthrough (mqtt publish/read/watch/topics)
│   ├── k8s_backend.py      # kubectl helpers
│   └── project.py          # local connection profile
└── utils/
    └── repl_skin.py
```

Every *bridge* mutation is a `zigbee2mqtt/bridge/request/<path>` publish correlated
by a `transaction` id, with the response read from
`zigbee2mqtt/bridge/response/<path>`. Device/group commands — `device set`,
`device on/off/toggle/brightness/color/color-temp`,
`group set`, and every `scene` subcommand — are Zigbee cluster commands instead,
so they publish to `<base>/<target>/set` (or `<base>/<target>/<endpoint>/set`) and
have no response topic; verify them by reading the target's retained state
(`device state` / `group state` / `scene list`).
Two external-converter paths exist: file-level state lives in the z2m
container's filesystem (`converter add` / `remove` / `list` / `show` via
`kubectl exec` through `core/k8s_backend.py`), and the MQTT bridge path
(`converter save` + `--via-mqtt` variants of the file commands)
eschews kubectl entirely — z2m writes the file, imports it, and hot-loads
the definitions immediately, publishing the resulting inventory to the
retained `bridge/converters` topic.

## Tests

```bash
python3 -m pytest cli_anything/zigbee2mqtt/tests/ -v
```

1240 tests (unit + CLI end-to-end via `CliRunner`) cover the BridgeClient against
a fake MQTT transport, every mutator in bindings / install_code / extensions /
groups / scenes / attributes, the converter MQTT bridge path (save / list / show /
remove with hot-load via the bridge API; list / show via the retained
`bridge/converters` inventory), the read-side helpers in devices.py (read_state /
find_stale / exposes / availability_sweep / battery_sweep /
generate_external_definition / configure_reporting), the lighting
convenience layer (on/off/toggle/brightness/color/color-temp), the cover
convenience layer (open/close/stop/position/tilt, device and group), and
multi-command workflows (create group → add member →
groupcast set → store/recall scene; `device exposes` → `device set`; raw
`device read` → `device state` read-back; `device find --capability
brightness` → `device brightness <name>`; `device find --capability
position` → `device position <name>` → `device state` read-back). No broker
and no kubectl needed.

## Releases

Every change merged to `main` is tagged and published as a semver GitHub Release
(`vMAJOR.MINOR.PATCH`) by the Release workflow. The version of record is the
`version=` field in `setup.py`. `CHANGELOG.md` carries a section per released
version with a summary of what changed.

## License

MIT — see [LICENSE](./LICENSE).
