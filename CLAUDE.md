# cli-anything-zigbee2mqtt

CLI + Python harness for [Zigbee2MQTT](https://www.zigbee2mqtt.io). Drives a running z2m
process over its MQTT request/response bridge — bridge control, device/group management,
OTA, network admin, bindings, install-codes, external converters, and extensions. Sibling
of `cli-anything-homeassistant`. Python 3.10+, Click + paho-mqtt.

## Layout
- `cli_anything/zigbee2mqtt/zigbee2mqtt_cli.py` — Click CLI + REPL (entry point `main`); 1,700+ lines, all command wiring.
- Raw surface: `mqtt publish/read/watch/topics` reaches any topic the typed
  groups don't model. Topics resolve against the base topic only when they
  don't already carry it; JSON-parseable payloads are published as JSON. The
  watch loops must treat `--duration 0` as a valid non-blocking window
  (`duration is not None`, not truthiness — the `time.time() + duration if
  duration else None` form hung on 0).
- `cli_anything/zigbee2mqtt/core/` — one module per command group: `mqtt_client.py` (`BridgeClient`, request/response correlation), `bridge.py` (plus the v0.14.0 escape hatch: `raw_request`/`normalize_request_path`, driving `bridge request <path>` — any unmodelled bridge request/response endpoint, including extension-registered ones), `devices.py` (incl. `exposes` introspection, availability sweep, `search_devices` inventory search, `identify` flash, `ping` liveness round trip, lighting helpers `light_payload`/`set_light` behind `device on/off/toggle/brightness/color/color-temp`, cover helpers `check_percentage`/`cover_payload`/`set_cover` behind `device open/close/stop/position/tilt`, climate helpers `check_setpoint`/`check_system_mode`/`check_fan_mode`/`climate_payload`/`set_climate` behind `device setpoint/system-mode/fan-mode/preset` and `read_climate` behind `device climate` (v0.21.0)), `attributes.py` (raw ZCL cluster read/write), `bindings.py`, `groups.py` (CRUD + groupcast set/get/state + `set_group_cover`
behind the `group open/close/stop/position/tilt` cover groupcasts + `set_group_climate` behind the `group setpoint/system-mode/fan-mode/preset` climate groupcasts (v0.21.0)), `scenes.py` (Zigbee scene store/recall/add/rename/remove), `ota.py` (check/update/abort/schedule/unschedule, `--downgrade` rollback variants, `check_all` network sweep, `update_all` fleet roll behind `ota update --all` (v0.19.0: serial flash of every pending device, `completed`/`running`/`failed` outcome rows — `running` means the completion response window elapsed, a running flash is then observable via `ota progress`; on z2m the update request blocks until the flash finishes, so a timeout is progress, not failure); v0.18.0 adds the OTA progress watcher — `ota progress <device>` tails `<base>/<device>` and streams the `update` state property as sample rows; core helpers `extract_update` (dual-layout: modern `update` object + legacy flat `update_state`/`update_progress` keys), `summarize_progress` (client-free) and `watch_update_progress` (publishes a `{"update": ""}` get for a first reading, stops when the update leaves `updating`), `admin.py` (permit-join/touchlink/network-map + derived `network stats` aggregators, joined by the join-event surface — `watch_joins`/`await_join` over `bridge/event`, `enrich_join`/`pair_step` (permit+wait on one connection); `await_join` raises `MqttError` on timeout so a `device_interview_failed` event still ends the wait — keep that contract when the CLI turns it into exit 1); the client-free stats aggregators (`bridge_summary`, `summarize_inventory`, `availability_overview`, `battery_overview`, `linkquality_overview`) are joined by `network_stats()` over retained `bridge/info` + `bridge/devices` + one short `<base>/#` window; `network topology` (v0.17.0) adds the client-free mesh-map analyzers `normalize_map_payload`/`analyze_network_map`/`network_topology` over a fresh `networkmap` request — schema-tolerant across z2m's map shapes, and `network map --type raw` stays the untouched-payload path), `converters.py`, `extensions.py`, `install_code.py`, `mqtt_raw.py` (raw MQTT passthrough —
`mqtt publish/read/watch/topics`, base-topic resolution + JSON-payload coercion in client-free helpers `normalize_topic`/`coerce_payload`), `k8s_backend.py` (kubectl helpers), `project.py` (local profile).
- `cli_anything/zigbee2mqtt/tests/` — `test_core.py`, `test_refine.py`, `test_full_e2e.py` (CliRunner end-to-end), plus focused regression/coverage suites. Run against a fake MQTT transport; no broker needed.
- `cli_anything/zigbee2mqtt/skills/SKILL.md` and `skills/cli-anything-zigbee2mqtt/SKILL.md` — agent-facing skill docs (keep in sync with CLI changes).
- `setup.py` is the only manifest (no pyproject/requirements). README.md (root) is the full command reference.

## Build / test / run
```bash
pip install -e .                                              # install + console_script
python3 -m pytest cli_anything/zigbee2mqtt/tests/ -v          # full suite, no broker
cli-anything-zigbee2mqtt --help
cli-anything-zigbee2mqtt --mqtt-host <broker> --base-topic zigbee2mqtt config save  # first-time setup
```
Version is hand-bumped in `setup.py` (currently `0.21.0`) and mirrored by
`__version__` in `cli_anything/zigbee2mqtt/__init__.py` / README / SKILL docs.

## Architecture notes
- Every mutation publishes `zigbee2mqtt/bridge/request/<path>` and reads the matching
  `zigbee2mqtt/bridge/response/<path>`, correlated by a `transaction` id — so success/failure
  is reliably detectable. Add new MQTT commands through `BridgeClient` in `mqtt_client.py`.
- Most commands need only the MQTT broker. Two paths require `kubectl`: `bridge restart --via-kubectl`
  and the kubectl paths of the `converter` group (`add`, and `list/show/remove` without
  `--via-mqtt`) — which manage `data/external_converters/*.js` files inside the z2m container via
  `core/k8s_backend.py`. The converter MQTT path (`converter save` + `--via-mqtt` variants in
  `core/converters.py`) and all extensions live on the bridge request/response API instead —
  `converter save` hot-loads the converter immediately, no restart.
- Device/group *cluster* commands (`device set`, `group set`, `device read`/`device write`,
  every `scene` subcommand) are NOT bridge requests: they publish to `<base>/<target>/set`
  and have no response topic, so success is only confirmed by reading retained state back
  (`device state` / `group state` / `scene list`). Keep that read-back path working when
  touching `core/scenes.py` or `core/attributes.py`.
- Read-only introspection prefers the retained `bridge/devices` payload over a round trip:
  `device exposes`, `device endpoints`, `device clusters`, `device reportings`,
  `device bindings`, `device stale` and `device availability-sweep` all
  derive from it locally, so they work against a sleeping battery device. `bridge definitions`
  does the same against the retained `bridge/definitions` cluster dictionary (z2m 1.35+) —
  the source of the cluster/attribute names `device read`/`write`/`configure-reporting` accept.
  Keep the pure helpers (`devices.flatten_endpoint_clusters`, `devices.flatten_reportings`,
  `bridge.summarize_clusters`/`cluster_attributes`/`cluster_commands`) client-free so they
  stay unit-testable without a transport.
- Every command supports `--json` for machine-readable output.

## Conventions / gotchas
- Connection profile lives at `~/.config/cli-anything-zigbee2mqtt.json`; per-key env overrides
  (`CLI_Z2M_MQTT_HOST`, `CLI_Z2M_BASE_TOPIC`, …). NEVER commit the profile (gitignored — it holds broker creds).
- New command group = new `core/` module + wiring in `zigbee2mqtt_cli.py` + a test using the
  fake transport + an entry in README.md and both SKILL.md files.
- `device rename` preserves the HA unique_id (no entity re-discovery), per README — keep that property if touching rename.
