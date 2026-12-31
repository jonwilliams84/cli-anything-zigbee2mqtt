"""cli-anything-zigbee2mqtt — control a running zigbee2mqtt bridge."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import click

from cli_anything.zigbee2mqtt import __version__
from cli_anything.zigbee2mqtt.core import (
    admin,
    attributes as attributes_core,
    bindings as bindings_core,
    bridge as bridge_core,
    converters as converters_core,
    devices as devices_core,
    extensions as extensions_core,
    groups as groups_core,
    install_code as install_code_core,
    k8s_backend,
    ota as ota_core,
    project,
    scenes as scenes_core,
)
from cli_anything.zigbee2mqtt.core import mqtt_raw as mqtt_raw
from cli_anything.zigbee2mqtt.core.mqtt_client import BridgeClient, MqttError

CONTEXT_SETTINGS = {"help_option_names": ["-h", "--help"]}


# ──────────────────────────────────────────────────────── helpers


def make_client(ctx: click.Context) -> BridgeClient:
    obj = ctx.obj
    host = obj.get("mqtt_host")
    if not host:
        _abort(
            "no MQTT broker configured. Set with:\n"
            "  cli-anything-zigbee2mqtt --mqtt-host 10.32.100.5 config save"
        )
    return BridgeClient(
        host=host,
        port=obj.get("mqtt_port", 1883),
        username=obj.get("mqtt_username"),
        password=obj.get("mqtt_password"),
        base_topic=obj.get("base_topic", "zigbee2mqtt"),
    )


def make_k8s_target(ctx: click.Context) -> k8s_backend.K8sTarget:
    obj = ctx.obj
    return k8s_backend.K8sTarget(
        namespace=obj["k8s_namespace"],
        deployment=obj["k8s_deployment"],
        container=obj["k8s_container"],
        data_path=obj["k8s_data_path"],
    )


def emit(ctx: click.Context, data) -> None:
    if ctx.obj.get("as_json"):
        click.echo(json.dumps(data, indent=2, default=str, sort_keys=True))
        return
    if data is None:
        return
    if isinstance(data, str):
        click.echo(data)
        return
    if isinstance(data, list):
        if data and isinstance(data[0], dict):
            _print_table(data)
        else:
            for item in data:
                click.echo(str(item))
        return
    if isinstance(data, dict):
        for k, v in data.items():
            if isinstance(v, (dict, list)):
                click.echo(f"{k}: {json.dumps(v, default=str)}")
            else:
                click.echo(f"{k}: {v}")
        return
    click.echo(str(data))


def _print_table(rows: list[dict]) -> None:
    if not rows:
        return
    keys: list[str] = []
    for r in rows:
        for k in r.keys():
            if k not in keys and not str(k).startswith("_"):
                keys.append(k)
    keys = keys[:10]

    def fmt(v):
        if v is None:
            return "-"
        if isinstance(v, float):
            return f"{v:.2f}"
        if isinstance(v, (list, dict)):
            s = json.dumps(v, default=str)
            return s if len(s) <= 40 else s[:37] + "..."
        s = str(v)
        return s if len(s) <= 40 else s[:37] + "..."

    widths = {k: max(len(k), max(len(fmt(r.get(k))) for r in rows)) for k in keys}
    click.echo("  ".join(k.ljust(widths[k]) for k in keys))
    click.echo("  ".join("-" * widths[k] for k in keys))
    for r in rows:
        click.echo("  ".join(fmt(r.get(k)).ljust(widths[k]) for k in keys))


def _abort(message: str) -> None:
    click.echo(f"error: {message}", err=True)
    sys.exit(1)


def _parse_kv_fields(fields) -> dict:
    """Turn ``key=value`` argv pairs into a z2m command payload.

    Values are JSON-decoded when possible so ``brightness=180`` becomes an int,
    ``state=ON`` stays a string, and ``color={"x":0.4,"y":0.4}`` becomes a dict.
    Aborts (exit 1) on a malformed pair or an empty list.
    """
    payload: dict = {}
    for f in fields:
        if "=" not in f:
            _abort(f"expected key=value, got {f!r}")
        k, v = f.split("=", 1)
        try:
            payload[k.strip()] = json.loads(v)
        except json.JSONDecodeError:
            payload[k.strip()] = v
    if not payload:
        _abort("no fields supplied")
    return payload


def _parse_json_obj(raw: str, label: str) -> dict:
    """Parse a CLI-supplied JSON object argument, aborting with a clear message."""
    try:
        parsed = json.loads(raw)
    except json.JSONDecodeError as exc:
        _abort(f"{label} is not valid JSON: {exc}")
        return {}
    if not isinstance(parsed, dict):
        _abort(f"{label} must be a JSON object")
        return {}
    return parsed


def _preflight_scene(target, scene_id=None, name=None) -> None:
    """Validate scene arguments BEFORE opening an MQTT connection.

    Scene ids are 8-bit and names must be non-empty; failing here means
    `scene store x 999` reports the real problem instead of a broker
    connection error.
    """
    try:
        scenes_core.check_target(target)
        if scene_id is not None:
            scenes_core.check_scene_id(scene_id)
        if name is not None:
            scenes_core.check_name(name)
    except ValueError as exc:
        _abort(str(exc))


def _preflight_attributes(target, cluster, *, attributes=None, payload=None) -> dict:
    """Validate raw cluster read/write args BEFORE opening an MQTT connection.

    Returns the normalised ``{cluster, attributes|payload}`` so the caller does
    not have to re-parse. Aborts (exit 1) with the real problem instead of a
    broker connection error.
    """
    try:
        out: dict = {
            "target": attributes_core.check_target(target),
            "cluster": attributes_core.check_cluster(cluster),
        }
        if attributes is not None:
            out["attributes"] = attributes_core.check_attributes(attributes)
        if payload is not None:
            if not payload:
                raise ValueError("payload must be a non-empty dict of attribute=value")
            out["payload"] = payload
        return out
    except ValueError as exc:
        _abort(str(exc))
        return {}


# ──────────────────────────────────────────────────────── root


@click.group(context_settings=CONTEXT_SETTINGS, invoke_without_command=True)
# Single source for the reported version: ``__version__`` in the package
# __init__, which the Release workflow (.github/workflows/release.yml) checks
# against setup.py before tagging — so --version can never disagree with what
# pip installs.
@click.version_option(version=__version__, prog_name="cli-anything-zigbee2mqtt")
@click.option("--mqtt-host", default=None, help="MQTT broker host (e.g. 10.32.100.5)")
@click.option("--mqtt-port", default=None, type=int, help="MQTT broker port (default 1883)")
@click.option("--mqtt-username", default=None)
@click.option("--mqtt-password", default=None)
@click.option("--base-topic", default=None, help="z2m base topic (default 'zigbee2mqtt')")
@click.option("--k8s-namespace", default=None)
@click.option("--k8s-deployment", default=None)
@click.option("--k8s-container", default=None)
@click.option("--k8s-data-path", default=None)
@click.option(
    "--config",
    "config_path",
    default=None,
    type=click.Path(),
    help="Connection profile path (default ~/.config/cli-anything-zigbee2mqtt.json)",
)
@click.option(
    "--json", "as_json", is_flag=True, default=False, help="Emit machine-readable JSON output"
)
@click.pass_context
def cli(
    ctx,
    mqtt_host,
    mqtt_port,
    mqtt_username,
    mqtt_password,
    base_topic,
    k8s_namespace,
    k8s_deployment,
    k8s_container,
    k8s_data_path,
    config_path,
    as_json,
):
    """cli-anything-zigbee2mqtt — bridge + device control over MQTT."""
    ctx.ensure_object(dict)
    cfg_path_obj = Path(config_path).expanduser() if config_path else None
    cfg = project.load_config(cfg_path_obj)
    cfg = project.merge_cli_overrides(
        cfg,
        mqtt_host=mqtt_host,
        mqtt_port=mqtt_port,
        mqtt_username=mqtt_username,
        mqtt_password=mqtt_password,
        base_topic=base_topic,
        k8s_namespace=k8s_namespace,
        k8s_deployment=k8s_deployment,
        k8s_container=k8s_container,
        k8s_data_path=k8s_data_path,
    )
    ctx.obj.update(cfg)
    ctx.obj["as_json"] = as_json
    ctx.obj["config_path"] = cfg_path_obj
    if ctx.invoked_subcommand is None:
        ctx.invoke(repl)


# ──────────────────────────────────────────────────────── profile


@cli.group()
def config():
    """Local connection profile (~/.config/cli-anything-zigbee2mqtt.json)."""


@config.command("show")
@click.pass_context
def config_show(ctx):
    """Show the current connection profile."""
    safe = {k: v for k, v in ctx.obj.items() if k not in ("config_path", "as_json")}
    if safe.get("mqtt_password"):
        safe["mqtt_password"] = "***"  # nosec B105 — redaction placeholder, not a credential
    emit(ctx, safe)


@config.command("save")
@click.pass_context
def config_save(ctx):
    """Save the current connection profile to disk."""
    safe = {k: v for k, v in ctx.obj.items() if k not in ("config_path", "as_json")}
    out = project.save_config(safe, ctx.obj.get("config_path"))
    emit(ctx, {"saved": str(out)})


# ──────────────────────────────────────────────────────── bridge


@cli.group()
def bridge():
    """Bridge-level info, state, restart, options, log/event tails."""


@bridge.command("info")
@click.pass_context
def bridge_info_cmd(ctx):
    """z2m version, coordinator, network params, log level, permit_join state."""
    with make_client(ctx) as c:
        emit(ctx, bridge_core.info(c))


@bridge.command("state")
@click.pass_context
def bridge_state_cmd(ctx):
    """online / offline."""
    with make_client(ctx) as c:
        emit(ctx, {"state": bridge_core.state(c)})


@bridge.command("restart")
@click.option(
    "--via-kubectl",
    is_flag=True,
    help="Force a kubectl rollout restart instead of asking z2m politely",
)
@click.pass_context
def bridge_restart_cmd(ctx, via_kubectl):
    """Restart the z2m process. Hard variant via kubectl when MQTT is unhealthy."""
    if via_kubectl:
        target = make_k8s_target(ctx)
        k8s_backend.restart(target)
        emit(ctx, {"restarted_via": "kubectl", "rollout": k8s_backend.rollout_status(target)})
        return
    with make_client(ctx) as c:
        try:
            emit(ctx, bridge_core.restart(c))
        except MqttError as exc:
            _abort(str(exc))


@bridge.command("status")
@click.pass_context
def bridge_status_cmd(ctx):
    """Combined bridge info and state."""
    with make_client(ctx) as c:
        emit(ctx, bridge_core.status(c))


@bridge.command("health")
@click.pass_context
def bridge_health_cmd(ctx):
    """Check the bridge health status."""
    with make_client(ctx) as c:
        emit(ctx, bridge_core.health_check(c))


@bridge.command("options-get")
@click.pass_context
def bridge_options_get(ctx):
    """Get the current bridge options."""
    with make_client(ctx) as c:
        emit(ctx, bridge_core.options_get(c))


@bridge.command("options-set")
@click.argument("options_json")
@click.pass_context
def bridge_options_set(ctx, options_json):
    """Patch runtime z2m options. Pass a JSON blob, e.g. '{"advanced":{"log_level":"info"}}'."""
    try:
        payload = json.loads(options_json)
    except json.JSONDecodeError as e:
        _abort(f"options_json is not valid JSON: {e}")
        return
    with make_client(ctx) as c:
        emit(ctx, bridge_core.options_set(c, payload))


@bridge.command("watch-events")
@click.option("--duration", default=15.0, type=float, help="Seconds to listen (default 15)")
@click.pass_context
def bridge_watch_events(ctx, duration):
    """Tail bridge events — device joined, removed, OTA progress, etc."""
    with make_client(ctx) as c:
        events = bridge_core.watch_events(c, duration=duration)
    emit(ctx, events)


@bridge.command("watch-logging")
@click.option("--duration", default=15.0, type=float)
@click.pass_context
def bridge_watch_logging(ctx, duration):
    """Tail z2m's own log stream via MQTT."""
    with make_client(ctx) as c:
        if ctx.obj.get("as_json"):
            logs = bridge_core.watch_logging(c, duration=duration)
            emit(ctx, logs)
            return
        bridge_core.watch_logging(
            c,
            duration=duration,
            callback=lambda d: click.echo(
                f"[{d.get('level', '?'):<5}] {d.get('message') or d.get('raw', '')}"
            ),
        )


