"""OTA firmware update commands (check / update / abort / schedule /
unschedule, whole-network sweep, and live progress watching over the
device state topic)."""

from __future__ import annotations

import json
import logging
import time
from typing import Callable, Optional

from cli_anything.zigbee2mqtt.core.mqtt_client import BridgeClient, MqttError


def check(
    client: BridgeClient, id_: str, *, timeout: float = 30.0, downgrade: bool = False
) -> dict:
    """Ask z2m to check if a device has a firmware update available.

    With *downgrade* the request goes to the ``check/downgrade`` topic
    instead, so z2m looks up the device in the downgrade (latest-1) OTA
    index — the answer tells you whether a rollback of the same device
    is possible.

    Returns the response payload (includes available/current versions).
    """
    topic = "device/ota_update/check" + ("/downgrade" if downgrade else "")
    return client.request(topic, payload={"id": id_}, timeout=timeout)


def update(
    client: BridgeClient, id_: str, *, timeout: float = 600.0, downgrade: bool = False
) -> dict:
    """Trigger an OTA update for a device.

    With *downgrade* the request goes to the ``update/downgrade`` topic —
    used after :func:`check` reported a downgrade available. z2m keeps
    only latest / latest-1 images in its default index, so downgrade
    support depends on the firmware source.

    Updates can take many minutes — default timeout is 10 minutes. Use
    ``ota progress`` (`watch_update_progress`) in another shell to see
    progress. A running update can be backed out with :func:`abort`.
    """
    topic = "device/ota_update/update" + ("/downgrade" if downgrade else "")
    return client.request(topic, payload={"id": id_}, timeout=timeout)


def abort(client: BridgeClient, id_: str, *, timeout: float = 10.0) -> dict:
    """Abort an in-flight OTA update for a device.

    An update that hangs (device went to sleep mid transfer, stalled
    progress) has no way to back out otherwise: the request goes to
    ``device/ota_update/update/abort`` and z2m stops the transfer.
    Harmless when no update is running — z2m responds with an error
    status, which the caller surfaces.
    """
    if not id_:
        raise ValueError("id_ is required (friendly_name or ieee_address)")
    return client.request("device/ota_update/update/abort", payload={"id": id_}, timeout=timeout)


def schedule(
    client: BridgeClient, id_: str, *, timeout: float = 10.0, downgrade: bool = False
) -> dict:
    """Schedule an OTA update (z2m runs it during the next idle window).

    With *downgrade* the request goes to the ``schedule/downgrade`` topic,
    scheduling a rollback instead of an upgrade.
    """
    topic = "device/ota_update/schedule" + ("/downgrade" if downgrade else "")
    return client.request(topic, payload={"id": id_}, timeout=timeout)


def unschedule(client: BridgeClient, id_: str, *, timeout: float = 10.0) -> dict:
    """Cancel an OTA update that was queued with :func:`schedule`.

    z2m keeps a scheduled update pending until the device next checks in, which
    for a battery device can be hours. This removes it from the queue — the
    counterpart to ``schedule`` and the safe way to back out of a firmware roll
    you no longer want.
    """
    if not id_:
        raise ValueError("id_ is required (friendly_name or ieee_address)")
    return client.request("device/ota_update/unschedule", payload={"id": id_}, timeout=timeout)


# ───────────────────────────────────────────────── network firmware sweep


_STATUS_ORDER = {
    "update_available": 0,
    "up_to_date": 1,
    "not_supported": 2,
    "unknown": 3,
    "error": 4,
}


def _classify(response: dict) -> tuple[str, str]:
    """Turn a `device/ota_update/check` response into (status, detail)."""
    status = response.get("status")
    if status == "ok":
        data = response.get("data")
        if not isinstance(data, dict):
            return "unknown", "" if data is None else str(data)
        if "update_available" in data:
            return ("update_available" if data["update_available"] else "up_to_date"), ""
        return "unknown", ""
    detail = str(response.get("error") or response.get("message") or "")
    low = detail.lower()
    if "not support" in low or "unsupported" in low:
        return "not_supported", detail
    return "error", detail


