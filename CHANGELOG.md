# Changelog

All notable changes to this project are documented here.

## [0.21.0] — 2026-12-31

- **Climate control (`device setpoint` / `system-mode` / `fan-mode` /
  `preset` / `climate` + the `group` groupcast twins)**: the CLI already
  had validated shortcuts for lights (v0.10.0) and covers (v0.15.0), but
  thermostats — the third big z2m device class with a dedicated set topic —
  were stuck behind hand-written `device set` payloads. This release adds
  the missing convenience layer for TRVs, wall thermostats and AC units.
  - `device setpoint <name> 21.5` publishes
    `{"current_heating_setpoint": 21.5}` to `<base>/<name>/set`;
    `--cool` flips the key to `occupied_cooling_setpoint`. Setpoints are
    sanity-checked (-50..100 °C) BEFORE any MQTT connection; the
    thermostat's own `min_temperature` / `max_temperature` bounds are
    then enforced by z2m.
  - `device system-mode <name> MODE` and `device fan-mode <name> MODE`
    match case-insensitively against z2m's enums (`system_mode`: `off`,
    `auto`, `heat`, `cool`, `dry`, `fan`, `sleep`, `emergency_heating`,
    `precooling`, `fan_only`, `heating`, `cooling`; `fan_mode`: `off`,
    `on`, `auto`, `smart`, `low`, `medium`, `high`) and abort before
    connecting on anything else.
  - `device preset <name> PRESET` activates a device-specific preset
    (eco / comfort / away / boost / ...) — names pass through, since
    presets vary per thermostat and z2m rejects unknown ones itself.
  - `device climate <name>` is the read-back: a one-shot slice of the
    retained state topic that keeps only the climate properties — local
    temperature, both setpoints plus min/max bounds, system/fan mode,
    preset and PI heating/cooling demand — and drops the rest, so a
    command/confirm round trip stays one command. Text mode prints a
    hint when nothing climate-shaped is retained (no exposed surfaces or
    never-seen device); `--json` returns the filtered dict.
  - The `group` twins — `group setpoint / system-mode / fan-mode /
    preset` — drive a whole room of thermostats in ONE Zigbee groupcast,
    with the same retained-`bridge/groups`-inventory guard the lighting
    (v0.10.0) and cover (v0.15.0) groupcasts use: the group is resolved
    first, so a mistyped or device-named target aborts without
    publishing. Like covers, climate set commands have no
    `bridge/response` — confirm with `device climate` / `group state`.
  - Why it matters: the full weekly ritual for a heated home is now
    one-liners — `group setpoint 'upstairs-trvs' 20`, `device preset
    'Lounge TRV' eco`, `device system-mode 'Guest TRV' off` — instead of
    `device set` with exact camelCase keys, and JSON scripts get the same
    validate-first abort guarantees the lighting/cover shortcuts have.
- Core functions: `core/devices.py` gains `CLIMATE_SETPOINT_MIN/MAX`,
  `CLIMATE_SYSTEM_MODES`, `CLIMATE_FAN_MODES` and `CLIMATE_STATE_KEYS`
  constants plus the validators and helpers `check_setpoint`,
  `check_system_mode`, `check_fan_mode`, `check_preset`,
  `climate_payload` (single-property payloads, `ValueError` before any
  connection), `set_climate` and `read_climate` (client-free filter over
  `read_state`); `core/groups.py` gains `set_group_climate` mirroring
  `set_group_cover`. Existing light/cover behavior is untouched.
- 58 new tests (30 unit + 28 E2E/workflow); total suite 1432 passed,
  coverage 96.92% (gate green). New tests: `test_core.py` —
  `TestClimateChecks`, `TestClimatePayload`, `TestSetClimate`,
  `TestReadClimate`, `TestGroupSetClimate` (enum/rounding/range
  validation, cooling-key selection, empty/blank rejections, wire-shape
  publishes, climate-slice filtering, groupcast + unknown-group aborts);
  `test_full_e2e.py` — `TestClimateCommands` (per-command happy paths,
  `--cool`, validate-before-connect aborts, IEEE resolution,
  unknown-device abort, `--json` shapes, climate read-back + hint, help
  listings), `TestGroupClimateCommands` (all four groupcasts, numeric-id
  resolution, unknown-group abort, JSON with group id) and
  `TestClimateWorkflows` (`device find --capability
  current_heating_setpoint` → setpoint, setpoint → `device climate`
  read-back, group system-mode → `group state` read-back).
- Documentation updated: README.md (command table, quick examples, new
  "Climate control: what to know" section), the package README, both
  SKILL.md copies (description, use-cases, command table, climate rules
  paragraph, thermostat workflow), CLAUDE.md (core module map) and
  TEST.md (test tables + latest run).

## [0.20.0] — 2026-12-24

- **`--version` on the top-level CLI**: `cli-anything-zigbee2mqtt --version`
  prints `cli-anything-zigbee2mqtt, version X` from the package `__version__`
  — the same value the Release workflow checks against `setup.py` before
  tagging — so the CLI can never report a version pip did not install.

## [0.19.0] — 2026-12-21