@bridge.command("log-level")
@click.argument("level", required=False)
@click.pass_context
def bridge_log_level(ctx, level):
    """Get or set the z2m log level.

    Without LEVEL: prints the current log level.
    With LEVEL: sets it (debug, info, warn, error, silent).
    """
    with make_client(ctx) as c:
        if level:
            emit(ctx, bridge_core.set_log_level(c, level))
        else:
            emit(ctx, bridge_core.get_log_level(c))


@bridge.command("definitions")
@click.option(
    "--cluster",
    default=None,
    help="Drill into one cluster by name or numeric id (genOnOff / 6 / 0x0006).",
)
@click.option(
    "--commands",
    is_flag=True,
    default=False,
    help="With --cluster: list commands instead of attributes.",
)
@click.option("--custom", is_flag=True, default=False, help="List manufacturer custom clusters.")
@click.option(
    "--timeout",
    default=5.0,
    type=float,
    show_default=True,
    help="Seconds to wait for the retained payload.",
)
@click.pass_context
def bridge_definitions(ctx, cluster, commands, custom, timeout):
    """Cluster dictionary z2m is running with (retained `bridge/definitions`).

    The authoritative source of the cluster/attribute names `device read`,
    `device write` and `device configure-reporting` accept — including
    manufacturer clusters added by external converters (`--custom`).

    No arguments: one row per cluster. `--cluster genOnOff`: its attributes
    (add `--commands` for its commands instead).
    """
    if commands and not cluster:
        _abort("--commands requires --cluster")
    with make_client(ctx) as c:
        defs = bridge_core.definitions(c, timeout=timeout)
    if not defs:
        _abort(
            "no retained bridge/definitions payload (needs zigbee2mqtt 1.35+; check --base-topic)"
        )
    if custom:
        rows = bridge_core.custom_clusters(defs)
        if not rows:
            _abort("no custom clusters defined")
        emit(ctx, rows)
        return
    if cluster:
        try:
            found = bridge_core.find_cluster(defs, cluster)
        except ValueError as exc:
            _abort(str(exc))
            return
        if not found:
            _abort(f"unknown cluster {cluster!r} (run `bridge definitions` for the full list)")
        rows = (
            bridge_core.cluster_commands(defs, cluster)
            if commands
            else bridge_core.cluster_attributes(defs, cluster)
        )
        if not rows:
            kind = "commands" if commands else "attributes"
            _abort(f"cluster {found['cluster']!r} defines no {kind}")
        emit(ctx, rows)
        return
    emit(ctx, bridge_core.summarize_clusters(defs))


@bridge.command("request")
@click.argument("path")
@click.option(
    "--data",
    "data_raw",
    default=None,
    help="Request payload as a JSON object string, e.g. '{\"value\": true}'.",
)
@click.option(
    "-F",
    "fields",
    multiple=True,
    help="Request payload field as key=value (repeatable; values are JSON-decoded when possible).",
)
@click.option(
    "--data-file",
    default=None,
    type=str,
    help="Read the JSON object payload from a file ('-' for stdin).",
)
@click.option(
    "--timeout",
    default=15.0,
    type=float,
    show_default=True,
    help="Seconds to wait for the bridge response.",
)
@click.pass_context
def bridge_request(ctx, path, data_raw, fields, data_file, timeout):
    """Send ANY bridge request and wait for the correlated response.

    Escape hatch for request/response endpoints the typed commands don't
    model — current or future z2m bridge API, or custom endpoints registered
    by z2m extensions. PATH is the bare request path (e.g. `permit_join`,
    `group/simulate/recall`); a `bridge/request/` prefix (with or without
    the base topic) is stripped, so any form works.

    Payload sources: -F key=value pairs, --data JSON object, --data-file
    (file or '-'), or none for an empty object. A transaction id is added
    automatically and z2m's `status: error` responses abort with the error.
    """
    if fields and (data_raw or data_file):
        _abort("use either -F key=value fields or --data/--data-file, not both")
    payload: dict = {}
    if data_raw is not None:
        payload = _parse_json_obj(data_raw, "--data")
    elif data_file is not None:
        if data_file == "-":
            raw = click.get_text_stream("stdin").read()
        else:
            try:
                raw = Path(data_file).read_text(encoding="utf-8")
            except OSError as exc:
                _abort(f"cannot read --data-file {data_file!r}: {exc}")
        payload = _parse_json_obj(raw, "--data-file")
    elif fields:
        payload = _parse_kv_fields(fields)
    with make_client(ctx) as c:
        try:
            emit(ctx, bridge_core.raw_request(c, path, payload, timeout=timeout))
        except (MqttError, ValueError) as exc:
            _abort(str(exc))


# ──────────────────────────────────────────────────────── devices


@cli.group()
def device():
    """Device list / show / rename / remove / interview / configure / set / get."""


@device.command("list")
@click.option("--full", is_flag=True, help="Include the full raw device records")
@click.pass_context
def device_list(ctx, full):
    """List all paired devices."""
    with make_client(ctx) as c:
        rows = devices_core.list_devices(c)
    if full:
        emit(ctx, rows)
        return
    emit(ctx, devices_core.summarize(rows))


@device.command("find")
@click.option("--like", help="Case-insensitive substring on friendly_name or IEEE address.")
@click.option("--manufacturer", help="Match the device's manufacturer field (substring).")
@click.option("--model", help="Match the definition model (substring).")
@click.option("--vendor", help="Match the definition vendor (substring).")
@click.option("--type", "type_", help="Match the Zigbee type, e.g. EndDevice / Router.")
@click.option("--power", help="Match power_source, e.g. battery / mains.")
@click.option(
    "--capability",
    help="Match an exposes property, e.g. brightness, color_temp, occupancy.",
)
@click.option(
    "--supported/--unsupported",
    "supported",
    default=None,
    help="Filter by converter support.",
)
@click.option(
    "--disabled/--enabled",
    "disabled",
    default=None,
    help="Filter by the disabled flag.",
)
@click.pass_context
def device_find(
    ctx, like, manufacturer, model, vendor, type_, power, capability, supported, disabled
):
    """Search the paired-device inventory by name / model / power / capability.

    All filters combine and are local reads of the retained bridge/devices
    payload — no round trip, works against sleeping devices.

    Example: device find --power battery --capability temperature
    """
    with make_client(ctx) as c:
        found = devices_core.search_devices(
            devices_core.list_devices(c),
            like=like,
            manufacturer=manufacturer,
            model=model,
            vendor=vendor,
            type_=type_,
            power=power,
            capability=capability,
            supported=supported,
            disabled=disabled,
        )
    if not found:
        if ctx.obj.get("as_json"):
            emit(ctx, [])
            return
        click.echo("No devices match the given filters.")
        return
    emit(ctx, devices_core.summarize(found))


@device.command("identify")
@click.argument("ident")
@click.option(
    "--duration",
    type=float,
    default=None,
    help="Seconds the device flashes (some devices cap it, e.g. 5).",
)
@click.pass_context
def device_identify(ctx, ident, duration):
    """Trigger the Identify effect (device flashes) so you can find it physically.

    Publishes {"identify": {...}} to <base>/<name>/set — only devices that
    implement the Identify cluster (most bulbs, some sensors) react.
    """
    with make_client(ctx) as c:
        dev = devices_core.show(c, ident)
        if not dev:
            _abort(f"no device matching {ident!r}")
        emit(
            ctx,
            devices_core.identify(c, dev.get("friendly_name") or ident, duration=duration),
        )


def _light_emit(ctx: click.Context, ident: str, payload: dict) -> None:
    """Resolve an ident (friendly name or IEEE) and publish a light payload.

    Shared by the lighting convenience commands; aborts with exit 1 when the
    device is unknown instead of publishing to a nonexistent topic.
    """
    with make_client(ctx) as c:
        dev = devices_core.show(c, ident)
        if not dev:
            _abort(f"no device matching {ident!r}")
            return
        emit(ctx, devices_core.set_light(c, dev.get("friendly_name") or ident, payload))


@device.command("ping")
@click.argument("ident")
@click.option(
    "--timeout",
    default=15.0,
    type=float,
    show_default=True,
    help="Seconds to wait for the bridge's ping response.",
)
@click.pass_context
def device_ping(ctx, ident, timeout):
    """Check whether a device is alive (bridge round trip, not a retained flag).

    IDENT is a friendly name or IEEE address. z2m asks the device for a read
    on its basic cluster and reports whether it answered. A sleeping battery
    device will time out even when healthy — use `device availability` for
    the last published flag instead. Exits 1 when the device does not answer.
    """
    with make_client(ctx) as c:
        dev = devices_core.show(c, ident)
        if not dev:
            _abort(f"no device matching {ident!r}")
            return
        name = dev.get("friendly_name") or ident
        ieee = dev.get("ieee_address")
        try:
            resp = devices_core.ping(c, name, timeout=timeout)
            resp["friendly_name"] = name
            resp["ieee_address"] = ieee
            resp["rc"] = 0 if resp["successful"] else 1
        except Exception as exc:
            resp = {
                "friendly_name": name,
                "ieee_address": ieee,
                "successful": False,
                "status": "error",
                "error": str(exc),
                "rc": 1,
            }
        emit(ctx, resp)
        if not resp["successful"]:
            ctx.exit(1)


@device.command("on")
@click.argument("ident")
@click.option("--transition", type=float, default=None, help="Seconds to fade in.")
@click.pass_context
def device_on(ctx, ident, transition):
    """Turn a light on (publishes {"state": "ON"} to <base>/<name>/set).

    IDENT is a friendly name or IEEE address. Only devices exposing the
    light/brightness feature react — check `device exposes <name> --settable`.
    """
    try:
        payload = devices_core.light_payload(state="ON", transition=transition)
    except ValueError as exc:
        _abort(str(exc))
        return
    _light_emit(ctx, ident, payload)


@device.command("off")
@click.argument("ident")
@click.option("--transition", type=float, default=None, help="Seconds to fade out.")
@click.pass_context
def device_off(ctx, ident, transition):
    """Turn a light off (publishes {"state": "OFF"} to <base>/<name>/set)."""
    try:
        payload = devices_core.light_payload(state="OFF", transition=transition)
    except ValueError as exc:
        _abort(str(exc))
        return
    _light_emit(ctx, ident, payload)


@device.command("toggle")
@click.argument("ident")
@click.pass_context
def device_toggle(ctx, ident):
    """Flip a light between on and off (publishes {"state": "TOGGLE"})."""
    try:
        payload = devices_core.light_payload(state="TOGGLE")
    except ValueError as exc:
        _abort(str(exc))
        return
    _light_emit(ctx, ident, payload)


