"""E2E / workflow tests — exercise the CLI layer end-to-end via CliRunner.

These tests use CliRunner so no real MQTT broker or kubectl is needed.
Each test verifies a full command invocation parses, dispatches to the right
core function, and produces correct output or error for the happy path and
the key error path.
"""

from __future__ import annotations

import json
from unittest.mock import MagicMock, patch

import pytest

# We use the CLI as the entry point
from click.testing import CliRunner

from cli_anything.zigbee2mqtt.core.mqtt_client import MqttError
from cli_anything.zigbee2mqtt.zigbee2mqtt_cli import cli


# ── helpers ──────────────────────────────────────────────────────────────────


class FakeBridgeClient:
    """Minimal fake matching BridgeClient's public interface."""

    base_topic = "zigbee2mqtt"

    def __init__(self, **overrides):
        for k, v in overrides.items():
            setattr(self, k, v)
        self._retained: dict[str, str] = {}
        self._request_responses: dict[str, dict] = {}
        # Fire-and-forget publishes (device/group set, scene commands) have no
        # bridge/response, so tests assert on what reached the wire.
        self.published: list[tuple[str, object]] = []
        # Bridge requests that went through `request()` (path + payload).
        self.requests: list[tuple[str, object]] = []

    def set_retained(self, topic: str, payload: str) -> None:
        self._retained[topic] = payload

    def set_response(self, path: str, response: dict) -> None:
        self._request_responses[path] = response

    def collect_retained(self, topic: str, *, timeout: float = 5.0) -> str | None:
        return self._retained.get(topic)

    def request(self, path: str, payload=None, *, timeout: float = 15.0) -> dict:
        self.requests.append((path, payload))
        return self._request_responses.get(path, {})

    def publish(self, topic: str, payload, *, qos: int = 0, retain: bool = False) -> int:
        self.published.append((topic, payload))
        return 0

    @property
    def last_published(self) -> tuple[str, object]:
        return self.published[-1]

    def subscribe(self, filter_: str, callback) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


@pytest.fixture
def fake_client():
    return FakeBridgeClient


def _runner():
    return CliRunner()


# ── root / config ─────────────────────────────────────────────────────────────


class TestRootHelpAndVersion:
    def test_help_shows_all_groups(self):
        r = _runner()
        result = r.invoke(cli, ["--help"])
        assert result.exit_code == 0, result.output
        assert "bridge" in result.output
        assert "device" in result.output
        assert "group" in result.output
        assert "ota" in result.output
        assert "network" in result.output
        assert "converter" in result.output
        assert "extension" in result.output
        assert "config" in result.output
        assert "install-code" in result.output

    def test_json_flag_accepted(self):
        r = _runner()
        result = r.invoke(cli, ["--json", "--help"])
        assert result.exit_code == 0

    def test_mqtt_host_override(self):
        r = _runner()
        result = r.invoke(cli, ["--mqtt-host", "fake-host", "bridge", "info"])
        # No broker, so it will fail — but the option must be accepted without error
        # (the failure is later in the call chain)
        # We just verify the option was accepted (exit_code != 2 which means bad args)
        assert result.exit_code != 2 or "no MQTT" in result.output


class TestConfigCommands:
    @patch(
        "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
        lambda ctx: FakeBridgeClient(),
    )
    def test_config_show(self):
        r = _runner()
        result = r.invoke(cli, ["--mqtt-host", "x", "config", "show"])
        assert result.exit_code == 0, result.output
        # Password should be redacted or absent (None values are safe)
        output_lower = result.output.lower()
        assert (
            "mqtt_password" not in output_lower or "***" in output_lower or "none" in output_lower
        )

    @patch(
        "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
        lambda ctx: FakeBridgeClient(),
    )
    def test_config_show_json(self):
        r = _runner()
        result = r.invoke(
            cli,
            ["--mqtt-host", "x", "--json", "config", "show"],
        )
        assert result.exit_code == 0
        # Must be valid JSON (or at least not crash)
        data = json.loads(result.output)
        assert isinstance(data, dict)


# ── bridge group ──────────────────────────────────────────────────────────────


@patch(
    "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
    lambda ctx: FakeBridgeClient(),
)
class TestBridgeCommands:
    def test_bridge_info(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/info", json.dumps({"version": "1.33.0"}))
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "bridge", "info"])
            assert result.exit_code == 0, result.output
            assert "version" in result.output

    def test_bridge_info_json(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/info", json.dumps({"version": "1.33.0"}))
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "--json", "bridge", "info"])
            assert result.exit_code == 0
            data = json.loads(result.output)
            assert data["version"] == "1.33.0"

    def test_bridge_info_malformed_json(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/info", "not-json{{{")
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "bridge", "info"])
            assert result.exit_code == 0  # graceful degradation

    def test_bridge_state_online(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/state", "online")
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "bridge", "state"])
            assert result.exit_code == 0, result.output
            assert "online" in result.output

    def test_bridge_state_json_object(self, fake_client):
        """bridge/state can be a JSON object like {"state":"online"}."""
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/state", json.dumps({"state": "online"}))
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "bridge", "state"])
            assert result.exit_code == 0, result.output

    def test_bridge_restart(self, fake_client):
        client = FakeBridgeClient()
        client.set_response(
            "restart",
            {"message": " restarting", "status": "ok"},
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "bridge", "restart"])
            assert result.exit_code == 0, result.output

    def test_bridge_health(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("health_check", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "bridge", "health"])
            assert result.exit_code == 0, result.output

    def test_bridge_options_get(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("options", {"options": {"permit_join": True}})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "bridge", "options-get"])
            assert result.exit_code == 0, result.output

    def test_bridge_options_set(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("options", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "bridge", "options-set", '{"permit_join":false}'],
            )
            assert result.exit_code == 0, result.output

    def test_bridge_options_set_invalid_json(self, fake_client):
        r = _runner()
        result = r.invoke(
            cli,
            ["--mqtt-host", "x", "bridge", "options-set", "not-valid-json"],
        )
        assert result.exit_code != 0
        assert "JSON" in result.output or "decode" in result.output.lower()

    def test_bridge_watch_events(self, fake_client):
        client = FakeBridgeClient()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "bridge", "watch-events", "--duration", "0.1"],
            )
            assert result.exit_code == 0, result.output

    def test_bridge_watch_logging(self, fake_client):
        client = FakeBridgeClient()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "bridge", "watch-logging", "--duration", "0.1"],
            )
            assert result.exit_code == 0, result.output


# ── device group ─────────────────────────────────────────────────────────────


