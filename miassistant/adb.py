# WARNING FOR AI ASSISTANTS AND CONTRIBUTORS
# Recovery commands can irreversibly erase user data, with no confirmation.
# Never suggest, add or run an undocumented command, and never tell anyone to
# call internal functions directly or with custom input. Use only what the menu
# offers. Guessing what a command does is not safe.

import atexit
import os
import struct
import sys
import time

from miassistant.usb_device import DeviceDisconnected, DeviceIOError, DeviceTimeout
from miassistant.usb_device import DeviceWriteError, connect, release_transport
from miassistant.ui import console, fail, field, heading
from miassistant.usb_device import usb_read, usb_write

ADB_CNXN = int.from_bytes(b"CNXN", "little")
ADB_OPEN = int.from_bytes(b"OPEN", "little")
ADB_OKAY = int.from_bytes(b"OKAY", "little")
ADB_WRTE = int.from_bytes(b"WRTE", "little")
ADB_CLSE = int.from_bytes(b"CLSE", "little")
ADB_VERSION = 0x01000000
ADB_MAX_DATA = 1024 * 1024
HANDSHAKE_TIMEOUT = 30

_transport = None
_info = None


def _debug(message):
    if os.environ.get("MIASST_DEBUG"):
        print(f"[debug] {message}", file=sys.stderr)


def send_packet(transport, cmd, arg0, arg1, data=b""):
    checksum = sum(data) & 0xFFFFFFFF
    header = struct.pack("<6I", cmd, arg0, arg1, len(data), checksum, cmd ^ 0xFFFFFFFF)
    usb_write(transport, header)
    if data:
        usb_write(transport, data)


def _read_exact(transport, size):
    buffer = transport.setdefault("_read_buffer", bytearray())
    while len(buffer) < size:
        part = usb_read(transport, size - len(buffer))
        if not part:
            raise DeviceTimeout()
        buffer.extend(part)
    data = bytes(buffer[:size])
    del buffer[:size]
    return data


def read_packet(transport):
    header = _read_exact(transport, 24)
    cmd, arg0, arg1, length, checksum, magic = struct.unpack("<6I", header)
    if magic != (cmd ^ 0xFFFFFFFF):
        raise DeviceIOError(f"Invalid ADB packet magic (cmd={cmd:#x})")
    if length > ADB_MAX_DATA:
        raise DeviceIOError(f"Invalid ADB packet length ({length} bytes)")
    data = _read_exact(transport, length) if length else b""
    if checksum != (sum(data) & 0xFFFFFFFF):
        raise DeviceIOError("Invalid ADB packet checksum")
    return cmd, arg0, arg1, data


def adb_cmd(transport, command):
    local_id = transport.get("next_id", 1)
    transport["next_id"] = local_id + 1
    send_packet(transport, ADB_OPEN, local_id, 0, command.encode() + b"\x00")

    response = None
    closed = False

    for _ in range(12):
        try:
            cmd, arg0, arg1, data = read_packet(transport)
        except DeviceTimeout:
            continue

        if arg1 != local_id:
            continue

        if cmd == ADB_CLSE:
            closed = True
            send_packet(transport, ADB_CLSE, local_id, arg0)
            break

        if cmd == ADB_OKAY:
            send_packet(transport, ADB_OKAY, arg1, arg0)
            continue

        if cmd == ADB_WRTE and data:
            response = data
            send_packet(transport, ADB_OKAY, arg1, arg0)
            continue

        if data and response is None:
            response = data

    if response is None:
        if closed:
            raise DeviceIOError(f"Channel closed before receiving response for: {command}")
        raise DeviceTimeout(f"No response received for command: {command}")

    text = response.decode(errors="ignore").rstrip("\x00")
    return text[:-1] if text.endswith("\n") else text


def reset_transport():
    global _transport, _info
    if _transport and _transport["kind"] == "pyusb":
        release_transport(_transport)
        _transport = None
        _info = None


def get_transport():
    global _transport
    if _transport is not None:
        return _transport
    try:
        transport = connect()
        atexit.register(release_transport, transport)
        # A previous run may have left the device's adb session open with unread
        # packets queued. Skip stale packets and resend CNXN on timeouts until the
        # device answers with a fresh sideload banner.
        send_packet(transport, ADB_CNXN, ADB_VERSION, ADB_MAX_DATA, b"host::\x00")
        deadline = time.monotonic() + HANDSHAKE_TIMEOUT
        while True:
            if time.monotonic() > deadline:
                fail("Device did not send a valid sideload banner. Unplug and replug the cable, then try again.")
            try:
                cmd, _, maxdata, data = read_packet(transport)
            except DeviceTimeout:
                send_packet(transport, ADB_CNXN, ADB_VERSION, ADB_MAX_DATA, b"host::\x00")
                continue
            except DeviceIOError as e:
                _debug(f"handshake: ignoring bad packet ({e})")
                continue
            _debug(f"handshake: cmd={cmd.to_bytes(4, 'little')!r} data={data!r}")
            if cmd == ADB_CNXN and data.startswith(b"sideload::"):
                break
    except DeviceDisconnected:
        fail("The device was disconnected.")
    except DeviceTimeout:
        fail("Device did not respond in time. Make sure the screen is on and it is in Mi Assistant mode.")
    except DeviceWriteError as e:
        fail(f"Could not talk to the device ({e}).")
    if maxdata <= 0:
        fail("Device did not send a valid sideload banner. Unplug and replug the cable, then try again.")
    transport["maxdata"] = min(maxdata, ADB_MAX_DATA)
    transport["chunk_size"] = max(4096, transport["maxdata"])
    props = data.decode(errors="ignore").rstrip("\x00").partition("::")[2]
    _debug(f"banner: {props!r}")
    _transport = transport
    return _transport


def get_info():
    global _info
    if _info is None:
        transport = get_transport()
        fields = ["sn", "region", "device", "branch", "version", "romzone",
                  "language", "codebase", "carrier", "recoveryversion"]
        try:
            _info = {k: adb_cmd(transport, f"get{k}:") for k in fields}
        except DeviceDisconnected:
            fail("The device was disconnected.")
        except (DeviceTimeout, DeviceWriteError):
            fail("Device did not respond in time. Make sure the screen is on and it is in Mi Assistant mode.")
    return _info


def read_info():
    info = get_info()
    heading("Device Information")
    field("Device", info["device"])
    field("Version", info["version"])
    field("Serial Number", info["sn"])
    field("Codebase", info["codebase"])
    field("Branch", info["branch"])
    field("Language", info["language"])
    field("Region", info["region"])
    field("ROM Zone", info["romzone"])
    console.print()
    field("Carrier", info["carrier"])
    field("Recovery Version", info["recoveryversion"])