- **Fleet firmware roll (`ota update --all`)**: v0.12.0 added `ota check
  --all` (who needs a flash) and `ota update` flashes one device at a
  time. Patching a network therefore meant shell scripting — a jq filter
  plus a loop, with zero record of what actually succeeded beyond each
  line's exit status. This release wires the two ends together:
  `ota update --all` sweeps the network (the same sweep as
  `ota check --all`), then flashes every device with a pending update
  **one after another**, and reports a per-device outcome.
  - Devices update **in series** — a Zigbee network stays usable during a
    flash, but two concurrent OTA transfers would saturate it — skipping
    the coordinator and, like the sweep, disabled devices unless
    `--include-disabled` is given.
  - Each row records one of three outcomes: `completed` (z2m
    acknowledged the roll, with device versions in `detail` when z2m
    provides them), `running` (no completion response within `--timeout`
    seconds — z2m holds the update response until the flash finishes, so a
    timeout usually means the flash is *still going*; the row's detail
    says so and names the `ota progress <device>` hand-off), or `failed`
    (z2m refused explicitly — device asleep, gone, unsupported). One dead
    battery sensor must not hold the whole fleet hostage, so the roll
    moves past failures; `--stop-on-failure` overrides that for careful
    runs.
  - `--max N` spreads a large roll over several runs (nothing else about
    the plan changes, so rerunning advances the same queue);
    `--sweep-timeout` sizes the per-device check phase;
    `ota update --all --downgrade` sweeps the downgrade index and flashes
    latest-1 — identical flag semantics to the single-device rollback.
  - Text mode streams the roll live (`→ flashing 'lamp1'…`, then
    `✔ lamp1 — completed: 1.2 → 2.0` / `✘ sensor1 — failed: ...`) and
    closes with a tally (`rolled 2 device(s): 1 completed, 0 running,
    1 failed`). `--json` is a pure row list for gate scripts, like every
    other command. The `--yes` confirmation still stands between you and
    every device going offline at once; `ota check --all --with-update`
    remains the dry-run.
  - Why it matters: firmware maintenance is now a one-command, resumable,
    auditable operation — check what the network needs (`ota check --all
    --with-update`), roll it (`ota update --all [--max N]`), and watch
    anything that timed out (`ota progress <device>`, v0.18.0) — with the
    outcome of every device in one JSON document.
- Core functions in `core/ota.py`, all unit-tested without a broker:
  `update_all` (client-free plan building on top of `check_all` + serial
  `update` calls, with an `on_device` hook the CLI uses to stream live
  lines, `MqttError`-timeout classification into `running`, failure
  tolerance, per-device rows) and `summarize_update_all` (client-free
  outcome counts). Existing `check_all` / `update` behavior is untouched —
  `ota update <name>` keeps its exact semantics.
- 26 new tests (13 unit + 13 E2E/workflow); total suite 1371 passed,
  coverage 97.09% (gate green). New tests: `test_core.py` —
  `TestOtaUpdateAll`; `test_full_e2e.py` — `TestOtaUpdateAllCommand`
  (JSON outcomes, text streaming + tally, empty-plan hint, ID+`--all`
  rejection, failed-device continue, stop-on-failure, `--max` cap,
  timeout-to-running row, single-device path unchanged, downgrade topics)
  and `TestOtaUpdateAllWorkflows` (`ota check --all` → roll with
  summarizer agreement, timed-out flash → `ota progress` hand-off on the
  same client). Documentation updated in README.md, the package README,
  both SKILL.md copies, TEST.md and CLAUDE.md.

## [0.18.0] — 2026-12-12