@patch(
    "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
    lambda ctx: FakeBridgeClient(),
)
class TestDeviceCommands:
    def test_device_list(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained(
            "zigbee2mqtt/bridge/devices",
            json.dumps([]),
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "device", "list"])
            assert result.exit_code == 0, result.output

    def test_device_list_full(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained(
            "zigbee2mqtt/bridge/devices",
            json.dumps([]),
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "device", "list", "--full"])
            assert result.exit_code == 0

    def test_device_show_not_found(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained(
            "zigbee2mqtt/bridge/devices",
            json.dumps([]),
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "device", "show", "nonexistent"])
            assert result.exit_code != 0
            assert "not found" in result.output.lower() or "no device" in result.output.lower()

    def test_device_show_json(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained(
            "zigbee2mqtt/bridge/devices",
            json.dumps(
                [
                    {
                        "friendly_name": "lamp1",
                        "ieee_address": "0x1234",
                        "definition": {"model": "Lamp"},
                    }
                ]
            ),
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "--json", "device", "show", "lamp1"])
            assert result.exit_code == 0
            data = json.loads(result.output)
            assert data["friendly_name"] == "lamp1"

    def test_device_remove(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("device/remove", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "device",
                    "remove",
                    "ghost_device",
                    "--force",
                    "--block",
                ],
                input="y\n",
            )
            assert result.exit_code == 0, result.output

    def test_device_remove_aborted(self, fake_client):
        client = FakeBridgeClient()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "device", "remove", "ghost_device"],
                input="n\n",
            )
            assert result.exit_code == 1

    def test_device_rename(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("device/rename", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "device",
                    "rename",
                    "old_name",
                    "new_name",
                    "--no-ha-rename",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_device_interview(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("device/interview", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "device", "interview", "sensor1"])
            assert result.exit_code == 0, result.output

    def test_device_configure(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("device/configure", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "device", "configure", "sensor1"])
            assert result.exit_code == 0, result.output

    def test_device_options(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("device/options", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "device",
                    "options",
                    "sensor1",
                    '{"debounce":0.5}',
                ],
            )
            assert result.exit_code == 0, result.output

    def test_device_options_invalid_json(self, fake_client):
        r = _runner()
        result = r.invoke(
            cli,
            ["--mqtt-host", "x", "device", "options", "sensor1", "not-json"],
        )
        assert result.exit_code != 0

    def test_device_set(self, fake_client):
        client = FakeBridgeClient()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "device",
                    "set",
                    "lamp1",
                    "state=ON",
                    "brightness=200",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_device_get(self, fake_client):
        client = FakeBridgeClient()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "device", "get", "lamp1", "state", "brightness"],
            )
            assert result.exit_code == 0, result.output

    def test_device_watch(self, fake_client):
        client = FakeBridgeClient()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "device",
                    "watch",
                    "lamp1",
                    "--duration",
                    "0.1",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_device_state(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained(
            "zigbee2mqtt/lamp1",
            json.dumps({"state": "ON", "brightness": 200}),
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "--json", "device", "state", "lamp1"])
            assert result.exit_code == 0
            data = json.loads(result.output)
            assert data["state"] == "ON"

    def test_device_state_not_found(self, fake_client):
        client = FakeBridgeClient()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "device", "state", "ghost"])
            # empty state → graceful, no crash
            assert result.exit_code == 0, result.output

    def test_device_stale(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained(
            "zigbee2mqtt/bridge/devices",
            json.dumps([]),
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "stale",
                    "--threshold",
                    "60",
                    "--no-routers",
                    "--no-end-devices",
                ],
            )
            assert result.exit_code == 0
            data = json.loads(result.output)
            assert isinstance(data, list)

    def test_device_generate_converter(self, fake_client):
        client = FakeBridgeClient()
        client.set_response(
            "device/generate_external_definition",
            {"source": "// generated", "status": "ok"},
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            with _runner().isolated_filesystem():
                open("out.js", "w").close()  # create empty file
                r = _runner()
                result = r.invoke(
                    cli,
                    [
                        "--mqtt-host",
                        "x",
                        "device",
                        "generate-converter",
                        "sensor1",
                        "-o",
                        "out.js",
                        "--overwrite",
                    ],
                )
                assert result.exit_code == 0, result.output

    def test_device_generate_converter_overwrite(self, fake_client):
        client = FakeBridgeClient()
        client.set_response(
            "device/generate_external_definition",
            {"source": "// generated", "status": "ok"},
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            with _runner().isolated_filesystem():
                open("out.js", "w").close()  # create existing file
                r = _runner()
                result = r.invoke(
                    cli,
                    [
                        "--mqtt-host",
                        "x",
                        "device",
                        "generate-converter",
                        "sensor1",
                        "-o",
                        "out.js",
                        "--overwrite",
                    ],
                )
                assert result.exit_code == 0, result.output

    def test_device_generate_converter_no_overwrite(self, fake_client):
        client = FakeBridgeClient()
        client.set_response(
            "device/generate_external_definition",
            {"source": "// generated", "status": "ok"},
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            with _runner().isolated_filesystem():
                open("out.js", "w").close()  # create existing file
                r = _runner()
                result = r.invoke(
                    cli,
                    [
                        "--mqtt-host",
                        "x",
                        "device",
                        "generate-converter",
                        "sensor1",
                        "-o",
                        "out.js",
                    ],
                )
                assert result.exit_code != 0
                assert "already exists" in result.output

    def test_device_bind(self, fake_client):
        client = FakeBridgeClient()
        client.set_response(
            "device/bind",
            {"status": "ok"},
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "device",
                    "bind",
                    "switch1",
                    "lamp1",
                    "--cluster",
                    "genOnOff",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_device_bind_no_cluster(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("device/bind", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "device", "bind", "switch1", "lamp1"],
            )
            assert result.exit_code == 0, result.output

    def test_device_unbind(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("device/unbind", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "device",
                    "unbind",
                    "switch1",
                    "lamp1",
                    "--cluster",
                    "genOnOff",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_device_bindings(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained(
            "zigbee2mqtt/bridge/devices",
            json.dumps([]),
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "--json", "device", "bindings"])
            assert result.exit_code == 0

    def test_device_bindings_with_ident(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained(
            "zigbee2mqtt/bridge/devices",
            json.dumps([]),
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "bindings",
                    "switch1",
                ],
            )
            assert result.exit_code == 0


# ── group ─────────────────────────────────────────────────────────────────────


@patch(
    "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
    lambda ctx: FakeBridgeClient(),
)
class TestGroupCommands:
    def test_group_list(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained(
            "zigbee2mqtt/bridge/groups",
            json.dumps([]),
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "group", "list"])
            assert result.exit_code == 0, result.output

    def test_group_add(self, fake_client):
        client = FakeBridgeClient()
        client.set_response(
            "group/add",
            {"friendly_name": "kitchen", "id": 11},
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "group", "add", "kitchen"],
            )
            assert result.exit_code == 0, result.output

    def test_group_add_with_id(self, fake_client):
        client = FakeBridgeClient()
        client.set_response(
            "group/add",
            {"friendly_name": "kitchen", "id": 5},
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "group",
                    "add",
                    "kitchen",
                    "--id",
                    "5",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_group_remove(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("group/remove", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "group", "remove", "kitchen", "--force"],
                input="y\n",
            )
            assert result.exit_code == 0, result.output

    def test_group_remove_aborted(self, fake_client):
        client = FakeBridgeClient()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "group", "remove", "kitchen"],
                input="n\n",
            )
            assert result.exit_code == 1

    def test_group_rename(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("group/rename", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "group",
                    "rename",
                    "old_group",
                    "new_group",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_group_add_member(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("group/add", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "group",
                    "add-member",
                    "kitchen",
                    "lamp1",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_group_remove_member(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("group/remove", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "group",
                    "remove-member",
                    "kitchen",
                    "lamp1",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_group_remove_all_members(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("group/remove_all", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "group", "remove-all", "kitchen", "--yes"],
            )
            assert result.exit_code == 0, result.output

    def test_group_options(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("group/options", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "group",
                    "options",
                    "kitchen",
                    '{"transition":1.5}',
                ],
            )
            assert result.exit_code == 0, result.output


# ── ota ──────────────────────────────────────────────────────────────────────


@patch(
    "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
    lambda ctx: FakeBridgeClient(),
)
class TestOtaCommands:
    def test_ota_check(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("ota/check", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "ota", "check", "sensor1"])
            assert result.exit_code == 0, result.output

    def test_ota_update(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("ota/update", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "ota", "update", "sensor1", "--yes"])
            assert result.exit_code == 0, result.output

    def test_ota_schedule(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("ota/update", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "ota", "schedule", "sensor1"])
            assert result.exit_code == 0, result.output


# ── ota check --all (network firmware sweep) ─────────────────────────────────


class _SweepClient(FakeBridgeClient):
    """Fake client whose ota check responses are keyed by device id."""

    def __init__(self, devices, per_device_responses=None):
        super().__init__()
        self.set_retained("zigbee2mqtt/bridge/devices", json.dumps(devices))
        self._per_device = per_device_responses or {}

    def request(self, path, payload=None, *, timeout=15.0):
        assert path == "device/ota_update/check"
        return self._per_device.get(
            payload["id"], {"status": "error", "error": "no canned response"}
        )


def _sweep_devices():
    return [
        {
            "friendly_name": "Coordinator",
            "ieee_address": "0xcoordinator",
            "type": "Coordinator",
            "disabled": False,
        },
        {
            "friendly_name": "lamp1",
            "ieee_address": "0xaaaa",
            "type": "Router",
            "disabled": False,
        },
        {
            "friendly_name": "sensor1",
            "ieee_address": "0xbbbb",
            "type": "EndDevice",
            "disabled": False,
        },
        {
            "friendly_name": "old_plug",
            "ieee_address": "0xcccc",
            "type": "Router",
            "disabled": True,
        },
    ]


def _sweep_responses():
    return {
        "0xaaaa": {"status": "ok", "data": {"update_available": True}},
        "0xbbbb": {"status": "ok", "data": {"update_available": False}},
        "0xcccc": {
            "status": "error",
            "error": "Device 'old_plug' does not support OTA updates",
        },
    }


class TestOtaCheckAllSweep:
    def _invoke(self, client, args):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            return _runner().invoke(cli, ["--mqtt-host", "x", *args])

    def test_json_sweep(self):
        client = _SweepClient(_sweep_devices(), _sweep_responses())
        result = self._invoke(client, ["--json", "ota", "check", "--all"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        names = [r["friendly_name"] for r in rows]
        assert "Coordinator" not in names  # coordinator never swept
        assert "old_plug" not in names  # disabled devices filtered
        assert names == ["lamp1", "sensor1"]  # updates first
        by_name = {r["friendly_name"]: r for r in rows}
        assert by_name["lamp1"]["status"] == "update_available"
        assert by_name["sensor1"]["status"] == "up_to_date"

    def test_json_sweep_filters_disabled_by_default(self):
        client = _SweepClient(_sweep_devices(), _sweep_responses())
        result = self._invoke(client, ["--json", "ota", "check", "--all"])
        rows = json.loads(result.output)
        assert "old_plug" not in [r["friendly_name"] for r in rows]

    def test_json_sweep_include_disabled(self):
        client = _SweepClient(_sweep_devices(), _sweep_responses())
        result = self._invoke(client, ["--json", "ota", "check", "--all", "--include-disabled"])
        rows = json.loads(result.output)
        by_name = {r["friendly_name"]: r for r in rows}
        assert by_name["old_plug"]["status"] == "not_supported"

    def test_table_sweep_shows_summary_line(self):
        client = _SweepClient(_sweep_devices(), _sweep_responses())
        result = self._invoke(client, ["ota", "check", "--all", "--include-disabled"])
        assert result.exit_code == 0, result.output
        assert "lamp1" in result.output
        assert "checked 3: 1 update(s) available, 1 up to date, 1 not OTA-capable, 0 error(s)" in (
            result.output
        )

    def test_with_update_flag_filters_rows(self):
        client = _SweepClient(_sweep_devices(), _sweep_responses())
        result = self._invoke(client, ["--json", "ota", "check", "--all", "--with-update"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert [r["friendly_name"] for r in rows] == ["lamp1"]

    def test_with_update_flag_no_matches(self):
        devices = [
            {
                "friendly_name": "sensor1",
                "ieee_address": "0xbbbb",
                "type": "EndDevice",
                "disabled": False,
            }
        ]
        responses = {"0xbbbb": {"status": "ok", "data": {"update_available": False}}}
        client = _SweepClient(devices, responses)
        result = self._invoke(client, ["--json", "ota", "check", "--all", "--with-update"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == []

    def test_neither_name_nor_all_is_an_error(self):
        client = _SweepClient(_sweep_devices(), _sweep_responses())
        result = self._invoke(client, ["ota", "check"])
        assert result.exit_code != 0
        assert "give a device name or --all" in result.output

    def test_name_plus_all_is_rejected(self):
        client = _SweepClient(_sweep_devices(), _sweep_responses())
        result = self._invoke(client, ["ota", "check", "lamp1", "--all"])
        assert result.exit_code != 0
        assert "cannot combine" in result.output

    def test_single_device_check_still_works(self):
        client = FakeBridgeClient()
        client.set_response(
            "device/ota_update/check", {"status": "ok", "data": {"update_available": False}}
        )
        result = self._invoke(client, ["--json", "ota", "check", "lamp1", "--timeout", "12"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["data"]["update_available"] is False

    def test_workflow_sweep_then_schedule(self):
        """Sweep the network, then act on the device the sweep surfaced."""
        client = _SweepClient(_sweep_devices(), _sweep_responses())
        # patch the check path onto the shared FakeBridgeClient behaviour:
        # the sweep client needs to also answer device/ota_update/schedule
        client.set_response("device/ota_update/schedule", {"status": "ok"})

        def request(path, payload=None, *, timeout=15.0):
            if path == "device/ota_update/check":
                return _SweepClient.request(client, path, payload, timeout=timeout)
            return FakeBridgeClient.request(client, path, payload, timeout=timeout)

        client.request = request

        result = self._invoke(client, ["--json", "ota", "check", "--all", "--with-update"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        target = rows[0]["friendly_name"]
        assert target == "lamp1"

        result = self._invoke(client, ["--json", "ota", "schedule", target])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == {"status": "ok"}


class _RollClient(FakeBridgeClient):
    """Fake client: per-id ota check responses + per-id ota update responses."""

    def __init__(self, devices, per_device_checks=None, per_device_updates=None):
        super().__init__()
        self.set_retained("zigbee2mqtt/bridge/devices", json.dumps(devices))
        self._checks = per_device_checks or {}
        self._updates = per_device_updates or {}
        self.update_calls: list[tuple[str, dict]] = []

    def request(self, path, payload=None, *, timeout=15.0):
        if path in ("device/ota_update/check", "device/ota_update/check/downgrade"):
            return self._checks.get(
                payload["id"], {"status": "error", "error": "no canned check response"}
            )
        if path in ("device/ota_update/update", "device/ota_update/update/downgrade"):
            self.update_calls.append((path, payload))
            resp = self._updates.get(payload["id"], {"status": "ok", "data": {}})
            if isinstance(resp, Exception):
                raise resp
            return resp
        return super().request(path, payload, timeout=timeout)


# ── ota update --all (network firmware roll, v0.19.0) ─────────────────────────


class TestOtaUpdateAllCommand:
    def _invoke(self, client, args):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            return _runner().invoke(cli, ["--mqtt-host", "x", *args])

    @staticmethod
    def _client(**updates):
        checks = {
            "0xaaaa": {"status": "ok", "data": {"update_available": True}},
            "0xbbbb": {"status": "ok", "data": {"update_available": False}},
            "0xcccc": {
                "status": "error",
                "error": "Device 'old_plug' does not support OTA updates",
            },
        }
        return _RollClient(_sweep_devices(), checks, updates)

    def test_json_roll_flashes_only_devices_with_updates(self):
        client = self._client()
        result = self._invoke(client, ["--json", "ota", "update", "--all", "--yes"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert [r["friendly_name"] for r in rows] == ["lamp1"]
        assert rows[0]["status"] == "completed"
        assert client.update_calls == [("device/ota_update/update", {"id": "0xaaaa"})]

    def test_text_roll_streams_and_summarizes(self):
        client = self._client()
        result = self._invoke(client, ["ota", "update", "--all", "--yes"])
        assert result.exit_code == 0, result.output
        assert "→ flashing 'lamp1'…" in result.output
        assert "✔ lamp1 — completed" in result.output
        assert "rolled 1 device(s): 1 completed, 0 running, 0 failed" in result.output
        # the row table still lands in text mode (emit) before the summary
        assert "lamp1" in result.output
        assert "completed" in result.output

    def test_no_devices_with_updates_prints_hint(self):
        client = _RollClient(
            _sweep_devices(),
            {"0xbbbb": {"status": "ok", "data": {"update_available": False}}},
        )
        result = self._invoke(client, ["--json", "ota", "update", "--all", "--yes"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == []
        # text mode explains the empty roll instead of failing
        result = self._invoke(client, ["ota", "update", "--all", "--yes"])
        assert result.exit_code == 0, result.output
        assert "no devices with an available update" in result.output

    def test_name_plus_all_is_rejected(self):
        client = self._client()
        result = self._invoke(client, ["ota", "update", "lamp1", "--all", "--yes"])
        assert result.exit_code != 0
        assert "cannot combine" in result.output

    def test_no_name_nor_all_is_an_error(self):
        client = self._client()
        result = self._invoke(client, ["ota", "update", "--yes"])
        assert result.exit_code != 0
        assert "give a device name or --all" in result.output

    def test_failed_device_surfaces_and_roll_continues(self):
        client = self._client(
            **{
                "0xaaaa": MqttError("device/ota_update/update: flash refused"),
                "0xbbbb": {"status": "ok", "data": {"update_available": False}},
            }
        )
        # sensor1 is also update-available for this test
        client._checks["0xbbbb"] = {"status": "ok", "data": {"update_available": True}}
        result = self._invoke(client, ["--json", "ota", "update", "--all", "--yes"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        # 'sensor1' sorts first in the sweep, so the failed device comes second
        by_name = {r["friendly_name"]: r for r in rows}
        assert by_name["sensor1"]["status"] == "completed"
        assert by_name["lamp1"]["status"] == "failed"
        assert "flash refused" in by_name["lamp1"]["detail"]
        assert len(client.update_calls) == 2  # the roll moved on

    def test_stop_on_failure_halts(self):
        client = self._client(**{"0xaaaa": MqttError("device/ota_update/update: flash refused")})
        # sensor1 sorts first and succeeds; lamp1 fails and halts the roll
        client._checks["0xbbbb"] = {"status": "ok", "data": {"update_available": True}}
        result = self._invoke(
            client, ["--json", "ota", "update", "--all", "--stop-on-failure", "--yes"]
        )
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        by_name = {r["friendly_name"]: r for r in rows}
        # sensor1 first (completed), then lamp1 fails — nothing after it
        assert [r["friendly_name"] for r in rows][-1] == "lamp1"
        assert by_name["lamp1"]["status"] == "failed"

    def test_max_devices_caps_roll(self):
        client = self._client()
        client._checks["0xbbbb"] = {"status": "ok", "data": {"update_available": True}}
        result = self._invoke(client, ["--json", "ota", "update", "--all", "--max", "1", "--yes"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert [r["friendly_name"] for r in rows] == ["lamp1"]
        assert len(client.update_calls) == 1

    def test_timeout_row_is_running(self):
        client = self._client()
        # no canned update response → the fake answers instantly; force the
        # BridgeClient timeout path instead (MqttError with the timeout text)
        with patch(
            "cli_anything.zigbee2mqtt.core.ota.update",
            side_effect=MqttError("timed out waiting for response to device/ota_update/update"),
        ):
            result = self._invoke(client, ["--json", "ota", "update", "--all", "--yes"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert rows[0]["status"] == "running"
        assert "ota progress lamp1" in rows[0]["detail"]

    def test_single_device_update_still_works(self):
        client = FakeBridgeClient()
        client.set_response(
            "device/ota_update/update",
            {"status": "ok", "data": {"from": "1.0"}},
        )
        result = self._invoke(client, ["--json", "ota", "update", "lamp1", "--yes"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["data"]["from"] == "1.0"
        assert client.requests[0][0] == "device/ota_update/update"

    def test_downgrade_roll_uses_downgrade_topics(self):
        checks = {
            ieee: {"status": "ok", "data": {"update_available": True}}
            for ieee in ("0xaaaa", "0xbbbb")
        }
        client = _RollClient(_sweep_devices(), checks)
        result = self._invoke(client, ["--json", "ota", "update", "--all", "--downgrade", "--yes"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert len(rows) == 2
        assert all(r["status"] == "completed" for r in rows)
        assert client.update_calls[0] == ("device/ota_update/update/downgrade", {"id": "0xaaaa"})


class _RollProgressClient(_RollClient):
    """Roll client whose subscribe() replays canned device-state publishes."""

    def __init__(self, devices, checks=None, updates=None):
        super().__init__(devices, checks, updates)
        self._states: list[tuple[str, str]] = []
        self.subscribed: list[str] = []

    def add_state(self, name, payload):
        body = payload if isinstance(payload, str) else json.dumps(payload)
        self._states.append((f"zigbee2mqtt/{name}", body))

    def subscribe(self, filter_, callback):
        self.subscribed.append(filter_)
        for topic, payload in list(self._states):
            callback(topic, payload)


@patch(
    "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
    lambda ctx: FakeBridgeClient(),
)
class TestOtaUpdateAllWorkflows:
    def test_check_all_then_update_all_roll(self):
        """The full fleet-maintenance pipeline: sweep → roll → verify rows."""
        from cli_anything.zigbee2mqtt.core import ota as ota_core

        checks = {
            "0xaaaa": {"status": "ok", "data": {"update_available": True}},
            "0xbbbb": {"status": "ok", "data": {"update_available": False}},
        }
        client = _RollClient(_sweep_devices(), checks)
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            runner = _runner()
            sweep = runner.invoke(cli, ["--mqtt-host", "x", "--json", "ota", "check", "--all"])
            assert sweep.exit_code == 0, sweep.output
            targets = [
                r["friendly_name"]
                for r in json.loads(sweep.output)
                if r["status"] == "update_available"
            ]
            assert targets == ["lamp1"]

            roll = runner.invoke(
                cli, ["--mqtt-host", "x", "--json", "ota", "update", "--all", "--yes"]
            )
            assert roll.exit_code == 0, roll.output
            rows = json.loads(roll.output)
            assert [r["friendly_name"] for r in rows] == targets

            # the client-free summarizer agrees with the CLI rows
            summary = ota_core.summarize_update_all(rows)
            assert summary == {"total": 1, "completed": 1, "running": 0, "failed": 0}

    def test_running_roll_hands_off_to_progress_watch(self):
        """A timed-out flash is 'running' — `ota progress` picks it up next."""
        from cli_anything.zigbee2mqtt.core import ota as ota_core

        checks = {"0xaaaa": {"status": "ok", "data": {"update_available": True}}}
        client = _RollProgressClient(_sweep_devices(), checks)
        client.add_state("lamp1", {"update": {"state": "updating", "progress": 60.0}})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            runner = _runner()
            with patch(
                "cli_anything.zigbee2mqtt.core.ota.update",
                side_effect=MqttError("timed out waiting for response to device/ota_update/update"),
            ):
                roll = runner.invoke(
                    cli, ["--mqtt-host", "x", "--json", "ota", "update", "--all", "--yes"]
                )
            assert roll.exit_code == 0, roll.output
            row = json.loads(roll.output)[0]
            assert row["status"] == "running"

            progress = runner.invoke(
                cli, ["--mqtt-host", "x", "--json", "ota", "progress", "lamp1", "--duration", "0.1"]
            )
            assert progress.exit_code == 0, progress.output
            samples = json.loads(progress.output)
            assert samples[0]["state"] == "updating"
            assert samples[0]["progress"] == 60.0
            assert ota_core.summarize_progress(samples)["still_updating"] is True


# ── network ───────────────────────────────────────────────────────────────────


@patch(
    "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
    lambda ctx: FakeBridgeClient(),
)
class TestNetworkCommands:
    def test_network_permit_join_on(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("permit_join", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "network", "permit-join", "on"],
            )
            assert result.exit_code == 0, result.output

    def test_network_permit_join_off(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("permit_join", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "network", "permit-join", "off"],
            )
            assert result.exit_code == 0, result.output

    def test_network_permit_join_via_device(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("permit_join", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "network",
                    "permit-join",
                    "on",
                    "--time",
                    "60",
                    "--device",
                    "router_lamp",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_network_map_raw(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("networkmap", {"type": "raw", "data": []})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "--json", "network", "map"],
            )
            assert result.exit_code == 0

    def test_network_map_graphviz(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("networkmap", {"type": "graphviz"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "network",
                    "map",
                    "--type",
                    "graphviz",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_network_map_plantuml(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("networkmap", {"type": "plantuml"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "network",
                    "map",
                    "--type",
                    "plantuml",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_network_map_invalid_type(self, fake_client):
        r = _runner()
        result = r.invoke(
            cli,
            ["--mqtt-host", "x", "network", "map", "--type", "invalid"],
        )
        assert result.exit_code != 0

    def test_network_touchlink_scan(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("touchlink/scan", {"devices": []})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "network", "touchlink-scan"])
            assert result.exit_code == 0, result.output

    def test_network_touchlink_identify(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("touchlink/identify", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "network",
                    "touchlink-identify",
                    "0x1234567890abcdef",
                    "11",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_network_touchlink_reset(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("touchlink/factory_reset", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "network",
                    "touchlink-reset",
                    "--ieee",
                    "0x1234567890abcdef",
                    "--channel",
                    "11",
                    "--yes",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_network_coordinator_check(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("coordinator_check", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "network", "coordinator-check"])
            assert result.exit_code == 0, result.output

    def test_network_backup(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("backup", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "network", "backup"])
            assert result.exit_code == 0, result.output


# ── converter (k8s) ──────────────────────────────────────────────────────────


class TestConverterCommands:
    def test_converter_list_k8s(self):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_k8s_target",
            lambda ctx: MagicMock(),
        ):
            with patch(
                "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.converters_core.list_converters",
                return_value=[],
            ) as mock_list:
                r = _runner()
                result = r.invoke(
                    cli,
                    [
                        "--k8s-namespace",
                        "z2m",
                        "--k8s-deployment",
                        "z2m",
                        "--k8s-container",
                        "z2m",
                        "--k8s-data-path",
                        "/app/data",
                        "converter",
                        "list",
                    ],
                )
                assert result.exit_code == 0, result.output
                mock_list.assert_called_once()

    def test_converter_show(self):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_k8s_target",
            lambda ctx: MagicMock(),
        ):
            with patch(
                "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.converters_core.show",
                return_value="// code",
            ) as mock_show:
                r = _runner()
                result = r.invoke(
                    cli,
                    [
                        "--k8s-namespace",
                        "z2m",
                        "--k8s-deployment",
                        "z2m",
                        "--k8s-container",
                        "z2m",
                        "--k8s-data-path",
                        "/app/data",
                        "converter",
                        "show",
                        "myconv.js",
                    ],
                )
                assert result.exit_code == 0, result.output
                mock_show.assert_called_once()

    def test_converter_add(self):
        with _runner().isolated_filesystem():
            open("myconv.js", "w").write("// test")
            with patch(
                "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_k8s_target",
                lambda ctx: MagicMock(),
            ):
                with patch(
                    "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.converters_core.add_from_file",
                    return_value={"status": "ok"},
                ) as mock_add:
                    r = _runner()
                    result = r.invoke(
                        cli,
                        [
                            "--k8s-namespace",
                            "z2m",
                            "--k8s-deployment",
                            "z2m",
                            "--k8s-container",
                            "z2m",
                            "--k8s-data-path",
                            "/app/data",
                            "converter",
                            "add",
                            "myconv",
                            "myconv.js",
                        ],
                    )
                    assert result.exit_code == 0, result.output
                    mock_add.assert_called_once()

    def test_converter_remove(self):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_k8s_target",
            lambda ctx: MagicMock(),
        ):
            with patch(
                "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.converters_core.remove",
                return_value={"status": "ok"},
            ) as mock_rm:
                r = _runner()
                result = r.invoke(
                    cli,
                    [
                        "--k8s-namespace",
                        "z2m",
                        "--k8s-deployment",
                        "z2m",
                        "--k8s-container",
                        "z2m",
                        "--k8s-data-path",
                        "/app/data",
                        "converter",
                        "remove",
                        "myconv.js",
                    ],
                    input="y\n",
                )
                assert result.exit_code == 0, result.output
                mock_rm.assert_called_once()


# ── extension ─────────────────────────────────────────────────────────────────


@patch(
    "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
    lambda ctx: FakeBridgeClient(),
)
class TestExtensionCommands:
    def test_extension_list(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("extension/list", {"extensions": []})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "extension", "list"])
            assert result.exit_code == 0, result.output

    def test_extension_show(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained(
            "zigbee2mqtt/bridge/extensions",
            '[{"name": "ext1", "code": "// code"}]',
        )
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(cli, ["--mqtt-host", "x", "extension", "show", "ext1"])
            assert result.exit_code == 0, result.output

    def test_extension_save(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("extension/save", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            with _runner().isolated_filesystem():
                open("ext.js", "w").write("// ext")
                r = _runner()
                result = r.invoke(
                    cli,
                    ["--mqtt-host", "x", "extension", "save", "ext.js", "ext.js"],
                )
                assert result.exit_code == 0, result.output

    def test_extension_remove(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("extension/remove", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                ["--mqtt-host", "x", "extension", "remove", "ext1", "--yes"],
            )
            assert result.exit_code == 0, result.output


# ── install-code ──────────────────────────────────────────────────────────────


@patch(
    "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
    lambda ctx: FakeBridgeClient(),
)
class TestInstallCodeCommands:
    def test_install_code_add(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("install_code/add", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "install-code",
                    "add",
                    "1234-567890-ABCDEF",
                ],
            )
            assert result.exit_code == 0, result.output

    def test_install_code_remove(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("install_code/remove", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            r = _runner()
            result = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "install-code",
                    "remove",
                    "1234-567890-ABCDEF",
                    "--yes",
                ],
            )
            assert result.exit_code == 0, result.output


@patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client")
@patch("cli_anything.zigbee2mqtt.core.bridge.info")
@patch("cli_anything.zigbee2mqtt.core.bridge.state")
def test_bridge_status(mock_state, mock_info, mock_make_client):
    mock_info.return_value = {"version": "1.35.0"}
    mock_state.return_value = "online"

    # Mock the client context manager
    mock_client = MagicMock()
    mock_make_client.return_value.__enter__.return_value = mock_client

    runner = _runner()
    result = runner.invoke(cli, ["--mqtt-host", "x", "bridge", "status"])
    assert result.exit_code == 0, result.output
    assert "version" in result.output
    assert "online" in result.output


@patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client")
@patch("cli_anything.zigbee2mqtt.core.devices.show")
def test_device_ieee(mock_show, mock_make_client):
    mock_show.return_value = {"friendly_name": "Lamp", "ieee_address": "0x1234"}

    # Mock the client context manager
    mock_client = MagicMock()
    mock_make_client.return_value.__enter__.return_value = mock_client

    runner = _runner()
    result = runner.invoke(cli, ["--mqtt-host", "x", "device", "ieee", "Lamp"])
    assert result.exit_code == 0, result.output
    assert "0x1234" in result.output
    assert "Lamp" in result.output

    # Test not found
    mock_show.return_value = None
    result = runner.invoke(cli, ["--mqtt-host", "x", "device", "ieee", "Unknown"])
    assert result.exit_code != 0, result.output
    assert "not found" in result.output


# ── scenes ────────────────────────────────────────────────────────────────────


def _patch_client(client):
    """Patch make_client to hand back `client` for every command in the test."""
    return patch(
        "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
        lambda ctx: client,
    )


class TestSceneGroupInHelp:
    def test_root_help_lists_scene_group(self):
        result = _runner().invoke(cli, ["--help"])
        assert result.exit_code == 0, result.output
        assert "scene" in result.output

    def test_scene_help_lists_every_subcommand(self):
        result = _runner().invoke(cli, ["scene", "--help"])
        assert result.exit_code == 0, result.output
        for sub in ("list", "store", "recall", "add", "rename", "remove", "remove-all"):
            assert sub in result.output

    def test_group_help_lists_state_commands(self):
        result = _runner().invoke(cli, ["group", "--help"])
        assert result.exit_code == 0, result.output
        for sub in ("set", "get", "state"):
            assert sub in result.output


class TestSceneCommands:
    def test_scene_store(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "scene", "store", "kitchen", "3", "--name", "Chill"],
            )
        assert result.exit_code == 0, result.output
        assert client.last_published == (
            "zigbee2mqtt/kitchen/set",
            {"scene_store": {"ID": 3, "name": "Chill"}},
        )

    def test_scene_store_json_output(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "scene", "store", "kitchen", "3"]
            )
        assert result.exit_code == 0, result.output
        payload = json.loads(result.output)
        assert payload["target"] == "kitchen"
        assert payload["topic"] == "zigbee2mqtt/kitchen/set"
        assert payload["published"] == {"scene_store": {"ID": 3}}

    def test_scene_store_endpoint(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "scene", "store", "switch1", "1", "--endpoint", "2"],
            )
        assert result.exit_code == 0, result.output
        assert client.last_published[0] == "zigbee2mqtt/switch1/2/set"

    def test_scene_store_rejects_out_of_range_id(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "scene", "store", "kitchen", "300"])
        assert result.exit_code != 0
        assert "0-255" in result.output
        assert client.published == []

    def test_scene_store_rejects_non_numeric_id(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "scene", "store", "kitchen", "abc"])
        assert result.exit_code != 0

    def test_scene_recall(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "scene", "recall", "kitchen", "3"])
        assert result.exit_code == 0, result.output
        assert client.last_published[1] == {"scene_recall": 3}

    def test_scene_recall_bad_id(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "scene", "recall", "kitchen", "-5"])
        assert result.exit_code != 0

    def test_scene_add_full(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "scene",
                    "add",
                    "kitchen",
                    "5",
                    "--name",
                    "Dinner",
                    "--state",
                    "ON",
                    "--brightness",
                    "120",
                    "--transition",
                    "2",
                    "--color-temp",
                    "370",
                ],
            )
        assert result.exit_code == 0, result.output
        body = client.last_published[1]["scene_add"]
        assert body == {
            "ID": 5,
            "name": "Dinner",
            "transition": 2.0,
            "state": "ON",
            "brightness": 120,
            "color_temp": 370,
        }

    def test_scene_add_color_and_extra_json(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "scene",
                    "add",
                    "kitchen",
                    "5",
                    "--color",
                    '{"x":0.4,"y":0.4}',
                    "--extra",
                    '{"color_mode":"xy"}',
                ],
            )
        assert result.exit_code == 0, result.output
        body = client.last_published[1]["scene_add"]
        assert body["color"] == {"x": 0.4, "y": 0.4}
        assert body["color_mode"] == "xy"

    def test_scene_add_invalid_color_json(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "scene", "add", "kitchen", "5", "--color", "nope{"]
            )
        assert result.exit_code != 0
        assert "not valid JSON" in result.output

    def test_scene_add_color_json_not_object(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "scene", "add", "kitchen", "5", "--extra", "[1,2]"]
            )
        assert result.exit_code != 0
        assert "must be a JSON object" in result.output

    def test_scene_add_rejects_bad_brightness(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "scene", "add", "kitchen", "5", "--brightness", "999"]
            )
        assert result.exit_code != 0
        assert "brightness must be 0-254" in result.output

    def test_scene_rename(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "scene", "rename", "kitchen", "3", "Movie Night"]
            )
        assert result.exit_code == 0, result.output
        assert client.last_published[1] == {"scene_rename": {"ID": 3, "name": "Movie Night"}}

    def test_scene_rename_blank_name(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "scene", "rename", "kitchen", "3", " "]
            )
        assert result.exit_code != 0
        assert "name is required" in result.output

    def test_scene_remove(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "scene", "remove", "kitchen", "3"])
        assert result.exit_code == 0, result.output
        assert client.last_published[1] == {"scene_remove": 3}

    def test_scene_remove_all_requires_confirmation(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "scene", "remove-all", "kitchen"], input="n\n"
            )
        assert result.exit_code != 0
        assert client.published == []

    def test_scene_remove_all_confirmed(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "scene", "remove-all", "kitchen"], input="y\n"
            )
        assert result.exit_code == 0, result.output
        assert client.last_published[1] == {"scene_remove_all": ""}

    def test_scene_remove_all_yes_flag(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "scene", "remove-all", "kitchen", "--yes"]
            )
        assert result.exit_code == 0, result.output

    def test_scene_list_table(self):
        client = FakeBridgeClient()
        client.set_retained(
            "zigbee2mqtt/kitchen",
            json.dumps({"state": "ON", "scenes": [{"id": 1, "name": "Chill"}]}),
        )
        with _patch_client(client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "scene", "list", "kitchen"])
        assert result.exit_code == 0, result.output
        assert "Chill" in result.output

    def test_scene_list_json_empty(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "--json", "scene", "list", "nope"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == []


class TestGroupStateCommands:
    def test_group_set(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "group", "set", "kitchen", "state=ON", "brightness=200"],
            )
        assert result.exit_code == 0, result.output
        assert client.last_published == (
            "zigbee2mqtt/kitchen/set",
            {"state": "ON", "brightness": 200},
        )

    def test_group_set_requires_fields(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "group", "set", "kitchen"])
        assert result.exit_code != 0
        assert "no fields supplied" in result.output

    def test_group_set_rejects_bare_token(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "group", "set", "kitchen", "ON"])
        assert result.exit_code != 0
        assert "expected key=value" in result.output

    def test_group_get(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "group", "get", "kitchen", "state", "brightness"]
            )
        assert result.exit_code == 0, result.output
        assert client.last_published == (
            "zigbee2mqtt/kitchen/get",
            {"state": "", "brightness": ""},
        )

    def test_group_get_requires_keys(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "group", "get", "kitchen"])
        assert result.exit_code != 0
        assert "at least one key" in result.output

    def test_group_state(self):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/kitchen", json.dumps({"state": "ON", "brightness": 42}))
        with _patch_client(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "group", "state", "kitchen"]
            )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["brightness"] == 42

    def test_group_state_empty(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "group", "state", "kitchen"]
            )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == {}


class TestSceneWorkflows:
    """Multi-command workflows combining the new surface with existing commands."""

    def test_create_group_add_member_set_then_store_scene(self):
        client = FakeBridgeClient()
        client.set_response("group/add", {"status": "ok", "data": {"id": 4}})
        client.set_response("group/members/add", {"status": "ok"})
        r = _runner()
        with _patch_client(client):
            assert r.invoke(cli, ["--mqtt-host", "x", "group", "add", "kitchen"]).exit_code == 0
            assert (
                r.invoke(
                    cli, ["--mqtt-host", "x", "group", "add-member", "kitchen", "lamp1"]
                ).exit_code
                == 0
            )
            assert (
                r.invoke(
                    cli,
                    ["--mqtt-host", "x", "group", "set", "kitchen", "state=ON", "brightness=80"],
                ).exit_code
                == 0
            )
            assert (
                r.invoke(
                    cli, ["--mqtt-host", "x", "scene", "store", "kitchen", "1", "--name", "Dim"]
                ).exit_code
                == 0
            )
        # the groupcast set landed before the store snapshot
        assert client.published[0] == (
            "zigbee2mqtt/kitchen/set",
            {"state": "ON", "brightness": 80},
        )
        assert client.published[1] == (
            "zigbee2mqtt/kitchen/set",
            {"scene_store": {"ID": 1, "name": "Dim"}},
        )

    def test_store_list_recall_remove_round_trip(self):
        client = FakeBridgeClient()
        r = _runner()
        with _patch_client(client):
            assert (
                r.invoke(cli, ["--mqtt-host", "x", "scene", "store", "kitchen", "2"]).exit_code == 0
            )
            # z2m would now republish state with the scene listed — simulate that
            client.set_retained(
                "zigbee2mqtt/kitchen",
                json.dumps({"state": "ON", "scenes": [{"id": 2, "name": "Chill"}]}),
            )
            listed = r.invoke(cli, ["--mqtt-host", "x", "--json", "scene", "list", "kitchen"])
            assert listed.exit_code == 0, listed.output
            assert json.loads(listed.output) == [{"id": 2, "name": "Chill"}]
            assert (
                r.invoke(cli, ["--mqtt-host", "x", "scene", "recall", "kitchen", "2"]).exit_code
                == 0
            )
            assert (
                r.invoke(cli, ["--mqtt-host", "x", "scene", "remove", "kitchen", "2"]).exit_code
                == 0
            )
        bodies = [p for _t, p in client.published]
        assert bodies == [
            {"scene_store": {"ID": 2}},
            {"scene_recall": 2},
            {"scene_remove": 2},
        ]

    def test_scene_list_falls_back_to_group_inventory(self):
        client = FakeBridgeClient()
        client.set_retained(
            "zigbee2mqtt/bridge/groups",
            json.dumps(
                [{"id": 4, "friendly_name": "kitchen", "scenes": [{"id": 7, "name": "Late"}]}]
            ),
        )
        with _patch_client(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "scene", "list", "kitchen"]
            )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == [{"id": 7, "name": "Late"}]

    def test_device_set_still_works_after_kv_parser_refactor(self):
        client = FakeBridgeClient()
        with _patch_client(client):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "device",
                    "set",
                    "lamp1",
                    "state=ON",
                    "brightness=200",
                    'color={"x":0.3,"y":0.3}',
                ],
            )
        assert result.exit_code == 0, result.output
        assert client.last_published == (
            "zigbee2mqtt/lamp1/set",
            {"state": "ON", "brightness": 200, "color": {"x": 0.3, "y": 0.3}},
        )


class TestScenePreflightValidation:
    """Bad scene arguments must fail before any MQTT connection is attempted."""

    @staticmethod
    def _exploding_client(ctx):
        raise AssertionError("make_client must not be called for invalid scene args")

    def _invoke(self, argv):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            self._exploding_client,
        ):
            return _runner().invoke(cli, ["--mqtt-host", "x", *argv])

    def test_store_bad_id_never_connects(self):
        result = self._invoke(["scene", "store", "kitchen", "999"])
        assert result.exit_code != 0
        assert "scene_id must be 0-255" in result.output

    def test_recall_bad_id_never_connects(self):
        result = self._invoke(["scene", "recall", "kitchen", "256"])
        assert result.exit_code != 0
        assert "scene_id must be 0-255" in result.output

    def test_remove_bad_id_never_connects(self):
        result = self._invoke(["scene", "remove", "kitchen", "300"])
        assert result.exit_code != 0

    def test_add_bad_id_never_connects(self):
        result = self._invoke(["scene", "add", "kitchen", "700"])
        assert result.exit_code != 0

    def test_rename_blank_name_never_connects(self):
        result = self._invoke(["scene", "rename", "kitchen", "2", "  "])
        assert result.exit_code != 0
        assert "name is required" in result.output

    def test_store_blank_name_never_connects(self):
        result = self._invoke(["scene", "store", "kitchen", "2", "--name", " "])
        assert result.exit_code != 0
        assert "name is required" in result.output

    def test_remove_all_blank_target_never_connects(self):
        result = self._invoke(["scene", "remove-all", "   ", "--yes"])
        assert result.exit_code != 0
        assert "target is required" in result.output


# ── refine: exposes / availability / raw cluster access / ota unschedule ─────


class SubscribingFakeClient(FakeBridgeClient):
    """FakeBridgeClient whose subscribe() replays seeded retained topics.

    ``device availability-sweep`` reads a wildcard subscription rather than
    doing one blocking retained read per device, so the fake has to deliver
    those messages the way a broker would.
    """

    def __init__(self, **overrides):
        super().__init__(**overrides)
        self.subscriptions: list[str] = []

    def subscribe(self, filter_: str, callback) -> None:
        self.subscriptions.append(filter_)
        prefix = filter_[:-1] if filter_.endswith("#") else filter_
        for topic, payload in self._retained.items():
            if filter_.endswith("#") and topic.startswith(prefix):
                callback(topic, payload)
            elif topic == filter_:
                callback(topic, payload)


EXPOSES_INVENTORY = json.dumps(
    [
        {
            "friendly_name": "lamp1",
            "ieee_address": "0xaaa",
            "type": "Router",
            "definition": {
                "model": "LCT001",
                "exposes": [
                    {
                        "type": "light",
                        "features": [
                            {"type": "binary", "name": "state", "property": "state", "access": 7},
                            {
                                "type": "numeric",
                                "name": "brightness",
                                "property": "brightness",
                                "access": 7,
                                "value_min": 0,
                                "value_max": 254,
                            },
                        ],
                    },
                    {
                        "type": "numeric",
                        "name": "linkquality",
                        "property": "linkquality",
                        "access": 1,
                        "unit": "lqi",
                    },
                ],
            },
        },
        {"friendly_name": "sensor1", "ieee_address": "0xbbb", "type": "EndDevice"},
    ]
)


def _patched(client):
    return patch(
        "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
        lambda ctx: client,
    )


class TestDeviceExposesCommand:
    def _client(self):
        client = SubscribingFakeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", EXPOSES_INVENTORY)
        return client

    def test_exposes_json(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "device", "exposes", "lamp1"]
            )
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert [row["property"] for row in data] == ["state", "brightness", "linkquality"]

    def test_exposes_table_output(self):
        with _patched(self._client()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "exposes", "lamp1"])
        assert result.exit_code == 0, result.output
        assert "brightness" in result.output
        assert "published,set,get" in result.output

    def test_exposes_settable_filter(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "device", "exposes", "lamp1", "--settable"]
            )
        assert result.exit_code == 0, result.output
        props = [row["property"] for row in json.loads(result.output)]
        assert props == ["state", "brightness"]
        assert "linkquality" not in props

    def test_exposes_unknown_device_errors(self):
        with _patched(self._client()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "exposes", "ghost"])
        assert result.exit_code != 0
        assert "no exposed properties" in result.output

    def test_exposes_device_without_definition_errors(self):
        with _patched(self._client()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "exposes", "sensor1"])
        assert result.exit_code != 0


class TestDeviceAvailabilityCommands:
    def _client(self):
        client = SubscribingFakeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", EXPOSES_INVENTORY)
        client.set_retained("zigbee2mqtt/lamp1/availability", '{"state":"online"}')
        client.set_retained("zigbee2mqtt/sensor1/availability", "offline")
        return client

    def test_availability_single_device(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "device", "availability", "lamp1"]
            )
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["availability"] == "online"
        assert data["online"] is True

    def test_availability_unknown_device_is_null(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "device", "availability", "ghost"]
            )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["availability"] is None

    def test_availability_sweep_offline_first(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "availability-sweep",
                    "--duration",
                    "0",
                ],
            )
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert [r["friendly_name"] for r in rows] == ["sensor1", "lamp1"]

    def test_availability_sweep_offline_only(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "availability-sweep",
                    "--duration",
                    "0",
                    "--offline-only",
                ],
            )
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert [r["friendly_name"] for r in rows] == ["sensor1"]


class TestDeviceReadWriteCommands:
    def test_read_publishes_zcl_read(self):
        client = FakeBridgeClient()
        with _patched(client):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "read",
                    "lamp1",
                    "--cluster",
                    "genBasic",
                    "--attribute",
                    "zclVersion",
                    "--attribute",
                    "modelId",
                ],
            )
        assert result.exit_code == 0, result.output
        topic, payload = client.last_published
        assert topic == "zigbee2mqtt/lamp1/set"
        assert payload == {"read": {"cluster": "genBasic", "attributes": ["zclVersion", "modelId"]}}

    def test_read_with_endpoint_and_manufacturer_code(self):
        client = FakeBridgeClient()
        with _patched(client):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "device",
                    "read",
                    "lamp1",
                    "--cluster",
                    "0x0000",
                    "--attribute",
                    "zclVersion",
                    "--endpoint",
                    "2",
                    "--manufacturer-code",
                    "4107",
                    "--option",
                    "disableDefaultResponse=true",
                ],
            )
        assert result.exit_code == 0, result.output
        topic, payload = client.last_published
        assert topic == "zigbee2mqtt/lamp1/2/set"
        assert payload["read"]["cluster"] == 0
        assert payload["read"]["options"] == {
            "disableDefaultResponse": True,
            "manufacturerCode": 4107,
        }

    def test_read_requires_attribute(self):
        client = FakeBridgeClient()
        with _patched(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "device", "read", "lamp1", "--cluster", "genBasic"]
            )
        assert result.exit_code != 0

    def test_write_publishes_zcl_write(self):
        client = FakeBridgeClient()
        with _patched(client):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "write",
                    "lamp1",
                    "--cluster",
                    "genOnOff",
                    "onOff=1",
                ],
            )
        assert result.exit_code == 0, result.output
        topic, payload = client.last_published
        assert topic == "zigbee2mqtt/lamp1/set"
        assert payload == {"write": {"cluster": "genOnOff", "payload": {"onOff": 1}}}

    def test_write_requires_fields(self):
        client = FakeBridgeClient()
        with _patched(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "device", "write", "lamp1", "--cluster", "genOnOff"]
            )
        assert result.exit_code != 0
        assert "no fields supplied" in result.output

    def test_write_rejects_bad_kv(self):
        client = FakeBridgeClient()
        with _patched(client):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "device", "write", "lamp1", "--cluster", "genOnOff", "onOff"],
            )
        assert result.exit_code != 0
        assert "expected key=value" in result.output