@device.command("brightness")
@click.argument("ident")
@click.argument("level", type=int)
@click.option("--transition", type=float, default=None, help="Seconds to fade to the level.")
@click.pass_context
def device_brightness(ctx, ident, level, transition):
    """Set a light's brightness (0-254, the standard Zigbee range)."""
    try:
        payload = devices_core.light_payload(brightness=level, transition=transition)
    except ValueError as exc:
        _abort(str(exc))
        return
    _light_emit(ctx, ident, payload)


@device.command("color")
@click.argument("ident")
@click.argument("color")
@click.option("--transition", type=float, default=None, help="Seconds to fade to the color.")
@click.pass_context
def device_color(ctx, ident, color, transition):
    """Set a light's color: named (red), hex (#ff8800) or '255,136,0'."""
    try:
        payload = devices_core.light_payload(color=color, transition=transition)
    except ValueError as exc:
        _abort(str(exc))
        return
    _light_emit(ctx, ident, payload)


@device.command("color-temp")
@click.argument("ident")
@click.argument("mireds", type=int)
@click.option(
    "--kelvin", is_flag=True, default=False, help="Interpret the value as Kelvin, not mireds."
)
@click.option("--transition", type=float, default=None, help="Seconds to fade.")
@click.pass_context
def device_color_temp(ctx, ident, mireds, kelvin, transition):
    """Set a light's colour temperature in mireds (150-500; lower = cooler).

    With --kelvin the value is read in Kelvin (1000-20000) and converted.
    """
    try:
        payload = devices_core.light_payload(
            color_temp=mireds, kelvin=kelvin, transition=transition
        )
    except ValueError as exc:
        _abort(str(exc))
        return
    _light_emit(ctx, ident, payload)


# ── cover (window-covering) convenience commands (v0.15.0) ───────────────


@device.command("open")
@click.argument("ident")
@click.pass_context
def device_open(ctx, ident):
    """Fully open a cover (publishes {"state": "OPEN"} to <base>/<name>/set).

    IDENT is a friendly name or IEEE address. Only devices exposing the cover
    feature react — check `device exposes <name> --settable`. Values never
    reach an unknown device: a bad name aborts, and there is no position to
    validate here so the payload is always well-formed.
    """
    try:
        payload = devices_core.cover_payload(action="OPEN")
    except ValueError as exc:
        _abort(str(exc))
        return
    _light_emit(ctx, ident, payload)


@device.command("close")
@click.argument("ident")
@click.pass_context
def device_close(ctx, ident):
    """Fully close a cover (publishes {"state": "CLOSE"} to <base>/<name>/set)."""
    try:
        payload = devices_core.cover_payload(action="CLOSE")
    except ValueError as exc:
        _abort(str(exc))
        return
    _light_emit(ctx, ident, payload)


@device.command("stop")
@click.argument("ident")
@click.pass_context
def device_stop(ctx, ident):
    """Halt a moving cover (publishes {"state": "STOP"} to <base>/<name>/set)."""
    try:
        payload = devices_core.cover_payload(action="STOP")
    except ValueError as exc:
        _abort(str(exc))
        return
    _light_emit(ctx, ident, payload)


@device.command("position")
@click.argument("ident")
@click.argument("pct", type=int)
@click.pass_context
def device_position(ctx, ident, pct):
    """Set a cover's position (0-100; 0 = fully closed, 100 = fully open)."""
    try:
        payload = devices_core.cover_payload(position=pct)
    except ValueError as exc:
        _abort(str(exc))
        return
    _light_emit(ctx, ident, payload)


@device.command("tilt")
@click.argument("ident")
@click.argument("pct", type=int)
@click.pass_context
def device_tilt(ctx, ident, pct):
    """Set a cover's tilt angle (0-100, published as tilt_position).

    Only covers with slats (blinds, shutters) accept tilt; check
    `device exposes <name> --settable` for `tilt_position`.
    """
    try:
        payload = devices_core.cover_payload(tilt=pct)
    except ValueError as exc:
        _abort(str(exc))
        return
    _light_emit(ctx, ident, payload)


# ── climate (thermostat) convenience commands (v0.21.0) ──────────────────


def _climate_emit(ctx: click.Context, ident: str, payload: dict) -> None:
    """Resolve an ident (friendly name or IEEE) and publish a climate payload.

    Shared by the thermostat convenience commands; aborts with exit 1 when the
    device is unknown instead of publishing to a nonexistent topic.
    """
    with make_client(ctx) as c:
        dev = devices_core.show(c, ident)
        if not dev:
            _abort(f"no device matching {ident!r}")
            return
        emit(ctx, devices_core.set_climate(c, dev.get("friendly_name") or ident, payload))


@device.command("setpoint")
@click.argument("ident")
@click.argument("celsius", type=float)
@click.option(
    "--cool",
    is_flag=True,
    default=False,
    help="Set the cooling setpoint (occupied_cooling_setpoint) instead of heating.",
)
@click.pass_context
def device_setpoint(ctx, ident, celsius, cool):
    """Set a thermostat's setpoint in °C.

    Publishes {"current_heating_setpoint": C} (or occupied_cooling_setpoint
    with --cool) to <base>/<name>/set. The thermostat's own min/max bounds are
    enforced by z2m; check them with `device climate IDENT`.
    """
    try:
        payload = devices_core.climate_payload(setpoint=celsius, cooling=cool)
    except ValueError as exc:
        _abort(str(exc))
        return
    _climate_emit(ctx, ident, payload)


@device.command("system-mode")
@click.argument("ident")
@click.argument("mode")
@click.pass_context
def device_system_mode(ctx, ident, mode):
    """Set a thermostat's system mode (off/auto/heat/cool/dry/fan/sleep/...).

    MODE is matched case-insensitively against z2m's system_mode enum — check
    which modes your thermostat exposes with `device exposes IDENT`.
    """
    try:
        payload = devices_core.climate_payload(system_mode=mode)
    except ValueError as exc:
        _abort(str(exc))
        return
    _climate_emit(ctx, ident, payload)


@device.command("fan-mode")
@click.argument("ident")
@click.argument("mode")
@click.pass_context
def device_fan_mode(ctx, ident, mode):
    """Set a thermostat/fan device's fan mode (off/on/auto/low/medium/high/smart).

    MODE is matched case-insensitively against z2m's fan_mode enum.
    """
    try:
        payload = devices_core.climate_payload(fan_mode=mode)
    except ValueError as exc:
        _abort(str(exc))
        return
    _climate_emit(ctx, ident, payload)


@device.command("preset")
@click.argument("ident")
@click.argument("name")
@click.pass_context
def device_preset(ctx, ident, name):
    """Activate one of a thermostat's presets (eco/comfort/away/boost/...).

    Presets are device-specific and pass through unvalidated — check the list
    with `device exposes IDENT`; z2m rejects unknown preset names itself.
    """
    try:
        payload = devices_core.climate_payload(preset=name)
    except ValueError as exc:
        _abort(str(exc))
        return
    _climate_emit(ctx, ident, payload)


@device.command("climate")
@click.argument("friendly_name")
@click.option(
    "--timeout",
    default=3.0,
    type=float,
    help="Seconds to wait for the retained payload (default 3)",
)
@click.pass_context
def device_climate(ctx, friendly_name, timeout):
    """Read a thermostat's climate state (temperature, setpoints, modes).

    One-shot read of the climate-relevant slice of the retained state topic —
    local temperature, heating/cooling setpoints and bounds, system/fan mode,
    preset and PI demand. Empty output means the device exposes no climate
    surfaces (check `device exposes IDENT`) or was never seen.
    """
    with make_client(ctx) as c:
        data = devices_core.read_climate(c, friendly_name, timeout=timeout)
        emit(ctx, data)
        if not data and not ctx.obj.get("as_json"):
            click.echo(
                "no climate surfaces found in the retained state — check "
                "`device exposes` for the device, or its last-seen time"
            )


@device.command("ieee")
@click.pass_context
@click.argument("ident")
def device_ieee_cmd(ctx, ident):
    """Get the IEEE address for a friendly name or vice versa."""
    with make_client(ctx) as c:
        dev = devices_core.show(c, ident)

        if not dev:
            _abort(f"Device {ident} not found")
        emit(
            ctx,
            {"ieee_address": dev.get("ieee_address"), "friendly_name": dev.get("friendly_name")},
        )


@device.command("show")
@click.argument("ident")
@click.pass_context
def device_show(ctx, ident):
    """Show full record for one device (IEEE address or friendly_name)."""
    with make_client(ctx) as c:
        d = devices_core.show(c, ident)
    if not d:
        _abort(f"no device matching {ident!r}")
    emit(ctx, d)


@device.command("rename")
@click.argument("from_name")
@click.argument("to_name")
@click.option(
    "--no-ha-rename", is_flag=True, help="Don't also rename the HA entities (default: do)."
)
@click.pass_context
def device_rename(ctx, from_name, to_name, no_ha_rename):
    """Rename a device by its friendly name or IEEE address."""
    with make_client(ctx) as c:
        try:
            emit(
                ctx,
                devices_core.rename(
                    c, from_=from_name, to=to_name, homeassistant_rename=not no_ha_rename
                ),
            )
        except MqttError as exc:
            _abort(str(exc))


@device.command("remove")
@click.argument("id_or_name")
@click.option(
    "--force", is_flag=True, help="Skip network-level removal (device already physically gone)."
)
@click.option("--block", is_flag=True, help="Add the device to the block-list so it can't rejoin.")
@click.confirmation_option(prompt="Really remove this device from the network?")
@click.pass_context
def device_remove(ctx, id_or_name, force, block):
    """Remove a device from the bridge."""
    with make_client(ctx) as c:
        emit(ctx, devices_core.remove(c, id_or_name, force=force, block=block))


@device.command("configure")
@click.argument("id_or_name")
@click.pass_context
def device_configure(ctx, id_or_name):
    """Configure a device's endpoints."""
    with make_client(ctx) as c:
        emit(ctx, devices_core.configure(c, id_or_name))


@device.command("interview")
@click.argument("id_or_name")
@click.pass_context
def device_interview(ctx, id_or_name):
    """Force a device interview."""
    with make_client(ctx) as c:
        emit(ctx, devices_core.interview(c, id_or_name))


@device.command("options")
@click.argument("id_or_name")
@click.argument("options_json")
@click.pass_context
def device_options(ctx, id_or_name, options_json):
    """Patch per-device options. e.g. '{"debounce":1, "debounce_ignore":["last_seen"]}'."""
    try:
        payload = json.loads(options_json)
    except json.JSONDecodeError as e:
        _abort(f"options_json is not valid JSON: {e}")
        return
    with make_client(ctx) as c:
        emit(ctx, devices_core.options(c, id_or_name, payload))


@device.command("set")
@click.argument("friendly_name")
@click.argument("fields", nargs=-1)
@click.pass_context
def device_set(ctx, friendly_name, fields):
    """Publish to <base>/<friendly_name>/set. Pass key=value pairs.

    Example: device set 'Lounge Lamp' state=ON brightness=128 color_temp=370
    """
    payload = _parse_kv_fields(fields)
    with make_client(ctx) as c:
        rc = devices_core.set_value(c, friendly_name, payload)
    emit(ctx, {"friendly_name": friendly_name, "published": payload, "rc": rc})


@device.command("get")
@click.argument("friendly_name")
@click.argument("keys", nargs=-1)
@click.pass_context
def device_get(ctx, friendly_name, keys):
    """Ask the device to publish state for the listed keys."""
    if not keys:
        _abort("provide at least one key (e.g. state, brightness)")
    with make_client(ctx) as c:
        rc = devices_core.get_value(c, friendly_name, list(keys))
    emit(ctx, {"friendly_name": friendly_name, "asked_for": list(keys), "rc": rc})