- **OTA progress watching (`ota progress`)**: `ota check` finds the update
  and `ota update` flashes it — but the update itself ran blind. The
  request/response round trip blocks for up to ten minutes with zero
  feedback (the docstring's remedy was "use `bridge watch-events` in
  another shell"), a `ota schedule` roll starts whenever the device next
  checks in (hours later, for battery devices), and the only observable of
  the whole affair was a raw state topic. This release gives the roll eyes:
  `ota progress <device> [--duration S]`.
  - z2m publishes OTA status as the `update` property of the device's
    state topic — `updating` with percent and seconds remaining, then a
    final state (`idle` / `error` / ...) when the roll ends. The command
    subscribes to `<base>/<device>`, streams every state publish that
    carries update information as a sample row, and exits when the update
    leaves `updating` (completion or failure) or when `--duration`
    elapses (default 300 s; `0` is a valid instant window). Ordinary
    on/off / temperature publishes in between are filtered out.
  - A first reading is forced by publishing `{"update": ""}` to
    `<base>/<device>/get` — `--no-trigger` skips it.
    `--no-stop-on-completion` keeps the whole window open (e.g. to see the
    device re-announce after the flash).
  - Both z2m payload layouts reduce to the same row: the modern `update`
    object and the legacy flat `update_state` / `update_progress` /
    `update_installed_version` / `update_latest_version` keys. Rows are
    `{state, progress, remaining, installed_version, latest_version, seq}`.
  - Text mode streams each sample live (`[2] updating 45.2% 110s left`),
    so a long transfer is visible as it happens, then a one-line summary
    (`3 sample(s), last 'idle' 100%, update completed`). `--json` is a
    pure sample list, gate-scriptable like every other command; a window
    with no update activity prints a hint ("no update activity observed")
    instead of failing, so catching a *scheduled* roll that has not
    started yet is not an error.
  - Why it matters: the workflow is now `ota check --all` (or
    `ota update --downgrade`) → `ota update` in one shell →
    `ota progress` in another — percent, seconds left and the completion
    moment without jq gymnastics — and for
    a scheduled battery device, one `ota progress` window simply waits for
    the device to wake up and roll. `ota update` and `ota schedule` are
    unchanged — same requests, same responses — so existing scripts keep
    working.
- Core functions in `core/ota.py`, all unit-tested without a broker:
  `extract_update` (client-free normalization, dual payload layout),
  `summarize_progress` (client-free facts over recorded samples:
  states tally, first/last state, max/current progress, `completed` /
  `still_updating`), and the transport wrapper `watch_update_progress`
  behind the command (with an `on_sample` hook the CLI uses for live
  streaming).
- 36 new tests (24 unit + 12 E2E/workflow); total suite 1345 passed,
  coverage 97.06% (gate green). New tests: `test_core.py` —
  `TestExtractUpdate`, `TestSummarizeProgress`, `TestWatchUpdateProgress`;
  `test_full_e2e.py` — `TestOtaProgressCommand` (live text streaming /
  JSON shape / trigger + `--no-trigger` / subscription topic / noise
  filtering / legacy payload shape / completion + still-updating summaries
  / no-activity hint / empty-name abort) and `TestOtaProgressWorkflows`
  (`ota check --all` → progress watch, `ota schedule` → progress until
  completion). Documentation updated in README.md, the package README,
  both SKILL.md copies, TEST.md and CLAUDE.md.

## [0.17.0] — 2026-12-04

- **Mesh topology analysis (`network topology`)**: `network stats` (v0.12.0)
  tells you *how* the fleet is doing; the raw network map has always been
  there (`network map --type raw`) — but as one untouched z2m payload of
  `nodes` / `neighbors` / `links` that you decode by hand (or with jq)
  before any of it is actionable, exactly the picture the z2m frontend
  draws as a graph. This release asks the *why* question in one command:
  `network topology [--min-lqi N] [--routes]` — requests a fresh networkmap
  and collapses it into mesh-health facts.
  - `summary` — node counts per type (coordinator / router / end device /
    other), link count, linkquality min / avg / max, `max_depth` /
    `deepest_node` (each extra mesh hop is another battery-drawn, loss-prone
    link), a `weak_links` tally, and `isolated` — non-coordinator nodes with
    no mesh edges at all: a sleeping end device whose parent entry never
    arrived, or a node that fell off the mesh.
  - `weak_links` — every link below `--min-lqi` (default 60 on the 0-255
    Zigbee scale), worst first, each as `{source, target, linkquality}`.
    LQI under ~50 usually means a flaky hop; this list is the drill-down
    target, straight into `device show <name>`.
  - `nodes` — one row per mesh member (`name`, `type`, `depth`, neighbor
    count, best/worst neighbor LQI), so the jump from "which hop is bad" to
    "how is this node doing overall" is the same output, no second round
    trip.
  - Schema-tolerant by design: z2m has shipped network maps as a
    request/response envelope (`data: {nodes, links}`), a `value` wrapper
    and an older links-only layout — all reduce to the same report, and
    link LQI is read from `linkquality` / `lqi` / `link_quality` wherever
    it appears. Route enumeration is skipped by default (`--routes` adds it
    back) because the analysis reads neighbors/links only — map generation
    gets that much cheaper.
  - Why it matters: mesh troubleshooting so far meant `network map --type
    raw` + jq gymnastics, and the isolated-node case (an end device with no
    edges) was invisible without it. The dashboard-then-drill-down loop is
    now `network topology` → weak-link culprit → `device show`. `network
    map --type raw` is unchanged — same request, untouched payload — so
    existing scripts keep working, and `--json` output follows the same
    gate-scriptable contract as every other command.
- Core functions in `core/admin.py`, all client-free and unit-tested:
  `normalize_map_payload` (any observed map shape → `{nodes, links}`),
  `analyze_network_map` (the summary / weak-links / nodes pass, client-free
  so it works against a recorded payload), and the transport wrapper
  `network_topology(client, ...)` behind the command.
- 29 new tests (20 unit + 9 E2E/workflow), suite at 1309 passed, coverage
  97.29% (gate green). New tests: `test_core.py` — `TestNormalizeMapPayload`,
  `TestAnalyzeNetworkMap`, `TestNetworkTopology`; `test_full_e2e.py` —
  `TestNetworkTopology` (JSON shape / plain output / `--min-lqi` /
  `--routes` forwarding / out-of-range LQI / empty map / `network map`
  regression) and `TestTopologyWorkflow` (topology weak-link culprit →
  `device show` drill-down; map/topology agreement on the node set).
  Documentation updated in README.md, the package README, both SKILL.md
  copies and TEST.md.

## [0.16.0] — 2026-11-23

- **Pairing / join-event workflow (`network watch-join`, `network await-join`)**:
  `network permit-join` has been typed since the first release, but nothing in
  the harness *answered* the one question every pairing session asks — "did my
  new device show up yet?". Until now that meant reading the raw
  `bridge watch-events` firehose (OTA progress, removals, notifications and
  all) or scripting `mqtt watch` yourself. The `network` group now carries the
  other half of the pairing workflow.
  - `network watch-join [--duration S]` — tails `bridge/event` and prints every
    pairing event as it arrives: `device_joined`, `device_announce` (a device
    re-announcing, e.g. after a reset or a second pairing attempt) and
    `device_interview_failed` (device too far away, or a model z2m can't talk
    to). Everything else is filtered out — `bridge watch-events` remains the
    full stream. `--json` emits the collected rows as one JSON array.
  - `network await-join [--timeout S]` — blocks until the *first* join event,
    then returns it; timeout exits 1 with
    `error: no device joined within N s (is permit-join open?)`.
    `device_interview_failed` also ends the wait — it *is* a pairing outcome,
    so a script never hangs to the whole timeout on a broken pair; it branches
    on the returned `event` key instead.
  - `network await-join --permit [--time S]` — the whole ritual in one command:
    `permit_join` is sent first (its z2m response echoed under the
    `permit_join` key in `--json`), then the wait happens on the same broker
    connection.
  - Both commands enrich the result from the retained `bridge/devices`
    inventory — `model`, `vendor`, `description` (and `inventory_friendly_name`
    when z2m renamed the device right after joining) — a local read that costs
    no round trip and does not wake a device that is still mid-interview.
  - Why it matters: pairing is the most common z2m operation after
    on/off, and it now runs as `network await-join --permit` →
    `device show <ieee>` without a single raw-bridge-event decode, and works
    in gate scripts because `--json` and the exit-1 timeout follow the same
    contract as every other command.
- Core functions in `core/admin.py`: client-free `JOIN_EVENT_TYPES`,
  `classify_join_event`, `summarize_joins`; transport-backed `watch_joins`,
  `await_join` (raises `MqttError` on timeout — same contract as every other
  wait in the harness), `enrich_join`, and the `pair_step` composition behind
  `--permit`. No existing network code paths changed.
- 40 new tests (28 unit + 12 E2E/workflow), suite at 1280 passed. Documentation
  updated in README.md, both SKILL.md copies, the package README, CLAUDE.md and
  TEST.md.

## [0.15.0] — 2026-11-15

- **Cover convenience layer (`device open/close/stop/position/tilt` + group
  groupcast twins)**: the harness could blind-toggle a bulb with one word
  since v0.7.0, but the other half of every smart home — blinds, curtains,
  roller shades — still meant hand-writing `device set` payloads like
  `{"position": 50}` or `{"state": "STOP"}` (and hoping the key was right).
  This release gives covers the same validated shortcut layer, device and
  group.
  - `device open <name>`, `device close <name>`, `device stop <name>` —
    publish `{"state": "OPEN" | "CLOSE" | "STOP"}` to `<base>/<name>/set`
    (the same `state` key lights use, with cover-specific values).
  - `device position <name> 0-100` — publish `{"position": N}` (0 = fully
    closed, 100 = fully open).
  - `device tilt <name> 0-100` — publish `{"tilt_position": N}`, the
    property z2m's cover exposes list actually names; only covers with
    slats (blinds, shutters) accept tilt, and `device exposes <name>
    --settable` tells you beforehand.
  - `group open/close/stop/position/tilt <group>` — the room-scale twins:
    one Zigbee groupcast drives every cover in the group at once, with the
    same guards as the lighting groupcasts — the group is resolved against
    the retained `bridge/groups` inventory first, so `group close` to a
    mistyped name (or one that matches a *device*) aborts without
    publishing anything.
  - Why it matters: covers are one of the most common device classes after
    lights and until now had zero typed surface. The lighting-layer
    conventions carry over exactly — values (`position`/`tilt` must be an
    integer 0-100, exactly one of action/position/tilt) are validated
    BEFORE any broker connection, IEEE addresses resolve to friendly names
    first, unknown devices/groups abort instead of publishing to a
    nonexistent topic, and `--json` output is gate-scriptable. Cover set
    commands arrive on `<base>/<name>/set` with no `bridge/response`
    counterpart, so verify with `device state <name>` / `group state
    <name>` — same read-back contract as lighting and scenes.
- Core functions in `core/devices.py`: `check_percentage`,
  `cover_payload`, `set_cover`; in `core/groups.py`: `set_group_cover` —
  all client-free where the transport allows, mirroring the
  `check_brightness` / `light_payload` / `set_light` /
  `set_group_light` family.
- 50 new tests (26 unit + 24 E2E/workflow), suite at 1240 passed.
  Documentation updated in README.md, both SKILL.md copies, CLAUDE.md and
  TEST.md.

## [0.14.0] — 2026-11-08

- **Raw bridge-request escape hatch (`bridge request`)**: the harness's typed
  command groups wrapped every bridge request/response endpoint z2m exposed
  when this version was built — but z2m's bridge API grows every release, and
  a z2m **extension** can register its own `bridge/request/...` endpoints at
  runtime. Until now, reaching any of those meant hand-crafting an
  `mqtt publish` at `bridge/request/<path>` and getting nothing back: no
  correlated response, no `status: error` detection, no timeout, no
  transaction id.
  - `bridge request <path> [-F key=value ...] [--data JSON] [--data-file FILE|-]
    [--timeout S] [--json]` — sends *any* bridge request through the same
    `BridgeClient` request/response machinery the typed commands ride:
    transaction-id correlation is added automatically, z2m's
    `status: error` responses abort with `error: ...` (exit 1), and JSON
    output (`--json`) is gate-scriptable like every other command.
  - Payload sources (exactly one): repeatable `-F key=value` fields (values
    are JSON-decoded — `value=true` is a bool, `time=60` an int), `--data
    '{...}'` for an inline JSON object, `--data-file payload.json` (`-` reads
    stdin), or nothing for an empty object. Combining sources is rejected
    locally, before any broker connection.
  - Path normalization: `permit_join`, `bridge/request/permit_join` and
    `zigbee2mqtt/bridge/request/permit_join` all mean the same request.
  - Why it matters: a new z2m bridge endpoint is reachable from the CLI the
    day z2m ships it (no harness release needed), extension-registered
    endpoints work at all, and the remaining documented endpoint the typed
    groups never modeled (`group/simulate/recall`, etc.) is one command away.
  - Validation (empty path, non-object payload, malformed JSON, missing
    `--data-file`) happens before any MQTT connection, following the
    harness's fail-fast convention.
- Core functions in `core/bridge.py`: `normalize_request_path` and
  `raw_request` — both client-free for the validation part, delegating
  transport to `BridgeClient.request`; no existing bridge code paths changed.
- 26 new tests (13 unit + 13 E2E/workflow); total suite 1190 passed, gate
  green (coverage 98.25%, ruff check/format clean, bandit clean).

## [0.13.0] — 2026-10-30

- **MQTT bridge path for external converters**: the `converter` group was
  the last mutation surface in the harness that required kubectl — z2m
  already ships a bridge request API for exactly this job
  (`bridge/request/converter/save {name, code}`,
  `bridge/request/converter/remove {name}`), identical in shape to the
  extension API the harness has used since v0.4.0. Until now a converter
  could be uploaded to the container (`converter add`) but the definitions
  only registered after a z2m restart, and a converter could not be managed
  at all on an installation reachable only over MQTT.
  - `converter save <name> <local.js>` — pushes the converter source through
    the bridge request API: z2m writes the file, imports it and **hot-loads**
    the definitions immediately — no restart, no kubectl. Name must end with
    `.js` / `.mjs` / `.cjs` (z2m's rule); invalid names are rejected locally
    before any MQTT connection.
  - `converter list --via-mqtt` — reads the bridge's retained
    `bridge/converters` inventory (each row: `name`, `code`, `bytes`) instead
    of `ls`-ing the pod filesystem, so it works without kubectl.
  - `converter show <name> --via-mqtt` — prints the source of one converter
    from the same retained inventory; an unknown name aborts with
    `error: no converter named …`.
  - `converter remove <name> --via-mqtt` — deletes and hot-unloads through
    the bridge request (z2m removes the file itself; no `.bak`). The kubectl
    `converter add` / `remove` paths and their backup behavior are unchanged.
  - Why it matters: an overriding converter (patching a broken exposes
    block) goes from "upload + remember to restart + hope" to one command
    that takes effect before the next CLI prompt, and converter management
    now works against any z2m the broker can reach — not just pod installs
    whose data directory kubectl can climb into.
  - The inventory after a `save` is verified with a
    `list --via-mqtt` / `show <name> --via-mqtt` read-back; JSON output
    (`--json`) is gate-scriptable on every new command like the rest of the
    harness.
- Core functions in `core/converters.py`: new MQTT-side helpers
  `list_mqtt()`, `show_mqtt()` (raises `KeyError` on unknown name),
  `save_mqtt()` / `save_mqtt_from_file()` (suffix + non-empty-source
  validation), `remove_mqtt()` — mirroring `core/extensions.py`; the
  kubectl helpers are untouched.
- 24 new tests (15 unit + 9 E2E/workflow); total suite 1164 passed, gate
  green (coverage 98.4%, ruff check/format clean, bandit clean).

## [0.12.0] — 2026-10-23

- **One-shot network health report** (`network stats`): until now the only
  way to answer "is anything wrong on the Zigbee network right now?" was to
  run the row-level sweeps (`device availability-sweep`, `device battery`,
  `device stale`) and tally the rows by hand — fine for humans, useless as a
  monitoring-gate or cron digest. z2m already publishes everything needed
  for a fleet-level answer on the retained MQTT surface.
  - `network stats [--duration S] [--below N]` — one command, three sources
    joined: retained `bridge/info` gives version, coordinator type + firmware,
    permit-join state and network parameters (PAN / extended PAN / channel);
    retained `bridge/devices` gives inventory totals (device count, count per
    type, unsupported, disabled); and a single short `<base>/#` subscription
    window (default 2s, not one round trip per device — the same technique the
    sweeps use) gives online / offline / unknown availability totals, battery
    health counts (`ok` / `low` / `unknown` / `mains`, reusing
    `device battery`'s classifier so the two always agree; `--below N`
    redefines "low", default 20%), min / max / avg linkquality, and the five
    weakest reported batteries in `battery.lowest`.
  - When no retained `bridge/info` arrives the command aborts with
    `error: no retained bridge/info — is z2m running?` instead of emitting a
    report of zeros — a stats tool must never lie about being unable to see.
  - Why it matters: the z2m frontend dashboard is mouse-only and its numbers
    were previously unreachable from scripts. `stats` makes the dashboard a
    one-`jq`-away JSON gate, and its totals provably match the row-level
    sweeps (same retained payloads, same classifier), so scripts can check
    one number and hand off to the sweep for detail.
- Core functions in `core/admin.py`: new client-free pure helpers
  `bridge_summary()`, `summarize_inventory()`, `availability_overview()`,
  `battery_overview()`, `linkquality_overview()`, composed by
  `network_stats()` (raises `MqttError` on missing `bridge/info`).
- 32 new tests (24 unit + 8 E2E/workflow, including the
  stats-vs-sweep agreement workflow); total suite 1163 passed, gate green
  (ruff check/format clean, bandit clean).

## [0.11.0] — 2026-10-17

- **OTA abort + downgrade**: the last piece of z2m's documented
  `device/ota_update/*` API the CLI did not model. Until now a hung
  transfer (the device fell asleep mid-flash, progress stalled) had no
  way out — you could only wait for it to time out — and rolling a device
  back a firmware version required hand-publishing raw `mqtt publish`
  payloads to four different topics.
  - `ota abort <ID_OR_NAME>` — sends
    `bridge/request/device/ota_update/update/abort` with `{"id": …}`,
    stopping an in-flight transfer. Harmless when nothing is running.
  - `--downgrade` on `ota check` / `ota check --all` / `ota update` /
    `ota schedule` — routes the request to the `/downgrade` variant of
    the same endpoint, so z2m consults the downgrade OTA index
    (latest-1 image) instead of the upgrade one: `ota check --downgrade`
    tells you whether a rollback exists, `ota check --all --downgrade`
    sweeps the network for rollback candidates exactly the upgrade sweep
    does, `ota update --downgrade` / `ota schedule --downgrade` start or
    queue the rollback (battery devices that never answer a manual
    request update on their next check-in).
  - Why it matters: the default z2m OTA source stores latest and
    latest-1 images, so a bad firmware version on a bulb or plug is
    recoverable from the CLI without round-tripping through the
    frontend.
- Core functions in `core/ota.py`: new `abort()`, plus a `downgrade`
  flag on `check()` / `update()` / `schedule()` / `check_all()` (the
  default paths are unchanged).
- 21 new tests (10 unit + 11 E2E/workflow); total suite 1108 passed, gate
  green (coverage 98.9%, ruff check/format clean, bandit clean).

## [0.10.0] — 2026-10-10

- **Group lighting convenience layer**: the device lighting shortcuts added in
  v0.7.0 (`device on/off/toggle/brightness/color/color-temp`) now have group
  twins — until now the only way to light a room was hand-writing a
  `group set` payload, and getting `state` casing or a mireds value wrong
  published to the wire anyway.
  - `group on <GROUP> [--transition S]`, `group off <GROUP> [--transition S]`,
    `group toggle <GROUP>`, `group brightness <GROUP> 0-254`
    `[--transition S]`, `group color <GROUP> red|#0088ff|'0,136,255'`
    `[--transition S]`, `group color-temp <GROUP> mireds [--kelvin]
    [--transition S]` — GROUP is the group's friendly_name or numeric id.
    One `--transition` flag each, exactly like the device commands.
  - Values are validated **before** any MQTT connection (`device on z2m
    light 300` aborts with "brightness must be between 0 and 254", never
    reaches the broker), and the group is resolved against the retained
    `bridge/groups` inventory first: an unknown group aborts without
    publishing instead of firing a groupcast into a (possibly device-named)
    topic.
  - `--json` output keeps the device lighting shape plus the group id:
    `{"friendly_name", "id", "topic", "published", "rc"}` — gate scripts on
    `rc` / `published` like the device lighting commands.
- Why it matters: writing to a group is a single Zigbee groupcast — one radio
  frame for every bulb in the room, visually atomic. It is both faster and
  more robust than looping `device set` across members, and should be the
  default for room control. Recommended loop: `group add` + `group
  add-member` to build the room, `group members` to verify it, `group on /
  brightness / color-temp` to drive it, `scene store` to snapshot the result.
- Core functions `find_group` and `set_group_light` in `core/groups.py`
  (payload validation reuses `devices.light_payload`, so group and device
  lighting can never drift apart).
- 32 new tests (14 unit + 18 E2E/workflow); total suite 1087 passed, gate
  green (coverage 98.9%, ruff check/format clean, bandit clean).

## [0.9.0] — 2026-10-03

- **Raw MQTT passthrough**: new `mqtt` command group — `mqtt publish`,
  `mqtt read`, `mqtt watch`, `mqtt topics`. z2m's control surface *is* MQTT:
  bridge request/response topics, per-device `<name>/set` and `<name>/get`
  writes, and retained state dumps. Every command until now went through a
  typed wrapper; these four reach anything the wrappers don't model — a
  payload key no convenience command covers, a retained dump
  (`bridge/info`, `bridge/devices`, a device's state topic), an MQTT
  wildcard tail, or a future/tweaked bridge API the moment z2m ships it —
  without leaving the CLI.
  - `mqtt publish <topic> [payload]` — topic resolves against the base
    topic (`lamp/set` → `zigbee2mqtt/lamp/set`; a topic that already starts
    with the base topic is used verbatim). A payload string that parses as
    JSON is sent as JSON (so the wire is indistinguishable from
    `device set`); any other text is published verbatim; an omitted payload
    publishes an empty message. `--retain` and `--qos 0-2` set the MQTT
    flags; bad values abort before any broker connection. Output
    `{"topic", "payload", "published", "rc", "retain", "qos"}` — gate
    scripts on `published`/`rc` like `device identify`.
  - `mqtt read <topic> [--timeout S]` — one-shot retained read, JSON-decoded
    when possible. `payload: null` means "nothing ever published on this
    topic" — a valid answer, not an error, and the fastest way to read any
    retained z2m dump.
  - `mqtt watch <filter> [--duration S]` — collect every message matching an
    MQTT wildcard filter (e.g. `sensor1/#`, `bridge/logging`) for
    `--duration` seconds (default 15, Ctrl-C stops early); consumer-callback
    errors are logged, never fatal (same contract as `bridge watch-events`).
  - `mqtt topics [--prefix P] [--duration S]` — enumerate the topics under
    `<base>/#`: subscribing pulls every retained dump in immediately, so a
    short default window (2s) snapshots the whole topic tree with payload
    size and a truncated preview per row — topic discovery without knowing
    names up front.
- Core functions `normalize_topic`, `coerce_payload`, `check_qos`,
  `publish_raw`, `read_raw`, `watch_topic`, `list_topics` in the new
  `core/mqtt_raw.py`; the topic-resolution and payload-coercion helpers are
  client-free, like the rest of the introspection helpers.
- Bug fix riding along: every watch loop (`mqtt watch`, `bridge
  watch-events` / `watch-logging`, `device watch`) treated `--duration 0` as
  "tail forever" — `time.time() + duration if duration else None` is falsy
  on 0 — so a zero-width window hung the CLI. All four now use
  `duration is not None`; `--duration 0` is a non-blocking drain.
- Why it matters: the typed groups are coverage, not a cage. When z2m adds or
  changes a bridge API, `mqtt publish` / `mqtt read` works against it the
  same minute; and one-off payloads that no convenience command models are a
  one-liner instead of a second MQTT tool. Recommended loop: `mqtt topics`
  to discover, `mqtt read` to inspect, `mqtt publish` to act, `mqtt watch`
  to confirm.
- 64 new tests (40 unit + 24 E2E/workflow); total suite 1055 passed, gate
  green (coverage 99.15%, ruff check/format clean, bandit clean).

## [0.8.0] — 2026-09-27

- `device ping`: the bridge liveness round trip. Publishes `{"id": ...}` to
  `bridge/request/device/ping`; z2m performs a real Zigbee read on the
  device's basic cluster and reports `data.successful`. This is the third —
  and only *active* — liveness view: `device availability` reads a retained
  flag the device last published, `device stale` reads raw `last_seen`, but
  only `device ping` proves the radio link works **right now**.
  - IDENT accepts a friendly name or IEEE address; unknown devices abort
    before any publish (same as `device identify`).
  - `--timeout S` (default 15) tunes how long the bridge gets to answer.
  - A bridge timeout or z2m error surfaces as `successful: false` with an
    `error` field — never a traceback — and `--json` output stays parseable,
    so scripts can gate on it: the command **exits 1** when the device does
    not answer.
  - The flip side, stated in the help text: a sleeping battery device will
    not answer a ping even when perfectly healthy — use
    `device availability` there. `device ping` + `device availability` /
    `availability-sweep` now cover both halves of "is it alive?".
- Core function `ping` in `core/devices.py`.
- Why it matters: after a `device availability-sweep --offline-only` or a
  firmware upgrade, `device ping <name>` is the one-liner that separates
  "flag says offline" from "the device really does not answer".
- 15 new tests (6 unit + 9 E2E/workflow); total suite 991 passed, gate
  green (coverage 99.3%, ruff check/format clean, bandit clean).

## [0.7.0] — 2026-09-18

- Lighting convenience layer: `device on / off / toggle / brightness / color /
  color-temp`. Until now the only way to drive a bulb was hand-writing a
  `device set` payload (`device set 'Lounge Lamp' state=ON brightness=128`) or
  a raw `device write` on the genOnOff/genLevelCtrl clusters. The new
  shortcuts cover the everyday cases with validated arguments:
  - `device on <name> [--transition S]` / `device off` / `device toggle`
    publish `{"state": "ON" | "OFF" | "TOGGLE"}`.
  - `device brightness <name> 0-254 [--transition S]` — the standard Zigbee
    range; `255` is rejected ("max" is not a settable level on z2m).
  - `device color <name> red | #ff8800 | '255,136,0' [--transition S]` —
    named colors, hex or RGB triples, all normalised to the
    `{"color": {"r","g","b"}}` object z2m expects.
  - `device color-temp <name> <mireds> [--kelvin] [--transition S]` — mireds
    150-500 (lower = cooler); `--kelvin` converts (e.g. `2700 --kelvin` →
    `color_temp 370`).
  All six resolve IEEE addresses to friendly names first (same as
  `device identify`), so `device toggle 0xa4c138…` works, and an unknown
  device aborts instead of publishing to a nonexistent topic. Payloads are
  validated BEFORE any MQTT connection is opened — `device brightness <name>
  255` reports "brightness must be between 0 and 254" rather than a broker
  connection error. Output is `{"friendly_name", "topic", "published",
  "rc"}` (same shape as `device identify`); like `device set` there is no
  bridge/response, so confirm with `device state <name>`. Room-wide changes
  still belong in a `group set` groupcast.
- Core functions `light_payload`, `set_light`, `parse_color`,
  `kelvin_to_mireds`, `check_brightness`, `check_color_temp`,
  `check_transition` in `core/devices.py`.
- Why it matters: `device find --capability brightness` → `device brightness
  <name> 128` is now a two-command light-dimming one-liner instead of
  property-name archaeology.
- 53 new tests (34 unit + 19 E2E/workflow); total suite 976 passed, gate
  green (coverage 99.3%, ruff check/format clean, bandit clean).

## [0.6.0] — 2026-09-11

- `device find`: multi-criteria search over the paired-device inventory.
  Every filter is a local read of the retained `bridge/devices` payload — no
  round trip, works against sleeping devices — and they all combine:
  `--like` (substring on friendly_name / IEEE address), `--manufacturer`,
  `--model`, `--vendor`, `--type` (EndDevice / Router / Coordinator),
  `--power` (e.g. `battery`, `mains`), `--capability` (matches any flattened
  exposes property, so `--capability color` finds `color_temp` too),
  `--supported/--unsupported` and `--disabled/--enabled`. `--json` stays a
  pure JSON list even with zero hits; text mode says "No devices match".
- `device identify`: trigger the Zigbee Identify effect so a device flashes —
  publishes `{"identify": {"duration": N}}` (or `{"identify": {}}`) to
  `<base>/<name>/set`, the documented z2m way to reach the Identify cluster.
  IEEE addresses are resolved to friendly names first, and an unknown device
  aborts instead of publishing to a nonexistent topic. `--duration` tunes the
  flash window; only devices implementing Identify (most bulbs, some sensors)
  react.
- Why it matters: the two commands compose —
  `device find --capability brightness` → `device identify <name>` is the
  answer to "what's this bulb actually called?" without touching the frontend.
- Core functions `search_devices` and `identify` in `core/devices.py`.
  40 new tests (21 unit + 19 E2E/workflow); total suite 923 passed, gate
  green (coverage ≥ 80%, ruff check/format clean, bandit clean).

## [0.5.0] — 2026-09-06

- `device battery`: network-wide battery audit. One `<base>/#` subscription
  collects every retained device state and joins `battery` (percent),
  `battery_low` and `voltage` (mV) onto the `bridge/devices` inventory — no
  per-device round trip. Rows sort worst-first (`low` → `unknown` → `ok`,
  then percent ascending) so the top row is the device that needs a fresh
  cell; mains-powered devices and the coordinator are dropped, and battery
  devices that never published state (sleeping sensors) classify as
  `unknown`. `--below N` redefines "low" (default 20%), `--low-only` drops
  healthy devices, `--timeout` tunes the inventory read, `--duration` the
  state-collection window. Core functions `battery_sweep` and
  `classify_battery` in `core/devices.py`. 37 new tests (unit + E2E +
  workflow); total coverage 99.8%.

## [0.4.0] — 2026-09-06

- Updated `test.md`. (1 file changed, 24 insertions(+))

## [0.3.0] — 2026-09-06

- Updated `test.md`. (1 file changed, 9 insertions(+), 7 deletions(-))

## [0.2.0] — 2026-09-06

- `ota check --all`: whole-network OTA firmware sweep. One
  `device/ota_update/check` round trip per device (coordinator and disabled
  devices skipped; `--include-disabled` overrides), sorted update-available-
  first. Each device is classified as `update_available` / `up_to_date` /
  `not_supported` / `unknown` / `error` — a dead device becomes an error row
  and never hides the rest of the network's firmware state. `--with-update`
  narrows to devices that actually have pending firmware, `--timeout` tunes
  the per-device round trip. Core functions `check_all`, `summarize_check`
  and `_classify` in `core/ota.py`. 25 new tests (unit + E2E + workflow).

## [0.1.1] — 2026-09-03

- README: a Releases section — every merge to `main` is tagged and published as a
  semver GitHub Release by the Release workflow, `setup.py` holds the version of
  record, and this file carries a section per released version.