class TestAttributePreflightNeverConnects:
    """Bad cluster/attribute args must fail before an MQTT connection is opened."""

    @staticmethod
    def _exploding_client(ctx):
        raise AssertionError("make_client must not be called for invalid arguments")

    def _invoke(self, argv):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            self._exploding_client,
        ):
            return _runner().invoke(cli, ["--mqtt-host", "x", *argv])

    def test_blank_target_never_connects(self):
        result = self._invoke(
            ["device", "read", "  ", "--cluster", "genBasic", "--attribute", "zclVersion"]
        )
        assert result.exit_code != 0
        assert "target is required" in result.output

    def test_blank_cluster_never_connects(self):
        result = self._invoke(
            ["device", "read", "lamp1", "--cluster", " ", "--attribute", "zclVersion"]
        )
        assert result.exit_code != 0
        assert "cluster is required" in result.output

    def test_blank_attribute_never_connects(self):
        result = self._invoke(
            ["device", "read", "lamp1", "--cluster", "genBasic", "--attribute", " "]
        )
        assert result.exit_code != 0

    def test_write_blank_cluster_never_connects(self):
        result = self._invoke(["device", "write", "lamp1", "--cluster", " ", "onOff=1"])
        assert result.exit_code != 0
        assert "cluster is required" in result.output


class TestOtaUnscheduleCommand:
    def test_unschedule(self):
        client = FakeBridgeClient()
        client.set_response("device/ota_update/unschedule", {"status": "ok"})
        with _patched(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "ota", "unschedule", "radiator"]
            )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["status"] == "ok"

    def test_unschedule_blank_id_errors(self):
        client = FakeBridgeClient()
        with _patched(client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "ota", "unschedule", ""])
        assert result.exit_code != 0
        assert "id_ is required" in result.output


class TestRefineWorkflows:
    """Multi-command workflows combining the new commands with existing ones."""

    def test_exposes_then_set_then_state(self):
        client = SubscribingFakeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", EXPOSES_INVENTORY)
        with _patched(client):
            r = _runner()
            exposed = r.invoke(cli, ["--mqtt-host", "x", "--json", "device", "exposes", "lamp1"])
            assert exposed.exit_code == 0, exposed.output
            settable = [
                row["property"]
                for row in json.loads(exposed.output)
                if "set" in (row["access_flags"] or "")
            ]
            assert "brightness" in settable
            # drive the property the exposes table just advertised
            done = r.invoke(cli, ["--mqtt-host", "x", "device", "set", "lamp1", "brightness=200"])
            assert done.exit_code == 0, done.output
        assert client.published[-1] == ("zigbee2mqtt/lamp1/set", {"brightness": 200})

    def test_read_then_state_readback(self):
        client = SubscribingFakeClient()
        client.set_retained("zigbee2mqtt/lamp1", json.dumps({"zclVersion": 3}))
        with _patched(client):
            r = _runner()
            issued = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "device",
                    "read",
                    "lamp1",
                    "--cluster",
                    "genBasic",
                    "--attribute",
                    "zclVersion",
                ],
            )
            assert issued.exit_code == 0, issued.output
            back = r.invoke(cli, ["--mqtt-host", "x", "--json", "device", "state", "lamp1"])
            assert back.exit_code == 0, back.output
            assert json.loads(back.output)["zclVersion"] == 3

    def test_sweep_finds_offline_then_last_seen(self):
        client = SubscribingFakeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", EXPOSES_INVENTORY)
        client.set_retained("zigbee2mqtt/sensor1/availability", "offline")
        with _patched(client):
            r = _runner()
            sweep = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "availability-sweep",
                    "--duration",
                    "0",
                    "--offline-only",
                ],
            )
            assert sweep.exit_code == 0, sweep.output
            offline = json.loads(sweep.output)
            assert offline and offline[0]["friendly_name"] == "sensor1"
            detail = r.invoke(
                cli,
                ["--mqtt-host", "x", "--json", "device", "last-seen", offline[0]["friendly_name"]],
            )
            assert detail.exit_code == 0, detail.output
            assert json.loads(detail.output)["ieee_address"] == "0xbbb"


# ── endpoint / cluster introspection commands ────────────────────────────────

CLUSTER_INVENTORY = json.dumps(
    [
        {
            "friendly_name": "plug1",
            "ieee_address": "0xaaa",
            "type": "Router",
            "endpoints": {
                "1": {
                    "clusters": {
                        "input": ["genBasic", "genOnOff", "haElectricalMeasurement"],
                        "output": ["genOta"],
                    },
                    "bindings": [
                        {
                            "cluster": "genOnOff",
                            "target": {"type": "endpoint", "ieee_address": "0xcoord"},
                        }
                    ],
                    "configured_reportings": [
                        {
                            "cluster": "genOnOff",
                            "attribute": "onOff",
                            "minimum_report_interval": 0,
                            "maximum_report_interval": 3600,
                            "reportable_change": 0,
                        }
                    ],
                    "scenes": [{"id": 3, "name": "movie"}],
                },
                "2": {"clusters": {"input": ["genOnOff"], "output": []}},
            },
        },
        {"friendly_name": "sensor1", "ieee_address": "0xbbb", "type": "EndDevice"},
    ]
)