@device.command("watch")
@click.argument("friendly_name")
@click.option("--duration", default=10.0, type=float)
@click.pass_context
def device_watch(ctx, friendly_name, duration):
    """Watch events for a specific device."""
    with make_client(ctx) as c:
        emit(ctx, devices_core.watch_device(c, friendly_name, duration=duration))


@device.command("state")
@click.argument("friendly_name")
@click.option(
    "--timeout",
    default=3.0,
    type=float,
    help="Seconds to wait for the retained payload (default 3)",
)
@click.pass_context
def device_state(ctx, friendly_name, timeout):
    """Read the device's last retained state payload (one-shot)."""
    with make_client(ctx) as c:
        emit(ctx, devices_core.read_state(c, friendly_name, timeout=timeout))


@device.command("stale")
@click.option(
    "--threshold",
    "threshold_minutes",
    default=60,
    type=int,
    show_default=True,
    help="Minimum minutes since last_seen to include",
)
@click.option(
    "--no-routers",
    is_flag=True,
    default=False,
    help="Skip mains-powered routers (focus on battery devices)",
)
@click.option(
    "--no-end-devices",
    is_flag=True,
    default=False,
    help="Skip end devices (e.g. only check infrastructure)",
)
@click.pass_context
def device_stale(ctx, threshold_minutes, no_routers, no_end_devices):
    """Rank devices by how long they've been silent (last_seen)."""
    with make_client(ctx) as c:
        emit(
            ctx,
            devices_core.find_stale(
                c,
                threshold_minutes=threshold_minutes,
                include_routers=not no_routers,
                include_end_devices=not no_end_devices,
            ),
        )


@device.command("battery")
@click.option(
    "--below",
    default=20.0,
    type=float,
    show_default=True,
    help="Percent under which a device counts as low",
)
@click.option(
    "--low-only",
    is_flag=True,
    default=False,
    help="Only show devices that are low or unknown",
)
@click.option(
    "--duration",
    default=2.0,
    type=float,
    show_default=True,
    help="Seconds to collect retained device states",
)
@click.pass_context
def device_battery(ctx, below, low_only, duration):
    """Battery audit across the network (percent, low flag, voltage).

    One wildcard subscription reads every retained device state and joins it
    onto the bridge inventory — no per-device round trip. Rows are sorted
    worst-first: the top row is the device that needs a fresh cell. Battery
    devices that never published state (sleeping sensors) show as
    ``unknown``; mains-powered devices are dropped.
    """
    with make_client(ctx) as c:
        emit(
            ctx,
            devices_core.battery_sweep(
                c,
                duration=duration,
                below=below,
                low_only=low_only,
            ),
        )


@device.command("generate-converter")
@click.argument("ident")
@click.option(
    "--output",
    "-o",
    "output_path",
    default=None,
    type=click.Path(dir_okay=False, writable=True),
    help="Write the generated .js to this path (else print to stdout)",
)
@click.option("--overwrite", is_flag=True, default=False, help="Replace --output if it exists")
@click.pass_context
def device_generate_converter(ctx, ident, output_path, overwrite):
    """Ask z2m to emit a starter external-converter .js for IDENT.

    IDENT is a friendly_name or ieee_address. Pair with `converter add`
    to drop the generated file into z2m's external_converters/.
    """
    import os

    with make_client(ctx) as c:
        resp = devices_core.generate_external_definition(c, ident)
    source = resp.get("source") if isinstance(resp, dict) else None
    if not source:
        emit(ctx, resp)
        return
    if output_path:
        if os.path.exists(output_path) and not overwrite:
            _abort(f"{output_path} already exists (--overwrite to replace)")
        with open(output_path, "w", encoding="utf-8") as fh:
            fh.write(source)
        emit(
            ctx,
            {
                "saved": output_path,
                "bytes": len(source.encode("utf-8")),
                "model": resp.get("model"),
            },
        )
    else:
        click.echo(source)


@device.command("configure-reporting")
@click.argument("ident")
@click.option(
    "--cluster",
    required=True,
    help="zigbee-herdsman cluster name, e.g. genOnOff, msTemperatureMeasurement",
)
@click.option(
    "--attribute",
    required=True,
    help="Attribute id within the cluster (e.g. measuredValue, batteryPercentageRemaining)",
)
@click.option(
    "--min", "min_interval", type=int, required=True, help="Minimum seconds between reports"
)
@click.option(
    "--max",
    "max_interval",
    type=int,
    required=True,
    help="Maximum seconds between reports (0 to disable)",
)
@click.option(
    "--change",
    "reportable_change",
    type=float,
    default=None,
    help="Reportable change in native units (omit for boolean attrs)",
)
@click.option(
    "--endpoint",
    type=int,
    default=None,
    help="Endpoint id (default lets z2m pick based on cluster)",
)
@click.pass_context
def device_configure_reporting(
    ctx, ident, cluster, attribute, min_interval, max_interval, reportable_change, endpoint
):
    """Manually configure attribute reporting on a device endpoint."""
    with make_client(ctx) as c:
        emit(
            ctx,
            devices_core.configure_reporting(
                c,
                id_=ident,
                cluster=cluster,
                attribute=attribute,
                minimum_report_interval=min_interval,
                maximum_report_interval=max_interval,
                reportable_change=reportable_change,
                endpoint=endpoint,
            ),
        )


@device.command("bind")
@click.argument("from_")
@click.argument("to")
@click.option(
    "--cluster",
    "clusters",
    multiple=True,
    help="Cluster to bind (repeatable). Omit to let z2m bind every common cluster",
)
@click.pass_context
def device_bind(ctx, from_, to, clusters):
    """Bind FROM endpoint to TO endpoint (or to a group).

    FROM / TO are friendly_name or ieee_address, optionally with `/N`
    suffix for endpoint id. TO may be a group friendly_name.
    """
    with make_client(ctx) as c:
        emit(
            ctx,
            bindings_core.bind(
                c,
                from_=from_,
                to=to,
                clusters=list(clusters) if clusters else None,
            ),
        )


@device.command("unbind")
@click.argument("from_")
@click.argument("to")
@click.option(
    "--cluster",
    "clusters",
    multiple=True,
    help="Cluster to unbind (repeatable). Omit to remove every common cluster",
)
@click.pass_context
def device_unbind(ctx, from_, to, clusters):
    """Remove the binding FROM ⇒ TO."""
    with make_client(ctx) as c:
        emit(
            ctx,
            bindings_core.unbind(
                c,
                from_=from_,
                to=to,
                clusters=list(clusters) if clusters else None,
            ),
        )


@device.command("bindings")
@click.argument("ident", required=False, default=None)
@click.pass_context
def device_bindings(ctx, ident):
    """List bindings (all devices, or just IDENT if given).

    Computed locally from the retained `bridge/devices` payload — no
    extra round trip. Each row gives source endpoint, cluster, and the
    target endpoint or group.
    """
    with make_client(ctx) as c:
        emit(ctx, bindings_core.list_bindings(c, device_ident=ident))


@device.command("disable")
@click.argument("id_or_name")
@click.pass_context
def device_disable(ctx, id_or_name):
    """Disable a device (stops polling and publishing)."""
    with make_client(ctx) as c:
        emit(ctx, devices_core.disable(c, id_or_name))


@device.command("enable")
@click.argument("id_or_name")
@click.pass_context
def device_enable(ctx, id_or_name):
    """Re-enable a previously disabled device."""
    with make_client(ctx) as c:
        emit(ctx, devices_core.enable(c, id_or_name))


@device.command("last-seen")
@click.argument("id_or_name")
@click.pass_context
def device_last_seen(ctx, id_or_name):
    """Show when a device was last seen and minutes since."""
    with make_client(ctx) as c:
        emit(ctx, devices_core.last_seen(c, id_or_name))


@device.command("exposes")
@click.argument("ident")
@click.option(
    "--settable",
    is_flag=True,
    default=False,
    help="Only properties you can write with `device set` (access bit 2).",
)
@click.pass_context
def device_exposes(ctx, ident, settable):
    """List the properties a device exposes (types, units, ranges, access).

    Read locally from the retained device inventory — no round trip, and it
    works on a sleeping battery device. Use it before `device set` to find the
    exact property names and valid values.
    """
    with make_client(ctx) as c:
        rows = devices_core.exposes(c, ident, settable_only=settable)
    if not rows:
        _abort(f"no exposed properties for {ident!r} (unknown device or no definition)")
    emit(ctx, rows)


@device.command("clusters")
@click.argument("ident")
@click.option(
    "--direction",
    type=click.Choice(list(devices_core.CLUSTER_DIRECTIONS)),
    default="all",
    show_default=True,
    help="input = clusters you can read/write, output = clusters you can bind away.",
)
@click.option("--endpoint", default=None, help="Only this endpoint id.")
@click.pass_context
def device_clusters(ctx, ident, direction, endpoint):
    """List a device's endpoints and their Zigbee clusters.

    Read locally from the retained device inventory — no round trip, works on
    a sleeping battery device. Use it to find the cluster names `device read`,
    `device write` and `device configure-reporting` accept, and to spot output
    clusters that are not bound yet (`bound` column) before `device bind`.
    """
    with make_client(ctx) as c:
        rows = devices_core.clusters(c, ident, direction=direction, endpoint=endpoint)
    if not rows:
        _abort(
            f"no clusters for {ident!r} "
            "(unknown device, endpoint filter too narrow, or never interviewed)"
        )
    emit(ctx, rows)


@device.command("endpoints")
@click.argument("ident")
@click.pass_context
def device_endpoints(ctx, ident):
    """Summarise a device's endpoints (cluster / binding / report / scene counts).

    The orientation view for multi-gang switches and multi-outlet plugs: it
    tells you which `--endpoint` to pass to `device read`, `device write` or
    `scene store` before drilling in with `device clusters`.
    """
    with make_client(ctx) as c:
        rows = devices_core.endpoint_summary(c, ident)
    if not rows:
        _abort(f"no endpoints for {ident!r} (unknown device or never interviewed)")
    emit(ctx, rows)


@device.command("reportings")
@click.argument("ident", required=False, default=None)
@click.option("--endpoint", default=None, help="Only this endpoint id.")
@click.pass_context
def device_reportings(ctx, ident, endpoint):
    """List configured attribute reports (all devices, or just IDENT).

    The read-back for `device configure-reporting`: the bridge response only
    confirms the request was accepted, this shows what z2m actually recorded.
    Computed locally from the retained `bridge/devices` payload.
    """
    with make_client(ctx) as c:
        emit(ctx, devices_core.reportings(c, device_ident=ident, endpoint=endpoint))


@device.command("availability")
@click.argument("friendly_name")
@click.option(
    "--timeout",
    default=3.0,
    type=float,
    show_default=True,
    help="Seconds to wait for the retained payload.",
)
@click.pass_context
def device_availability(ctx, friendly_name, timeout):
    """Read a device's retained availability (online / offline)."""
    with make_client(ctx) as c:
        emit(ctx, devices_core.read_availability(c, friendly_name, timeout=timeout))


@device.command("availability-sweep")
@click.option(
    "--duration",
    default=2.0,
    type=float,
    show_default=True,
    help="Seconds to collect retained availability messages.",
)
@click.option("--offline-only", is_flag=True, default=False, help="Only show offline devices.")
@click.pass_context
def device_availability_sweep(ctx, duration, offline_only):
    """Availability for every device in one pass (offline-first)."""
    with make_client(ctx) as c:
        emit(
            ctx,
            devices_core.availability_sweep(c, duration=duration, offline_only=offline_only),
        )


