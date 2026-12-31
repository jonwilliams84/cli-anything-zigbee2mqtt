# cli-anything-zigbee2mqtt

CLI harness for [zigbee2mqtt](https://www.zigbee2mqtt.io) — bridge control,
device management, OTA, network admin, and external-converter file management
from the command line. Talks to a running z2m process over its MQTT control
surface (no frontend / HTTP dependency).

## Install

```bash
pip install -e .
cli-anything-zigbee2mqtt --help
```

## First-time config

```bash
cli-anything-zigbee2mqtt --mqtt-host 10.32.100.5 --base-topic zigbee2mqtt config save
```

Profile lives at `~/.config/cli-anything-zigbee2mqtt.json`. Per-key env overrides
are available as `CLI_Z2M_<KEY>`.

## Quick examples

```bash
# Bridge status
cli-anything-zigbee2mqtt bridge state
cli-anything-zigbee2mqtt bridge info

# Device inventory
cli-anything-zigbee2mqtt device list
cli-anything-zigbee2mqtt device show 'Lounge Lamp'

# Search the inventory (local read of retained bridge/devices — combinable)
cli-anything-zigbee2mqtt device find --power battery --capability temperature
cli-anything-zigbee2mqtt --json device find --model 'TRADFRI' --type Router

# Find it physically (device flashes via the Zigbee Identify cluster)
cli-anything-zigbee2mqtt device identify 'Lounge Lamp' --duration 5

# Rename a device (keeps HA unique_id, no entity re-discovery needed)
cli-anything-zigbee2mqtt device rename 'Old Name' 'New Name'

# Send / read state
cli-anything-zigbee2mqtt device set 'Lounge Lamp' state=ON brightness=180
cli-anything-zigbee2mqtt device get 'Lounge Lamp' state brightness

# OTA
cli-anything-zigbee2mqtt ota check 'Radiator - Master Bedroom'
cli-anything-zigbee2mqtt --json ota check --all --with-update   # network firmware sweep
cli-anything-zigbee2mqtt ota update 'Radiator - Master Bedroom'
cli-anything-zigbee2mqtt ota unschedule 'Radiator - Master Bedroom'
# roll the whole network: flash every device with a pending update (v0.19.0):
cli-anything-zigbee2mqtt ota update --all --max 5 --stop-on-failure
# watch a running (or scheduled) firmware roll live (v0.18.0):
cli-anything-zigbee2mqtt ota progress 'Radiator - Master Bedroom' --duration 600

# Introspect + reachability (all read the retained topics, no device wake-up)
cli-anything-zigbee2mqtt device exposes 'Lounge Lamp' --settable
cli-anything-zigbee2mqtt device endpoints 'Lounge Lamp'
cli-anything-zigbee2mqtt device clusters 'Lounge Lamp' --direction input
cli-anything-zigbee2mqtt --json device reportings 'Lounge Lamp'
cli-anything-zigbee2mqtt --json device availability-sweep --offline-only
cli-anything-zigbee2mqtt --json device ping 'Sleepy Button'   # bridge round trip

# Cluster dictionary the running bridge accepts (retained bridge/definitions)
cli-anything-zigbee2mqtt bridge definitions
cli-anything-zigbee2mqtt bridge definitions --cluster genOnOff

# Raw ZCL attribute access (answer arrives on the device state topic)
cli-anything-zigbee2mqtt device read 'Lounge Lamp' --cluster genBasic --attribute zclVersion
cli-anything-zigbee2mqtt device write 'Lounge Lamp' --cluster genOnOff onOff=1

# ANY bridge request — endpoints this harness never modeled (v0.14.0)
cli-anything-zigbee2mqtt --json bridge request group/simulate/recall -F id=3 -F scene_id=1
cli-anything-zigbee2mqtt bridge request my_extension/do_thing -F value=1

# Open the network for 60 seconds (pair a new device)
cli-anything-zigbee2mqtt network permit-join on --time 60

# ...or open it and wait for the new device in one round trip (v0.16.0)
cli-anything-zigbee2mqtt --json network await-join --permit --timeout 120
# stream every join event while pairing:
cli-anything-zigbee2mqtt network watch-join --duration 120

# Network map (graphviz DOT, ready to render with `dot -Tpng`)
cli-anything-zigbee2mqtt --json network map --type graphviz
# ...or the analyzed view: weak links, isolated nodes, mesh depth (v0.17.0)
cli-anything-zigbee2mqtt --json network topology

# Group control + scenes
cli-anything-zigbee2mqtt group set kitchen-lights state=ON brightness=60
cli-anything-zigbee2mqtt scene store kitchen-lights 1 --name Chill
cli-anything-zigbee2mqtt scene recall kitchen-lights 1
cli-anything-zigbee2mqtt --json scene list kitchen-lights

# Cover shortcuts (v0.15.0 — validated before connecting, `tilt` = tilt_position)
cli-anything-zigbee2mqtt device open 'Lounge Blinds'
cli-anything-zigbee2mqtt --json device position 'Lounge Blinds' 50
cli-anything-zigbee2mqtt device tilt 'Lounge Blinds' 30
cli-anything-zigbee2mqtt --json group close 'dining-shades'   # one room groupcast

# Thermostat shortcuts (v0.21.0 — setpoints, modes, presets + climate read-back)
cli-anything-zigbee2mqtt device setpoint 'Lounge TRV' 21.5
cli-anything-zigbee2mqtt device system-mode 'Lounge TRV' heat
cli-anything-zigbee2mqtt --json device climate 'Lounge TRV'   # climate slice of retained state
cli-anything-zigbee2mqtt --json group setpoint 'upstairs-trvs' 20

# External converter file management (uses kubectl)
cli-anything-zigbee2mqtt converter list
cli-anything-zigbee2mqtt converter add my-override.js ./my-override.js
cli-anything-zigbee2mqtt converter remove my-override.js
```

## Command groups

| Group | Purpose |
|---|---|
| `bridge` | info / state / status / restart / health / options-get / options-set / definitions / log-level / watch-events / watch-logging — plus `request PATH` (v0.14.0): send any bridge request/response endpoint (future z2m API or extension-registered) with full transaction correlation |
| `device` | list / find / show / rename / remove / configure / interview / options / set / get / state / watch / stale / battery / identify / on / off / toggle / brightness / color / color-temp / open / close / stop / position / tilt / setpoint / system-mode / fan-mode / preset / climate / exposes / endpoints / clusters / reportings / availability / availability-sweep / read / write / generate-converter / configure-reporting / bind / unbind / bindings / disable / enable / last-seen |
| `group` | list / members / add / remove / rename / add-member / remove-member / remove-all / options / set / get / state / on / off / toggle / brightness / color / color-temp / open / close / stop / position / tilt / setpoint / system-mode / fan-mode / preset |
| `scene` | list / store / recall / add / rename / remove / remove-all (Zigbee scenes on a device or group) |
| `ota` | check / update / schedule / unschedule / progress (`check --all` sweeps the network; `update --all` (v0.19.0) flashes every pending device in series with per-device outcomes; `progress` (v0.18.0) streams a running or scheduled update live from the device state topic) |
| `network` | permit-join / map / topology / touchlink-* / coordinator-check / backup / stats — plus `watch-join` / `await-join` (v0.16.0): stream or block for the join events of the pairing workflow; `topology` (v0.17.0): weak links, isolated nodes and mesh depth from a fresh networkmap |
| `converter` | list / show / add / remove (external_converters via kubectl) |
| `config` | show / save |
| `repl` | Interactive shell (default if no subcommand) |

All commands support `--json` for machine-readable output.

## Architecture

```
cli_anything/zigbee2mqtt/
├── zigbee2mqtt_cli.py      # Click CLI + REPL
├── core/
│   ├── mqtt_client.py      # BridgeClient — request/response over MQTT
│   ├── bridge.py           # bridge info/state/restart/health/options/watch/definitions
│   │                       # + raw_request / normalize_request_path (v0.14.0 escape hatch)
│   ├── devices.py          # list/show/rename/remove/configure/interview/set/get
│   │                       # + exposes / endpoints / clusters / reportings introspection
│   │                       # + lighting / cover / climate payload helpers + set_*
│   ├── groups.py           # group CRUD + membership + groupcast set/get/state
│   │                       # + find_group / set_group_light (lighting groupcast)
│   │                       # + set_group_cover (cover groupcast)
│   │                       # + set_group_climate (thermostat groupcast)
│   ├── scenes.py           # scene store/recall/add/remove/rename + list
│   ├── ota.py              # OTA check / update / schedule / unschedule
│   │                       # + check_all (whole-network firmware sweep)
│   ├── admin.py            # permit-join / map / touchlink / coordinator / backup
│   │                       # + network stats + join events (watch_joins / await_join / enrich_join)
│   │                       # + mesh topology analysis (normalize_map_payload / analyze_network_map / network_topology)
│   ├── converters.py       # external_converters/ file mgmt (uses k8s_backend)
│   ├── k8s_backend.py      # kubectl helpers
│   └── project.py          # local connection profile
└── utils/
    └── repl_skin.py        # shared REPL UI
```

The control plane is MQTT — every mutation is a request to
`zigbee2mqtt/bridge/request/<path>` correlated by a `transaction` id, with the
response read from `zigbee2mqtt/bridge/response/<path>`. Each `BridgeClient`
opens a single MQTT connection and dispatches both responses and event/log
subscriptions.

Device- and group-level commands (`device set`, `group set`, all of `scene`) are
Zigbee cluster commands rather than bridge requests, so they publish to
`<base>/<target>/set` and are verified by reading the target's retained state
instead of a response topic.

The exception is file-level state (the external converters in
`/app/data/external_converters/`) — those live in the z2m container's filesystem
and are managed via `kubectl exec` through `core/k8s_backend.py`.