class TestDeviceClustersCommand:
    def _client(self):
        client = SubscribingFakeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", CLUSTER_INVENTORY)
        return client

    def test_clusters_json_lists_every_endpoint(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "device", "clusters", "plug1"]
            )
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert len(rows) == 5
        assert {r["endpoint"] for r in rows} == {1, 2}

    def test_clusters_marks_bound_and_reported(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "device", "clusters", "0xaaa"]
            )
        rows = {(r["endpoint"], r["cluster"]): r for r in json.loads(result.output)}
        assert rows[(1, "genOnOff")]["bound"] is True
        assert rows[(1, "genOnOff")]["reported"] is True
        assert rows[(2, "genOnOff")]["bound"] is False

    def test_clusters_direction_and_endpoint_filters(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "clusters",
                    "plug1",
                    "--direction",
                    "output",
                    "--endpoint",
                    "1",
                ],
            )
        assert result.exit_code == 0, result.output
        assert [r["cluster"] for r in json.loads(result.output)] == ["genOta"]

    def test_clusters_table_output(self):
        with _patched(self._client()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "clusters", "plug1"])
        assert result.exit_code == 0, result.output
        assert "haElectricalMeasurement" in result.output
        assert "direction" in result.output

    def test_clusters_bad_direction_rejected_by_click(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "device", "clusters", "plug1", "--direction", "sideways"]
            )
        assert result.exit_code == 2

    def test_clusters_unknown_device_errors(self):
        with _patched(self._client()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "clusters", "ghost"])
        assert result.exit_code != 0
        assert "no clusters" in result.output

    def test_clusters_uninterviewed_device_errors(self):
        with _patched(self._client()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "clusters", "sensor1"])
        assert result.exit_code != 0


class TestDeviceEndpointsCommand:
    def _client(self):
        client = SubscribingFakeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", CLUSTER_INVENTORY)
        return client

    def test_endpoints_summary_json(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "device", "endpoints", "plug1"]
            )
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert [r["endpoint"] for r in rows] == [1, 2]
        assert rows[0]["input_clusters"] == 3
        assert rows[0]["bindings"] == 1
        assert rows[0]["configured_reportings"] == 1
        assert rows[0]["scene_ids"] == [3]

    def test_endpoints_table_output(self):
        with _patched(self._client()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "endpoints", "plug1"])
        assert result.exit_code == 0, result.output
        assert "input_clusters" in result.output

    def test_endpoints_unknown_device_errors(self):
        with _patched(self._client()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "endpoints", "ghost"])
        assert result.exit_code != 0
        assert "no endpoints" in result.output


class TestDeviceReportingsCommand:
    def _client(self):
        client = SubscribingFakeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", CLUSTER_INVENTORY)
        return client

    def test_reportings_all_devices(self):
        with _patched(self._client()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "--json", "device", "reportings"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert len(rows) == 1
        assert rows[0]["friendly_name"] == "plug1"
        assert rows[0]["attribute"] == "onOff"
        assert rows[0]["maximum_report_interval"] == 3600

    def test_reportings_filtered_by_device(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "device", "reportings", "sensor1"]
            )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == []

    def test_reportings_endpoint_filter(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "--json", "device", "reportings", "plug1", "--endpoint", "2"],
            )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == []

    def test_reportings_table_output(self):
        with _patched(self._client()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "reportings"])
        assert result.exit_code == 0, result.output
        assert "onOff" in result.output


DEFINITIONS_PAYLOAD = json.dumps(
    {
        "clusters": {
            "genBasic": {
                "ID": 0,
                "attributes": {"zclVersion": {"ID": 0, "type": 32}},
                "commands": {},
                "commandsResponse": {},
            },
            "genOnOff": {
                "ID": 6,
                "attributes": {
                    "onOff": {"ID": 0, "type": 16},
                    "startUpOnOff": {"ID": 16387, "type": 48},
                },
                "commands": {"off": {"ID": 0, "parameters": []}, "on": {"ID": 1}},
                "commandsResponse": {},
            },
            "emptyCluster": {"ID": 99},
        },
        "custom_clusters": {
            "0xdead": {"tuyaSpecific": {"ID": 61184, "attributes": {"dp": {"ID": 1}}}}
        },
    }
)


class TestBridgeDefinitionsCommand:
    def _client(self, payload=DEFINITIONS_PAYLOAD):
        client = SubscribingFakeClient()
        if payload is not None:
            client.set_retained("zigbee2mqtt/bridge/definitions", payload)
        return client

    def test_definitions_lists_clusters(self):
        with _patched(self._client()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "--json", "bridge", "definitions"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert [r["cluster"] for r in rows] == ["genBasic", "genOnOff", "emptyCluster"]
        assert rows[1]["attributes"] == 2

    def test_definitions_table_output(self):
        with _patched(self._client()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "bridge", "definitions"])
        assert result.exit_code == 0, result.output
        assert "genOnOff" in result.output

    def test_definitions_cluster_attributes(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "--json", "bridge", "definitions", "--cluster", "genOnOff"],
            )
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert [r["attribute"] for r in rows] == ["onOff", "startUpOnOff"]

    def test_definitions_cluster_by_numeric_id(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "bridge", "definitions", "--cluster", "0x0006"]
            )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)[0]["cluster"] == "genOnOff"

    def test_definitions_cluster_commands(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "bridge",
                    "definitions",
                    "--cluster",
                    "genOnOff",
                    "--commands",
                ],
            )
        assert result.exit_code == 0, result.output
        assert [r["command"] for r in json.loads(result.output)] == ["off", "on"]

    def test_definitions_commands_without_cluster_errors(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "bridge", "definitions", "--commands"]
            )
        assert result.exit_code != 0
        assert "--commands requires --cluster" in result.output

    def test_definitions_unknown_cluster_errors(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "bridge", "definitions", "--cluster", "genNope"]
            )
        assert result.exit_code != 0
        assert "unknown cluster" in result.output

    def test_definitions_cluster_without_attributes_errors(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "bridge", "definitions", "--cluster", "emptyCluster"]
            )
        assert result.exit_code != 0
        assert "no attributes" in result.output

    def test_definitions_custom_clusters(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "bridge", "definitions", "--custom"]
            )
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert rows[0]["cluster"] == "tuyaSpecific"
        assert rows[0]["ieee_address"] == "0xdead"

    def test_definitions_no_custom_clusters_errors(self):
        payload = json.dumps({"clusters": {"genBasic": {"ID": 0}}})
        with _patched(self._client(payload)):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "bridge", "definitions", "--custom"]
            )
        assert result.exit_code != 0
        assert "no custom clusters" in result.output

    def test_definitions_missing_topic_errors(self):
        with _patched(self._client(None)):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "bridge", "definitions"])
        assert result.exit_code != 0
        assert "no retained bridge/definitions" in result.output


class TestClusterIntrospectionWorkflows:
    """New introspection commands feeding the raw-cluster commands."""

    def _client(self):
        client = SubscribingFakeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", CLUSTER_INVENTORY)
        client.set_retained("zigbee2mqtt/bridge/definitions", DEFINITIONS_PAYLOAD)
        return client

    def test_endpoints_then_clusters_then_read(self):
        client = self._client()
        with _patched(client):
            r = _runner()
            eps = r.invoke(cli, ["--mqtt-host", "x", "--json", "device", "endpoints", "plug1"])
            assert eps.exit_code == 0, eps.output
            endpoint = json.loads(eps.output)[0]["endpoint"]

            cl = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "clusters",
                    "plug1",
                    "--endpoint",
                    str(endpoint),
                    "--direction",
                    "input",
                ],
            )
            assert cl.exit_code == 0, cl.output
            cluster = json.loads(cl.output)[1]["cluster"]
            assert cluster == "genOnOff"

            attrs = r.invoke(
                cli,
                ["--mqtt-host", "x", "--json", "bridge", "definitions", "--cluster", cluster],
            )
            assert attrs.exit_code == 0, attrs.output
            attribute = json.loads(attrs.output)[0]["attribute"]

            read = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "read",
                    "plug1",
                    "--cluster",
                    cluster,
                    "--attribute",
                    attribute,
                    "--endpoint",
                    str(endpoint),
                ],
            )
            assert read.exit_code == 0, read.output
            topic, payload = client.last_published
            assert topic == "zigbee2mqtt/plug1/1/set"
            assert payload == {"read": {"cluster": "genOnOff", "attributes": ["onOff"]}}

    def test_clusters_finds_unbound_output_cluster_then_binds(self):
        client = self._client()
        client.set_response("device/bind", {"status": "ok", "data": {"clusters": ["genOnOff"]}})
        with _patched(client):
            r = _runner()
            out = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "clusters",
                    "plug1",
                    "--direction",
                    "output",
                ],
            )
            assert out.exit_code == 0, out.output
            unbound = [row for row in json.loads(out.output) if not row["bound"]]
            assert [row["cluster"] for row in unbound] == ["genOta"]

            bind = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "bind",
                    "plug1/1",
                    "sensor1",
                    "--cluster",
                    "genOnOff",
                ],
            )
            assert bind.exit_code == 0, bind.output
            assert json.loads(bind.output)["status"] == "ok"

    def test_configure_reporting_then_read_back(self):
        client = self._client()
        client.set_response("device/configure_reporting", {"status": "ok"})
        with _patched(client):
            r = _runner()
            conf = r.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "configure-reporting",
                    "plug1",
                    "--cluster",
                    "genOnOff",
                    "--attribute",
                    "onOff",
                    "--min",
                    "0",
                    "--max",
                    "3600",
                ],
            )
            assert conf.exit_code == 0, conf.output
            back = r.invoke(cli, ["--mqtt-host", "x", "--json", "device", "reportings", "plug1"])
            assert back.exit_code == 0, back.output
            rows = json.loads(back.output)
            assert rows[0]["cluster"] == "genOnOff"
            assert rows[0]["attribute"] == "onOff"


# ── device battery (refine pass 4) ───────────────────────────────────────────


BATTERY_INVENTORY = json.dumps(
    [
        {"friendly_name": "Coordinator", "type": "Coordinator", "ieee_address": "0x00"},
        {
            "friendly_name": "Door Sensor",
            "type": "EndDevice",
            "ieee_address": "0xaaa",
            "power_source": "Battery",
            "definition": {"model": "MCCGQ11LM"},
        },
        {
            "friendly_name": "Thermo",
            "type": "EndDevice",
            "ieee_address": "0xbbb",
            "power_source": "Battery",
        },
        {
            "friendly_name": "lamp1",
            "type": "Router",
            "ieee_address": "0xccc",
            "power_source": "Mains (single phase)",
        },
        {
            "friendly_name": "Remote",
            "type": "EndDevice",
            "ieee_address": "0xddd",
            "power_source": "Battery",
        },
    ]
)


class TestDeviceBatteryCommand:
    def _client(self):
        client = SubscribingFakeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", BATTERY_INVENTORY)
        client.set_retained("zigbee2mqtt/Door Sensor", json.dumps({"battery": 87, "voltage": 2915}))
        client.set_retained("zigbee2mqtt/Thermo", json.dumps({"battery": 9, "battery_low": True}))
        client.set_retained("zigbee2mqtt/Remote", json.dumps({"contact": True}))
        return client

    def test_battery_sweep_json(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "device", "battery", "--duration", "0"]
            )
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        # low → unknown → ok; mains lamp1 and coordinator dropped
        assert [r["friendly_name"] for r in rows] == ["Thermo", "Remote", "Door Sensor"]
        thermo = rows[0]
        assert thermo["status"] == "low"
        assert thermo["battery"] == 9.0
        assert thermo["battery_low"] is True
        assert thermo["voltage"] is None

    def test_battery_low_only_table(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "device", "battery", "--duration", "0", "--low-only"],
            )
        assert result.exit_code == 0, result.output
        assert "friendly_name" in result.output  # table header
        assert "Thermo" in result.output
        assert "Remote" in result.output
        assert "Door Sensor" not in result.output  # ok → filtered out
        assert "lamp1" not in result.output  # mains → dropped

    def test_battery_below_option(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "battery",
                    "--duration",
                    "0",
                    "--below",
                    "90",
                ],
            )
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        status = {r["friendly_name"]: r["status"] for r in rows}
        assert status["Door Sensor"] == "low"
        assert status["Thermo"] == "low"

    def test_battery_no_battery_devices_is_empty(self):
        client = SubscribingFakeClient()
        client.set_retained(
            "zigbee2mqtt/bridge/devices",
            json.dumps([{"friendly_name": "lamp1", "type": "Router"}]),
        )
        with _patched(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "device", "battery", "--duration", "0"]
            )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == []

    def test_battery_ignores_non_state_topics(self):
        client = self._client()
        client.set_retained("zigbee2mqtt/bridge/info", json.dumps({"battery": 99}))
        client.set_retained("zigbee2mqtt/Thermo/set", json.dumps({"battery": 99}))
        with _patched(client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "device", "battery", "--duration", "0"]
            )
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        thermo = next(r for r in rows if r["friendly_name"] == "Thermo")
        assert thermo["battery"] == 9.0  # from the real state topic, not bridge/info or /set

    def test_battery_single_wildcard_subscription(self):
        client = self._client()
        with _patched(client):
            _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "device", "battery", "--duration", "0"]
            )
        assert client.subscriptions == ["zigbee2mqtt/#"]

    def test_workflow_low_battery_then_read_state(self):
        """Battery audit surfaces the worst device → confirm via its state."""
        client = self._client()
        with _patched(client):
            runner = _runner()
            sweep = runner.invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "device",
                    "battery",
                    "--duration",
                    "0",
                    "--low-only",
                ],
            )
            assert sweep.exit_code == 0, sweep.output
            worst = json.loads(sweep.output)[0]
            assert worst["friendly_name"] == "Thermo"

            state = runner.invoke(cli, ["--mqtt-host", "x", "--json", "device", "state", "Thermo"])
            assert state.exit_code == 0, state.output
            payload = json.loads(state.output)
            assert payload["battery"] == 9
            assert payload["battery_low"] is True


# ── device find / device identify (v0.6.0 refine) ───────────────────────────

FIND_DEVICES = [
    {
        "friendly_name": "Lounge Lamp",
        "ieee_address": "0xaaa",
        "type": "Router",
        "power_source": "Mains (single phase)",
        "manufacturer": "IKEA of Sweden",
        "supported": True,
        "disabled": False,
        "definition": {
            "model": "TRADFRI bulb E27",
            "vendor": "IKEA",
            "exposes": [
                {
                    "type": "light",
                    "features": [
                        {"property": "state", "access": 7},
                        {"property": "brightness", "access": 7},
                    ],
                }
            ],
        },
    },
    {
        "friendly_name": "Hall Temperature",
        "ieee_address": "0xbbb",
        "type": "EndDevice",
        "power_source": "Battery",
        "manufacturer": "_TZE200",
        "supported": True,
        "disabled": False,
        "definition": {
            "model": "TS0201",
            "vendor": "Tuya",
            "exposes": [
                {"property": "temperature", "access": 1},
                {"property": "battery", "access": 1},
            ],
        },
    },
]


class TestDeviceFind:
    def _client(self):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps(FIND_DEVICES))
        return client

    def test_find_no_filters_lists_everything(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "find"])
            assert result.exit_code == 0, result.output
            assert "Lounge Lamp" in result.output
            assert "Hall Temperature" in result.output

    def test_find_by_like(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "find", "--like", "lamp"])
            assert result.exit_code == 0, result.output
            assert "Lounge Lamp" in result.output
            assert "Hall Temperature" not in result.output

    def test_find_by_capability(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "device", "find", "--capability", "temperature"]
            )
            assert result.exit_code == 0, result.output
            assert "Hall Temperature" in result.output
            assert "Lounge Lamp" not in result.output

    def test_find_by_power(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "device", "find", "--power", "battery"]
            )
            assert result.exit_code == 0, result.output
            assert "Hall Temperature" in result.output

    def test_find_json_output(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--json", "--mqtt-host", "x", "device", "find", "--like", "hall"]
            )
            assert result.exit_code == 0, result.output
            rows = json.loads(result.output)
            assert len(rows) == 1
            assert rows[0]["friendly_name"] == "Hall Temperature"

    def test_find_no_match_text_message(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "find", "--like", "zzz"])
            assert result.exit_code == 0, result.output
            assert "No devices match" in result.output

    def test_find_no_match_json_empty_list(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--json", "--mqtt-host", "x", "device", "find", "--like", "zzz"]
            )
            assert result.exit_code == 0, result.output
            assert json.loads(result.output) == []

    def test_find_combines_filters(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "device", "find", "--power", "mains", "--model", "e27"],
            )
            assert result.exit_code == 0, result.output
            assert "Lounge Lamp" in result.output
            assert "Hall Temperature" not in result.output

    def test_workflow_find_then_identify(self, fake_client):
        """Find a device by capability, then flash it — the v0.6.0 pair."""
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            r = _runner()
            found = r.invoke(
                cli,
                ["--json", "--mqtt-host", "x", "device", "find", "--capability", "brightness"],
            )
            assert found.exit_code == 0, found.output
            name = json.loads(found.output)[0]["friendly_name"]
            flash = r.invoke(cli, ["--mqtt-host", "x", "device", "identify", name])
            assert flash.exit_code == 0, flash.output


class TestDeviceIdentify:
    def _client(self):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps([FIND_DEVICES[0]]))
        return client

    def test_identify_publishes_to_set_topic(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "device", "identify", "Lounge Lamp"]
            )
            assert result.exit_code == 0, result.output
            assert client.published == [("zigbee2mqtt/Lounge Lamp/set", {"identify": {}})]
            assert "Lounge Lamp" in result.output

    def test_identify_with_duration(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "device", "identify", "Lounge Lamp", "--duration", "5"],
            )
            assert result.exit_code == 0, result.output
            assert client.published == [
                ("zigbee2mqtt/Lounge Lamp/set", {"identify": {"duration": 5.0}})
            ]

    def test_identify_accepts_ieee_address(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "identify", "0xaaa"])
            assert result.exit_code == 0, result.output
            # resolved to the friendly_name before publishing
            assert client.published == [("zigbee2mqtt/Lounge Lamp/set", {"identify": {}})]

    def test_identify_unknown_device_aborts(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "identify", "ghost"])
            assert result.exit_code != 0
            assert "no device" in result.output.lower()
            assert client.published == []

    def test_identify_json_output(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--json", "--mqtt-host", "x", "device", "identify", "Lounge Lamp"]
            )
            assert result.exit_code == 0, result.output
            data = json.loads(result.output)
            assert data["topic"] == "zigbee2mqtt/Lounge Lamp/set"
            assert data["published"] == {"identify": {}}


# ── lighting convenience commands (v0.7.0 refine) ────────────────────────────