@device.command("read")
@click.argument("ident")
@click.option("--cluster", required=True, help="Cluster name or numeric id, e.g. genBasic / 0x0000")
@click.option(
    "--attribute",
    "attributes",
    multiple=True,
    required=True,
    help="Attribute to read (repeatable), e.g. zclVersion",
)
@click.option("--endpoint", default=None, help="Endpoint id (default: the device's first).")
@click.option(
    "--manufacturer-code",
    type=int,
    default=None,
    help="Manufacturer code for manufacturer-specific attributes.",
)
@click.option(
    "--option",
    "options",
    multiple=True,
    help="Extra ZCL option as key=value (repeatable).",
)
@click.pass_context
def device_read(ctx, ident, cluster, attributes, endpoint, manufacturer_code, options):
    """Read raw cluster attributes not covered by the device's exposes block.

    Fire-and-forget: the answer arrives asynchronously on the device's state
    topic, so follow with `device state IDENT` (or run `device watch IDENT`).
    """
    opts = _parse_kv_fields(options) if options else None
    _preflight_attributes(ident, cluster, attributes=list(attributes))
    try:
        with make_client(ctx) as c:
            emit(
                ctx,
                attributes_core.read(
                    c,
                    ident,
                    cluster,
                    list(attributes),
                    endpoint=endpoint,
                    options=opts,
                    manufacturer_code=manufacturer_code,
                ),
            )
    except ValueError as exc:
        _abort(str(exc))


@device.command("write")
@click.argument("ident")
@click.argument("fields", nargs=-1)
@click.option("--cluster", required=True, help="Cluster name or numeric id, e.g. genOnOff / 0x0006")
@click.option("--endpoint", default=None, help="Endpoint id (default: the device's first).")
@click.option(
    "--manufacturer-code",
    type=int,
    default=None,
    help="Manufacturer code for manufacturer-specific attributes.",
)
@click.option(
    "--option",
    "options",
    multiple=True,
    help="Extra ZCL option as key=value (repeatable).",
)
@click.pass_context
def device_write(ctx, ident, fields, cluster, endpoint, manufacturer_code, options):
    """Write raw cluster attributes. Pass attribute=value pairs.

    Example: device write 'Lounge Lamp' --cluster genOnOff onOff=1
    """
    payload = _parse_kv_fields(fields)
    opts = _parse_kv_fields(options) if options else None
    _preflight_attributes(ident, cluster, payload=payload)
    try:
        with make_client(ctx) as c:
            emit(
                ctx,
                attributes_core.write(
                    c,
                    ident,
                    cluster,
                    payload,
                    endpoint=endpoint,
                    options=opts,
                    manufacturer_code=manufacturer_code,
                ),
            )
    except ValueError as exc:
        _abort(str(exc))


# ──────────────────────────────────────────────────────── groups


@cli.group()
def group():
    """Zigbee groups — list / membership / lighting groupcasts / scenes etc.

    Mutations are bridge requests; `group on/off/toggle/brightness/color/
    color-temp` and `group set/get/state` are Zigbee groupcasts to
    `<base>/<group>/set` — one radio frame for every bulb in the room.
    """


@group.command("list")
@click.pass_context
def group_list(ctx):
    """List all Zigbee groups."""
    with make_client(ctx) as c:
        emit(ctx, groups_core.list_groups(c))


@group.command("members")
@click.argument("group_name")
@click.pass_context
def group_members(ctx, group_name):
    """List the members of a group."""
    with make_client(ctx) as c:
        emit(ctx, groups_core.list_members(c, group_name))


@group.command("add")
@click.argument("friendly_name")
@click.option(
    "--id", "id_", type=int, default=None, help="Specific group id (default: auto-assign)"
)
@click.pass_context
def group_add(ctx, friendly_name, id_):
    """Create a new Zigbee group."""
    with make_client(ctx) as c:
        emit(ctx, groups_core.add(c, friendly_name, id_=id_))


@group.command("remove")
@click.argument("id_or_name")
@click.option("--force", is_flag=True)
@click.confirmation_option(prompt="Remove this group?")
@click.pass_context
def group_remove(ctx, id_or_name, force):
    """Remove a Zigbee group."""
    with make_client(ctx) as c:
        emit(ctx, groups_core.remove(c, id_or_name, force=force))


@group.command("rename")
@click.argument("from_name")
@click.argument("to_name")
@click.pass_context
def group_rename(ctx, from_name, to_name):
    """Rename a Zigbee group."""
    with make_client(ctx) as c:
        emit(ctx, groups_core.rename(c, from_name, to_name))


@group.command("add-member")
@click.argument("group_name")
@click.argument("device_name")
@click.pass_context
def group_add_member(ctx, group_name, device_name):
    """Add a device to a group."""
    with make_client(ctx) as c:
        emit(ctx, groups_core.add_member(c, group_name, device_name))


@group.command("remove-member")
@click.argument("group_name")
@click.argument("device_name")
@click.option("--skip-disable-reporting", is_flag=True)
@click.pass_context
def group_remove_member(ctx, group_name, device_name, skip_disable_reporting):
    """Remove a device from a group."""
    with make_client(ctx) as c:
        emit(
            ctx,
            groups_core.remove_member(
                c,
                group_name,
                device_name,
                skip_disable_reporting=skip_disable_reporting,
            ),
        )


@group.command("remove-all")
@click.argument("group_name")
@click.confirmation_option(prompt="Remove ALL members from the group?")
@click.pass_context
def group_remove_all(ctx, group_name):
    """Remove all devices from a group."""
    with make_client(ctx) as c:
        emit(ctx, groups_core.remove_all_members(c, group_name))


@group.command("options")
@click.argument("group_name")
@click.argument("options_json")
@click.pass_context
def group_options(ctx, group_name, options_json):
    """Set group-level options (transition / retain / off_state).

    OPTIONS_JSON is a JSON object, e.g. '{"transition": 1.5, "retain": true}'.
    """
    try:
        opts = json.loads(options_json)
    except json.JSONDecodeError as exc:
        _abort(f"--options must be a JSON object: {exc}")
    if not isinstance(opts, dict):
        _abort("options must be a JSON object")
    with make_client(ctx) as c:
        emit(ctx, groups_core.options(c, group_name, opts))


@group.command("set")
@click.argument("group_name")
@click.argument("fields", nargs=-1)
@click.pass_context
def group_set(ctx, group_name, fields):
    """Command every member of a group at once (single Zigbee groupcast).

    Example: group set kitchen-lights state=ON brightness=200 transition=2
    """
    payload = _parse_kv_fields(fields)
    with make_client(ctx) as c:
        rc = groups_core.set_state(c, group_name, payload)
    emit(ctx, {"group": group_name, "published": payload, "rc": rc})


@group.command("get")
@click.argument("group_name")
@click.argument("keys", nargs=-1)
@click.pass_context
def group_get(ctx, group_name, keys):
    """Ask a group to republish state for the listed keys."""
    if not keys:
        _abort("provide at least one key (e.g. state, brightness)")
    with make_client(ctx) as c:
        rc = groups_core.get_state(c, group_name, list(keys))
    emit(ctx, {"group": group_name, "asked_for": list(keys), "rc": rc})


@group.command("state")
@click.argument("group_name")
@click.option(
    "--timeout",
    default=3.0,
    type=float,
    show_default=True,
    help="Seconds to wait for the retained payload.",
)
@click.pass_context
def group_state(ctx, group_name, timeout):
    """Read the group's last retained state payload (one-shot)."""
    with make_client(ctx) as c:
        emit(ctx, groups_core.read_state(c, group_name, timeout=timeout))


# ─── group lighting convenience layer (mirrors the device commands) ─────────


def _group_light_emit(ctx: click.Context, group_name: str, payload: dict) -> None:
    """Resolve a group and single-groupcast a light payload.

    Shared by the group lighting convenience commands; aborts with exit 1 when
    the group is unknown instead of publishing to a (possibly device-named)
    topic.
    """
    with make_client(ctx) as c:
        try:
            emit(ctx, groups_core.set_group_light(c, group_name, payload))
        except ValueError as exc:
            _abort(str(exc))


@group.command("on")
@click.argument("group_name")
@click.option("--transition", type=float, default=None, help="Seconds to fade in.")
@click.pass_context
def group_on(ctx, group_name, transition):
    """Turn every light in GROUP_NAME on with one Zigbee groupcast.

    GROUP_NAME is the group's friendly_name or numeric id (matched against the
    retained bridge/groups inventory). Only the group's light members react —
    check membership with `group members GROUP_NAME`. Values are validated
    BEFORE any MQTT connection; an unknown group aborts without publishing.
    """
    try:
        payload = devices_core.light_payload(state="ON", transition=transition)
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_light_emit(ctx, group_name, payload)


@group.command("off")
@click.argument("group_name")
@click.option("--transition", type=float, default=None, help="Seconds to fade out.")
@click.pass_context
def group_off(ctx, group_name, transition):
    """Turn every light in GROUP_NAME off with one Zigbee groupcast."""
    try:
        payload = devices_core.light_payload(state="OFF", transition=transition)
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_light_emit(ctx, group_name, payload)


@group.command("toggle")
@click.argument("group_name")
@click.pass_context
def group_toggle(ctx, group_name):
    """Flip every light in GROUP_NAME (publishes {"state": "TOGGLE"})."""
    try:
        payload = devices_core.light_payload(state="TOGGLE")
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_light_emit(ctx, group_name, payload)


@group.command("brightness")
@click.argument("group_name")
@click.argument("level", type=int)
@click.option("--transition", type=float, default=None, help="Seconds to fade to the level.")
@click.pass_context
def group_brightness(ctx, group_name, level, transition):
    """Set every light's brightness in GROUP_NAME (0-254, standard Zigbee)."""
    try:
        payload = devices_core.light_payload(brightness=level, transition=transition)
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_light_emit(ctx, group_name, payload)


@group.command("color")
@click.argument("group_name")
@click.argument("color")
@click.option("--transition", type=float, default=None, help="Seconds to fade to the color.")
@click.pass_context
def group_color(ctx, group_name, color, transition):
    """Set every light's color in GROUP_NAME: named (red), hex (#ff8800) or '255,136,0'."""
    try:
        payload = devices_core.light_payload(color=color, transition=transition)
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_light_emit(ctx, group_name, payload)


@group.command("color-temp")
@click.argument("group_name")
@click.argument("mireds", type=int)
@click.option(
    "--kelvin", is_flag=True, default=False, help="Interpret the value as Kelvin, not mireds."
)
@click.option("--transition", type=float, default=None, help="Seconds to fade.")
@click.pass_context
def group_color_temp(ctx, group_name, mireds, kelvin, transition):
    """Set every light's colour temperature in GROUP_NAME (mireds 150-500).

    Lower is cooler. With --kelvin the value is read in Kelvin (1000-20000)
    and converted.
    """
    try:
        payload = devices_core.light_payload(
            color_temp=mireds, kelvin=kelvin, transition=transition
        )
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_light_emit(ctx, group_name, payload)


# ── cover groupcast convenience commands (v0.15.0) ───────────────────────


def _group_cover_emit(ctx: click.Context, group_name: str, payload: dict) -> None:
    """Resolve a group and single-groupcast a cover payload (mirrors lights)."""
    with make_client(ctx) as c:
        try:
            emit(ctx, groups_core.set_group_cover(c, group_name, payload))
        except ValueError as exc:
            _abort(str(exc))


