import os
import time

from rich.markup import escape

from miassistant.adb import ADB_CLSE, ADB_OKAY, ADB_OPEN, ADB_WRTE, read_packet, send_packet
from miassistant.ui import console, error, fail, heading, progress
from miassistant.usb_device import DeviceDisconnected, DeviceIOError, DeviceTimeout, DeviceWriteError


SIDELOAD_IDLE_LIMIT = 900


def format_elapsed(seconds):
    total_seconds = int(round(seconds))
    hours, remainder = divmod(total_seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def start_sideload(transport, file_path, validate):
    file_size = os.path.getsize(file_path)
    chunk_size = transport["chunk_size"]
    wrte_payload_size = transport["maxdata"]
    service = (f"sideload-host:{file_size}:{chunk_size}:{validate}:0").encode() + b"\x00"

    heading("Flashing ROM")
    if chunk_size == wrte_payload_size == transport.get("maxdata"):
        console.print(f" [dim]Transfer block size: {chunk_size} bytes[/]")
    else:
        console.print(f" [dim]ADB maxdata: {transport.get('maxdata', 'unknown')} bytes[/]")
        console.print(f" [dim]Sideload block size: {chunk_size} bytes[/]")
        console.print(f" [dim]WRTE payload size: {wrte_payload_size} bytes[/]")
    console.print(
        " [dim]Note: The phone may stay at 4.99% during Step 1/2. "
        "Follow the terminal progress instead.[/]\n"
    )
    local_id = transport.get("next_id", 1)
    transport["next_id"] = local_id + 1
    try:
        send_packet(transport, ADB_OPEN, local_id, 0, service)
    except DeviceDisconnected:
        fail("The device was disconnected during the transfer.")
    except DeviceWriteError as e:
        fail(f"Could not start flashing ({e}). Aborting.")

    total_blocks = max(1, -(-file_size // chunk_size))
    pass1 = set()
    pass2 = set()
    phase = 1

    final_message = ""
    finished = False
    pending_packets = []
    last_activity = time.monotonic()
    last_pct = 0
    started_at = time.monotonic()
    progress("1/2", "Transferring", 0)

    try:
        with open(file_path, "rb") as f:
            while True:
                try:
                    if pending_packets:
                        cmd, arg0, arg1, data = pending_packets.pop(0)
                    else:
                        cmd, arg0, arg1, data = read_packet(transport)
                except DeviceDisconnected:
                    fail("The device was disconnected during the transfer.")
                except DeviceIOError as e:
                    fail(f"USB read error ({e}). Aborting.")
                except (DeviceTimeout, DeviceWriteError):
                    idle = time.monotonic() - last_activity
                    if idle > SIDELOAD_IDLE_LIMIT:
                        fail(f"No response from the device for {int(idle)} seconds. Aborting.")
                    time.sleep(0.1)
                    continue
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
                    continue

                if cmd != ADB_WRTE:
                    continue

                if data == b"DONEDONE":
                    send_packet(transport, ADB_OKAY, arg1, arg0)
                    continue

                if len(data) != 8 or not data.isdigit():
                    fail("Invalid block request from the device. Aborting.")

                block = int(data)
                offset = block * chunk_size
                if offset >= file_size:
                    fail("The device requested a block past the end of the ROM file. Aborting.")
                to_write = min(chunk_size, file_size - offset)
                f.seek(offset)
                chunk = f.read(to_write)
                if len(chunk) != to_write:
                    fail("Could not read the complete ROM block from the local file. Aborting.")

                try:
                    send_packet(transport, ADB_OKAY, arg1, arg0)
                    for start in range(0, len(chunk), wrte_payload_size):
                        piece = chunk[start:start + wrte_payload_size]
                        send_packet(transport, ADB_WRTE, arg1, arg0, piece)
                        while True:
                            try:
                                ack_cmd, ack_arg0, ack_arg1, ack_data = read_packet(transport)
                            except (DeviceDisconnected, DeviceIOError):
                                raise
                            except DeviceTimeout:
                                if time.monotonic() - last_activity > SIDELOAD_IDLE_LIMIT:
                                    fail("No response from the device. Aborting.")
                                continue
                            last_activity = time.monotonic()
                            if ack_arg1 != local_id:
                                continue
                            if ack_cmd == ADB_OKAY:
                                if ack_arg0 != arg0:
                                    fail("Unexpected acknowledgement from the device. Aborting.")
                                break
                            if ack_cmd == ADB_CLSE or len(ack_data) > 8:
                                if ack_data:
                                    final_message = ack_data.decode(errors="ignore")
                                finished = True
                                break
                            if ack_cmd == ADB_WRTE and len(ack_data) == 8:
                                pending_packets.append((ack_cmd, ack_arg0, ack_arg1, ack_data))
                        if finished:
                            break
                except DeviceDisconnected:
                    fail("The device was disconnected during the transfer.")
                except DeviceIOError as e:
                    fail(f"USB read error ({e}). Aborting.")
                except DeviceWriteError as e:
                    fail(f"Could not send block {block} ({e}). Aborting.")
                if finished:
                    break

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
                    if pct != last_pct:
                        last_pct = pct
                        progress("2/2", "Installing", pct)
    finally:
        if os.environ.get("MIASST_DEBUG"):
            console.print(f" [dim]USB stats: {transport.get('stats', {})}[/]")

    installed = (
        "Installation_complete" in final_message
        or "Install from ADB complete" in final_message
    )
    if installed:
        step = "2/2" if phase == 2 else "1/2"
        label = "Installing" if phase == 2 else "Transferring"
        progress(step, label, 100, final=True)
        console.print(f" [dim]Total time: {format_elapsed(time.monotonic() - started_at)}[/]")

    if final_message:
        heading("Installation Result")
        console.print(f" {escape(final_message.strip())}", soft_wrap=True)
        if not installed:
            error("Flashing did not complete successfully.")
    else:
        error("Flashing ended without a success message from the device.")
    return final_message