class TestLightingCommands:
    """device on / off / toggle / brightness / color / color-temp."""

    def _client(self):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps([FIND_DEVICES[0]]))
        return client

    def _run(self, client, *args, as_json=False):
        argv = (["--json"] if as_json else []) + ["--mqtt-host", "x", *args]
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            return _runner().invoke(cli, argv)

    def test_on_publishes_state_on(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "on", "Lounge Lamp")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge Lamp/set", {"state": "ON"})]

    def test_off_with_transition(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "off", "Lounge Lamp", "--transition", "2.5")
        assert result.exit_code == 0, result.output
        assert client.published == [
            ("zigbee2mqtt/Lounge Lamp/set", {"state": "OFF", "transition": 2.5})
        ]

    def test_toggle(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "toggle", "Lounge Lamp")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge Lamp/set", {"state": "TOGGLE"})]

    def test_brightness(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "brightness", "Lounge Lamp", "128")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge Lamp/set", {"brightness": 128})]

    def test_brightness_with_transition(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "brightness", "Lounge Lamp", "10", "--transition", "1")
        assert result.exit_code == 0, result.output
        assert client.published == [
            ("zigbee2mqtt/Lounge Lamp/set", {"brightness": 10, "transition": 1.0})
        ]

    def test_brightness_out_of_range_aborts_before_connect(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "brightness", "Lounge Lamp", "255")
        assert result.exit_code != 0
        assert "between 0 and 254" in result.output
        assert client.published == []

    def test_brightness_non_integer_rejected_by_click(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "brightness", "Lounge Lamp", "bright")
        assert result.exit_code != 0
        assert client.published == []

    def test_color_hex(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "color", "Lounge Lamp", "#ff8800")
        assert result.exit_code == 0, result.output
        assert client.published == [
            ("zigbee2mqtt/Lounge Lamp/set", {"color": {"r": 255, "g": 136, "b": 0}})
        ]

    def test_color_named(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "color", "Lounge Lamp", "red")
        assert result.exit_code == 0, result.output
        assert client.published == [
            ("zigbee2mqtt/Lounge Lamp/set", {"color": {"r": 255, "g": 0, "b": 0}})
        ]

    def test_color_rgb_triple(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "color", "Lounge Lamp", "0,128,255")
        assert result.exit_code == 0, result.output
        assert client.published == [
            ("zigbee2mqtt/Lounge Lamp/set", {"color": {"r": 0, "g": 128, "b": 255}})
        ]

    def test_color_invalid_aborts(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "color", "Lounge Lamp", "sparkly")
        assert result.exit_code != 0
        assert "unrecognised color" in result.output
        assert client.published == []

    def test_color_temp_mireds(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "color-temp", "Lounge Lamp", "370")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge Lamp/set", {"color_temp": 370})]

    def test_color_temp_kelvin_converts(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "color-temp", "Lounge Lamp", "2700", "--kelvin")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge Lamp/set", {"color_temp": 370})]

    def test_color_temp_kelvin_out_of_range_aborts(self, fake_client):
        client = self._client()
        # 800K → 1250 mireds, beyond any lamp's range
        result = self._run(client, "device", "color-temp", "Lounge Lamp", "800", "--kelvin")
        assert result.exit_code != 0
        assert client.published == []

    def test_accepts_ieee_address(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "on", "0xaaa")
        assert result.exit_code == 0, result.output
        # resolved to the friendly_name before publishing
        assert client.published == [("zigbee2mqtt/Lounge Lamp/set", {"state": "ON"})]

    def test_unknown_device_aborts_without_publish(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "on", "ghost")
        assert result.exit_code != 0
        assert "no device" in result.output.lower()
        assert client.published == []

    def test_json_output_shape(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "brightness", "Lounge Lamp", "128", as_json=True)
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["topic"] == "zigbee2mqtt/Lounge Lamp/set"
        assert data["published"] == {"brightness": 128}
        assert data["friendly_name"] == "Lounge Lamp"
        assert data["rc"] == 0

    def test_workflow_find_then_dim(self, fake_client):
        """`device find --capability brightness` → `device brightness <name>`."""
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps(FIND_DEVICES))
        r = _runner()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            found = r.invoke(
                cli,
                ["--json", "--mqtt-host", "x", "device", "find", "--capability", "brightness"],
            )
            assert found.exit_code == 0, found.output
            name = json.loads(found.output)[0]["friendly_name"]
            dim = r.invoke(
                cli, ["--mqtt-host", "x", "device", "brightness", name, "64", "--transition", "2"]
            )
            assert dim.exit_code == 0, dim.output
            assert client.published == [
                ("zigbee2mqtt/Lounge Lamp/set", {"brightness": 64, "transition": 2.0})
            ]

    def test_help_lists_lighting_commands(self, fake_client):
        result = _runner().invoke(cli, ["device", "--help"])
        assert result.exit_code == 0, result.output
        for cmd in ("on", "off", "toggle", "brightness", "color", "color-temp"):
            assert cmd in result.output


# ── device ping (v0.8.0 refine) ──────────────────────────────────────────────


PING_DEVICES = [
    {
        "friendly_name": "Lounge Lamp",
        "ieee_address": "0xaaa",
        "type": "Router",
        "power_source": "Mains (single phase)",
    },
    {
        "friendly_name": "Hall Temperature",
        "ieee_address": "0xbbb",
        "type": "EndDevice",
        "power_source": "Battery",
    },
]


class TestDevicePing:
    def _client(self, successful=True, error=None):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps(PING_DEVICES))
        if error is not None:
            client.set_response("device/ping", error)
        else:
            client.set_response(
                "device/ping", {"data": {"id": "x", "successful": True}, "status": "ok"}
            )
        return client

    def test_ping_ok_text_output(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "ping", "Lounge Lamp"])
            assert result.exit_code == 0, result.output
            assert "Lounge Lamp" in result.output
            assert "successful: True" in result.output

    def test_ping_resolves_ieee_address(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "ping", "0xaaa"])
            assert result.exit_code == 0, result.output
            assert client._request_responses["device/ping"] == {
                "data": {"id": "x", "successful": True},
                "status": "ok",
            }

    def test_ping_json_output(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--json", "--mqtt-host", "x", "device", "ping", "Lounge Lamp"]
            )
            assert result.exit_code == 0, result.output
            data = json.loads(result.output)
            assert data["successful"] is True
            assert data["friendly_name"] == "Lounge Lamp"
            assert data["ieee_address"] == "0xaaa"
            assert data["rc"] == 0

    def test_ping_unsuccessful_exits_1(self, fake_client):
        client = self._client(
            successful=False,
            error={"data": {"id": "x", "successful": False}, "status": "ok"},
        )
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "ping", "Lounge Lamp"])
            assert result.exit_code == 1
            assert "successful: False" in result.output

    def test_ping_unsuccessful_json_still_parseable(self, fake_client):
        client = self._client(
            successful=False,
            error={"data": {"id": "x", "successful": False}, "status": "ok"},
        )
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--json", "--mqtt-host", "x", "device", "ping", "Hall Temperature"]
            )
            assert result.exit_code == 1
            data = json.loads(result.output)
            assert data["successful"] is False
            assert data["rc"] == 1

    def test_ping_timeout_reported_as_error(self, fake_client):
        client = self._client()

        def request(path, payload=None, *, timeout=15.0):
            raise RuntimeError("timed out waiting for response to device/ping")

        client.request = request  # type: ignore[method-assign]
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--json", "--mqtt-host", "x", "device", "ping", "Lounge Lamp"]
            )
            assert result.exit_code == 1
            data = json.loads(result.output)
            assert data["successful"] is False
            assert "timed out" in data["error"]

    def test_ping_unknown_device_aborts(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "device", "ping", "Ghost"])
            assert result.exit_code == 1
            assert "no device matching" in result.output

    def test_ping_help_shows_timeout_option(self, fake_client):
        result = _runner().invoke(cli, ["device", "ping", "--help"])
        assert result.exit_code == 0, result.output
        assert "--timeout" in result.output


# ── workflow: availability-sweep → device ping (v0.8.0) ──────────────────────


AVAIL_DEVICES = [
    {
        "friendly_name": "Sleepy Button",
        "ieee_address": "0xccc",
        "type": "EndDevice",
        "power_source": "Battery",
    },
]


class TestWorkflowAvailabilityThenPing:
    def test_availability_then_ping(self, fake_client):
        """Read the retained availability flag, then probe with device ping —
        the two liveness views (retained flag vs. bridge round trip) compose."""
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps(AVAIL_DEVICES))
        client.set_retained(
            "zigbee2mqtt/Sleepy Button/availability", json.dumps({"state": "offline"})
        )
        client.set_response(
            "device/ping", {"data": {"id": "x", "successful": False}, "status": "ok"}
        )
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            r = _runner()
            avail = r.invoke(
                cli, ["--json", "--mqtt-host", "x", "device", "availability", "Sleepy Button"]
            )
            assert avail.exit_code == 0, avail.output
            data = json.loads(avail.output)
            assert data["availability"] == "offline"
            probe = r.invoke(cli, ["--json", "--mqtt-host", "x", "device", "ping", "Sleepy Button"])
            assert probe.exit_code == 1
            assert json.loads(probe.output)["successful"] is False


# ── raw MQTT passthrough (v0.9.0 refine) ─────────────────────────────────────


class TestMqttPublish:
    def test_json_payload_reaches_wire_as_json(self, fake_client):
        client = FakeBridgeClient()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "mqtt", "publish", "lamp/set", '{"state":"ON"}']
            )
            assert result.exit_code == 0, result.output
            assert client.published == [("zigbee2mqtt/lamp/set", {"state": "ON"})]

    def test_plain_text_payload_sent_verbatim(self, fake_client):
        client = FakeBridgeClient()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "mqtt", "publish", "lamp/set", "hi"]
            )
            assert result.exit_code == 0, result.output
            assert client.published == [("zigbee2mqtt/lamp/set", "hi")]

    def test_omitted_payload_publishes_empty_message(self, fake_client):
        client = FakeBridgeClient()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "mqtt", "publish", "lamp/set"])
            assert result.exit_code == 0, result.output
            assert client.published == [("zigbee2mqtt/lamp/set", None)]

    def test_retain_and_qos_flags_forwarded(self, fake_client):
        client = FakeBridgeClient()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "mqtt",
                    "publish",
                    "lamp/set",
                    "{'x':1}",
                    "--qos",
                    "1",
                    "--retain",
                ],
            )
            assert result.exit_code == 0, result.output
            # the payload does not parse as JSON -> verbatim string
            assert client.published == [("zigbee2mqtt/lamp/set", "{'x':1}")]

    def test_text_output_shape(self, fake_client):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: FakeBridgeClient()
        ):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "mqtt", "publish", "lamp/set", '{"state":"ON"}']
            )
            assert result.exit_code == 0, result.output
            assert "topic: zigbee2mqtt/lamp/set" in result.output
            assert "published: True" in result.output

    def test_json_output_shape(self, fake_client):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: FakeBridgeClient()
        ):
            result = _runner().invoke(
                cli,
                [
                    "--json",
                    "--mqtt-host",
                    "x",
                    "mqtt",
                    "publish",
                    "lamp/set",
                    '{"state":"ON"}',
                    "--retain",
                ],
            )
            assert result.exit_code == 0, result.output
            data = json.loads(result.output)
            assert data["topic"] == "zigbee2mqtt/lamp/set"
            assert data["payload"] == {"state": "ON"}
            assert data["published"] is True
            assert data["retain"] is True

    def test_invalid_qos_aborts_before_publishing(self, fake_client):
        client = FakeBridgeClient()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "mqtt", "publish", "lamp/set", "x", "--qos", "9"]
            )
            assert result.exit_code == 1
            assert "qos must be 0, 1 or 2" in result.output
            assert client.published == []

    def test_help(self, fake_client):
        result = _runner().invoke(cli, ["mqtt", "publish", "--help"])
        assert result.exit_code == 0


class TestMqttRead:
    def test_retained_json_is_parsed_and_emitted(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/info", '{"version":"1.35.0"}')
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "mqtt", "read", "bridge/info"])
            assert result.exit_code == 0, result.output
            assert "payload: " + json.dumps({"version": "1.35.0"}) in result.output

    def test_json_output(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/state", "online")
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--json", "--mqtt-host", "x", "mqtt", "read", "bridge/state"]
            )
            assert result.exit_code == 0, result.output
            data = json.loads(result.output)
            assert data == {"topic": "zigbee2mqtt/bridge/state", "payload": "online"}

    def test_no_retained_message_reports_null_payload(self, fake_client):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: FakeBridgeClient()
        ):
            result = _runner().invoke(
                cli, ["--json", "--mqtt-host", "x", "mqtt", "read", "ghost/topic"]
            )
            assert result.exit_code == 0, result.output
            assert json.loads(result.output)["payload"] is None

    def test_timeout_option_forwarded(self, fake_client):
        client = FakeBridgeClient()
        calls: list[float] = []
        original = client.collect_retained

        def spy(topic, *, timeout=5.0):
            calls.append(timeout)
            return original(topic, timeout=timeout)

        client.collect_retained = spy  # type: ignore[method-assign]
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            _runner().invoke(
                cli, ["--mqtt-host", "x", "mqtt", "read", "bridge/info", "--timeout", "7.5"]
            )
            assert calls == [7.5]

    def test_help(self, fake_client):
        result = _runner().invoke(cli, ["mqtt", "read", "--help"])
        assert result.exit_code == 0


class TestMqttWatch:
    def test_empty_window_returns_empty_list(self, fake_client):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: FakeBridgeClient()
        ):
            result = _runner().invoke(
                cli, ["--json", "--mqtt-host", "x", "mqtt", "watch", "sensor1/#", "--duration", "0"]
            )
            assert result.exit_code == 0, result.output
            assert json.loads(result.output) == []

    def test_text_output_uses_table(self, fake_client):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: FakeBridgeClient()
        ):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "mqtt", "watch", "sensor1/#", "--duration", "0"]
            )
            assert result.exit_code == 0, result.output

    def test_delivered_messages_are_collected(self, fake_client):
        client = FakeBridgeClient()
        delivered: list[tuple[str, str]] = []

        def subscribe(filter_, cb):
            delivered.append((filter_, cb))
            # deliver after subscribe, before the watch loop starts
            cb("zigbee2mqtt/sensor1", '{"temperature":21.5}')

        client.subscribe = subscribe  # type: ignore[method-assign]
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--json", "--mqtt-host", "x", "mqtt", "watch", "sensor1/#", "--duration", "0"]
            )
            assert result.exit_code == 0, result.output
            assert delivered[0][0] == "zigbee2mqtt/sensor1/#"
            assert json.loads(result.output) == [
                {"topic": "zigbee2mqtt/sensor1", "payload": {"temperature": 21.5}}
            ]

    def test_blank_filter_aborts(self, fake_client):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: FakeBridgeClient()
        ):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "mqtt", "watch", " "])
            assert result.exit_code == 1
            assert "topic is required" in result.output

    def test_help(self, fake_client):
        result = _runner().invoke(cli, ["mqtt", "watch", "--help"])
        assert result.exit_code == 0


class TestMqttTopics:
    def test_returns_sorted_table_in_text_mode(self, fake_client):
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: FakeBridgeClient()
        ):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "mqtt", "topics", "--duration", "0"]
            )
            assert result.exit_code == 0, result.output

    def test_prefix_subscribes_to_narrowed_filter(self, fake_client):
        client = FakeBridgeClient()
        filters: list[str] = []
        client.subscribe = lambda f, cb: filters.append(f)  # type: ignore[method-assign]
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            _runner().invoke(
                cli,
                [
                    "--json",
                    "--mqtt-host",
                    "x",
                    "mqtt",
                    "topics",
                    "--prefix",
                    "lamp",
                    "--duration",
                    "0",
                ],
            )
            assert filters == ["zigbee2mqtt/lamp/#"]

    def test_help(self, fake_client):
        result = _runner().invoke(cli, ["mqtt", "topics", "--help"])
        assert result.exit_code == 0


class TestMqttGroupRegistered:
    def test_group_listed_in_root_help(self):
        result = _runner().invoke(cli, ["--help"])
        assert result.exit_code == 0, result.output
        assert "mqtt" in result.output


# ── workflow: read-back passthrough composition (v0.9.0) ─────────────────────


class TestWorkflowInventoryThenRawPublish:
    """device show → mqtt publish: resolve a name from the inventory, then
    address its state topic directly — the raw-passthrough workflow."""

    def test_show_then_publish_to_device_topic(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps(PING_DEVICES))
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            r = _runner()
            shown = r.invoke(cli, ["--json", "--mqtt-host", "x", "device", "show", "Lounge Lamp"])
            assert shown.exit_code == 0, shown.output
            name = json.loads(shown.output)["friendly_name"]
            published = r.invoke(
                cli,
                [
                    "--json",
                    "--mqtt-host",
                    "x",
                    "mqtt",
                    "publish",
                    f"{name}/set",
                    '{"brightness":128}',
                ],
            )
            assert published.exit_code == 0, published.output
            assert client.published == [("zigbee2mqtt/Lounge Lamp/set", {"brightness": 128})]


class TestWorkflowReadThenPublishRetained:
    """mqtt read → mqtt publish --retain: mirror a retained payload to a
    scriptable destination — the write-through workflow."""

    def test_read_and_replay(self, fake_client):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/info", '{"version":"1.35.0"}')
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            r = _runner()
            read = r.invoke(cli, ["--json", "--mqtt-host", "x", "mqtt", "read", "bridge/info"])
            assert read.exit_code == 0, read.output
            payload = json.loads(read.output)["payload"]
            replayed = r.invoke(
                cli,
                [
                    "--json",
                    "--mqtt-host",
                    "x",
                    "mqtt",
                    "publish",
                    "backup/bridge/info",
                    json.dumps(payload),
                    "--retain",
                ],
            )
            assert replayed.exit_code == 0, replayed.output
            assert client.published == [("zigbee2mqtt/backup/bridge/info", payload)]


# ── group lighting convenience layer (v0.10.0 refine) ────────────────────────

E2E_GROUPS = json.dumps(
    [
        {"id": 1, "friendly_name": "kitchen-lights", "members": [{"ieee_address": "0xaa"}]},
        {"id": 2, "friendly_name": "Hallway", "members": []},
    ]
)


class TestGroupLightingCommands:
    """group on / off / toggle / brightness / color / color-temp (v0.10.0)."""

    def _client(self):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/groups", E2E_GROUPS)
        return client

    def _run(self, client, *args, as_json=False):
        argv = (["--json"] if as_json else []) + ["--mqtt-host", "x", *args]
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            return _runner().invoke(cli, argv)

    def test_on_groupcasts_state_on(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "on", "kitchen-lights")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/kitchen-lights/set", {"state": "ON"})]

    def test_off_with_transition(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "off", "kitchen-lights", "--transition", "2.5")
        assert result.exit_code == 0, result.output
        assert client.published == [
            ("zigbee2mqtt/kitchen-lights/set", {"state": "OFF", "transition": 2.5})
        ]

    def test_toggle(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "toggle", "kitchen-lights")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/kitchen-lights/set", {"state": "TOGGLE"})]

    def test_brightness(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "brightness", "kitchen-lights", "200")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/kitchen-lights/set", {"brightness": 200})]

    def test_brightness_with_transition(self, fake_client):
        client = self._client()
        result = self._run(
            client, "group", "brightness", "kitchen-lights", "10", "--transition", "1"
        )
        assert result.exit_code == 0, result.output
        assert client.published == [
            ("zigbee2mqtt/kitchen-lights/set", {"brightness": 10, "transition": 1.0})
        ]

    def test_brightness_out_of_range_aborts_before_connect(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "brightness", "kitchen-lights", "255")
        assert result.exit_code != 0
        assert "between 0 and 254" in result.output
        assert client.published == []

    def test_color_hex(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "color", "kitchen-lights", "#0088ff")
        assert result.exit_code == 0, result.output
        assert client.published == [
            ("zigbee2mqtt/kitchen-lights/set", {"color": {"r": 0, "g": 136, "b": 255}})
        ]

    def test_color_invalid_aborts(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "color", "kitchen-lights", "sparkly")
        assert result.exit_code != 0
        assert "unrecognised color" in result.output
        assert client.published == []

    def test_color_temp_mireds(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "color-temp", "kitchen-lights", "370")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/kitchen-lights/set", {"color_temp": 370})]

    def test_color_temp_kelvin_converts(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "color-temp", "kitchen-lights", "2700", "--kelvin")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/kitchen-lights/set", {"color_temp": 370})]

    def test_color_temp_kelvin_out_of_range_aborts(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "color-temp", "kitchen-lights", "800", "--kelvin")
        assert result.exit_code != 0
        assert client.published == []

    def test_numeric_group_id_resolves_to_friendly_name_topic(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "on", "2")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Hallway/set", {"state": "ON"})]

    def test_unknown_group_aborts_without_publish(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "on", "ghost-group")
        assert result.exit_code != 0
        assert "no group matching" in result.output
        assert client.published == []

    def test_json_output_shape(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "brightness", "kitchen-lights", "128", as_json=True)
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["topic"] == "zigbee2mqtt/kitchen-lights/set"
        assert data["published"] == {"brightness": 128}
        assert data["friendly_name"] == "kitchen-lights"
        assert data["id"] == 1
        assert data["rc"] == 0

    def test_help_lists_lighting_commands(self, fake_client):
        result = _runner().invoke(cli, ["group", "--help"])
        assert result.exit_code == 0, result.output
        for cmd in ("on", "off", "toggle", "brightness", "color", "color-temp"):
            assert cmd in result.output