@group.command("open")
@click.argument("group_name")
@click.pass_context
def group_open(ctx, group_name):
    """Fully open every cover in GROUP_NAME with one Zigbee groupcast.

    GROUP_NAME is the group's friendly_name or numeric id (matched against the
    retained bridge/groups inventory). An unknown group aborts before any
    publish; values are validated BEFORE any MQTT connection.
    """
    try:
        payload = devices_core.cover_payload(action="OPEN")
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_cover_emit(ctx, group_name, payload)


@group.command("close")
@click.argument("group_name")
@click.pass_context
def group_close(ctx, group_name):
    """Fully close every cover in GROUP_NAME with one Zigbee groupcast."""
    try:
        payload = devices_core.cover_payload(action="CLOSE")
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_cover_emit(ctx, group_name, payload)


@group.command("stop")
@click.argument("group_name")
@click.pass_context
def group_stop(ctx, group_name):
    """Halt every moving cover in GROUP_NAME with one Zigbee groupcast."""
    try:
        payload = devices_core.cover_payload(action="STOP")
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_cover_emit(ctx, group_name, payload)


@group.command("position")
@click.argument("group_name")
@click.argument("pct", type=int)
@click.pass_context
def group_position(ctx, group_name, pct):
    """Set every cover's position in GROUP_NAME (0-100; 0 closed, 100 open)."""
    try:
        payload = devices_core.cover_payload(position=pct)
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_cover_emit(ctx, group_name, payload)


@group.command("tilt")
@click.argument("group_name")
@click.argument("pct", type=int)
@click.pass_context
def group_tilt(ctx, group_name, pct):
    """Set every cover's tilt angle in GROUP_NAME (0-100, as tilt_position)."""
    try:
        payload = devices_core.cover_payload(tilt=pct)
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_cover_emit(ctx, group_name, payload)


# ── climate groupcast convenience commands (v0.21.0) ─────────────────────


def _group_climate_emit(ctx: click.Context, group_name: str, payload: dict) -> None:
    """Resolve a group and single-groupcast a climate payload (mirrors covers)."""
    with make_client(ctx) as c:
        try:
            emit(ctx, groups_core.set_group_climate(c, group_name, payload))
        except ValueError as exc:
            _abort(str(exc))


@group.command("setpoint")
@click.argument("group_name")
@click.argument("celsius", type=float)
@click.option(
    "--cool",
    is_flag=True,
    default=False,
    help="Set the cooling setpoint (occupied_cooling_setpoint) instead of heating.",
)
@click.pass_context
def group_setpoint(ctx, group_name, celsius, cool):
    """Set every thermostat's setpoint in GROUP_NAME with one groupcast (°C).

    Publishes {"current_heating_setpoint": C} (or occupied_cooling_setpoint
    with --cool) to <base>/<group>/set. An unknown group aborts before any
    publish.
    """
    try:
        payload = devices_core.climate_payload(setpoint=celsius, cooling=cool)
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_climate_emit(ctx, group_name, payload)


@group.command("system-mode")
@click.argument("group_name")
@click.argument("mode")
@click.pass_context
def group_system_mode(ctx, group_name, mode):
    """Set every thermostat's system mode in GROUP_NAME (off/auto/heat/cool/...)."""
    try:
        payload = devices_core.climate_payload(system_mode=mode)
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_climate_emit(ctx, group_name, payload)


@group.command("fan-mode")
@click.argument("group_name")
@click.argument("mode")
@click.pass_context
def group_fan_mode(ctx, group_name, mode):
    """Set every thermostat/fan's fan mode in GROUP_NAME (off/on/auto/low/...)."""
    try:
        payload = devices_core.climate_payload(fan_mode=mode)
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_climate_emit(ctx, group_name, payload)


@group.command("preset")
@click.argument("group_name")
@click.argument("name")
@click.pass_context
def group_preset(ctx, group_name, name):
    """Activate a preset on every thermostat in GROUP_NAME (eco/comfort/...)."""
    try:
        payload = devices_core.climate_payload(preset=name)
    except ValueError as exc:
        _abort(str(exc))
        return
    _group_climate_emit(ctx, group_name, payload)


# ──────────────────────────────────────────────────────── scenes


@cli.group()
def scene():
    """Zigbee scenes on a device or group (store / recall / add / rename).

    TARGET is a device or group friendly_name. Storing on a group is the
    normal pattern — every member keeps the same scene id, so one
    `scene recall` restores the whole room in a single groupcast.
    """


@scene.command("list")
@click.argument("target")
@click.option(
    "--timeout",
    default=3.0,
    type=float,
    show_default=True,
    help="Seconds to wait for the retained payload.",
)
@click.pass_context
def scene_list(ctx, target, timeout):
    """List the scenes stored on a device or group."""
    with make_client(ctx) as c:
        emit(ctx, scenes_core.list_scenes(c, target, timeout=timeout))


@scene.command("store")
@click.argument("target")
@click.argument("scene_id", type=int)
@click.option("--name", default=None, help="Label to store alongside the scene.")
@click.option("--endpoint", default=None, help="Endpoint to scope the scene to (multi-gang).")
@click.pass_context
def scene_store(ctx, target, scene_id, name, endpoint):
    """Snapshot the target's CURRENT state into scene SCENE_ID (0-255).

    Set the lights first (`group set kitchen state=ON brightness=80`), then
    store — the device captures whatever it is doing right now.
    """
    _preflight_scene(target, scene_id, name)
    try:
        with make_client(ctx) as c:
            emit(ctx, scenes_core.store(c, target, scene_id, name=name, endpoint=endpoint))
    except ValueError as exc:
        _abort(str(exc))


@scene.command("recall")
@click.argument("target")
@click.argument("scene_id", type=int)
@click.option("--endpoint", default=None, help="Endpoint the scene is stored on.")
@click.pass_context
def scene_recall(ctx, target, scene_id, endpoint):
    """Apply stored scene SCENE_ID on the target."""
    _preflight_scene(target, scene_id)
    try:
        with make_client(ctx) as c:
            emit(ctx, scenes_core.recall(c, target, scene_id, endpoint=endpoint))
    except ValueError as exc:
        _abort(str(exc))


@scene.command("add")
@click.argument("target")
@click.argument("scene_id", type=int)
@click.option("--name", default=None, help="Label to store alongside the scene.")
@click.option("--transition", default=None, type=float, help="Recall fade time in seconds.")
@click.option("--state", default=None, help="ON / OFF.")
@click.option("--brightness", default=None, type=int, help="0-254.")
@click.option("--color-temp", default=None, type=int, help="Mireds.")
@click.option("--color", default=None, help='JSON object, e.g. \'{"x":0.4,"y":0.4}\'.')
@click.option(
    "--extra",
    default=None,
    help='Any other exposed attributes as a JSON object, e.g. \'{"color_mode":"xy"}\'.',
)
@click.option("--endpoint", default=None, help="Endpoint to scope the scene to (multi-gang).")
@click.pass_context
def scene_add(
    ctx, target, scene_id, name, transition, state, brightness, color_temp, color, extra, endpoint
):
    """Write scene SCENE_ID explicitly, without setting the lights first."""
    _preflight_scene(target, scene_id, name)
    color_obj = _parse_json_obj(color, "--color") if color else None
    extra_obj = _parse_json_obj(extra, "--extra") if extra else None
    try:
        with make_client(ctx) as c:
            emit(
                ctx,
                scenes_core.add(
                    c,
                    target,
                    scene_id,
                    name=name,
                    transition=transition,
                    state=state,
                    brightness=brightness,
                    color_temp=color_temp,
                    color=color_obj,
                    extra=extra_obj,
                    endpoint=endpoint,
                ),
            )
    except ValueError as exc:
        _abort(str(exc))


@scene.command("rename")
@click.argument("target")
@click.argument("scene_id", type=int)
@click.argument("name")
@click.option("--endpoint", default=None, help="Endpoint the scene is stored on.")
@click.pass_context
def scene_rename(ctx, target, scene_id, name, endpoint):
    """Rename stored scene SCENE_ID (metadata only, light values untouched)."""
    _preflight_scene(target, scene_id, name)
    try:
        with make_client(ctx) as c:
            emit(ctx, scenes_core.rename(c, target, scene_id, name, endpoint=endpoint))
    except ValueError as exc:
        _abort(str(exc))


@scene.command("remove")
@click.argument("target")
@click.argument("scene_id", type=int)
@click.option("--endpoint", default=None, help="Endpoint the scene is stored on.")
@click.pass_context
def scene_remove(ctx, target, scene_id, endpoint):
    """Delete one scene from the target's scene table."""
    _preflight_scene(target, scene_id)
    try:
        with make_client(ctx) as c:
            emit(ctx, scenes_core.remove(c, target, scene_id, endpoint=endpoint))
    except ValueError as exc:
        _abort(str(exc))


@scene.command("remove-all")
@click.argument("target")
@click.option("--endpoint", default=None, help="Endpoint to clear.")
@click.confirmation_option(prompt="Delete EVERY scene stored on this target?")
@click.pass_context
def scene_remove_all(ctx, target, endpoint):
    """Delete every scene stored on the target."""
    _preflight_scene(target)
    try:
        with make_client(ctx) as c:
            emit(ctx, scenes_core.remove_all(c, target, endpoint=endpoint))
    except ValueError as exc:
        _abort(str(exc))


# ──────────────────────────────────────────────────────── ota


@cli.group()
def ota():
    """OTA firmware update (check / update / abort / schedule — plus --downgrade)."""


@ota.command("check")
@click.argument("id_or_name", required=False)
@click.option(
    "--all",
    "check_all_flag",
    is_flag=True,
    default=False,
    help="Sweep every device in the network instead of one (skips coordinator and disabled devices).",
)
@click.option(
    "--include-disabled",
    is_flag=True,
    default=False,
    help="With --all: also check disabled devices.",
)
@click.option(
    "--with-update",
    is_flag=True,
    default=False,
    help="With --all: only show devices that have an update available.",
)
@click.option(
    "--downgrade",
    is_flag=True,
    default=False,
    help="Check the downgrade OTA index (latest-1 image) instead — is a rollback available?",
)
@click.option(
    "--timeout",
    default=30.0,
    type=float,
    help="Per-device response timeout in seconds (default 30).",
)
@click.pass_context
def ota_check(ctx, id_or_name, check_all_flag, include_disabled, with_update, downgrade, timeout):
    """Check for available OTA updates — one device, or the whole network with --all."""
    if check_all_flag:
        if id_or_name:
            _abort("cannot combine ID_OR_NAME with --all (the sweep covers every device).")
        with make_client(ctx) as c:
            rows = ota_core.check_all(
                c, timeout=timeout, include_disabled=include_disabled, downgrade=downgrade
            )
            if with_update:
                rows = [r for r in rows if r["status"] == "update_available"]
            if not ctx.obj.get("as_json") and rows:
                counts = ota_core.summarize_check(rows)
                emit(ctx, rows)
                click.echo(
                    "checked {total}: {ua} update(s) available, {utd} up to date, "
                    "{ns} not OTA-capable, {err} error(s)".format(
                        total=counts["total"],
                        ua=counts["update_available"],
                        utd=counts["up_to_date"],
                        ns=counts["not_supported"],
                        err=counts["error"],
                    )
                )
            else:
                emit(ctx, rows)
        return
    if not id_or_name:
        _abort("give a device name or --all.")
    with make_client(ctx) as c:
        emit(ctx, ota_core.check(c, id_or_name, timeout=timeout, downgrade=downgrade))


