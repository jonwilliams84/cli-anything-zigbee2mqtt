"""The top-level ``--version`` option.

``cli-anything-zigbee2mqtt --version`` must print the package's
``__version__`` — the same value ``.github/workflows/release.yml`` checks
against ``setup.py`` before it tags a release — so the CLI can never report a
version the release workflow would not ship.
"""

from __future__ import annotations

import re
from pathlib import Path

from click.testing import CliRunner

from cli_anything.zigbee2mqtt import __version__
from cli_anything.zigbee2mqtt.zigbee2mqtt_cli import cli


def test_version_option_prints_package_version():
    result = CliRunner().invoke(cli, ["--version"])
    assert result.exit_code == 0
    assert result.output.strip() == f"cli-anything-zigbee2mqtt, version {__version__}"


def test_version_option_listed_in_help():
    result = CliRunner().invoke(cli, ["--help"])
    assert result.exit_code == 0
    assert "--version" in result.output


def test_version_matches_setup_py():
    """The release contract: setup.py is the version of record and every
    ``cli_anything/*/__init__.py`` ``__version__`` must agree with it, or the
    Release workflow refuses to tag."""
    setup_py = next(
        (p / "setup.py" for p in Path(__file__).resolve().parents if (p / "setup.py").is_file()),
        None,
    )
    assert setup_py is not None, "setup.py not found above the tests package"
    match = re.search(
        r'^\s*version\s*=\s*["\']([^"\']+)["\']', setup_py.read_text(encoding="utf-8"), re.M
    )
    assert match is not None, "setup.py has no version="
    assert match.group(1) == __version__