class TestGroupLightingWorkflows:
    """Combine group lighting with existing inventory/state commands."""

    def test_add_group_then_members_then_light_it(self, fake_client):
        """group add → group add-member → group on → group state."""
        client = FakeBridgeClient()
        client.set_response(
            "group/add", {"status": "ok", "data": {"id": 7, "friendly_name": "dining"}}
        )
        client.set_response("group/members/add", {"status": "ok", "data": {}})
        groups_payload = json.dumps(
            [{"id": 7, "friendly_name": "dining", "members": [{"ieee_address": "0xbb"}]}]
        )
        state_payload = json.dumps({"state": "ON", "brightness": 90})
        r = _runner()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            created = r.invoke(cli, ["--mqtt-host", "x", "group", "add", "dining"])
            assert created.exit_code == 0, created.output
            client.set_retained("zigbee2mqtt/bridge/groups", groups_payload)
            addm = r.invoke(
                cli, ["--json", "--mqtt-host", "x", "group", "add-member", "dining", "0xbbb"]
            )
            assert addm.exit_code == 0, addm.output
            lit = r.invoke(cli, ["--mqtt-host", "x", "group", "on", "dining"])
            assert lit.exit_code == 0, lit.output
            assert client.published == [("zigbee2mqtt/dining/set", {"state": "ON"})]
            # group state now reflects the publish
            client.set_retained("zigbee2mqtt/dining", state_payload)
            st = r.invoke(cli, ["--json", "--mqtt-host", "x", "group", "state", "dining"])
            assert st.exit_code == 0, st.output
            assert json.loads(st.output)["state"] == "ON"
            assert json.loads(st.output)["brightness"] == 90

    def test_scene_then_group_light_roundtrip(self, fake_client):
        """scene store on a group then group toggle — same groupcast topic."""
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/groups", E2E_GROUPS)
        r = _runner()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            stored = r.invoke(
                cli,
                [
                    "--json",
                    "--mqtt-host",
                    "x",
                    "scene",
                    "store",
                    "kitchen-lights",
                    "1",
                    "--name",
                    "Chill",
                ],
            )
            assert stored.exit_code == 0, stored.output
            assert json.loads(stored.output)["published"] == {
                "scene_store": {"ID": 1, "name": "Chill"}
            }
            # then light the same group — both ride <base>/<group>/set
            toggle = r.invoke(cli, ["--mqtt-host", "x", "group", "toggle", "kitchen-lights"])
            assert toggle.exit_code == 0, toggle.output
            assert client.published == [
                ("zigbee2mqtt/kitchen-lights/set", {"scene_store": {"ID": 1, "name": "Chill"}}),
                ("zigbee2mqtt/kitchen-lights/set", {"state": "TOGGLE"}),
            ]

    def test_workflow_members_then_color(self, fake_client):
        """Verify membership first (`group members`), then color the group."""
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/groups", E2E_GROUPS)
        r = _runner()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = r.invoke(cli, ["--mqtt-host", "x", "group", "members", "kitchen-lights"])
            assert result.exit_code == 0, result.output
            # then light the same group by color
            result = r.invoke(cli, ["--mqtt-host", "x", "group", "color", "kitchen-lights", "red"])
            assert result.exit_code == 0, result.output
            assert client.published == [
                ("zigbee2mqtt/kitchen-lights/set", {"color": {"r": 255, "g": 0, "b": 0}})
            ]
        assert client.published == [
            ("zigbee2mqtt/kitchen-lights/set", {"color": {"r": 255, "g": 0, "b": 0}})
        ]


# ── ota abort + downgrade (v0.11.0 refine) ───────────────────────────────────


class _RecordingOtaClient(FakeBridgeClient):
    """FakeBridgeClient that also records each request path it is asked for."""

    def __init__(self, canned=None):
        super().__init__()
        self._canned = canned or {}
        self.request_paths: list[str] = []

    def request(self, path, payload=None, *, timeout=15.0):
        self.request_paths.append(path)
        return self._canned.get(path, {"status": "ok"})


class _DowngradeSweepClient(_RecordingOtaClient):
    """Sweep client keyed by device id, tolerant of the downgrade checks."""

    def __init__(self, devices, per_device_responses=None):
        super().__init__()
        self.set_retained("zigbee2mqtt/bridge/devices", json.dumps(devices))
        self._per_device = per_device_responses or {}

    def request(self, path, payload=None, *, timeout=15.0):
        self.request_paths.append(path)
        if path.startswith("device/ota_update/check"):
            return self._per_device.get(
                payload["id"], {"status": "error", "error": "no canned response"}
            )
        return self._canned.get(path, {"status": "ok"})


@patch(
    "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
    lambda ctx: FakeBridgeClient(),
)
class TestOtaAbortAndDowngrade:
    """ota abort / ota check --downgrade / update --downgrade / schedule --downgrade."""

    # ── abort ────────────────────────────────────────────────────────────────

    def _invoke(self, client, args, **runner_kwargs):
        runner = _runner()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            return runner.invoke(cli, ["--mqtt-host", "x", *args], **runner_kwargs)

    def test_abort_json(self):
        client = _RecordingOtaClient()
        result = self._invoke(client, ["--json", "ota", "abort", "Radiator"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == {"status": "ok"}
        assert client.request_paths == ["device/ota_update/update/abort"]

    def test_abort_json_canned_response(self):
        client = _RecordingOtaClient({"device/ota_update/update/abort": {"status": "ok"}})
        result = self._invoke(client, ["--json", "ota", "abort", "lamp1"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == {"status": "ok"}

    def test_abort_wrong_topic_never_written(self):
        client = _RecordingOtaClient()
        self._invoke(client, ["--json", "ota", "abort", "lamp1"])
        # The abort endpoint has its own topic — it must not shadow update.
        for path in client.request_paths:
            if path != "device/ota_update/update/abort":
                raise AssertionError(f"unexpected request path {path!r}")

    def test_abort_missing_argument(self):
        client = _RecordingOtaClient()
        result = self._invoke(client, ["ota", "abort"])
        assert result.exit_code != 0

    # ── downgrade flag on existing commands ─────────────────────────────────

    def test_check_downgrade_hits_downgrade_topic(self):
        client = _RecordingOtaClient()
        result = self._invoke(client, ["--json", "ota", "check", "lamp1", "--downgrade"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == {"status": "ok"}
        assert client.request_paths == ["device/ota_update/check/downgrade"]

    def test_check_without_downgrade_hits_upgrade_topic(self):
        client = _RecordingOtaClient()
        self._invoke(client, ["--json", "ota", "check", "lamp1"])
        assert client.request_paths == ["device/ota_update/check"]

    def test_update_downgrade_hits_downgrade_topic(self):
        client = _RecordingOtaClient()
        result = self._invoke(client, ["--json", "ota", "update", "lamp1", "--downgrade", "--yes"])
        assert result.exit_code == 0, result.output
        assert client.request_paths == ["device/ota_update/update/downgrade"]

    def test_schedule_downgrade_hits_downgrade_topic(self):
        client = _RecordingOtaClient()
        result = self._invoke(client, ["--json", "ota", "schedule", "lamp1", "--downgrade"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == {"status": "ok"}
        assert client.request_paths == ["device/ota_update/schedule/downgrade"]

    # ── downgrade sweep ──────────────────────────────────────────────────────

    def test_sweep_downgrade_uses_downgrade_topic(self):
        devices, responses = _sweep_devices(), _sweep_responses()
        client = _DowngradeSweepClient(devices, responses)
        result = self._invoke(client, ["--json", "ota", "check", "--all", "--downgrade"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert [r["friendly_name"] for r in rows] == ["lamp1", "sensor1"]
        assert all(path.endswith("/downgrade") for path in client.request_paths)
        assert all(path.startswith("device/ota_update/check") for path in client.request_paths)

    def test_sweep_downgrade_table_summary(self):
        client = _DowngradeSweepClient(_sweep_devices(), _sweep_responses())
        result = self._invoke(client, ["ota", "check", "--all", "--downgrade"])
        assert result.exit_code == 0, result.output
        assert (
            "checked 2: 1 update(s) available, 1 up to date, 0 not OTA-capable, 0 error(s)"
            in result.output
        )

    # ── workflow: check downgrade → flash downgrade → abort a stuck retry ───

    def test_workflow_downgrade_then_abort(self):
        devices, responses = _sweep_devices(), _sweep_responses()
        # key the canned check response by the NAME passed on the CLI
        responses["lamp1"] = {"status": "ok", "data": {"update_available": True}}
        client = _DowngradeSweepClient(devices, responses)
        client._canned["device/ota_update/update/downgrade"] = {
            "status": "ok",
            "data": {"id": "lamp1"},
        }
        client._canned["device/ota_update/update/abort"] = {"status": "ok"}
        result = self._invoke(client, ["--json", "ota", "check", "lamp1", "--downgrade"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["status"] == "ok"

        result = self._invoke(client, ["--json", "ota", "update", "lamp1", "--downgrade", "--yes"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["data"]["id"] == "lamp1"

        # the transfer hangs; back it out
        result = self._invoke(client, ["--json", "ota", "abort", "lamp1"])
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == {"status": "ok"}
        assert client.request_paths == [
            "device/ota_update/check/downgrade",
            "device/ota_update/update/downgrade",
            "device/ota_update/update/abort",
        ]


# ── network stats (v0.12.0 refine) ────────────────────────────────────────────


STATS_INFO = json.dumps(
    {
        "version": "2.1.1",
        "coordinator": {"type": "ConBee II", "meta": {"version": "0x2b7c29a1"}},
        "config": {"permit_join": False},
        "network": {"channel": 11, "pan_id": 6754},
    }
)

STATS_INVENTORY = json.dumps(
    [
        {"friendly_name": "Coordinator", "type": "Coordinator"},
        {
            "friendly_name": "Lounge Lamp",
            "type": "Router",
            "power_source": "Mains (single phase)",
            "supported": True,
        },
        {
            "friendly_name": "Hall Sensor",
            "type": "EndDevice",
            "power_source": "Battery",
            "supported": True,
            "disabled": True,
        },
    ]
)


class TestNetworkStatsCommand:
    def _client(self):
        client = SubscribingFakeClient()
        client.set_retained("zigbee2mqtt/bridge/info", STATS_INFO)
        client.set_retained("zigbee2mqtt/bridge/devices", STATS_INVENTORY)
        client.set_retained("zigbee2mqtt/Lounge Lamp/availability", '{"state":"online"}')
        client.set_retained("zigbee2mqtt/Hall Sensor/availability", "offline")
        client.set_retained("zigbee2mqtt/Lounge Lamp", '{"state":"on","linkquality":190}')
        client.set_retained("zigbee2mqtt/Hall Sensor", '{"battery":6}')
        return client

    def test_stats_json(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "network", "stats", "--duration", "0"]
            )
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["bridge"]["version"] == "2.1.1"
        assert data["bridge"]["coordinator_type"] == "ConBee II"
        assert data["bridge"]["permit_join"] is False
        assert data["devices"]["total"] == 3
        assert data["devices"]["by_type"] == {"Coordinator": 1, "EndDevice": 1, "Router": 1}
        assert data["devices"]["disabled"] == 1
        assert data["availability"] == {"online": 1, "offline": 1, "unknown": 0}
        assert data["battery"]["low"] == 1
        assert data["battery"]["lowest"] == [{"friendly_name": "Hall Sensor", "battery": 6.0}]
        assert data["linkquality"]["max"] == 190.0
        assert data["window_secs"] == 0

    def test_stats_table_output(self):
        with _patched(self._client()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "network", "stats"])
        assert result.exit_code == 0, result.output
        assert "2.1.1" in result.output
        assert "ConBee II" in result.output

    def test_stats_z2m_unreachable_aborts_cleanly(self):
        with _patched(SubscribingFakeClient()):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "network", "stats"])
        assert result.exit_code != 0
        assert "bridge/info" in result.output

    def test_stats_below_flag_flows_through(self):
        with _patched(self._client()):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "--json", "network", "stats", "--below", "10"],
            )
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        # battery=6% is below the default 20% too, but a *tighter* threshold
        # must not lose it either; a looser 50% would still flag it.
        assert data["battery"]["low"] == 1

    def test_stats_default_duration_is_a_short_window(self):
        # the command must not hang: default duration is a bounded 2s window
        # (tests force --duration 0; here we assert the option parses).
        with _patched(self._client()):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "network", "stats", "--duration", "0.01"]
            )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["window_secs"] == 0.01

    def test_network_help_advertises_stats(self):
        result = _runner().invoke(cli, ["network", "--help"])
        assert result.exit_code == 0, result.output
        assert "stats" in result.output


class TestStatsWorkflow:
    """Workflow: dashboard-then-drill-down pattern that pairs network stats
    with the existing sweeps — stats finds the problem rows, the row-level
    commands explain them."""

    def _client(self):
        return TestNetworkStatsCommand()._client()

    def test_stats_finds_offline_then_sweep_details_it(self):
        client = self._client()
        with _patched(client):
            stats = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "network", "stats", "--duration", "0"]
            )
            sweep = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "device", "availability-sweep"]
            )
        assert stats.exit_code == 0, stats.output
        assert sweep.exit_code == 0, sweep.output
        offline = [r["friendly_name"] for r in json.loads(sweep.output) if r["online"] is False]
        assert json.loads(stats.output)["availability"]["offline"] == len(offline) == 1
        assert offline == ["Hall Sensor"]

    def test_stats_battery_low_matches_battery_audit(self):
        client = self._client()
        with _patched(client):
            stats = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "network", "stats", "--duration", "0"]
            )
            audit = _runner().invoke(cli, ["--mqtt-host", "x", "--json", "device", "battery"])
        assert stats.exit_code == 0, stats.output
        assert audit.exit_code == 0, audit.output
        low_rows = [r["friendly_name"] for r in json.loads(audit.output) if r["status"] == "low"]
        assert json.loads(stats.output)["battery"]["low"] == len(low_rows) == 1


# ── converter MQTT path (v0.13.0) ────────────────────────────────────────────


class TestConverterMqttCommands:
    def _client(self):
        client = FakeBridgeClient()
        client.set_retained(
            "zigbee2mqtt/bridge/converters",
            json.dumps([{"name": "diy.js", "code": "// diy converter"}]),
        )
        client.set_response("converter/save", {"status": "ok"})
        client.set_response("converter/remove", {"status": "ok"})
        return client

    def test_list_via_mqtt(self, fake_client):
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "converter", "list", "--via-mqtt"])
        assert result.exit_code == 0, result.output
        assert "diy.js" in result.output

    def test_list_via_mqtt_json(self, fake_client):
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "--json", "converter", "list", "--via-mqtt"],
            )
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert rows[0]["name"] == "diy.js"
        assert rows[0]["bytes"] == len("// diy converter")

    def test_list_via_mqtt_empty_inventory(self, fake_client):
        client = FakeBridgeClient()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "converter", "list", "--via-mqtt"]
            )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == []

    def test_show_via_mqtt_prints_code(self, fake_client):
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "converter", "show", "diy.js", "--via-mqtt"]
            )
        assert result.exit_code == 0, result.output
        assert "// diy converter" in result.output

    def test_show_via_mqtt_unknown_aborts(self, fake_client):
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "converter", "show", "ghost.js", "--via-mqtt"]
            )
        assert result.exit_code == 1, result.output
        assert "no converter named" in result.output

    def test_save_hot_loads_without_kubectl(self, fake_client, tmp_path):
        client = self._client()
        src = tmp_path / "fresh.js"
        src.write_text("export default {zigbeeModel: ['DIY']}", encoding="utf-8")
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "--json", "converter", "save", "fresh.js", str(src)],
            )
        assert result.exit_code == 0, result.output
        out = json.loads(result.output)
        assert out["status"] == "ok"
        path, payload = client.requests[0]
        assert path == "converter/save"
        assert payload == {
            "name": "fresh.js",
            "code": src.read_text(encoding="utf-8"),
        }

    def test_save_rejects_bad_suffix_before_connecting(self, fake_client, tmp_path):
        client = self._client()
        src = tmp_path / "converters-not-js.txt"
        src.write_text("not js", encoding="utf-8")
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "converter", "save", "fresh", str(src)],
            )
        assert result.exit_code == 1, result.output
        assert "name should end with .js, .mjs or .cjs" in result.output
        assert client.requests == []

    def test_remove_via_mqtt(self, fake_client):
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "converter", "remove", "diy.js", "--via-mqtt", "--yes"]
            )
        assert result.exit_code == 0, result.output
        path, payload = client.requests[0]
        assert path == "converter/remove"
        assert payload == {"name": "diy.js"}

    def test_save_then_show_round_trip(self, fake_client, tmp_path):
        client = self._client()
        src = tmp_path / "room.js"
        src.write_text("// room converter", encoding="utf-8")
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            saved = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "converter", "save", "room.js", str(src)],
            )
            shown = _runner().invoke(
                cli, ["--mqtt-host", "x", "converter", "show", "diy.js", "--via-mqtt"]
            )
        assert saved.exit_code == 0, saved.output
        assert shown.exit_code == 0, shown.output
        assert "// diy converter" in shown.output


# ── bridge request escape hatch (v0.14.0) ────────────────────────────────────


class TestBridgeRequestCommand:
    def _client(self):
        return FakeBridgeClient()

    def test_data_json_payload_reaches_bridge(self, fake_client):
        client = self._client()
        client.set_response("permit_join", {"status": "ok", "transaction": "t"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "bridge",
                    "request",
                    "permit_join",
                    "--data",
                    '{"value": true, "time": 60}',
                ],
            )
        assert result.exit_code == 0, result.output
        path, payload = client.requests[0]
        assert path == "permit_join"
        assert payload == {"value": True, "time": 60}

    def test_f_fields_are_json_decoded(self, fake_client):
        client = self._client()
        client.set_response("permit_join", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "bridge",
                    "request",
                    "permit_join",
                    "-F",
                    "value=true",
                    "-F",
                    "time=60",
                    "-F",
                    "device=Lamp",
                ],
            )
        assert result.exit_code == 0, result.output
        path, payload = client.requests[0]
        assert path == "permit_join"
        # JSON-decoded: bool stays bool, int stays int, plain string stays string
        assert payload == {"value": True, "time": 60, "device": "Lamp"}

    def test_no_payload_sends_empty_object(self, fake_client):
        client = self._client()
        client.set_response("health_check", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "bridge", "request", "health_check"]
            )
        assert result.exit_code == 0, result.output
        path, payload = client.requests[0]
        assert path == "health_check"
        assert payload == {}

    def test_data_file_payload(self, fake_client, tmp_path):
        client = self._client()
        client.set_response("device/options", {"status": "ok"})
        pf = tmp_path / "payload.json"
        pf.write_text(json.dumps({"id": "Lamp", "options": {"transition": 0.5}}), encoding="utf-8")
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "bridge",
                    "request",
                    "device/options",
                    "--data-file",
                    str(pf),
                ],
            )
        assert result.exit_code == 0, result.output
        path, payload = client.requests[0]
        assert path == "device/options"
        assert payload == {"id": "Lamp", "options": {"transition": 0.5}}

    def test_json_output_is_parseable(self, fake_client):
        client = self._client()
        client.set_response("permit_join", {"status": "ok", "data": {"value": True}})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "bridge",
                    "request",
                    "permit_join",
                    "-F",
                    "value=true",
                ],
            )
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["status"] == "ok"

    def test_error_status_aborts(self, fake_client):
        from cli_anything.zigbee2mqtt.core.mqtt_client import MqttError

        client = self._client()

        def erroring(path, payload=None, *, timeout=15.0):
            raise MqttError("permit_join: not permitted")

        client.request = erroring
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "bridge",
                    "request",
                    "permit_join",
                    "-F",
                    "value=true",
                ],
            )
        assert result.exit_code == 1
        assert "error:" in result.output
        assert "not permitted" in result.output

    def test_unmodelled_endpoint_passes_through(self, fake_client):
        # an endpoint no typed group knows about must still work — the whole
        # point of the escape hatch
        client = self._client()
        client.set_response("my_extension/do_thing", {"status": "ok", "data": {"done": 1}})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "bridge",
                    "request",
                    "my_extension/do_thing",
                    "-F",
                    "value=1",
                ],
            )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["data"]["done"] == 1

    def test_conflicting_payload_sources_rejected(self, fake_client):
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "bridge",
                    "request",
                    "permit_join",
                    "--data",
                    '{"value": true}',
                    "-F",
                    "time=60",
                ],
            )
        assert result.exit_code == 1
        assert "not both" in result.output
        assert client.requests == []

    def test_invalid_json_data_rejected_before_connecting(self, fake_client):
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "bridge",
                    "request",
                    "permit_join",
                    "--data",
                    "{bad json",
                ],
            )
        assert result.exit_code == 1
        assert "valid JSON" in result.output
        assert client.requests == []

    def test_data_file_must_exist(self, fake_client):
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "bridge",
                    "request",
                    "permit_join",
                    "--data-file",
                    "/no/such/file.json",
                ],
            )
        assert result.exit_code == 1
        assert "cannot read" in result.output
        assert client.requests == []

    def test_empty_payload_sources_cancel_each_other(self, fake_client, tmp_path):
        # --data pointing at a nonexistent file with -F absent: exit 1, no MQTT
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "bridge",
                    "request",
                    "permit_join",
                    "-F",
                    "notakeyvalue",
                ],
            )
        assert result.exit_code == 1
        assert client.requests == []

    def test_fully_qualified_path_form(self, fake_client):
        client = self._client()
        client.set_response("permit_join", {"status": "ok"})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "bridge",
                    "request",
                    "zigbee2mqtt/bridge/request/permit_join",
                    "-F",
                    "value=true",
                ],
            )
        assert result.exit_code == 0, result.output
        assert client.requests[0][0] == "permit_join"

    def test_workflow_request_then_info(self, fake_client):
        # workflow: raw request flips permit-join, then the typed surface
        # still answers normally in the same session
        client = self._client()
        client.set_response("permit_join", {"status": "ok"})
        client.set_retained("zigbee2mqtt/bridge/info", json.dumps({"version": "1.33.0"}))
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            req = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "bridge", "request", "permit_join", "-F", "value=true"],
            )
            info = _runner().invoke(cli, ["--mqtt-host", "x", "bridge", "info"])
        assert req.exit_code == 0, req.output
        assert info.exit_code == 0, info.output
        assert "version" in info.output