@ota.command("update")
@click.argument("id_or_name", required=False)
@click.option(
    "--all",
    "update_all_flag",
    is_flag=True,
    default=False,
    help=(
        "Roll the whole network: check every device, flash each one with an "
        "available update in series (skips coordinator and disabled devices — "
        "--include-disabled overrides)."
    ),
)
@click.option(
    "--include-disabled",
    is_flag=True,
    default=False,
    help="With --all: also check and flash disabled devices.",
)
@click.option(
    "--max",
    "max_devices",
    type=int,
    default=None,
    help="With --all: flash at most N devices this run.",
)
@click.option(
    "--stop-on-failure",
    is_flag=True,
    default=False,
    help="With --all: abort the roll when a device fails to update.",
)
@click.option(
    "--sweep-timeout",
    default=30.0,
    type=float,
    help="With --all: per-device check-response timeout in seconds (default 30).",
)
@click.option(
    "--timeout", default=600.0, type=float, help="How long to wait for completion (default 600s)."
)
@click.option(
    "--downgrade",
    is_flag=True,
    default=False,
    help="Flash the downgrade image instead (check --downgrade first).",
)
@click.confirmation_option(
    prompt="Trigger OTA update? Device may be unavailable for several minutes."
)
@click.pass_context
def ota_update(
    ctx,
    id_or_name,
    update_all_flag,
    include_disabled,
    max_devices,
    stop_on_failure,
    sweep_timeout,
    timeout,
    downgrade,
):
    """Start an OTA update for a device — or roll the whole network with --all."""
    if update_all_flag:
        if id_or_name:
            _abort("cannot combine ID_OR_NAME with --all (each device is swept and flashed).")
        as_json = bool(ctx.obj.get("as_json"))

        def _on_device(evt: dict) -> None:
            if as_json:
                return
            if evt.get("event") == "start":
                click.echo(f"→ flashing '{evt['device']}'…")
                return
            icon = {"completed": "✔", "running": "…", "failed": "✘"}.get(evt.get("status"), "?")
            line = f"{icon} {evt.get('friendly_name')} — {evt.get('status')}"
            if evt.get("detail"):
                line += f": {evt['detail']}"
            click.echo(line)

        with make_client(ctx) as c:
            rows = ota_core.update_all(
                c,
                timeout=timeout,
                sweep_timeout=sweep_timeout,
                include_disabled=include_disabled,
                downgrade=downgrade,
                max_devices=max_devices,
                stop_on_failure=stop_on_failure,
                on_device=_on_device,
            )
            emit(ctx, rows)
        if not as_json:
            if not rows:
                click.echo(
                    "no devices with an available update "
                    "(run `ota check --all` for the full firmware state)"
                )
            else:
                counts = ota_core.summarize_update_all(rows)
                click.echo(
                    "rolled {total} device(s): {completed} completed, "
                    "{running} running, {failed} failed".format(**counts)
                )
        return
    if not id_or_name:
        _abort("give a device name or --all.")
    with make_client(ctx) as c:
        emit(ctx, ota_core.update(c, id_or_name, timeout=timeout, downgrade=downgrade))


@ota.command("abort")
@click.argument("id_or_name")
@click.option(
    "--timeout", default=10.0, type=float, help="Response timeout in seconds (default 10)."
)
@click.pass_context
def ota_abort(ctx, id_or_name, timeout):
    """Abort an in-flight OTA update (stops a hanging or stuck transfer)."""
    with make_client(ctx) as c:
        try:
            emit(ctx, ota_core.abort(c, id_or_name, timeout=timeout))
        except (MqttError, ValueError) as exc:
            _abort(str(exc))


@ota.command("schedule")
@click.argument("id_or_name")
@click.option(
    "--downgrade",
    is_flag=True,
    default=False,
    help="Schedule a downgrade instead (runs when the device next checks in).",
)
@click.pass_context
def ota_schedule(ctx, id_or_name, downgrade):
    """Schedule an OTA update for a device."""
    with make_client(ctx) as c:
        emit(ctx, ota_core.schedule(c, id_or_name, downgrade=downgrade))


@ota.command("unschedule")
@click.argument("id_or_name")
@click.pass_context
def ota_unschedule(ctx, id_or_name):
    """Cancel a previously scheduled OTA update."""
    with make_client(ctx) as c:
        try:
            emit(ctx, ota_core.unschedule(c, id_or_name))
        except (MqttError, ValueError) as exc:
            _abort(str(exc))


def _format_progress_row(row: dict) -> str:
    state = row.get("state") or "unknown"
    bits = [f"[{row['seq']}] {state}"]
    if row.get("progress") is not None:
        bits.append(f"{row['progress']:g}%")
    if row.get("remaining") is not None:
        bits.append(f"{row['remaining']:g}s left")
    versions = []
    if row.get("installed_version"):
        versions.append(f"installed {row['installed_version']}")
    if row.get("latest_version"):
        versions.append(f"latest {row['latest_version']}")
    if versions:
        bits.append(" — ".join(versions))
    return " ".join(bits)


@ota.command("progress")
@click.argument("id_or_name")
@click.option(
    "--duration",
    default=300.0,
    type=float,
    help="Seconds to watch the device's state topic (default 300).",
)
@click.option(
    "--no-trigger",
    is_flag=True,
    default=False,
    help="Do not publish a get request for the update property first.",
)
@click.option(
    "--no-stop-on-completion",
    is_flag=True,
    default=False,
    help="Keep watching for the full duration even after the update leaves 'updating'.",
)
@click.pass_context
def ota_progress(ctx, id_or_name, duration, no_trigger, no_stop_on_completion):
    """Watch an OTA update's progress live (from the device state topic).

    z2m reports firmware progress as the ``update`` property of the
    device's retained state (``updating`` with percent / seconds remaining,
    then a final state when done) — so OTA runs streamed from a second
    shell while :command:`ota update` blocks, or after an ``ota schedule``
    whenever the device checks in. Exits when the update leaves ``updating``
    (or at the end of --duration, whichever is first); the JSON form is a
    pure list of samples, one per state publish.
    """
    as_json = bool(ctx.obj.get("as_json"))
    with make_client(ctx) as c:
        try:
            on_sample = None if as_json else lambda row: click.echo(_format_progress_row(row))
            rows = ota_core.watch_update_progress(
                c,
                id_or_name,
                duration=duration,
                trigger=not no_trigger,
                stop_on_completion=not no_stop_on_completion,
                on_sample=on_sample,
            )
        except ValueError as exc:
            _abort(str(exc))
            return
        emit(ctx, rows)
        if not as_json:
            summary = ota_core.summarize_progress(rows)
            if not rows:
                click.echo(
                    "no update activity observed on the state topic "
                    "(is an OTA update running or scheduled?)"
                )
            else:
                last = rows[-1]
                bits = [f"{summary['samples']} sample(s)", f"last '{last.get('state')}'"]
                if summary["current_progress"] is not None:
                    bits.append(f"{summary['current_progress']:g}%")
                if summary["completed"]:
                    bits.append("update completed")
                elif summary["still_updating"]:
                    bits.append("still updating")
                click.echo(", ".join(bits))


# ──────────────────────────────────────────────────────── network admin


@cli.group("network")
def network_grp():
    """Permit-join, network map, touchlink, coordinator check, backup, stats."""


@network_grp.command("permit-join")
@click.argument("state", type=click.Choice(["on", "off"]))
@click.option(
    "--time", "time_secs", default=254, type=int, help="Seconds permit_join stays open (max 254)."
)
@click.option("--device", default=None, help="Open via a specific router (friendly name).")
@click.pass_context
def network_permit_join(ctx, state, time_secs, device):
    """Enable/disable permit-join for the network."""
    with make_client(ctx) as c:
        emit(
            ctx,
            admin.permit_join(
                c,
                value=(state == "on"),
                time_secs=time_secs,
                device=device,
            ),
        )


@network_grp.command("map")
@click.option("--type", "type_", default="raw", type=click.Choice(["raw", "graphviz", "plantuml"]))
@click.option("--no-routes", is_flag=True, help="Skip route enumeration (faster).")
@click.pass_context
def network_map_cmd(ctx, type_, no_routes):
    """Generate a fresh network map (30-60s)."""
    with make_client(ctx) as c:
        emit(ctx, admin.network_map(c, type_=type_, routes=not no_routes))


@network_grp.command("topology")
@click.option(
    "--min-lqi",
    default=60,
    type=click.IntRange(0, 255),
    show_default=True,
    help="Links below this LQI (0-255) are flagged as weak.",
)
@click.option(
    "--routes",
    is_flag=True,
    default=False,
    help="Enumerate routes too (the analysis itself does not use them).",
)
@click.pass_context
def network_topology_cmd(ctx, min_lqi, routes):
    """Analyze the mesh: node rollup, weak links (< min LQI), isolated nodes.

    Requests a fresh network map (30-60s while z2m polls every router) and
    collapses it into the mesh-health facts the raw dump makes you
    hand-decode: per-type node counts, linkquality min/avg/max, deepest
    node, every weak link worst-first, and non-coordinator nodes with no
    mesh edges at all. Use `network map --type raw` when you want the
    untouched z2m payload.
    """
    with make_client(ctx) as c:
        emit(ctx, admin.network_topology(c, min_lqi=min_lqi, routes=routes))


@network_grp.command("touchlink-scan")
@click.pass_context
def network_touchlink_scan(ctx):
    """Scan for devices via Touchlink."""
    with make_client(ctx) as c:
        emit(ctx, admin.touchlink_scan(c))


@network_grp.command("touchlink-identify")
@click.argument("ieee")
@click.argument("channel", type=int)
@click.pass_context
def network_touchlink_identify(ctx, ieee, channel):
    """Identify a device via Touchlink."""
    with make_client(ctx) as c:
        emit(ctx, admin.touchlink_identify(c, ieee, channel))


@network_grp.command("touchlink-reset")
@click.option("--ieee", default=None)
@click.option("--channel", default=None, type=int)
@click.confirmation_option(prompt="Factory-reset via touchlink?")
@click.pass_context
def network_touchlink_reset(ctx, ieee, channel):
    """Reset a device via Touchlink."""
    with make_client(ctx) as c:
        emit(ctx, admin.touchlink_factory_reset(c, ieee=ieee, channel=channel))


@network_grp.command("coordinator-check")
@click.pass_context
def network_coordinator_check(ctx):
    """Check the coordinator's status."""
    with make_client(ctx) as c:
        emit(ctx, admin.coordinator_check(c))


@network_grp.command("backup")
@click.pass_context
def network_backup(ctx):
    """Backup the coordinator's network state."""
    with make_client(ctx) as c:
        emit(ctx, admin.backup(c))


@network_grp.command("stats")
@click.option(
    "--duration",
    default=2.0,
    type=float,
    show_default=True,
    help="Seconds to listen for retained device state (availability/battery/LQI).",
)
@click.option(
    "--below",
    default=20.0,
    type=float,
    show_default=True,
    help="Battery percent below which devices count as low.",
)
@click.pass_context
def network_stats_cmd(ctx, duration, below):
    """One-shot network health summary (devices, availability, battery, LQI)."""
    with make_client(ctx) as c:
        try:
            emit(ctx, admin.network_stats(c, duration=duration, below=below))
        except MqttError as exc:
            _abort(str(exc))


@network_grp.command("watch-join")
@click.option(
    "--duration",
    default=60.0,
    type=float,
    show_default=True,
    help="Seconds to listen (a device can take ~90 s to join after permit-join).",
)
@click.pass_context
def network_watch_join(ctx, duration):
    """Stream join events (device_joined / device_announce / interview failed).

    The other half of the pairing workflow: `network permit-join on` opens
    the network, this reports what comes through the door. Non-join events
    (OTA progress, removals) are filtered out — use `bridge watch-events`
    for the full firehose.
    """
    with make_client(ctx) as c:
        if ctx.obj.get("as_json"):
            emit(ctx, admin.watch_joins(c, duration=duration))
            return

        def _print(row: dict) -> None:
            name = row.get("friendly_name") or "-"
            ieee = row.get("ieee_address") or "-"
            suffix = ""
            if row.get("event") == "device_interview_failed":
                suffix = " (interview failed — device too far or unsupported)"
            click.echo(f"{row['event']}: {name} ({ieee}){suffix}")

        admin.watch_joins(c, duration=duration, callback=_print)