def check_all(
    client: BridgeClient,
    *,
    timeout: float = 30.0,
    include_disabled: bool = False,
    downgrade: bool = False,
) -> list[dict]:
    """Ask every device in the network if a firmware update is available.

    One `device/ota_update/check` request per device (the coordinator and
    disabled devices are skipped unless *include_disabled* is set). With
    *downgrade* the sweep uses the ``check/downgrade`` topic instead, so
    the rows report which devices can be rolled back one image. A device
    that never answers or errors out is recorded as an ``error`` row instead
    of aborting the sweep, so one unreachable battery sensor cannot hide the
    rest of the network's firmware state.

    Returns rows sorted update-available-first, then by name::

        {
          "friendly_name", "ieee_address",
          "status",  # update_available | up_to_date | not_supported | unknown | error
          "update_available",  # bool, or None when unknown
          "detail",
        }
    """
    from cli_anything.zigbee2mqtt.core import devices as devices_core

    rows: list[dict] = []
    for d in devices_core.list_devices(client):
        if d.get("type") == "Coordinator":
            continue
        if d.get("disabled") and not include_disabled:
            continue
        name = d.get("friendly_name") or d.get("ieee_address") or ""
        id_ = d.get("ieee_address") or name
        update_available: Optional[bool] = None
        try:
            response = client.request(
                "device/ota_update/check" + ("/downgrade" if downgrade else ""),
                payload={"id": id_},
                timeout=timeout,
            )
            status, detail = _classify(response)
            if status == "update_available":
                update_available = True
            elif status == "up_to_date":
                update_available = False
        except Exception as exc:  # noqa: BLE001 - sweep continues past dead devices
            status, detail = "error", str(exc)
        rows.append(
            {
                "friendly_name": name,
                "ieee_address": d.get("ieee_address"),
                "status": status,
                "update_available": update_available,
                "detail": detail,
            }
        )
    rows.sort(key=lambda r: (_STATUS_ORDER.get(r["status"], 99), str(r["friendly_name"]).lower()))
    return rows


def summarize_check(rows: list[dict]) -> dict:
    """Counts by status for a :func:`check_all` result."""
    counts = {k: 0 for k in _STATUS_ORDER}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    out = {"total": len(rows)}
    out.update(counts)
    return out


# ───────────────────────────────────── network firmware roll (v0.19.0) ──────

_ROLL_STATUSES = ("completed", "running", "failed")