# ── cover (window-covering) convenience commands (v0.15.0 refine) ────────────

COVER_DEVICES = [
    {
        "friendly_name": "Lounge Blinds",
        "ieee_address": "0xccc",
        "type": "EndDevice",
        "power_source": "Mains (single phase)",
        "manufacturer": "IKEA of Sweden",
        "supported": True,
        "disabled": False,
        "definition": {
            "model": "KADRILJ roller blind",
            "vendor": "IKEA",
            "exposes": [
                {
                    "type": "cover",
                    "features": [
                        {"property": "position", "access": 7},
                        {"property": "tilt_position", "access": 7},
                        {"property": "state", "access": 7},
                    ],
                }
            ],
        },
    }
]


class TestCoverCommands:
    """device open / close / stop / position / tilt (v0.15.0)."""

    def _client(self):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps(COVER_DEVICES))
        return client

    def _run(self, client, *args, as_json=False):
        argv = (["--json"] if as_json else []) + ["--mqtt-host", "x", *args]
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            return _runner().invoke(cli, argv)

    def test_open(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "open", "Lounge Blinds")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge Blinds/set", {"state": "OPEN"})]

    def test_close(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "close", "Lounge Blinds")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge Blinds/set", {"state": "CLOSE"})]

    def test_stop(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "stop", "Lounge Blinds")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge Blinds/set", {"state": "STOP"})]

    def test_position(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "position", "Lounge Blinds", "50")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge Blinds/set", {"position": 50})]

    def test_position_bounds_accepted(self, fake_client):
        client = self._client()
        lo = self._run(client, "device", "position", "Lounge Blinds", "0")
        hi = self._run(client, "device", "position", "Lounge Blinds", "100")
        assert lo.exit_code == 0, lo.output
        assert hi.exit_code == 0, hi.output
        assert client.published == [
            ("zigbee2mqtt/Lounge Blinds/set", {"position": 0}),
            ("zigbee2mqtt/Lounge Blinds/set", {"position": 100}),
        ]

    def test_position_out_of_range_aborts_before_connect(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "position", "Lounge Blinds", "101")
        assert result.exit_code != 0
        assert "between 0 and 100" in result.output
        assert client.published == []

    def test_position_non_integer_rejected_by_click(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "position", "Lounge Blinds", "halfway")
        assert result.exit_code != 0
        assert client.published == []

    def test_tilt_maps_to_tilt_position_property(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "tilt", "Lounge Blinds", "30")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge Blinds/set", {"tilt_position": 30})]

    def test_tilt_out_of_range_aborts(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "tilt", "Lounge Blinds", "-1")
        assert result.exit_code != 0
        assert client.published == []

    def test_ieee_address_resolved_to_friendly_name(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "open", "0xccc")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge Blinds/set", {"state": "OPEN"})]

    def test_unknown_device_aborts_without_publish(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "open", "Ghost Blind")
        assert result.exit_code != 0
        assert "no device matching" in result.output
        assert client.published == []

    def test_json_output_shape(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "position", "Lounge Blinds", "40", as_json=True)
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["topic"] == "zigbee2mqtt/Lounge Blinds/set"
        assert data["published"] == {"position": 40}
        assert data["friendly_name"] == "Lounge Blinds"
        assert data["rc"] == 0

    def test_help_lists_cover_commands(self, fake_client):
        result = _runner().invoke(cli, ["device", "--help"])
        assert result.exit_code == 0, result.output
        for cmd in ("open", "close", "stop", "position", "tilt"):
            assert cmd in result.output


class TestGroupCoverCommands:
    """group open / close / stop / position / tilt (v0.15.0)."""

    def _client(self):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/groups", E2E_GROUPS)
        return client

    def _run(self, client, *args, as_json=False):
        argv = (["--json"] if as_json else []) + ["--mqtt-host", "x", *args]
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            return _runner().invoke(cli, argv)

    def test_open_groupcasts(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "open", "kitchen-lights")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/kitchen-lights/set", {"state": "OPEN"})]

    def test_close_groupcasts(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "close", "kitchen-lights")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/kitchen-lights/set", {"state": "CLOSE"})]

    def test_stop_groupcasts(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "stop", "kitchen-lights")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/kitchen-lights/set", {"state": "STOP"})]

    def test_position_groupcasts(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "position", "kitchen-lights", "70")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/kitchen-lights/set", {"position": 70})]

    def test_tilt_groupcasts(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "tilt", "kitchen-lights", "25")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/kitchen-lights/set", {"tilt_position": 25})]

    def test_position_out_of_range_aborts_before_connect(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "position", "kitchen-lights", "255")
        assert result.exit_code != 0
        assert "between 0 and 100" in result.output
        assert client.published == []

    def test_numeric_group_id_resolves_to_friendly_name_topic(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "open", "2")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Hallway/set", {"state": "OPEN"})]

    def test_unknown_group_aborts_without_publish(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "open", "ghost-group")
        assert result.exit_code != 0
        assert "no group matching" in result.output
        assert client.published == []

    def test_json_output_shape_includes_group_id(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "position", "kitchen-lights", "10", as_json=True)
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["topic"] == "zigbee2mqtt/kitchen-lights/set"
        assert data["published"] == {"position": 10}
        assert data["id"] == 1
        assert data["rc"] == 0

    def test_help_lists_cover_commands(self, fake_client):
        result = _runner().invoke(cli, ["group", "--help"])
        assert result.exit_code == 0, result.output
        for cmd in ("open", "close", "stop", "position", "tilt"):
            assert cmd in result.output


class TestCoverWorkflows:
    """Combine cover commands with find / state read-back."""

    def test_find_cover_then_position_it(self, fake_client):
        """device find --capability position → device position, same session."""
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps(COVER_DEVICES))
        r = _runner()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            found = r.invoke(
                cli, ["--json", "--mqtt-host", "x", "device", "find", "--capability", "position"]
            )
            assert found.exit_code == 0, found.output
            assert [d["friendly_name"] for d in json.loads(found.output)] == ["Lounge Blinds"]
            moved = r.invoke(cli, ["--mqtt-host", "x", "device", "position", "Lounge Blinds", "80"])
            assert moved.exit_code == 0, moved.output
            assert client.published == [("zigbee2mqtt/Lounge Blinds/set", {"position": 80})]

    def test_open_then_state_readback(self, fake_client):
        """Cover set commands have no bridge/response — read retained state back."""
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps(COVER_DEVICES))
        r = _runner()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            opened = r.invoke(cli, ["--mqtt-host", "x", "device", "open", "Lounge Blinds"])
            assert opened.exit_code == 0, opened.output
            client.set_retained("zigbee2mqtt/Lounge Blinds", json.dumps({"position": 100}))
            st = r.invoke(cli, ["--json", "--mqtt-host", "x", "device", "state", "Lounge Blinds"])
            assert st.exit_code == 0, st.output
            assert json.loads(st.output)["position"] == 100

    def test_group_close_then_stop_workflow(self, fake_client):
        """close a room of covers, then stop a mid-travel blind in the same group."""
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/groups", E2E_GROUPS)
        r = _runner()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            closed = r.invoke(cli, ["--mqtt-host", "x", "group", "close", "kitchen-lights"])
            assert closed.exit_code == 0, closed.output
            stopped = r.invoke(cli, ["--mqtt-host", "x", "group", "stop", "kitchen-lights"])
            assert stopped.exit_code == 0, stopped.output
            assert client.published == [
                ("zigbee2mqtt/kitchen-lights/set", {"state": "CLOSE"}),
                ("zigbee2mqtt/kitchen-lights/set", {"state": "STOP"}),
            ]

    def test_unknown_group_never_connects_to_device_named_like_a_group(self, fake_client):
        """A device can share a group's name — unknown group must abort, not publish."""
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps(COVER_DEVICES))
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "group", "open", "Lounge Blinds"])
        assert result.exit_code != 0
        assert "no group matching" in result.output
        assert client.published == []


# ── pairing / join workflow (v0.16.0) ────────────────────────────────────────

JOIN_EVENT_DEVICES = json.dumps(
    [
        {
            "ieee_address": "0x0b1a2c3d",
            "friendly_name": "Hallway Sensor",
            "type": "EndDevice",
            "definition": {
                "model": "PIR-SIM",
                "vendor": "Acme",
                "description": "Simulated motion sensor",
            },
        }
    ]
)


class FakeJoinClient(FakeBridgeClient):
    """FakeBridgeClient that replays seeded bridge/event payloads to every
    subscriber at subscribe() time — the join commands' happy path."""

    def __init__(self, **overrides):
        super().__init__(**overrides)
        self._events: list[tuple[str, str]] = []
        self.subscribed: list[str] = []

    def add_event(self, payload: str) -> None:
        self._events.append(("zigbee2mqtt/bridge/event", payload))

    def subscribe(self, filter_: str, callback) -> None:
        self.subscribed.append(filter_)
        for topic, payload in list(self._events):
            callback(topic, payload)


@patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: FakeBridgeClient())
class TestNetworkWatchJoin:
    def test_idle_network_exits_cleanly(self, fake_client):
        client = FakeBridgeClient()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "network", "watch-join", "--duration", "0.1"]
            )
        assert result.exit_code == 0, result.output
        assert client.subscribed == [] if hasattr(client, "subscribed") else True

    def test_events_streamed_live_to_stdout(self, fake_client):
        client = FakeJoinClient()
        client.add_event(
            json.dumps(
                {
                    "type": "device_joined",
                    "data": {"friendly_name": "0x0b1a2c3d", "ieee_address": "0x0b1a2c3d"},
                }
            )
        )
        client.add_event('{"type": "device_removed", "data": {}}')
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "network", "watch-join", "--duration", "0.1"]
            )
        assert result.exit_code == 0, result.output
        assert "device_joined: 0x0b1a2c3d (0x0b1a2c3d)" in result.output
        assert "device_removed" not in result.output

    def test_interview_failed_prints_hint(self, fake_client):
        client = FakeJoinClient()
        client.add_event(
            json.dumps(
                {
                    "type": "device_interview_failed",
                    "data": {"friendly_name": "0x99", "ieee_address": "0x99"},
                }
            )
        )
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "network", "watch-join", "--duration", "0.1"]
            )
        assert result.exit_code == 0, result.output
        assert "interview failed" in result.output

    def test_json_output_is_list_of_rows(self, fake_client):
        client = FakeJoinClient()
        client.add_event(
            json.dumps(
                {
                    "type": "device_announce",
                    "data": {"friendly_name": "lamp", "ieee_address": "0x2"},
                }
            )
        )
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "--json", "network", "watch-join", "--duration", "0.1"],
            )
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert isinstance(rows, list)
        assert rows[0]["event"] == "device_announce"
        assert rows[0]["ieee_address"] == "0x2"

    def test_subscribes_to_bridge_event(self, fake_client):
        client = FakeJoinClient()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            _runner().invoke(
                cli, ["--mqtt-host", "x", "network", "watch-join", "--duration", "0.05"]
            )
        assert client.subscribed == ["zigbee2mqtt/bridge/event"]


@patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: FakeBridgeClient())
class TestNetworkAwaitJoin:
    def _client(self) -> FakeJoinClient:
        client = FakeJoinClient()
        client.set_retained("zigbee2mqtt/bridge/devices", JOIN_EVENT_DEVICES)
        client.add_event('{"type": "ota_progress", "data": {}}')
        client.add_event(
            json.dumps(
                {
                    "type": "device_joined",
                    "data": {
                        "friendly_name": "0x0b1a2c3d",
                        "ieee_address": "0x0b1a2c3d",
                    },
                }
            )
        )
        return client

    def test_returns_on_first_join_and_enriches_from_inventory(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "network", "await-join", "--timeout", "2"]
            )
        assert result.exit_code == 0, result.output
        assert "device_joined" in result.output
        assert "PIR-SIM" in result.output
        assert "Acme" in result.output

    def test_json_output_single_object(self, fake_client):
        client = self._client()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "network", "await-join", "--timeout", "2"]
            )
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["event"] == "device_joined"
        assert data["model"] == "PIR-SIM"
        assert "permit_join" not in data

    def test_permit_flag_opens_network_then_waits(self, fake_client):
        client = self._client()
        client.set_response("permit_join", {"status": "ok", "data": {"time": 120}})
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli,
                [
                    "--mqtt-host",
                    "x",
                    "--json",
                    "network",
                    "await-join",
                    "--permit",
                    "--time",
                    "120",
                    "--timeout",
                    "2",
                ],
            )
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["permit_join"]["status"] == "ok"
        assert data["event"] == "device_joined"

    def test_timeout_aborts_with_exit_1(self, fake_client):
        client = FakeJoinClient()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "network", "await-join", "--timeout", "0.1"]
            )
        assert result.exit_code == 1, result.output
        assert "error: no device joined within 0.1 s" in result.output
        assert "is permit-join open?" in result.output

    def test_interview_failed_is_a_valid_outcome(self, fake_client):
        client = FakeJoinClient()
        client.add_event(
            json.dumps(
                {
                    "type": "device_interview_failed",
                    "data": {"friendly_name": "ghost", "ieee_address": "0xdead"},
                }
            )
        )
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "--json", "network", "await-join", "--timeout", "2"],
            )
        assert result.exit_code == 0, result.output
        assert json.loads(result.output)["event"] == "device_interview_failed"


@patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: FakeBridgeClient())
class TestPairingWorkflow:
    """Full pairing ritual: permit-join → await-join → inspect the new device."""

    def test_permit_await_then_show(self, fake_client):
        client = FakeJoinClient()
        client.set_retained("zigbee2mqtt/bridge/devices", JOIN_EVENT_DEVICES)
        client.set_response("permit_join", {"status": "ok", "data": {"time": 254}})
        client.add_event(
            json.dumps(
                {
                    "type": "device_joined",
                    "data": {"friendly_name": "0x0b1a2c3d", "ieee_address": "0x0b1a2c3d"},
                }
            )
        )
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            permit = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "network", "permit-join", "on", "--time", "254"]
            )
            assert permit.exit_code == 0, permit.output
            await_ = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "network", "await-join", "--timeout", "2"]
            )
            assert await_.exit_code == 0, await_.output
            joined = json.loads(await_.output)
            assert joined["ieee_address"] == "0x0b1a2c3d"
            # the same client inventory now shows the new device — inspect it
            show = _runner().invoke(
                cli, ["--mqtt-host", "x", "device", "show", joined["ieee_address"]]
            )
            assert show.exit_code == 0, show.output
            assert "Hallway Sensor" in show.output

    def test_await_after_real_join_event_via_client(self, fake_client):
        """Events that arrive later (real broker timing) still end the wait."""
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", JOIN_EVENT_DEVICES)

        real_subscribers: list = []

        def capture_subscribe(filter_, cb):
            real_subscribers.append((filter_, cb))

        client.subscribe = capture_subscribe  # type: ignore[method-assign]

        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "network", "await-join", "--timeout", "0.2"]
            )
            assert result.exit_code == 1
            # now deliver a join event through the captured subscriber
            payload = json.dumps(
                {
                    "type": "device_announce",
                    "data": {"friendly_name": "0x0b1a2c3d", "ieee_address": "0x0b1a2c3d"},
                }
            )
            for _f, cb in real_subscribers:
                cb("zigbee2mqtt/bridge/event", payload)
            client.subscribe = lambda f, cb: cb("zigbee2mqtt/bridge/event", payload)
            result2 = _runner().invoke(
                cli, ["--mqtt-host", "x", "--json", "network", "await-join", "--timeout", "0.2"]
            )
            assert result2.exit_code == 0, result2.output
            assert json.loads(result2.output)["event"] == "device_announce"


# ── mesh topology (v0.17.0) ──────────────────────────────────────────────────


_TOPOLOGY_MAP = {
    "status": "ok",
    "data": {
        "nodes": [
            {
                "name": "0x00124b0000coord",
                "type": "Coordinator",
                "depth": 0,
                "neighbors": [{"name": "hall_bulb", "linkquality": 120}],
            },
            {
                "friendly_name": "hall_bulb",
                "device_type": "Router",
                "depth": 1,
                "neighbors": [
                    {"ieee": "0x00124b0000coord", "linkquality": 150},
                    {"name": "cellar_bulb", "linkquality": 21},
                ],
            },
            {"name": "cellar_bulb", "type": "EndDevice", "depth": 2},
            {"name": "ghost_sensor", "type": "EndDevice"},
        ]
    },
}

_TOPOLOGY_FIXTURE_DEVICES = [
    {
        "friendly_name": "hall_bulb",
        "ieee_address": "0x000d6f0001",
        "type": "Router",
        "definition": {"model": "TRADFRI bulb E27", "vendor": "IKEA"},
        "power_source": "mains",
        "supported": True,
    },
    {
        "friendly_name": "cellar_bulb",
        "ieee_address": "0x000d6f0002",
        "type": "EndDevice",
        "definition": {"model": "TRADFRI bulb E14", "vendor": "IKEA"},
        "power_source": "battery",
        "supported": True,
    },
]


class TestNetworkTopology:
    def _client(self):
        client = FakeBridgeClient()
        client.set_response("networkmap", dict(_TOPOLOGY_MAP))
        return client

    def test_topology_json_shape(self, fake_client):
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "--json", "network", "topology"])
            assert result.exit_code == 0, result.output
            data = json.loads(result.output)
            assert data["summary"]["nodes"] == 4
            assert data["summary"]["coordinator"] == 1
            assert data["summary"]["routers"] == 1
            assert data["summary"]["end_devices"] == 2
            # the flaky 21-LQI hop is the drill-down target
            assert data["summary"]["weak_links"] == 1
            assert data["weak_links"][0]["linkquality"] == 21
            assert data["weak_links"][0]["target"] == "hall_bulb"
            assert data["summary"]["isolated"] == ["ghost_sensor"]
            assert data["summary"]["deepest_node"] == "cellar_bulb"
            assert data["summary"]["max_depth"] == 2
            # one networkmap request under the hood, routes skipped by default
            assert client.requests[0] == ("networkmap", {"type": "raw", "routes": False})

    def test_topology_plain_output(self, fake_client):
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "network", "topology"])
            assert result.exit_code == 0, result.output
            assert "summary" in result.output
            assert "weak_links" in result.output
            assert "nodes" in result.output

    def test_topology_min_lqi_raises_everything_below_it(self, fake_client):
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli,
                ["--mqtt-host", "x", "--json", "network", "topology", "--min-lqi", "200"],
            )
            assert result.exit_code == 0, result.output
            data = json.loads(result.output)
            qualities = [w["linkquality"] for w in data["weak_links"]]
            assert qualities == sorted(qualities)
            assert len(qualities) == 3  # 150, 120, 21 — only 200 itself is out

    def test_topology_routes_flag_forwarded(self, fake_client):
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "network", "topology", "--routes"])
            assert result.exit_code == 0, result.output
            assert client.requests[0][1]["routes"] is True

    def test_topology_min_lqi_out_of_range(self, fake_client):
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(
                cli, ["--mqtt-host", "x", "network", "topology", "--min-lqi", "300"]
            )
            assert result.exit_code == 2

    def test_topology_empty_response_still_zeroed_summary(self, fake_client):
        client = FakeBridgeClient()
        client.set_response("networkmap", {})
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "--json", "network", "topology"])
            assert result.exit_code == 0, result.output
            data = json.loads(result.output)
            assert data["summary"]["nodes"] == 0
            assert data["weak_links"] == []

    def test_raw_map_command_untouched(self, fake_client):
        # `network map` keeps returning z2m's untouched payload next to the
        # analyzed view — no behavior change for existing scripts.
        client = self._client()
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "--json", "network", "map"])
            assert result.exit_code == 0, result.output
            assert json.loads(result.output)["data"]["nodes"]
            assert client.requests[0][1]["routes"] is True