@network_grp.command("await-join")
@click.option(
    "--timeout",
    "timeout_secs",
    default=60.0,
    type=float,
    show_default=True,
    help="Seconds to wait for the first join event (exit 1 on timeout).",
)
@click.option(
    "--permit",
    is_flag=True,
    default=False,
    help="Open permit-join first, then wait — one round trip, one flag.",
)
@click.option(
    "--time",
    "permit_time",
    default=254,
    type=int,
    help="Seconds permit-join stays open when --permit is given (max 254).",
)
@click.pass_context
def network_await_join(ctx, timeout_secs, permit, permit_time):
    """Wait until a new device joins, announce, or fails its interview.

    Returns as soon as the first join event arrives on `bridge/event` —
    `device_interview_failed` also returns (it *is* a pairing outcome), so
    scripts never hang to the full timeout on a broken pair. The result is
    enriched from the retained `bridge/devices` inventory (model / vendor)
    when the device is there yet.

    With `--permit` this is the whole pairing ritual in one command:
    open the network and block until something walks in.
    """
    with make_client(ctx) as c:
        try:
            result = admin.pair_step(
                c, permit=permit, permit_time=permit_time, timeout=timeout_secs
            )
            result = admin.enrich_join(c, result)
        except MqttError as exc:
            _abort(str(exc))
    emit(ctx, result)


# ──────────────────────────────────────────────────────── converters


@cli.group()
def converter():
    """Manage z2m's external converters — file ops via kubectl, save/remove via MQTT."""


@converter.command("list")
@click.option(
    "--via-mqtt",
    is_flag=True,
    default=False,
    help="List from the bridge's retained converter inventory (no kubectl).",
)
@click.pass_context
def converter_list(ctx, via_mqtt):
    """List all external converters."""
    if via_mqtt:
        with make_client(ctx) as c:
            emit(ctx, converters_core.list_mqtt(c))
    else:
        target = make_k8s_target(ctx)
        emit(ctx, converters_core.list_converters(target))


@converter.command("show")
@click.argument("name")
@click.option(
    "--via-mqtt",
    is_flag=True,
    default=False,
    help="Read the code from the bridge's retained converter inventory (no kubectl).",
)
@click.pass_context
def converter_show(ctx, name, via_mqtt):
    """Show the content of an external converter."""
    if via_mqtt:
        with make_client(ctx) as c:
            try:
                click.echo(converters_core.show_mqtt(c, name))
            except KeyError as exc:
                _abort(str(exc))
    else:
        target = make_k8s_target(ctx)
        click.echo(converters_core.show(target, name))


@converter.command("save")
@click.argument("name")
@click.argument("local_path", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def converter_save(ctx, name, local_path):
    """Push a converter through the MQTT bridge API — saved AND hot-loaded.

    Unlike `converter add` (which only writes the file into the container and
    needs a z2m restart), z2m imports the module and registers the converted
    definitions immediately. No kubectl needed. NAME must end with
    .js / .mjs / .cjs.
    """
    with make_client(ctx) as c:
        try:
            emit(
                ctx,
                converters_core.save_mqtt_from_file(c, name=name, local_path=local_path),
            )
        except ValueError as exc:
            _abort(str(exc))


@converter.command("add")
@click.argument("name")
@click.argument("local_path", type=click.Path(exists=True, dir_okay=False))
@click.option("--no-backup", is_flag=True)
@click.pass_context
def converter_add(ctx, name, local_path, no_backup):
    """Upload a local .js file as a z2m external converter."""
    target = make_k8s_target(ctx)
    emit(
        ctx,
        converters_core.add_from_file(
            target,
            name=name,
            local_path=local_path,
            backup=not no_backup,
        ),
    )


@converter.command("remove")
@click.argument("name")
@click.option(
    "--via-mqtt",
    is_flag=True,
    default=False,
    help="Remove through the bridge request API (hot-unloads the converter, no kubectl).",
)
@click.option("--no-backup", is_flag=True)
@click.confirmation_option(prompt="Remove this external converter file?")
@click.pass_context
def converter_remove(ctx, name, via_mqtt, no_backup):
    """Remove an external converter."""
    if via_mqtt:
        with make_client(ctx) as c:
            try:
                emit(ctx, converters_core.remove_mqtt(c, name))
            except ValueError as exc:
                _abort(str(exc))
    else:
        target = make_k8s_target(ctx)
        emit(ctx, converters_core.remove(target, name, backup=not no_backup))


# ──────────────────────────────────────────────────────── install codes


@cli.group("install-code")
def install_code_grp():
    """Pre-register install codes for join-code-protected devices."""


@install_code_grp.command("add")
@click.argument("value")
@click.pass_context
def install_code_add(ctx, value):
    """Add an install code (QR-code text or `ieee:install_code` pair)."""
    with make_client(ctx) as c:
        emit(ctx, install_code_core.add(c, value))


@install_code_grp.command("remove")
@click.argument("value")
@click.confirmation_option(prompt="Remove this install code?")
@click.pass_context
def install_code_remove(ctx, value):
    """Remove a previously-added install code."""
    with make_client(ctx) as c:
        emit(ctx, install_code_core.remove(c, value))


# ──────────────────────────────────────────────────────── extensions


@cli.group()
def extension():
    """z2m external extensions (JS) — list / show / save / remove via MQTT."""


@extension.command("list")
@click.pass_context
def extension_list(ctx):
    """List every extension z2m has loaded (retained bridge/extensions)."""
    with make_client(ctx) as c:
        emit(ctx, extensions_core.list_extensions(c))


@extension.command("show")
@click.argument("name")
@click.pass_context
def extension_show(ctx, name):
    """Print the source code of one extension."""
    with make_client(ctx) as c:
        ext = extensions_core.show(c, name)
    if not ext:
        _abort(f"no extension named {name!r}")
    if ctx.obj.get("as_json"):
        emit(ctx, ext)
    else:
        click.echo(ext.get("code") or "")


@extension.command("save")
@click.argument("name")
@click.argument("local_path", type=click.Path(exists=True, dir_okay=False))
@click.pass_context
def extension_save(ctx, name, local_path):
    """Upload a local .js file as an extension."""
    with make_client(ctx) as c:
        emit(
            ctx,
            extensions_core.save_from_file(
                c,
                name=name,
                local_path=local_path,
            ),
        )


@extension.command("remove")
@click.argument("name")
@click.confirmation_option(prompt="Remove this extension?")
@click.pass_context
def extension_remove(ctx, name):
    """Remove an extension by name."""
    with make_client(ctx) as c:
        emit(ctx, extensions_core.remove(c, name))


# ──────────────────────────────────────────────────────── raw mqtt


@cli.group()
def mqtt():
    """Raw MQTT passthrough — publish / read / watch / list on the message plane.

    Reach any z2m topic the typed command groups do not model: device or
    group ``set``/``get`` with arbitrary payloads, retained state dumps
    (``bridge/info``, ``bridge/devices``, ``bridge/groups``), or a newer
    bridge API before this CLI wraps it. TOPIC is resolved against the base
    topic; one that already starts with the base topic is used verbatim, and
    a payload that parses as JSON is sent as JSON.
    """


@mqtt.command("publish")
@click.argument("topic")
@click.argument("payload", required=False)
@click.option(
    "--retain", is_flag=True, default=False, help="Publish with the MQTT retain flag set."
)
@click.option("--qos", default=0, type=int, help="MQTT QoS level 0-2 (default 0).")
@click.pass_context
def mqtt_publish(ctx, topic, payload, retain, qos):
    """Publish a raw payload to <base>/TOPIC.

    e.g. `mqtt publish 'lamp/set' '{"state":"ON"}'` — a payload that parses
    as JSON is sent as JSON, anything else goes out verbatim.
    """
    try:
        mqtt_raw.check_qos(qos)
        mqtt_raw.normalize_topic(topic, ctx.obj.get("base_topic") or "zigbee2mqtt")
    except ValueError as exc:
        _abort(str(exc))
        return
    with make_client(ctx) as c:
        emit(ctx, mqtt_raw.publish_raw(c, topic, payload, retain=retain, qos=qos))


@mqtt.command("read")
@click.argument("topic")
@click.option(
    "--timeout",
    default=5.0,
    type=float,
    show_default=True,
    help="Seconds to wait for a retained message.",
)
@click.pass_context
def mqtt_read(ctx, topic, timeout):
    """One-shot read of TOPIC's retained message (e.g. 'bridge/info', 'lamp')."""
    with make_client(ctx) as c:
        emit(ctx, mqtt_raw.read_raw(c, topic, timeout=timeout))


@mqtt.command("watch")
@click.argument("topic_filter")
@click.option("--duration", default=15.0, type=float, help="Seconds to listen (default 15)")
@click.pass_context
def mqtt_watch(ctx, topic_filter, duration):
    """Collect every message matching TOPIC_FILTER (MQTT wildcards OK) for --duration seconds.

    e.g. `mqtt watch 'bridge/logging' --duration 30` or `mqtt watch 'sensor1/#'`.
    """
    try:
        mqtt_raw.normalize_topic(topic_filter, ctx.obj.get("base_topic") or "zigbee2mqtt")
    except ValueError as exc:
        _abort(str(exc))
        return
    with make_client(ctx) as c:
        emit(ctx, mqtt_raw.watch_topic(c, topic_filter, duration=duration))


@mqtt.command("topics")
@click.option("--prefix", default=None, help="Only topics under <base>/<prefix> (e.g. 'sensor1').")
@click.option(
    "--duration",
    default=2.0,
    type=float,
    help="Window for retained dumps to arrive (default 2 seconds).",
)
@click.pass_context
def mqtt_topics(ctx, prefix, duration):
    """List the topics under <base>/# that published during the window.

    Retained dumps arrive immediately on subscribe, so a short window is
    enough to enumerate device state topics and the bridge surface without
    knowing names up front.
    """
    with make_client(ctx) as c:
        emit(ctx, mqtt_raw.list_topics(c, duration=duration, prefix=prefix))


# ──────────────────────────────────────────────────────── REPL


@cli.command()
@click.pass_context
def repl(ctx):
    """Start an interactive shell."""
    try:
        from cli_anything.zigbee2mqtt.utils.repl_skin import ReplSkin
    except ImportError:
        click.echo("REPL requires prompt-toolkit. pip install prompt-toolkit", err=True)
        return
    from cli_anything.zigbee2mqtt import __version__

    skin = ReplSkin("zigbee2mqtt", version=__version__)
    skin.print_banner()
    pt_session = skin.create_prompt_session()
    while True:
        try:
            line = skin.get_input(pt_session)
        except (EOFError, KeyboardInterrupt):
            skin.print_goodbye()
            break
        line = (line or "").strip()
        if not line:
            continue
        if line in ("exit", "quit"):
            skin.print_goodbye()
            break
        if line == "help":
            skin.help(cli.commands)
            continue
        import shlex

        argv = shlex.split(line)
        try:
            cli.main(args=argv, standalone_mode=False, prog_name="(z2m)")
        except SystemExit:
            pass
        except Exception as exc:
            skin.error(str(exc))


def main():
    cli(obj={})


if __name__ == "__main__":
    main()
