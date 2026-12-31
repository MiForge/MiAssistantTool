import os
import re
import stat
import struct
import time

from miassistant.adb import ADB_CLSE, ADB_OKAY, ADB_OPEN, ADB_WRTE
from rich.markup import escape

from miassistant.adb import get_transport, read_packet, send_packet
from miassistant.ui import DIM, WHITE, console, error, field, heading, message, prompt, received_progress, success
from miassistant.usb_device import DeviceDisconnected, DeviceIOError, DeviceTimeout, DeviceWriteError

SYNC_IDLE_LIMIT = 30
SYNC_MAX_PATH = 1024
SYNC_DATA_MAX = 64 * 1024


class _SyncStream:
    def __init__(self, transport):
        self.t = transport
        self.local_id = transport.get("next_id", 1)
        transport["next_id"] = self.local_id + 1
        self.remote_id = None
        self.closed = False
        self.buf = bytearray()

        send_packet(transport, ADB_OPEN, self.local_id, 0, b"sync:\x00")
        last = time.monotonic()
        while self.remote_id is None:
            if self.closed:
                raise DeviceIOError("the device refused the sync: service")
            if self._pump():
                last = time.monotonic()
            elif time.monotonic() - last > SYNC_IDLE_LIMIT:
                raise DeviceTimeout("timed out while opening the sync: service")

    def _pump(self):
        try:
            cmd, arg0, arg1, data = read_packet(self.t)
        except DeviceDisconnected:
            raise
        except DeviceTimeout:
            return False
        if arg1 != self.local_id:
            return False
        if cmd == ADB_OKAY:
            if self.remote_id is None:
                self.remote_id = arg0
            send_packet(self.t, ADB_OKAY, self.local_id, self.remote_id)
        elif cmd == ADB_WRTE:
            self.buf += data
            send_packet(self.t, ADB_OKAY, self.local_id, arg0)
        elif cmd == ADB_CLSE:
            self.closed = True
        return True

    def write(self, data):
        send_packet(self.t, ADB_WRTE, self.local_id, self.remote_id, data)

    def read(self, n):
        last = time.monotonic()
        while len(self.buf) < n:
            if self.closed:
                raise DeviceIOError("the device closed the channel before the reply was complete")
            if self._pump():
                last = time.monotonic()
            elif time.monotonic() - last > SYNC_IDLE_LIMIT:
                raise DeviceTimeout("timed out waiting for the device")
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out


def sync_list_v2():
    heading("List Files")
    path = prompt("Remote directory", "/cache/").strip() or "/cache/"
    if not path.startswith("/"):
        path = "/" + path
    if not path.endswith("/"):
        path += "/"
    console.print()
    field("Directory", path)

    raw_path = path.encode()
    entries, buf, status = [], bytearray(), None
    try:
        if len(raw_path) > SYNC_MAX_PATH:
            raise ValueError("path is too long")
        stream = _SyncStream(get_transport())
        stream.write(b"LIS2" + struct.pack("<I", len(raw_path)) + raw_path)
        last_activity = time.monotonic()

        while status is None and time.monotonic() - last_activity < SYNC_IDLE_LIMIT and not (stream.closed and not stream.buf):
            buf += stream.buf
            stream.buf.clear()
            while status is None:
                tag = bytes(buf[:4])
                if tag == b"DONE":
                    status = "ok"
                elif tag == b"FAIL":
                    if len(buf) < 8:
                        break
                    fail_len = struct.unpack_from("<I", buf, 4)[0]
                    if fail_len > SYNC_MAX_PATH:
                        status = "bad"
                    elif len(buf) < 8 + fail_len:
                        break
                    else:
                        status = bytes(buf[8:8 + fail_len]).decode(errors="replace")
                elif len(buf) < 76:
                    break
                elif tag != b"DNT2":
                    status = "bad"
                else:
                    name_len = struct.unpack_from("<I", buf, 72)[0]
                    if name_len > SYNC_MAX_PATH:
                        status = "bad"
                    elif len(buf) < 76 + name_len:
                        break
                    else:
                        entries.append({
                            "name": bytes(buf[76:76 + name_len]).decode("utf-8", errors="replace"),
                            "mode": struct.unpack_from("<I", buf, 24)[0],
                            "size": struct.unpack_from("<Q", buf, 40)[0],
                            "mtime": struct.unpack_from("<Q", buf, 56)[0],
                        })
                        del buf[:76 + name_len]
            if status is None:
                if stream._pump():
                    last_activity = time.monotonic()
                else:
                    time.sleep(0.01)
    except (DeviceTimeout, DeviceWriteError, DeviceIOError, ValueError, OSError) as e:
        error(f"Could not list directory: {e}")
        return

    if status != "ok":
        if status and status != "bad":
            error(f"Could not list directory: {status}")
        else:
            error("The device returned an unrecognized response.")
        return
    if not entries:
        message("Empty directory.")
        return
    entries = [e for e in entries if e["name"] not in (".", "..")]
    if not entries:
        message("Directory contains only . and ..")
        return

    entries.sort(key=lambda e: (not stat.S_ISDIR(e["mode"]), e["name"].lower()))
    console.print(
        f"\n [{DIM}]{'Mode':<11} {'Size':>12}  {'Modified':<16}  Name[/]"
    )
    console.print(f" [{DIM}]{'-' * 60}[/]")
    for e in entries:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(e["mtime"])) if e["mtime"] else "-"
        console.print(
            f" [{DIM}]{stat.filemode(e['mode']):<11} {e['size']:>12}  {when:<16}[/]  "
            f"[{WHITE}]{escape(e['name'])}[/]"
        )
    message(f"Total: {len(entries)} entries")


