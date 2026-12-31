# TEST.md — test strategy & results for cli-anything-zigbee2mqtt

All tests run without a real MQTT broker or kubectl: core modules are
exercised against fake `BridgeClient` objects, and the CLI layer end-to-end
via Click's `CliRunner` with `make_client` patched.

## Running the suite

```bash
/work/venv/bin/python -m pytest cli_anything/zigbee2mqtt/tests \
  --cov=cli_anything --cov-fail-under=80 -q --durations=10
/work/venv/bin/ruff check cli_anything/ --output-format=github
/work/venv/bin/ruff format --check --diff cli_anything/
/work/venv/bin/bandit -r cli_anything/ -ll -x '*/tests/*,*/test_*.py,*/conftest.py'
```

This is exactly the CI gate; it must exit 0 before merge.

## Test files

| File | What it covers |
|---|---|
| `test_core.py` | Every core module against fake clients: bridge (info/state/options/definitions/watch/**`raw_request` + `normalize_request_path` (v0.14.0)*/), devices (list/rename/remove/set/get/state/stale/exposes/endpoints/clusters/reportings/availability **+ `battery_sweep` network battery audit, `search_devices` inventory search, `identify` Identify-effect flash, **climate helpers (v0.21.0)**: `check_setpoint`/`check_system_mode`/`check_fan_mode`/`climate_payload`/`set_climate`/`read_climate`**), groups (**+ `set_group_climate` climate groupcast (v0.21.0)**), scenes, ota (check/update/**abort**/schedule/unschedule **+ `check_all` network firmware sweep + `update_all` fleet roll incl. `--downgrade` (v0.19.0) + OTA progress watching (v0.18.0)**: `extract_update` / `summarize_progress` / `watch_update_progress`), admin (**`network stats` aggregators**: `bridge_summary`/`summarize_inventory`/`availability_overview`/`battery_overview`/`linkquality_overview`/`network_stats` **+ mesh topology analysis (v0.17.0)**: `normalize_map_payload`/`analyze_network_map`/`network_topology`), attributes (raw ZCL read/write), bindings, install_code, extensions, converters, k8s backend, mqtt_client, project config |
| `test_full_e2e.py` | CLI layer end-to-end via CliRunner: every command group happy path + key error paths, `--json` output shapes, workflow tests (e.g. `ota check --all` → `ota schedule`, `device find --capability` → `device identify`, `network stats` totals → `device availability-sweep` / `device battery` drill-down agreement, `bridge request` → `bridge info`, v0.14.0 payload-source tests for `bridge request`: `--data` / `-F` / `--data-file` / JSON / error abort / conflict rejection, v0.17.0 `network topology` tests + workflow tests (weak-link culprit → `device show`, map/topology node-set agreement), v0.18.0 `ota progress` tests + workflow tests (`ota check --all` → progress watch, `ota schedule` → progress until completion), v0.19.0 `ota update --all` tests + workflow tests (check sweep → roll, timed-out flash → `ota progress` handoff), v0.21.0 climate tests (`device setpoint/system-mode/fan-mode/preset/climate`, `group setpoint/system-mode/fan-mode/preset`: validate-before-connect aborts, unknown device/group aborts, `--json` shapes, help listings) + workflow tests (`device find --capability current_heating_setpoint` → setpoint, setpoint → `device climate` read-back, group system-mode → `group state` read-back) |
| `test_cli_helpers.py` | CLI helper functions (`emit`, `_print_table`, `_parse_kv_fields`, …) |
| `test_refine.py` | The v0.2.0 refine pass: bindings, generate-converter, configure-reporting, install codes, extensions, group options |
| `test_coverage_boost.py` / `test_coverage_boost2.py` | Branch coverage for watch callbacks, malformed payloads, k8s backend |
| `test_refine2.py` | Second refine pass: interactive REPL loop E2E (banner, exit/quit/help, command dispatch, unknown-command and exception handling, EOF/Ctrl-C, bare-invocation fallback), ReplSkin banner/prompt/session factory (incl. ImportError fallbacks), CLI argument error paths (invalid JSON, missing keys, clobber guard, unknown cluster/extension, MqttError propagation), core branches (log-level get/set, device disable/enable/last_seen, flatten edge cases, extension save validation, converter ls parsing, env overrides, BridgeClient payload coercion + missing-paho guard) |
| `test_repl_skin.py` | REPL prompt/parsing helpers |
| `test_b101_regression.py`, `test_b105_regression.py`, `test_security_regression.py` | Regression locks: no `time.time()` misuse, shell-safety, callback exceptions logged |

## Latest run (refine pass 13 / v0.21.0, 2026-12-31)

- **1432 passed, 0 failed** (58 new: 30 unit + 28 E2E/workflow)
- Coverage: gate green (`--cov-fail-under=80`), 96.92% total
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **climate control** — the CLI already had validated
  shortcuts for lights (v0.10.0) and covers (v0.15.0) but nothing for
  thermostats, so TRVs, wall thermostats and AC units still needed
  hand-written `device set` payloads. This release adds
  `device setpoint <name> 21.5 [--cool]` (`current_heating_setpoint` /
  `occupied_cooling_setpoint`), `device system-mode <name> MODE` and
  `device fan-mode <name> MODE` (z2m enums, matched case-insensitively,
  validated BEFORE any MQTT connection), `device preset <name> PRESET`
  (device-specific names pass through; z2m rejects unknown ones) and
  `device climate <name>` (the climate-relevant slice of the retained
  state: local temperature, setpoints and bounds, modes, preset, PI
  demand). The `group` twins (`group setpoint/system-mode/fan-mode/preset`)
  drive a room in one Zigbee groupcast with the same retained-inventory
  group-vs-device guard as the lighting and cover groupcasts. Core:
  `CLIMATE_SYSTEM_MODES`/`CLIMATE_FAN_MODES`/`CLIMATE_STATE_KEYS`
  constants plus `check_setpoint`, `check_system_mode`, `check_fan_mode`,
  `check_preset`, `climate_payload`, `set_climate`, `read_climate` in
  `core/devices.py` and `set_group_climate` in `core/groups.py` — all
  client-free or fake-transport tested. New tests: `test_core.py` —
  `TestClimateChecks`, `TestClimatePayload`, `TestSetClimate`,
  `TestReadClimate`, `TestGroupSetClimate`; `test_full_e2e.py` —
  `TestClimateCommands`, `TestGroupClimateCommands`,
  `TestClimateWorkflows`.

## Latest run (refine pass 12 / v0.19.0, 2026-12-21)

- **1371 passed, 0 failed** (26 new: 13 unit + 13 E2E/workflow)
- Coverage: gate green (`--cov-fail-under=80`), 97.09% total
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **fleet firmware roll** — `ota update --all [options]`
  closes the gap between `ota check --all` (who needs a flash) and
  `ota update <name>` (one flash at a time): it sweeps the network (same
  sweep as `check --all`, honoring `--include-disabled`, `--downgrade`, a
  `--sweep-timeout`), then flashes every device with a pending update
  **in series**, recording a per-device outcome row: `completed`
  (z2m acknowledged), `running` (no completion response within `--timeout`
  — likely still in progress; hands off to `ota progress`), or `failed`
  (z2m refused). One broken battery device never stops the rest of the
  fleet — unlike `--stop-on-failure`. `--max N` spreads a big roll over
  several runs; text mode streams `→ flashing 'x'…` / `✔ completed` /
  `✘ failed` lines live plus an outcome tally; `--json` is a pure row list.
  Core: `update_all` (sweep → serial flash with an `on_device` streaming
  hook) and `summarize_update_all` (client-free outcome counts) in
  `core/ota.py`. New tests: `test_core.py` — `TestOtaUpdateAll` (plan
  filtering, versions, timeout→running, error→failed-continue,
  stop-on-failure, cap, include-disabled, downgrade topics, callback,
  empty plan, summarizer); `test_full_e2e.py` — `TestOtaUpdateAllCommand`
  (JSON rows, text streaming + tally, empty-plan hint, ID+--all rejection,
  failed-continue, stop-on-failure, `--max`, timeout row, single-device
  unchanged, downgrade topics) and `TestOtaUpdateAllWorkflows`
  (`ota check --all` → roll with summarizer agreement, timed-out flash →
  `ota progress` handoff).

## Latest run (refine pass 11 / v0.18.0, 2026-12-12)

- **1345 passed, 0 failed** (36 new: 24 unit + 12 E2E/workflow)
- Coverage: gate green (`--cov-fail-under=80`), 97.06% total
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **OTA progress watching** — `ota progress <device>
  [--duration S] [--no-trigger] [--no-stop-on-completion]` streams the
  `update` property of the device state topic live (sample rows: `state`,
  `progress`, `remaining`, `installed_version` / `latest_version`, `seq`),
  so a ten-minute `ota update` run or an `ota schedule` roll whenever the
  device wakes up is finally observable from the CLI. Both z2m payload
  layouts (modern `update` object, legacy flat `update_state` /
  `update_progress` keys) normalize to the same row; ordinary state
  publishes are filtered out; a `{"update": ""}` get to `<base>/<device>/get`
  forces a first reading; the watch ends when the update leaves `updating`
  (completion or failure) or at the window end. Core functions
  `extract_update` / `summarize_progress` / `watch_update_progress` in
  `core/ota.py` are client-free and unit-tested without a broker. New tests:
  `test_core.py` — `TestExtractUpdate`, `TestSummarizeProgress`,
  `TestWatchUpdateProgress`; `test_full_e2e.py` — `TestOtaProgressCommand`
  (live text streaming, JSON sample list, trigger/no-trigger, topic
  subscription, noise filtering, legacy payload shape, still-updating
  summary, no-activity hint, empty-name abort) and `TestOtaProgressWorkflows`
  (`ota check --all` → progress watch, `ota schedule` → progress until
  completion, docstring companion check).

## Latest run (refine pass 10 / v0.17.0, 2026-12-04)

- **1309 passed, 0 failed** (29 new: 20 unit + 9 E2E/workflow)
- Coverage: gate green (`--cov-fail-under=80`), 97.29% total
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **mesh topology analysis** — `network topology [--min-lqi N] [--routes]`
  requests a fresh z2m networkmap and collapses it into the mesh-health facts
  the raw dump makes you hand-decode: `summary` (node counts per type, link
  count, linkquality min/avg/max, `max_depth` / `deepest_node`, `weak_links`
  count, `isolated` list), `weak_links` (every link below `--min-lqi`, default
  60 on the 0-255 scale, worst first) and `nodes` (per-node
  name/type/depth/neighbors/best/worst LQI). The analyzer
  (`core/admin.py`: `normalize_map_payload` / `analyze_network_map` /
  `network_topology`) is client-free and schema-tolerant across z2m's map
  layouts (`data:` / `value:` envelopes and the older links-only format;
  `linkquality` / `lqi` / `link_quality` keys). `network map --type raw` is
  unchanged — same request, untouched payload. New tests:
  `test_core.py` — `TestNormalizeMapPayload`, `TestAnalyzeNetworkMap`,
  `TestNetworkTopology`; `test_full_e2e.py` — `TestNetworkTopology` (JSON
  shape, plain output, `--min-lqi`, `--routes` forwarding, out-of-range LQI,
  empty map, `network map` regressions) and `TestTopologyWorkflow`
  (topology → weak-link culprit → `device show` drill-down;
  map/topology agreement on the node set).

## Latest run (refine pass 9 / v0.16.0, 2026-11-23)

- **1280 passed, 0 failed** (40 new: 28 unit + 12 E2E/workflow)
- Coverage: gate green (`--cov-fail-under=80`)
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **pairing / join-event workflow** — the `network` group now
  answers "did my new device join?" instead of offering only the raw
  `bridge watch-events` firehose. `network watch-join [--duration S]` streams
  the pairing events (`device_joined`, `device_announce`,
  `device_interview_failed`), filtering everything else out of
  `bridge/event`; `network await-join [--timeout S]` blocks for the first
  join event and exits 1 on timeout (`error: no device joined within ...`),
  with interview failures treated as a valid outcome so scripts never hang;
  `network await-join --permit` sends `permit_join` first on the same broker
  connection and returns a result enriched with `model` / `vendor` /
  `description` from the retained `bridge/devices` inventory (no round trip).
  Core additions in `core/admin.py`: client-free
  `JOIN_EVENT_TYPES` / `classify_join_event` / `summarize_joins` plus
  transport functions `watch_joins` / `await_join` / `enrich_join` and the
  `pair_step` composition. New tests: `test_core.py` —
  `TestClassifyJoinEvent`, `TestSummarizeJoins`, `TestWatchJoins`,
  `TestAwaitJoin`, `TestEnrichJoin`, `TestPairStep`;
  `test_full_e2e.py` — `TestNetworkWatchJoin`, `TestNetworkAwaitJoin`,
  `TestPairingWorkflow` (permit-join → await-join → `device show` read-back).

## Latest run (refine pass 8 / v0.15.0, 2026-11-15)

- **1240 passed, 0 failed** (50 new: 26 unit + 24 E2E/workflow)
- Coverage: gate green (`--cov-fail-under=80`)
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **cover convenience layer** — `device open` / `close` /
  `stop` / `position` / `tilt` and the `group` groupcast twins, mirroring the
  lighting convenience layer for window coverings (blinds, curtains, shades).
  Core functions `check_percentage` / `cover_payload` / `set_cover` in
  `core/devices.py` and `set_group_cover` in `core/groups.py`. `open`/`close`/
  `stop` publish `{"state": "OPEN" | "CLOSE" | "STOP"}` to
  `<base>/<name>/set`, `position` publishes `{"position": N}` (0 = fully
  closed, 100 = fully open) and `tilt` publishes the `tilt_position` property
  the cover exposes list uses. Payloads are validated before any MQTT
  connection (position/tilt must be 0-100, exactly one of action/position/
  tilt), IEEE addresses are resolved to friendly names first, unknown devices
  abort without publishing, and the group twins resolve the group against the
  retained `bridge/groups` inventory first so a device sharing the group's
  name is never hit. New tests: `test_core.py` — `TestCheckPercentage`,
  `TestCoverPayload`, `TestSetCover`, `TestSetGroupCover`;
  `test_full_e2e.py` — `TestCoverCommands`, `TestGroupCoverCommands`,
  `TestCoverWorkflows` (find-cover → position it → `device state` read-back,
  group close → group stop, unknown-group-with-device-name abort).

## Latest run (refine pass 2, 2026-09-06)

- 815 passed, 0 failed
- Coverage: **97.6%** total (gate requires 80%)
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: `test_refine2.py` — 71 tests for the previously
  untested interactive REPL usage pattern, ReplSkin banner/session paths,
  user-facing CLI error paths, and remaining core branches (see table
  above). Overall coverage went 92.8% → 97.6%; the REPL loop and
  `print_banner` went from 0% to fully covered.

## Latest run (refine pass 3, 2026-09-06)

- 851 passed, 0 failed
- Coverage: **99.9%** total (gate requires 80%)
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: `test_refine3.py` — 36 tests closing the last
  uncovered CLI error/edge branches (config save, bridge restart
  `--via-kubectl` and its MqttError abort, watch-logging `--json`,
  log-level get/set, blank-cluster definitions abort, device
  disable/enable command bodies, generate-converter without source,
  device write ValueError, all five scene command aborts, extension
  show `--json`, REPL ImportError fallback and SystemExit swallowing,
  `main()` entry point, defensive returns after `_abort` in
  `_parse_json_obj` / `_preflight_attributes` / options-set /
  definitions) plus core branches (`devices.last_seen` with a naive
  timestamp, `bindings.unbind` without clusters, binding targets
  without an ieee, converters ls passthrough, `BridgeClient.publish`
  lazy connect, non-matching subscriber filters, ReplSkin packaged-
  skill fallback and no-isatty color detection). Overall coverage went
  97.6% → 99.9%; `zigbee2mqtt_cli.py` and `repl_skin.py` are now at
  100%. The only line left uncovered is `project.load_config`'s
  boolean-env branch (line 52) — unreachable because no `DEFAULTS`
  key is a boolean.

## Latest run (refine pass 4, 2026-09-06)

- 888 passed, 0 failed
- Coverage: **99.8%** total (gate requires 80%)
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: `device battery` — network-wide battery audit
  (`battery_sweep` + `classify_battery` in `core/devices.py`, CLI command in
  `zigbee2mqtt_cli.py`). One `<base>/#` subscription collects every retained
  device state and joins `battery` / `battery_low` / `voltage` onto the
  bridge inventory; rows sort worst-first (low → unknown → ok, then percent
  ascending); `--below`, `--low-only`, `--json`, `--duration` options;
  mains devices and the coordinator are dropped; sleeping battery devices
  classify as `unknown`. 37 new tests: 30 unit (`test_core.py`:
  `TestClassifyBattery` + `TestBatterySweep`) and 7 E2E/workflow
  (`test_full_e2e.py`: `TestDeviceBatteryCommand`, including the
  `battery --low-only` → `device state` confirm-a-low-device workflow).

## Latest run (refine pass 5, 2026-09-11)

- 923 passed, 0 failed
- Coverage: gate green (`--cov-fail-under=80`)
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **device discovery & identification** —
  `device find` (multi-criteria inventory search over the retained
  `bridge/devices` payload: `--like`, `--manufacturer`, `--model`, `--vendor`,
  `--type`, `--power`, `--capability` (matches flattened exposes property
  names), `--supported/--unsupported`, `--disabled/--enabled`; all combinable,
  all local — no round trip, works against sleeping devices) and
  `device identify` (triggers the Zigbee Identify effect via
  `{"identify": {"duration": N}}` published to `<base>/<name>/set`, resolving
  IEEE addresses to friendly names first). Core functions
  `search_devices` and `identify` in `core/devices.py`. 40 new tests:
  21 unit (`test_core.py`: `TestSearchDevices` + `TestIdentify`) and
  19 E2E/workflow (`test_full_e2e.py`: `TestDeviceFind` +
  `TestDeviceIdentify`, including the
  `find --capability brightness` → `identify` workflow).

## Latest run (refine pass 8 / v0.9.0, 2026-10-03)

- 1055 passed, 0 failed
- Coverage: gate green (`--cov-fail-under=80`), total 99.15%
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **raw MQTT passthrough** — `mqtt publish` / `mqtt read` /
  `mqtt watch` / `mqtt topics`. z2m's control surface *is* MQTT (bridge
  request/response, `<name>/set`/`<name>/get`, retained state dumps); the
  typed groups wrap the common paths, and these four reach everything else
  — any payload key, any retained dump (`bridge/info`, `bridge/devices`,
  a device's state topic), an MQTT wildcard tail, or a topic-tree enumerate
  (`mqtt topics` reads the retained dumps a subscribe pulls in) — without
  leaving the CLI. Topics resolve against the base topic
  (`normalize_topic`), JSON-parseable payloads are published as JSON and
  read output is JSON-decoded when possible (`coerce_payload`); an omitted
  `mqtt publish` payload publishes an empty message; `payload: null` from
  `mqtt read` means "nothing ever published on this topic", not an error.
  Core functions `normalize_topic` / `coerce_payload` / `check_qos` /
  `publish_raw` / `read_raw` / `watch_topic` / `list_topics` in
  `core/mqtt_raw.py`. Bug fix riding along: every watch loop
  (`mqtt watch`, `bridge watch-events` / `watch-logging`, `device watch`)
  now treats `--duration 0` as a valid non-blocking drain window — the old
  `time.time() + duration if duration else None` form hung on 0
  (falsy → infinite tail). 64 new tests: 40 unit
  (`test_core.py`: `TestNormalizeTopic`, `TestCoercePayload`, `TestCheckQos`,
  `TestPublishRaw`, `TestReadRaw`, `TestWatchTopic`, `TestListTopics`) and
  24 E2E/workflow (`test_full_e2e.py`: `TestMqttPublish`, `TestMqttRead`,
  `TestMqttWatch`, `TestMqttTopics`, `TestMqttGroupRegistered`,
  `TestWorkflowInventoryThenRawPublish`, `TestWorkflowReadThenPublishRetained`).

## Latest run (refine pass 9 / v0.10.0, 2026-10-10)

- 1087 passed, 0 failed
- Coverage: gate green (`--cov-fail-under=80`), total 98.85%
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **group lighting convenience layer** — the v0.7.0 device
  lighting shortcuts now have group twins: `group on/off/toggle/brightness/
  color/color-temp`. One Zigbee groupcast per command (one radio frame for
  every bulb in the room) instead of hand-writing `group set` payloads.
  Arguments are validated before any MQTT connection (`group brightness
  kitchen 255` aborts with "between 0 and 254") and the group is resolved
  against the retained `bridge/groups` inventory first, so an unknown group
  aborts without publishing. Core functions `find_group` and
  `set_group_light` in `core/groups.py` (payload validation reuses
  `devices.light_payload`, so group and device lighting can never drift).
  32 new tests: 14 unit (`test_core.py`: `TestGroupFind`,
  `TestGroupSetLight`) and 18 E2E/workflow (`test_full_e2e.py`:
  `TestGroupLightingCommands`, `TestGroupLightingWorkflows` — including
  `group add → add-member → group on → group state` and
  `scene store → group toggle` round trips).

## Latest run (refine pass 11 / v0.12.0, 2026-10-23)

- 1140 passed, 0 failed
- Coverage: gate green (`--cov-fail-under=80`), total 98.41%
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **one-shot network health report** (`network stats`) —
  the z2m frontend dashboard as a JSON gate. One command joins three
  retained sources: `bridge/info` (version, coordinator, permit-join,
  network parameters), `bridge/devices` (inventory totals by type +
  unsupported/disabled counts) and a single short `<base>/#` subscription
  window (default 2s — one wildcard subscription, not one round trip per
  device) for availability totals, battery health counts (reusing
  `devices.classify_battery` so `stats` and `device battery` can never
  disagree) and min/max/avg linkquality, plus the five weakest reported
  batteries in `battery.lowest`. Missing retained `bridge/info` aborts with
  a clear error instead of printing a report of zeros. Core functions in
  `core/admin.py`: client-free pure helpers `bridge_summary`,
  `summarize_inventory`, `availability_overview`, `battery_overview`,
  `linkquality_overview`, composed by `network_stats()`.
  32 new tests: 24 unit (`test_core.py`: `TestBridgeSummary`,
  `TestSummarizeInventory`, `TestAvailabilityOverview`,
  `TestBatteryOverview`, `TestLinkqualityOverview`, `TestNetworkStats`) and
  8 E2E/workflow (`test_full_e2e.py`: `TestNetworkStatsCommand`,
  `TestStatsWorkflow` — including the dashboard-then-drill-down workflow
  proving `availability.offline` equals the offline rows of
  `device availability-sweep` and `battery.low` equals the `low` rows of
  `device battery`).

## Latest run (refine pass 13 / v0.14.0, 2026-11-08)

- 1190 passed, 0 failed
- Coverage: gate green (`--cov-fail-under=80`), total 98.25%
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **raw bridge-request escape hatch (`bridge request`)** —
  the typed groups wrap every bridge request/response endpoint z2m exposed
  when the harness was built, but z2m's bridge API grows every release and a
  z2m *extension* can register custom `bridge/request/...` endpoints at
  runtime. Until now such endpoints required hand-crafted `mqtt publish`
  calls with no correlated response, no error-status detection and no
  timeout. `bridge request <path> [-F key=value] [--data JSON]
  [--data-file FILE|-] [--timeout S] [--json]` goes through the same
  `BridgeClient.request` machinery as every typed command: transaction-id
  correlation, `status: error` → `error:` abort (exit 1), and local
  validation (payload-source conflict, bad JSON, empty path) before any
  broker connection. Path accepts bare (`permit_join`), prefixed
  (`bridge/request/permit_join`) and fully-qualified
  (`zigbee2mqtt/bridge/request/permit_join`) forms. Core functions in
  `core/bridge.py`: `normalize_request_path`, `raw_request` (client-free
  validation, delegates to `BridgeClient`).
  26 new tests: 13 unit (`test_core.py`: `TestNormalizeRequestPath`,
  `TestRawRequest`) and 12 E2E/workflow (`test_full_e2e.py`:
  `TestBridgeRequestCommand` — payload via `--data` / `-F` / `--data-file`,
  JSON output, error-status abort, conflict rejection before connecting,
  unmodelled endpoint pass-through, path normalization, and a
  `bridge request` → `bridge info` workflow).

## Previous run (refine pass 12 / v0.13.0, 2026-10-30)

- 1164 passed, 0 failed
- Coverage: gate green (`--cov-fail-under=80`), total 98.40%
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **MQTT bridge path for external converters** — until now
  the `converter` group was the only mutation surface that required kubectl,
  even though z2m ships the same bridge request API for converters that it
  already uses for extensions (`bridge/request/converter/save {name, code}`,
  `bridge/request/converter/remove {name}`, retained `bridge/converters`
  inventory). Saving through the bridge also hot-loads the converter — z2m
  writes the file, imports it and registers the definitions immediately, no
  restart. Core functions in `core/converters.py`: `list_mqtt` (retained
  inventory with byte counts), `show_mqtt` (KeyError on unknown name),
  `save_mqtt` / `save_mqtt_from_file` (suffix-validated: `.js` / `.mjs` /
  `.cjs`), `remove_mqtt`; the kubectl helpers are unchanged.
  24 new tests: 17 unit (`test_core.py`: `TestConverterMqttSave`,
  `TestConverterMqttListShow`, `TestConverterMqttRemove`) and 12
  E2E/workflow (`test_full_e2e.py`: `TestConverterMqttCommands` — list /
  list `--json` / empty inventory / show / unknown-name abort / save with
  payload verification / bad-suffix abort before connecting / remove with
  `--yes` / save→show round trip). `FakeBridgeClient` in `test_full_e2e.py`
  now records bridge requests (`client.requests`) for payload assertions.

## Previous run (refine pass 10 / v0.11.0, 2026-10-17)

- 1108 passed, 0 failed
- Coverage: gate green (`--cov-fail-under=80`), total 98.9%
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **OTA abort + downgrade** — the last piece of z2m's
  documented `device/ota_update/*` API the CLI did not model.
  `ota abort <name>` stops a running transfer that hung (topic
  `bridge/request/device/ota_update/update/abort`); `--downgrade` on
  `ota check` / `ota check --all` / `ota update` / `ota schedule` routes
  the request to the `/downgrade` variant of the same endpoint so the
  downgrade OTA index is used instead of the upgrade one — network-wide
  rollback sweeps included. Core functions `abort` in `core/ota.py` plus a
  `downgrade` flag on `check` / `update` / `schedule` / `check_all`.
  21 new tests: 10 unit (`test_core.py`: `TestOtaAbort`,
  `TestOtaDowngrade`, `TestOtaCheckAllDowngrade`) and 11 E2E/workflow
  (`test_full_e2e.py`: `TestOtaAbortAndDowngrade` — including a
  `check --downgrade` → `update --downgrade` → `abort` round trip).

## Previous run (refine pass 7 / v0.8.0, 2026-09-27)

- 991 passed, 0 failed
- Coverage: gate green (`--cov-fail-under=80`)
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **`device ping`** — the bridge liveness round trip. A
  `{"id": ...}` request to `bridge/request/device/ping`; z2m performs a real
  Zigbee read on the device's basic cluster and reports `data.successful`.
  Core function `ping` in `core/devices.py`. The CLI command resolves IEEE
  addresses to friendly names first (unknown devices abort without
  publishing), treats a bridge timeout / z2m error as `successful: false`
  with an `error` field (never a traceback, JSON still parseable in
  `--json` mode), and exits 1 when the device does not answer so it can gate
  scripts. It is the active counterpart to `device availability` (retained
  flag) and `device last-seen` (raw evidence) — the only one of the three
  that proves the radio link works *now*; sleeping battery devices will not
  answer even when healthy. 15 new tests: 6 unit
  (`test_core.py`: `TestPing` — payload shape, success/failure parsing,
  timeout pass-through, empty-id guard, exception propagation) and 9
  E2E/workflow (`test_full_e2e.py`: `TestDevicePing` — text/JSON happy path,
  IEEE resolution, unsuccessful exit code, error-as-result, unknown-device
  abort, `--help`; `TestWorkflowAvailabilityThenPing` — availability flag →
  ping round trip composition).

## Previous run (refine pass 6 / v0.7.0, 2026-09-18)

- 976 passed, 0 failed
- Coverage: gate green (`--cov-fail-under=80`)
- `ruff check` / `ruff format --check` / `bandit -ll`: clean
- New in this run: **lighting convenience layer** — `device on` / `off` /
  `toggle` / `brightness` / `color` / `color-temp`, a validated shortcut
  layer over the raw `device set` payload format. Core functions
  `light_payload` / `set_light` / `parse_color` / `kelvin_to_mireds` /
  `check_brightness` / `check_color_temp` / `check_transition` in
  `core/devices.py`; payloads are validated before any MQTT connection is
  opened, IEEE addresses are resolved to friendly names first, and unknown
  devices abort without publishing. 53 new tests: 34 unit
  (`test_core.py`: `TestKelvinToMireds`, `TestParseColor`,
  `TestCheckHelpers`, `TestLightPayload`, `TestSetLight`) and 19
  E2E/workflow (`test_full_e2e.py`: `TestLightingCommands`, including the
  `device find --capability brightness` → `device brightness <name>` dim
  workflow and the validate-before-connect aborts).