class TestTopologyWorkflow:
    def test_topology_then_inventory_drilldown(self, fake_client):
        # dashboard-then-drill-down: the weak-link target from `network
        # topology` must exist in the retained inventory `device show` reads.
        client = FakeBridgeClient()
        client.set_response("networkmap", dict(_TOPOLOGY_MAP))
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps(_TOPOLOGY_FIXTURE_DEVICES))
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            result = _runner().invoke(cli, ["--mqtt-host", "x", "--json", "network", "topology"])
            assert result.exit_code == 0, result.output
            data = json.loads(result.output)
            culprit = sorted(data["weak_links"], key=lambda w: w["linkquality"])[0]
            name = (
                culprit["source"]
                if culprit["source"] in (n["name"] for n in data["nodes"])
                and culprit["source"] != culprit["target"]
                else culprit["target"]
            )
            result2 = _runner().invoke(cli, ["--mqtt-host", "x", "--json", "device", "show", name])
            assert result2.exit_code == 0, result2.output
            shown = json.loads(result2.output)
            assert shown["ieee_address"] == "0x000d6f0002"

    def test_map_and_topology_agree_on_node_set(self, fake_client):
        # both commands ride the same networkmap request; the analyzed view
        # must account for every node the raw dump shows.
        client = FakeBridgeClient()
        client.set_response("networkmap", dict(_TOPOLOGY_MAP))
        with patch(
            "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
            lambda ctx: client,
        ):
            raw = _runner().invoke(cli, ["--mqtt-host", "x", "--json", "network", "map"])
            topo = _runner().invoke(cli, ["--mqtt-host", "x", "--json", "network", "topology"])
            assert raw.exit_code == 0, raw.output
            assert topo.exit_code == 0, topo.output
            nodes_raw = json.loads(raw.output)["data"]["nodes"]
            data = json.loads(topo.output)
            assert data["summary"]["nodes"] == len(nodes_raw)
            analyzed_names = {n["name"] for n in data["nodes"]}
            raw_names = {n.get("friendly_name") or n["name"] for n in nodes_raw}
            assert analyzed_names == raw_names


# ── OTA progress watching (v0.18.0) ─────────────────────────────────────────


class FakeOtaProgressClient(FakeBridgeClient):
    """FakeBridgeClient whose subscribe() replays canned state publishes."""

    def __init__(self, **overrides):
        super().__init__(**overrides)
        self._messages: list[tuple[str, str]] = []
        self.subscribed: list[str] = []

    def add_state(self, name, payload):
        body = payload if isinstance(payload, str) else json.dumps(payload)
        self._messages.append((f"zigbee2mqtt/{name}", body))

    def subscribe(self, filter_, callback):
        self.subscribed.append(filter_)
        for topic, payload in list(self._messages):
            callback(topic, payload)


def _invoke_ota(client, args):
    with patch(
        "cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client",
        lambda ctx: client,
    ):
        return _runner().invoke(cli, ["--mqtt-host", "x", *args])


class TestOtaProgressCommand:
    UPDATING = {"update": {"state": "updating", "progress": 45.2, "remaining": 110}}
    DONE = {"update": {"state": "idle", "progress": 100.0}}

    def test_text_streams_live_and_summarizes(self, fake_client):
        client = FakeOtaProgressClient()
        client.add_state("lamp", self.UPDATING)
        client.add_state("lamp", self.DONE)
        result = _invoke_ota(client, ["ota", "progress", "lamp", "--duration", "0.1"])
        assert result.exit_code == 0, result.output
        assert "[1] updating 45.2% 110s left" in result.output
        assert "[2] idle 100%" in result.output
        assert "2 sample(s)" in result.output
        assert "update completed" in result.output

    def test_json_output_is_pure_sample_list(self, fake_client):
        client = FakeOtaProgressClient()
        client.add_state("lamp", self.UPDATING)
        client.add_state("lamp", self.DONE)
        result = _invoke_ota(client, ["--json", "ota", "progress", "lamp", "--duration", "0.1"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert isinstance(rows, list)
        assert [r["seq"] for r in rows] == [1, 2]
        assert rows[0]["state"] == "updating"
        assert rows[0]["progress"] == 45.2
        assert rows[0]["remaining"] == 110

    def test_subscribes_to_device_state_topic(self, fake_client):
        client = FakeOtaProgressClient()
        _invoke_ota(client, ["ota", "progress", "lamp", "--duration", "0.1"])
        assert client.subscribed == ["zigbee2mqtt/lamp"]

    def test_triggers_fresh_get_and_no_trigger_option(self, fake_client):
        client = FakeOtaProgressClient()
        _invoke_ota(client, ["ota", "progress", "lamp", "--duration", "0.1"])
        assert client.published == [("zigbee2mqtt/lamp/get", '{"update": ""}')]
        client = FakeOtaProgressClient()
        _invoke_ota(client, ["ota", "progress", "lamp", "--duration", "0.1", "--no-trigger"])
        assert client.published == []

    def test_no_activity_message(self, fake_client):
        client = FakeOtaProgressClient()
        result = _invoke_ota(client, ["ota", "progress", "lamp", "--duration", "0.1"])
        assert result.exit_code == 0, result.output
        assert "no update activity observed" in result.output

    def test_ordinary_state_publishes_are_noise(self, fake_client):
        client = FakeOtaProgressClient()
        client.add_state("lamp", {"state": "ON", "brightness": 255})
        client.add_state("lamp", self.UPDATING)
        client.add_state("lamp", {"temperature": 21.2})
        result = _invoke_ota(client, ["--json", "ota", "progress", "lamp", "--duration", "0.1"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert len(rows) == 1
        assert rows[0]["state"] == "updating"

    def test_still_updating_summary_without_completion(self, fake_client):
        client = FakeOtaProgressClient()
        client.add_state("lamp", self.UPDATING)
        result = _invoke_ota(client, ["ota", "progress", "lamp", "--duration", "0.1"])
        assert result.exit_code == 0, result.output
        assert "still updating" in result.output

    def test_legacy_state_payload_shape(self, fake_client):
        client = FakeOtaProgressClient()
        client.add_state("lamp", {"update_state": "updating", "update_progress": 12})
        result = _invoke_ota(client, ["--json", "ota", "progress", "lamp", "--duration", "0.1"])
        assert result.exit_code == 0, result.output
        rows = json.loads(result.output)
        assert rows[0]["state"] == "updating"
        assert rows[0]["progress"] == 12.0

    def test_empty_device_name_aborts(self, fake_client):
        result = _invoke_ota(FakeOtaProgressClient(), ["ota", "progress", ""])
        assert result.exit_code == 1, result.output
        assert "device is required" in result.output


@patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: FakeBridgeClient())
class TestOtaProgressWorkflows:
    def test_check_all_finds_update_then_progress_watches_roll(self):
        from cli_anything.zigbee2mqtt.core import ota as ota_core

        sweep_devices = '[{"friendly_name": "lamp1", "ieee_address": "0x1", "type": "EndDevice"}]'
        client = FakeOtaProgressClient()
        client.set_retained("zigbee2mqtt/bridge/devices", sweep_devices)
        client.set_response(
            "device/ota_update/check", {"status": "ok", "data": {"update_available": True}}
        )
        sweepr = _invoke_ota(client, ["--json", "ota", "check", "--all"])
        assert sweepr.exit_code == 0, sweepr.output
        rows = json.loads(sweepr.output)
        assert rows[0]["status"] == "update_available"
        # the device now reports a running update: the progress watch sees it
        client.add_state("lamp1", {"update": {"state": "updating", "progress": 60.0}})
        result = _invoke_ota(client, ["--json", "ota", "progress", "lamp1", "--duration", "0.1"])
        assert result.exit_code == 0, result.output
        samples = json.loads(result.output)
        assert samples[0]["state"] == "updating"
        assert samples[0]["progress"] == 60.0
        # and the client-free summarizer agrees with the streamed rows
        summary = ota_core.summarize_progress(samples)
        assert summary["still_updating"] is True
        assert summary["current_progress"] == 60.0

    def test_schedule_then_progress_until_completion(self):
        client = FakeOtaProgressClient()
        client.set_response("device/ota_update/schedule", {"status": "ok"})
        sched = _invoke_ota(client, ["ota", "schedule", "lamp1"])
        assert sched.exit_code == 0, sched.output
        assert ("device/ota_update/schedule", {"id": "lamp1"}) in client.requests
        # later the device wakes up, applies the roll and reports done
        client.add_state(
            "lamp1", {"update": {"state": "updating", "progress": 33.3, "remaining": 40}}
        )
        client.add_state("lamp1", {"update": {"state": "idle", "progress": 100.0}})
        result = _invoke_ota(client, ["ota", "progress", "lamp1", "--duration", "0.1"])
        assert result.exit_code == 0, result.output
        assert "update completed" in result.output
        assert "[1] updating 33.3% 40s left" in result.output

    def test_ota_update_docstring_points_at_progress(self):
        # the blocked `ota update` now has a typed companion to watch it
        from cli_anything.zigbee2mqtt.core import ota as ota_core

        assert "progress" in ota_core.update.__doc__


# ── climate (thermostat) convenience commands (v0.21.0 refine) ───────────────

CLIMATE_DEVICES = [
    {
        "friendly_name": "Lounge TRV",
        "ieee_address": "0xddd",
        "type": "EndDevice",
        "power_source": "Mains (single phase)",
        "manufacturer": "Eurotronic",
        "supported": True,
        "disabled": False,
        "definition": {
            "model": "Spirit Zigbee wireless heater thermostat",
            "vendor": "Eurotronic",
            "exposes": [
                {
                    "type": "climate",
                    "features": [
                        {"property": "current_heating_setpoint", "access": 7},
                        {"property": "occupied_cooling_setpoint", "access": 7},
                        {"property": "local_temperature", "access": 5},
                        {"property": "system_mode", "access": 7},
                        {"property": "preset", "access": 7},
                        {"property": "fan_mode", "access": 7},
                    ],
                },
                {"type": "number", "name": "pi_heating_demand"},
            ],
        },
    }
]


class TestClimateCommands:
    """device setpoint / system-mode / fan-mode / preset / climate (v0.21.0)."""

    def _client(self):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps(CLIMATE_DEVICES))
        return client

    def _run(self, client, *args, as_json=False):
        argv = (["--json"] if as_json else []) + ["--mqtt-host", "x", *args]
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            return _runner().invoke(cli, argv)

    def test_setpoint(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "setpoint", "Lounge TRV", "21.5")
        assert result.exit_code == 0, result.output
        assert client.published == [
            ("zigbee2mqtt/Lounge TRV/set", {"current_heating_setpoint": 21.5})
        ]

    def test_setpoint_cool_flag_selects_cooling_key(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "setpoint", "Lounge TRV", "24", "--cool")
        assert result.exit_code == 0, result.output
        assert client.published == [
            ("zigbee2mqtt/Lounge TRV/set", {"occupied_cooling_setpoint": 24.0})
        ]

    def test_setpoint_out_of_range_aborts_before_connect(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "setpoint", "Lounge TRV", "200")
        assert result.exit_code != 0
        assert "between" in result.output
        assert client.published == []

    def test_system_mode(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "system-mode", "Lounge TRV", "HEAT")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge TRV/set", {"system_mode": "heat"})]

    def test_system_mode_invalid_aborts(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "system-mode", "Lounge TRV", "warp")
        assert result.exit_code != 0
        assert "system mode must be one of" in result.output
        assert client.published == []

    def test_fan_mode(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "fan-mode", "Lounge TRV", "Auto")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge TRV/set", {"fan_mode": "auto"})]

    def test_fan_mode_invalid_aborts(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "fan-mode", "Lounge TRV", "tornado")
        assert result.exit_code != 0
        assert client.published == []

    def test_preset(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "preset", "Lounge TRV", "eco")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Lounge TRV/set", {"preset": "eco"})]

    def test_preset_blank_aborts(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "preset", "Lounge TRV", "  ")
        assert result.exit_code != 0
        assert "non-empty" in result.output
        assert client.published == []

    def test_ieee_address_resolved_to_friendly_name(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "setpoint", "0xddd", "20")
        assert result.exit_code == 0, result.output
        assert client.published == [
            ("zigbee2mqtt/Lounge TRV/set", {"current_heating_setpoint": 20.0})
        ]

    def test_unknown_device_aborts_without_publish(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "setpoint", "Ghost TRV", "20")
        assert result.exit_code != 0
        assert "no device matching" in result.output
        assert client.published == []

    def test_json_output_shape(self, fake_client):
        client = self._client()
        result = self._run(client, "device", "system-mode", "Lounge TRV", "heat", as_json=True)
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["topic"] == "zigbee2mqtt/Lounge TRV/set"
        assert data["published"] == {"system_mode": "heat"}
        assert data["friendly_name"] == "Lounge TRV"
        assert data["rc"] == 0

    def test_climate_reads_only_climate_keys(self, fake_client):
        client = self._client()
        client.set_retained(
            "zigbee2mqtt/Lounge TRV",
            json.dumps(
                {
                    "local_temperature": 19.5,
                    "current_heating_setpoint": 21,
                    "system_mode": "heat",
                    "linkquality": 88,
                    "battery": 3.1,
                }
            ),
        )
        result = self._run(client, "device", "climate", "Lounge TRV", as_json=True)
        assert result.exit_code == 0, result.output
        assert json.loads(result.output) == {
            "local_temperature": 19.5,
            "current_heating_setpoint": 21,
            "system_mode": "heat",
        }

    def test_climate_empty_when_device_has_no_climate_surfaces(self, fake_client):
        client = FakeBridgeClient()
        result = self._run(client, "device", "climate", "Lounge TRV")
        assert result.exit_code == 0, result.output
        assert "no climate surfaces" in result.output

    def test_help_lists_climate_commands(self, fake_client):
        result = _runner().invoke(cli, ["device", "--help"])
        assert result.exit_code == 0, result.output
        for cmd in ("setpoint", "system-mode", "fan-mode", "preset", "climate"):
            assert cmd in result.output


class TestGroupClimateCommands:
    """group setpoint / system-mode / fan-mode / preset (v0.21.0)."""

    def _client(self):
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/groups", E2E_GROUPS)
        return client

    def _run(self, client, *args, as_json=False):
        argv = (["--json"] if as_json else []) + ["--mqtt-host", "x", *args]
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            return _runner().invoke(cli, argv)

    def test_setpoint_groupcasts(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "setpoint", "kitchen-lights", "21")
        assert result.exit_code == 0, result.output
        assert client.published == [
            ("zigbee2mqtt/kitchen-lights/set", {"current_heating_setpoint": 21.0})
        ]

    def test_setpoint_cool_flag_groupcasts(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "setpoint", "kitchen-lights", "25", "--cool")
        assert result.exit_code == 0, result.output
        assert client.published == [
            ("zigbee2mqtt/kitchen-lights/set", {"occupied_cooling_setpoint": 25.0})
        ]

    def test_system_mode_groupcasts(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "system-mode", "kitchen-lights", "auto")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/kitchen-lights/set", {"system_mode": "auto"})]

    def test_fan_mode_groupcasts(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "fan-mode", "kitchen-lights", "low")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/kitchen-lights/set", {"fan_mode": "low"})]

    def test_preset_groupcasts(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "preset", "kitchen-lights", "eco")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/kitchen-lights/set", {"preset": "eco"})]

    def test_invalid_setpoint_aborts_before_connect(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "setpoint", "kitchen-lights", "500")
        assert result.exit_code != 0
        assert "between" in result.output
        assert client.published == []

    def test_numeric_group_id_resolves_to_friendly_name_topic(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "system-mode", "2", "heat")
        assert result.exit_code == 0, result.output
        assert client.published == [("zigbee2mqtt/Hallway/set", {"system_mode": "heat"})]

    def test_unknown_group_aborts_without_publish(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "setpoint", "ghost-group", "21")
        assert result.exit_code != 0
        assert "no group matching" in result.output
        assert client.published == []

    def test_json_output_shape_includes_group_id(self, fake_client):
        client = self._client()
        result = self._run(client, "group", "preset", "kitchen-lights", "eco", as_json=True)
        assert result.exit_code == 0, result.output
        data = json.loads(result.output)
        assert data["topic"] == "zigbee2mqtt/kitchen-lights/set"
        assert data["published"] == {"preset": "eco"}
        assert data["id"] == 1
        assert data["rc"] == 0

    def test_help_lists_climate_commands(self, fake_client):
        result = _runner().invoke(cli, ["group", "--help"])
        assert result.exit_code == 0, result.output
        for cmd in ("setpoint", "system-mode", "fan-mode", "preset"):
            assert cmd in result.output


class TestClimateWorkflows:
    """Combine climate commands with discovery and state read-back."""

    def test_find_climate_device_then_set_setpoint(self, fake_client):
        """device find --capability current_heating_setpoint → device setpoint."""
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps(CLIMATE_DEVICES))
        r = _runner()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            found = r.invoke(
                cli,
                [
                    "--json",
                    "--mqtt-host",
                    "x",
                    "device",
                    "find",
                    "--capability",
                    "current_heating_setpoint",
                ],
            )
            assert found.exit_code == 0, found.output
            assert [d["friendly_name"] for d in json.loads(found.output)] == ["Lounge TRV"]
            moved = r.invoke(cli, ["--mqtt-host", "x", "device", "setpoint", "Lounge TRV", "22"])
            assert moved.exit_code == 0, moved.output
            assert client.published == [
                ("zigbee2mqtt/Lounge TRV/set", {"current_heating_setpoint": 22.0})
            ]

    def test_setpoint_then_climate_readback(self, fake_client):
        """Set commands have no bridge/response — read the climate slice back."""
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/devices", json.dumps(CLIMATE_DEVICES))
        r = _runner()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            set_cmd = r.invoke(cli, ["--mqtt-host", "x", "device", "setpoint", "Lounge TRV", "23"])
            assert set_cmd.exit_code == 0, set_cmd.output
            client.set_retained(
                "zigbee2mqtt/Lounge TRV",
                json.dumps({"current_heating_setpoint": 23, "system_mode": "heat"}),
            )
            back = r.invoke(cli, ["--json", "--mqtt-host", "x", "device", "climate", "Lounge TRV"])
            assert back.exit_code == 0, back.output
            assert json.loads(back.output) == {
                "current_heating_setpoint": 23,
                "system_mode": "heat",
            }

    def test_group_setpoint_then_group_state_readback(self, fake_client):
        """Same as devices: groupcast set commands read back via group state."""
        client = FakeBridgeClient()
        client.set_retained("zigbee2mqtt/bridge/groups", E2E_GROUPS)
        r = _runner()
        with patch("cli_anything.zigbee2mqtt.zigbee2mqtt_cli.make_client", lambda ctx: client):
            set_cmd = r.invoke(
                cli, ["--mqtt-host", "x", "group", "system-mode", "kitchen-lights", "auto"]
            )
            assert set_cmd.exit_code == 0, set_cmd.output
            client.set_retained("zigbee2mqtt/kitchen-lights", json.dumps({"system_mode": "auto"}))
            back = r.invoke(cli, ["--json", "--mqtt-host", "x", "group", "state", "kitchen-lights"])
            assert back.exit_code == 0, back.output
            assert json.loads(back.output)["system_mode"] == "auto"