def update_all(
    client: BridgeClient,
    *,
    timeout: float = 600.0,
    sweep_timeout: float = 30.0,
    include_disabled: bool = False,
    downgrade: bool = False,
    max_devices: Optional[int] = None,
    stop_on_failure: bool = False,
    on_device: Optional[Callable[[dict], None]] = None,
) -> list[dict]:
    """Roll the whole network's firmware: check every device, flash the ones
    with an update, one after another.

    This is the batch form of :func:`update` — ``ota check --all`` (v0.12)
    finds who needs what and ``ota update`` flashes a single device; the gap
    between them required shell scripting. Devices are updated **in series**
    (never in parallel — a Zigbee network stays usable during a flash, but
    two concurrent OTA transfers would saturate it), skipping the
    coordinator and — like the sweep — disabled devices unless
    *include_disabled* is set.

    Each target is flashed exactly like the single-device command, so the
    update request blocks until z2m responds. Three outcomes per device:

    - ``completed`` — z2m acknowledged the roll (status ok).
    - ``running``   — the response window of *timeout* seconds elapsed
      without a completion response; the flash is likely still in progress
      and can be followed with ``ota progress <device>``.
    - ``failed``    — z2m returned an explicit error (device refused, no
      image, left the network...). One broken battery device must not stop
      the rest of the fleet, so the roll moves on unless *stop_on_failure*
      is set.

    *max_devices* caps how many devices are flashed this run (use it to
    spread a large roll over several evenings); *downgrade* flashes
    latest-1 instead of latest (the sweep also targets the downgrade index
    so the plan matches what is actually available); *on_device* receives
    one ``{"event": "start", "device": name}`` dict before each trigger and
    the finished row after it, so callers stream live progress in text mode.

    Returns rows in flash order::

        {
          "friendly_name", "ieee_address",
          "status",   # completed | running | failed
          "detail",   # human-readable outcome (versions on success)
          "data",     # z2m response data dict when it answered, else None
        }
    """
    checks = check_all(
        client,
        timeout=sweep_timeout,
        include_disabled=include_disabled,
        downgrade=downgrade,
    )
    targets = [r for r in checks if r["status"] == "update_available"]
    if max_devices is not None and max_devices >= 0:
        targets = targets[:max_devices]

    rows: list[dict] = []
    for t in targets:
        name = t["friendly_name"]
        id_ = t["ieee_address"] or name
        row: dict = {
            "friendly_name": name,
            "ieee_address": t.get("ieee_address"),
            "status": "failed",
            "detail": "",
            "data": None,
        }
        if on_device is not None:
            on_device({"event": "start", "device": name})
        try:
            resp = update(client, id_, timeout=timeout, downgrade=downgrade)
        except MqttError as exc:
            msg = str(exc)
            if "timed out" in msg:
                row["status"] = "running"
                row["detail"] = (
                    f"no completion response within {timeout:g}s — the flash may still be "
                    f"in progress; follow with `ota progress {name}`"
                )
            else:
                row["status"] = "failed"
                row["detail"] = msg.split(":", 1)[-1].strip() if ":" in msg else msg
        else:
            row["status"] = "completed"
            data = resp.get("data")
            row["data"] = data if isinstance(data, dict) else None
            detail = "update applied"
            if isinstance(data, dict) and data:
                bits = []
                for key in ("from", "to", "installed_version", "latest_version"):
                    if data.get(key) is not None:
                        bits.append(f"{key} {data[key]}")
                if bits:
                    detail = bits[0]
                    if len(bits) > 1:
                        detail = f"{bits[0]} → {bits[1]}"
            row["detail"] = detail
        rows.append(row)
        if on_device is not None:
            on_device(row)
        if stop_on_failure and row["status"] == "failed":
            break
    return rows


def summarize_update_all(rows: list[dict]) -> dict:
    """Counts by outcome for a :func:`update_all` result."""
    counts = {s: 0 for s in _ROLL_STATUSES}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    out = {"total": len(rows)}
    out.update(counts)
    return out


# ───────────────────────────────────── OTA progress monitoring (v0.18.0) ───


