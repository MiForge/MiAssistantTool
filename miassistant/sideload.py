import os
import re
import sys
import time

from rich.markup import escape

from miassistant.adb import ADB_CLSE, ADB_OKAY, ADB_OPEN, ADB_WRTE, read_packet, send_packet
from miassistant.ui import console, fail, heading, progress
from miassistant.usb_device import DeviceDisconnected, DeviceIOError, DeviceTimeout, DeviceWriteError


DEFAULT_CHUNK_SIZE = 1024 * 64
MAX_CONSECUTIVE_IO_ERRORS = 10
SIDELOAD_IDLE_LIMIT = 900
MAX_CONSECUTIVE_WRITE_ERRORS = 20


def start_sideload(transport, file_path, validate):
    file_size = os.path.getsize(file_path)
    chunk_size = transport.get("chunk_size", DEFAULT_CHUNK_SIZE)
    service = (f"sideload-host:{file_size}:{chunk_size}:{validate}:0").encode() + b"\x00"

    heading("Flashing ROM")
    local_id = transport.get("next_id", 1)
    transport["next_id"] = local_id + 1
    send_packet(transport, ADB_OPEN, local_id, 0, service)

    total_blocks = max(1, -(-file_size // chunk_size))
    pass1 = set()
    pass2 = set()
    phase = 1

    final_message = ""
    last_activity = time.monotonic()
    near_end = False
    last_pct = -1
    io_errors = 0

    with open(file_path, "rb") as f:
        while True:
            try:
                cmd, arg0, arg1, data = read_packet(transport)
            except DeviceDisconnected:
                fail("The device was disconnected during the transfer.")
            except DeviceIOError as e:
                io_errors += 1
                if io_errors >= MAX_CONSECUTIVE_IO_ERRORS:
                    if near_end:
                        fail(
                            f"The device stopped responding near the end of the installation ({e}). "
                            "It probably left sideload mode; check the phone screen and the installed version."
                        )
                    fail(f"Repeated USB read errors ({e}). Aborting.")
                time.sleep(0.1)
                continue
            except (DeviceTimeout, DeviceWriteError):
                idle = time.monotonic() - last_activity
                if idle > SIDELOAD_IDLE_LIMIT:
                    phase_name = "installation" if phase == 2 else "transfer"
                    progress_pct = max(last_pct, 0)
                    fail(
                        f"No response from the device for {int(idle)} seconds during {phase_name} "
                        f"({progress_pct}% host progress). Flash completion was not confirmed; "
                        "check the phone screen."
                    )
                time.sleep(0.1)
                continue
            io_errors = 0
            last_activity = time.monotonic()

            if arg1 != local_id:
                continue

            if cmd == ADB_CLSE:
                if final_message:
                    break
                if data:
                    final_message = data.decode(errors="ignore")
                break

            if len(data) > 8:
                final_message = data.decode(errors="ignore")
                break

            if cmd == ADB_OKAY:
                send_packet(transport, ADB_OKAY, arg1, arg0)
                continue

            if cmd != ADB_WRTE:
                continue

            m = re.match(r"\d+", data.decode(errors="ignore"))
            block = int(m.group()) if m else 0
            offset = block * chunk_size
            if offset > file_size:
                break
            to_write = min(chunk_size, file_size - offset)
            f.seek(offset)
            chunk = f.read(to_write)

            attempt = 0
            while True:
                try:
                    send_packet(transport, ADB_WRTE, arg1, arg0, chunk)
                    send_packet(transport, ADB_OKAY, arg1, arg0)
                    break
                except DeviceDisconnected:
                    fail("The device was disconnected during the transfer.")
                except DeviceWriteError as e:
                    attempt += 1
                    if attempt >= 3:
                        fail(f"Could not send block {block} ({e}). Aborting.")
                    time.sleep(0.3)

            if block not in pass1:
                pass1.add(block)
            elif block not in pass2:
                pass2.add(block)

            if phase == 1:
                pct = int(len(pass1) * 100 / total_blocks)
                if pct != last_pct:
                    last_pct = pct
                    progress("1/2", "Transferring", pct, final=pct == 100)
                if len(pass1) >= total_blocks:
                    phase = 2
                    last_pct = 0
                    progress("2/2", "Installing", 0)
            else:
                pct = min(99, int(len(pass2) * 100 / total_blocks))
                if pct >= 99:
                    near_end = True
                if pct != last_pct:
                    last_pct = pct
                    progress("2/2", "Installing", pct)

    if "installation complete" not in final_message.lower():
        result = final_message.strip() or "the device returned no completion status"
        fail(f"Flash did not complete successfully: {result}")

    if "installation complete" in final_message.lower():
        step = "2/2" if phase == 2 else "1/2"
        label = "Installing" if phase == 2 else "Transferring"
        progress(step, label, 100, final=True)

    if final_message:
        heading("Installation Result")
        console.print(f" {escape(final_message.strip())}", soft_wrap=True)
    return final_message