def pull_file_bytes(remote, limit=8 * 1024 * 1024, stop_pattern=None):
    raw_path = remote.encode()
    if len(raw_path) > SYNC_MAX_PATH:
        raise ValueError("path is too long")
    stream = _SyncStream(get_transport())
    stream.write(b"RCV2" + struct.pack("<I", len(raw_path)) + raw_path)
    stream.write(struct.pack("<II", 0, 0))
    buf = bytearray()
    out = bytearray()
    last_activity = time.monotonic()
    try:
        while len(out) < limit:
            tag = bytes(buf[:4])
            need = 4
            if tag in (b"DATA", b"FAIL"):
                need = 8
                if len(buf) >= 8:
                    n = struct.unpack_from("<I", buf, 4)[0]
                    if tag == b"DATA" and n > SYNC_DATA_MAX:
                        raise DeviceIOError(f"invalid RCV2 data block size ({n})")
                    if tag == b"FAIL" and n > SYNC_MAX_PATH:
                        raise DeviceIOError(f"invalid RCV2 failure size ({n})")
                    need = 8 + n
            elif tag == b"DONE":
                break
            elif len(buf) >= 4:
                raise DeviceIOError(f"unexpected RCV2 reply: {tag!r}")

            if len(buf) < need:
                if stream.buf:
                    buf += stream.buf
                    stream.buf.clear()
                    last_activity = time.monotonic()
                elif stream.closed:
                    raise DeviceIOError("the device closed the channel before the file was complete")
                elif not stream._pump():
                    if time.monotonic() - last_activity > SYNC_IDLE_LIMIT:
                        raise DeviceTimeout("timed out waiting for RCV2 data")
                    time.sleep(0.01)
                continue

            if tag == b"FAIL":
                raise DeviceIOError(f"RCV2 failed: {bytes(buf[8:need]).decode(errors='replace')}")
            out += buf[8:need]
            del buf[:need]
            last_activity = time.monotonic()
            if stop_pattern and re.search(stop_pattern, bytes(out)):
                break
    finally:
        try:
            send_packet(stream.t, ADB_CLSE, stream.local_id, stream.remote_id or 0)
        except Exception:
            pass
    return bytes(out[:limit])


def sync_pull_v2():
    heading("Pull File")
    remote = prompt("Remote file path (eg: /cache/recovery/last_log)").strip()
    if not remote:
        message("Cancelled.")
        return
    default = os.path.basename(remote.rstrip("/")) or "pulled_file"
    raw = prompt("Local save path", default).strip().strip("\"'")
    local = os.path.expanduser(raw) if raw else default
    if os.path.isdir(local):
        local = os.path.join(local, default)
    console.print()
    field("Remote", remote)
    field("Local", local)
    console.print()

    tmp_path = local + ".part"
    buf = bytearray()
    total = 0
    try:
        raw_path = remote.encode()
        if len(raw_path) > SYNC_MAX_PATH:
            raise ValueError("path is too long")
        stream = _SyncStream(get_transport())
        stream.write(b"RCV2" + struct.pack("<I", len(raw_path)) + raw_path)
        stream.write(struct.pack("<II", 0, 0))
        last_activity = time.monotonic()

        with open(tmp_path, "wb") as out:
            while True:
                tag = bytes(buf[:4])
                need = 4
                if tag in (b"DATA", b"FAIL"):
                    need = 8
                    if len(buf) >= 8:
                        n = struct.unpack_from("<I", buf, 4)[0]
                        if tag == b"DATA" and n > SYNC_DATA_MAX:
                            raise DeviceIOError(f"invalid RCV2 data block size ({n})")
                        if tag == b"FAIL" and n > SYNC_MAX_PATH:
                            raise DeviceIOError(f"invalid RCV2 failure size ({n})")
                        need = 8 + n
                elif tag == b"DONE":
                    break
                elif len(buf) >= 4:
                    raise DeviceIOError(f"unexpected RCV2 reply: {tag!r}")

                if len(buf) < need:
                    if stream.buf:
                        buf += stream.buf
                        stream.buf.clear()
                        last_activity = time.monotonic()
                    elif stream.closed:
                        raise DeviceIOError("the device closed the channel before the file was complete")
                    elif not stream._pump():
                        if time.monotonic() - last_activity > SYNC_IDLE_LIMIT:
                            raise DeviceTimeout("timed out waiting for RCV2 data")
                        time.sleep(0.01)
                    continue

                if tag == b"FAIL":
                    raise DeviceIOError(f"RCV2 failed: {bytes(buf[8:need]).decode(errors='replace')}")
                out.write(buf[8:need])
                del buf[:need]
                total += need - 8
                last_activity = time.monotonic()
                received_progress(total / 1024 / 1024)

        os.replace(tmp_path, local)
        success(f"Done. Saved {total} bytes to {local}")
    except BaseException as e:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        if isinstance(e, (DeviceTimeout, DeviceWriteError, DeviceIOError, ValueError, OSError)):
            error(str(e))
        else:
            raise