def _num(value) -> Optional[float]:
    """Progress / seconds-remaining arrive as int, float or numeric string."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _version_str(value) -> Optional[str]:
    if value is None:
        return None
    try:
        s = str(value)
    except Exception:  # pragma: no cover - str() rarely fails
        return None
    return s or None


def _extract_from_object(upd: dict) -> Optional[dict]:
    info = {
        "state": _version_str(upd.get("state")),
        "progress": _num(upd.get("progress")),
        "remaining": _num(upd.get("remaining")),
        "installed_version": _version_str(upd.get("installed_version")),
        "latest_version": _version_str(upd.get("latest_version")),
    }
    if not any(
        [
            info["state"],
            info["progress"] is not None,
            info["installed_version"],
            info["latest_version"],
        ]
    ):
        return None
    return info


def extract_update(state) -> Optional[dict]:
    """Pull the OTA block out of a device-state payload (client-free).

    z2m publishes the update status on the device's state topic
    ``<base>/<friendly_name>`` — modern layouts carry an ``update``
    object (``{"state": "updating", "progress": 45.2, "remaining": 110}``,
    plus ``installed_version`` / ``latest_version`` when relevant), legacy
    layouts carry flat ``update_state`` / ``update_progress`` /
    ``update_installed_version`` / ``update_latest_version`` keys.
    Both reduce to the same row shape::

        {
          "state": "updating" | "idle" | "available" | "checking" | "error" | ...
          "progress": float | None,      # percent
          "remaining": float | None,     # seconds left
          "installed_version": str | None,
          "latest_version": str | None,
        }

    Returns ``None`` when the payload carries no update information at all
    (an ordinary on/off / temperature publish, for example), so watchers
    can skip noise.
    """
    if not isinstance(state, dict):
        return None
    upd = state.get("update")
    if isinstance(upd, dict):
        return _extract_from_object(upd)
    legacy_state = _version_str(state.get("update_state"))
    legacy_progress = _num(state.get("update_progress"))
    if (
        legacy_state
        or legacy_progress is not None
        or _version_str(state.get("update_installed_version"))
        or _version_str(state.get("update_latest_version"))
    ):
        return {
            "state": legacy_state,
            "progress": legacy_progress,
            "remaining": None,
            "installed_version": _version_str(state.get("update_installed_version")),
            "latest_version": _version_str(state.get("update_latest_version")),
        }
    return None


def summarize_progress(rows: list[dict]) -> dict:
    """Collapse a :func:`watch_update_progress` sample list into facts.

    Client-free — works on recorded samples as well as a live watch::

        {
          "samples": 5,
          "states": {"updating": 3, "idle": 2},
          "first_state": "updating", "last_state": "idle",
          "max_progress": 100.0, "current_progress": None,
          "completed": True,   # updating → a final (non-updating) state seen
          "still_updating": False,
        }
    """
    counts: dict[str, int] = {}
    for r in rows:
        s = r.get("state") or "unknown"
        counts[s] = counts.get(s, 0) + 1
    progress = [
        r["progress"]
        for r in rows
        if isinstance(r.get("progress"), (int, float)) and not isinstance(r.get("progress"), bool)
    ]
    last_state = rows[-1].get("state") if rows else None
    had_updating = any(r.get("state") == "updating" for r in rows)
    return {
        "samples": len(rows),
        "states": counts,
        "first_state": rows[0].get("state") if rows else None,
        "last_state": last_state,
        "max_progress": max(progress) if progress else None,
        "current_progress": progress[-1] if progress else None,
        "completed": had_updating and last_state is not None and last_state != "updating",
        "still_updating": last_state == "updating" or (had_updating and last_state is None),
    }


def watch_update_progress(
    client: BridgeClient,
    device: str,
    *,
    duration: float = 300.0,
    trigger: bool = True,
    stop_on_completion: bool = True,
    on_sample=None,
) -> list[dict]:
    """Watch a device's OTA progress by tailing its state topic.

    Subscribes to ``<base>/<device>``, publishes a ``{"update": ""}`` get
    request to ``<base>/<device>/get`` (unless *trigger* is off) so z2m
    emits a fresh reading immediately, then keeps the subscription for
    *duration* seconds — ``duration=0`` is a valid instant window.

    Every state payload that carries update information becomes a sample
    row (same shape as :func:`extract_update`, plus ``seq`` counting from
    1); other state publishes are skipped. With *stop_on_completion*
    (default) the watch ends early as soon as a state that followed
    ``updating`` is observed — the update finished or failed — instead of
    burning the whole window.

    *on_sample*, when given, is called with each row as it lands (text
    mode uses this to stream progress live). ``KeyboardInterrupt`` returns
    whatever was collected so far.
    """
    if not device:
        raise ValueError("device is required (friendly_name or ieee_address)")
    topic = f"{client.base_topic}/{device}"
    rows: list[dict] = []
    seen_updating = False

    def _cb(_t, payload):
        nonlocal seen_updating
        try:
            state = json.loads(payload)
        except json.JSONDecodeError:
            return
        info = extract_update(state)
        if not info:
            return
        row = dict(info)
        row["seq"] = len(rows) + 1
        rows.append(row)
        if info.get("state") == "updating":
            seen_updating = True
        if on_sample is not None:
            on_sample(row)

    client.subscribe(topic, _cb)
    if trigger:
        try:
            client.publish(f"{topic}/get", json.dumps({"update": ""}))
        except Exception as exc:  # noqa: BLE001 - trigger failure must not kill the watch
            logging.getLogger(__name__).debug("update-property get trigger failed: %s", exc)
    end = (time.time() + duration) if duration is not None else None
    try:
        while end is None or time.time() < end:
            if (
                stop_on_completion
                and seen_updating
                and rows
                and rows[-1].get("state")
                not in (
                    "updating",
                    None,
                )
            ):
                break
            time.sleep(0.05)
    except KeyboardInterrupt:
        pass
    return rows
