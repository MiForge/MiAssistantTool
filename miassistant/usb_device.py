import ctypes
import errno
import os
import platform
import socket
import sys
import time
import usb.backend.libusb1
import usb.core
import usb.util

from miassistant.ui import DIM, console, error, fail, message


class DeviceWriteError(Exception):
    pass


class DeviceTimeout(Exception):
    pass


class DeviceDisconnected(DeviceTimeout):
    pass


class DeviceIOError(DeviceTimeout):
    pass


BACKEND = None
if platform.system() == "Windows":
    try:
        import libusb_package
        BACKEND = usb.backend.libusb1.get_backend(find_library=libusb_package.find_library)
    except ImportError:
        pass


B_INTERFACE_CLASS = 0xFF
B_INTERFACE_SUBCLASS = 0x42
B_INTERFACE_PROTOCOL = 0x1

LIBUSB_OPTION_NO_DEVICE_DISCOVERY = 2
USB_TIMEOUT_MS = 10000
LIBUSB_ERROR_ACCESS = -3
LIBUSB_ERROR_NO_DEVICE = -4
LIBUSB_ERROR_NOT_FOUND = -5
LIBUSB_ERROR_BUSY = -6
LIBUSB_ERROR_TIMEOUT = -7


class EPDesc(ctypes.Structure):
    _fields_ = [
        ("bLength", ctypes.c_uint8), ("bDescriptorType", ctypes.c_uint8),
        ("bEndpointAddress", ctypes.c_uint8), ("bmAttributes", ctypes.c_uint8),
        ("wMaxPacketSize", ctypes.c_uint16), ("bInterval", ctypes.c_uint8),
        ("bRefresh", ctypes.c_uint8), ("bSynchAddress", ctypes.c_uint8),
        ("extra", ctypes.c_void_p), ("extra_length", ctypes.c_int),
    ]


class IntfDesc(ctypes.Structure):
    _fields_ = [
        ("bLength", ctypes.c_uint8), ("bDescriptorType", ctypes.c_uint8),
        ("bInterfaceNumber", ctypes.c_uint8), ("bAlternateSetting", ctypes.c_uint8),
        ("bNumEndpoints", ctypes.c_uint8), ("bInterfaceClass", ctypes.c_uint8),
        ("bInterfaceSubClass", ctypes.c_uint8), ("bInterfaceProtocol", ctypes.c_uint8),
        ("iInterface", ctypes.c_uint8), ("endpoint", ctypes.POINTER(EPDesc)),
        ("extra", ctypes.c_void_p), ("extra_length", ctypes.c_int),
    ]


class Intf(ctypes.Structure):
    _fields_ = [("altsetting", ctypes.POINTER(IntfDesc)), ("num_altsetting", ctypes.c_int)]


class ConfigDesc(ctypes.Structure):
    _fields_ = [
        ("bLength", ctypes.c_uint8), ("bDescriptorType", ctypes.c_uint8),
        ("wTotalLength", ctypes.c_uint16), ("bNumInterfaces", ctypes.c_uint8),
        ("bConfigurationValue", ctypes.c_uint8), ("iConfiguration", ctypes.c_uint8),
        ("bmAttributes", ctypes.c_uint8), ("MaxPower", ctypes.c_uint8),
        ("interface", ctypes.POINTER(Intf)),
        ("extra", ctypes.c_void_p), ("extra_length", ctypes.c_int),
    ]


def connect_termux_nonroot():
    fd = os.environ.get("TERMUX_USB_FD")
    if fd is None:
        fail("Without root, termux-usb must be used.")
    fd = int(fd)

    m = usb.backend.libusb1
    lib_path = f"{os.environ.get('PREFIX', '')}/lib/libusb-1.0.so"
    lib = m._load_library(find_library=lambda _: lib_path)
    m._setup_prototypes(lib)

    lib.libusb_set_option.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.libusb_set_option.restype = ctypes.c_int
    lib.libusb_set_option(None, LIBUSB_OPTION_NO_DEVICE_DISCOVERY)

    backend = m._LibUSB(lib)

    lib.libusb_wrap_sys_device.argtypes = [ctypes.c_void_p, ctypes.c_longlong, ctypes.POINTER(ctypes.c_void_p)]
    lib.libusb_wrap_sys_device.restype = ctypes.c_int
    handle = ctypes.c_void_p()
    rc = lib.libusb_wrap_sys_device(backend.ctx, fd, ctypes.byref(handle))
    if rc != 0 or not handle.value:
        fail(f"Device is not connected, or not in Mi Assistant mode (libusb error {rc}).")

    lib.libusb_get_device.argtypes = [ctypes.c_void_p]
    lib.libusb_get_device.restype = ctypes.c_void_p
    dev = lib.libusb_get_device(handle)

    lib.libusb_get_active_config_descriptor.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(ConfigDesc))]
    lib.libusb_get_active_config_descriptor.restype = ctypes.c_int
    cfg = ctypes.POINTER(ConfigDesc)()
    ep_out = ep_in = interface_number = None
    ep_out_max_packet = None
    if lib.libusb_get_active_config_descriptor(dev, ctypes.byref(cfg)) == 0:
        for i in range(cfg.contents.bNumInterfaces):
            intf = cfg.contents.interface[i]
            if intf.num_altsetting == 0:
                continue
            alt = intf.altsetting[0]
            if (alt.bInterfaceClass, alt.bInterfaceSubClass, alt.bInterfaceProtocol) != (
                B_INTERFACE_CLASS, B_INTERFACE_SUBCLASS, B_INTERFACE_PROTOCOL
            ):
                continue
            ep_out = ep_in = None
            ep_out_max_packet = None
            interface_number = alt.bInterfaceNumber
            for e in range(alt.bNumEndpoints):
                ep = alt.endpoint[e]
                if ep.bmAttributes & 0x03 != 0x02:
                    continue
                if ep.bEndpointAddress & 0x80:
                    ep_in = ep.bEndpointAddress
                else:
                    ep_out = ep.bEndpointAddress
                    ep_out_max_packet = ep.wMaxPacketSize & 0x07FF
            if ep_out is not None and ep_in is not None:
                break
        else:
            ep_out = ep_in = interface_number = None
            ep_out_max_packet = None
    if ep_out is None:
        fail("Device is not connected, or not in Mi Assistant mode.")

    lib.libusb_claim_interface.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.libusb_claim_interface.restype = ctypes.c_int
    rc = lib.libusb_claim_interface(handle, interface_number)
    if rc in (LIBUSB_ERROR_ACCESS, LIBUSB_ERROR_BUSY):
        message("Device is in use, stopping ADB server and retrying...")
        if _stop_adb_server():
            rc = lib.libusb_claim_interface(handle, interface_number)
    if rc != 0:
        _access_denied()

    lib.libusb_bulk_transfer.argtypes = [
        ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_char_p,
        ctypes.c_int, ctypes.POINTER(ctypes.c_int), ctypes.c_uint,
    ]
    lib.libusb_bulk_transfer.restype = ctypes.c_int

    return {
        "kind": "raw", "lib": lib, "handle": handle, "ep_out": ep_out, "ep_in": ep_in,
        "ep_out_max_packet": ep_out_max_packet,
        "interface": interface_number, "backend": backend,
    }


def connect_normal():
    try:
        dev_list = list(usb.core.find(find_all=True, backend=BACKEND))
    except usb.core.USBError:
        return None

    for dev in dev_list:
        for cfg in dev:
            for intf in cfg:
                if (intf.bInterfaceClass, intf.bInterfaceSubClass, intf.bInterfaceProtocol) != (
                    B_INTERFACE_CLASS, B_INTERFACE_SUBCLASS, B_INTERFACE_PROTOCOL
                ):
                    continue
                out_ep = usb.util.find_descriptor(
                    intf, custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_OUT
                )
                in_ep = usb.util.find_descriptor(
                    intf, custom_match=lambda e: usb.util.endpoint_direction(e.bEndpointAddress) == usb.util.ENDPOINT_IN
                )
                if not out_ep or not in_ep:
                    continue
                try:
                    if dev.is_kernel_driver_active(intf.bInterfaceNumber):
                        dev.detach_kernel_driver(intf.bInterfaceNumber)
                except (NotImplementedError, usb.core.USBError):
                    pass
                try:
                    active = dev.get_active_configuration()
                except usb.core.USBError:
                    active = None
                if active is None or active.bConfigurationValue != cfg.bConfigurationValue:
                    dev.set_configuration(cfg.bConfigurationValue)
                usb.util.claim_interface(dev, intf.bInterfaceNumber)
                return {
                    "kind": "pyusb",
                    "out_ep": out_ep,
                    "in_ep": in_ep,
                    "ep_out_max_packet": out_ep.wMaxPacketSize & 0x07FF,
                    "interface": intf.bInterfaceNumber,
                }
    return None


def is_nonroot_termux():
    return (
        bool(os.environ.get("PREFIX"))
        and os.path.exists("/data/data/com.termux")
        and hasattr(os, "geteuid")
        and os.geteuid() != 0
    )


def _is_device_in_use_error(error):
    return (
        getattr(error, "backend_error_code", None) in (LIBUSB_ERROR_ACCESS, LIBUSB_ERROR_BUSY)
        or getattr(error, "errno", None) in (errno.EACCES, errno.EBUSY)
    )


def _stop_adb_server():
    """Ask the local ADB server to quit through its standard host protocol."""
    try:
        port = int(os.environ.get("ANDROID_ADB_SERVER_PORT", "5037"))
    except ValueError:
        port = 5037
    if not 1 <= port <= 65535:
        port = 5037
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=2) as server:
            server.sendall(b"0009host:kill")
            try:
                response = server.recv(4)
            except OSError:
                response = b""
    except OSError:
        return False
    if response not in (b"", b"OKAY"):
        return False
    time.sleep(1)
    return True


def _access_denied():
    error("Access denied while opening the device.")
    console.print(
        f"\n [{DIM}]Another program is probably using it, or the driver is not libusb-compatible.[/]\n"
    )
    console.print(f" [{DIM}]-[/] Close the ADB server, Mi Flash, Mi PC Suite and phone manager apps")
    console.print(
        f" [{DIM}]-[/] On Windows, install the WinUSB driver for the device with Zadig "
        "(https://zadig.akeo.ie)"
    )
    console.print(f" [{DIM}]-[/] On Linux, run with sudo or check the udev rules\n")
    raise SystemExit(1)


def connect():
    if is_nonroot_termux():
        transport = connect_termux_nonroot()
    else:
        try:
            transport = connect_normal()
        except usb.core.USBError as e:
            if not _is_device_in_use_error(e):
                raise
            message("Device is in use, stopping ADB server and retrying...")
            if not _stop_adb_server():
                _access_denied()
            try:
                transport = connect_normal()
            except usb.core.USBError as e2:
                if _is_device_in_use_error(e2):
                    _access_denied()
                raise
    if not transport:
        fail("Device is not connected, or not in Mi Assistant mode.")
    return transport


def _pyusb_error_kind(error):
    code = getattr(error, "backend_error_code", None)
    errno = getattr(error, "errno", None)
    timeout_error = getattr(usb.core, "USBTimeoutError", None)
    if code == LIBUSB_ERROR_NO_DEVICE or errno == 19:
        return "no_device"
    if (timeout_error is not None and isinstance(error, timeout_error)) or code == LIBUSB_ERROR_TIMEOUT or errno == 110:
        return "timeout"
    return "other"


def _send_zero_length_packet(transport):
    try:
        if transport["kind"] == "pyusb":
            transport["out_ep"].write(b"", timeout=USB_TIMEOUT_MS)
        else:
            buf = ctypes.create_string_buffer(1)
            n = ctypes.c_int(0)
            transport["lib"].libusb_bulk_transfer(
                transport["handle"], transport["ep_out"], buf, 0, ctypes.byref(n), USB_TIMEOUT_MS
            )
    except Exception:
        pass


def usb_write(transport, data):
    offset = 0
    while offset < len(data):
        part = data[offset:]
        if transport["kind"] == "pyusb":
            try:
                written = transport["out_ep"].write(part, timeout=USB_TIMEOUT_MS)
            except usb.core.USBError as e:
                if _pyusb_error_kind(e) == "no_device":
                    raise DeviceDisconnected(str(e))
                raise DeviceWriteError(str(e))
        else:
            buf = ctypes.create_string_buffer(part, len(part))
            n = ctypes.c_int(0)
            r = transport["lib"].libusb_bulk_transfer(
                transport["handle"], transport["ep_out"], buf, len(part), ctypes.byref(n), USB_TIMEOUT_MS
            )
            if r == LIBUSB_ERROR_NO_DEVICE:
                raise DeviceDisconnected("device disconnected")
            if r != 0:
                raise DeviceWriteError(f"libusb_bulk_transfer write failed (code {r})")
            written = n.value
        if written <= 0:
            raise DeviceWriteError("USB write made no progress")
        if written < len(part):
            stats = transport.setdefault("stats", {})
            stats["partial_writes"] = stats.get("partial_writes", 0) + 1
        offset += written

    max_packet = transport.get("ep_out_max_packet")
    if data and max_packet and len(data) % max_packet == 0:
        _send_zero_length_packet(transport)


def usb_read(transport, size):
    if transport["kind"] == "pyusb":
        try:
            return bytes(transport["in_ep"].read(size, timeout=USB_TIMEOUT_MS))
        except usb.core.USBError as e:
            kind = _pyusb_error_kind(e)
            if kind == "no_device":
                raise DeviceDisconnected(str(e))
            if kind == "timeout":
                stats = transport.setdefault("stats", {})
                stats["read_timeouts"] = stats.get("read_timeouts", 0) + 1
                return b""
            raise DeviceIOError(str(e))
    buf = ctypes.create_string_buffer(size)
    n = ctypes.c_int(0)
    r = transport["lib"].libusb_bulk_transfer(
        transport["handle"], transport["ep_in"], buf, size, ctypes.byref(n), USB_TIMEOUT_MS
    )
    if r in (LIBUSB_ERROR_NO_DEVICE, LIBUSB_ERROR_NOT_FOUND):
        raise DeviceDisconnected("device disconnected")
    if r not in (0, LIBUSB_ERROR_TIMEOUT):
        raise DeviceIOError(f"libusb read failed (code {r})")
    return buf.raw[: n.value]


def release_transport(transport):
    """Release the USB interface on exit so the next run starts from a clean state."""
    if transport.get("kind") != "pyusb":
        return
    try:
        dev = transport["out_ep"].device
        intf = transport.get("interface")
        if intf is not None:
            usb.util.release_interface(dev, intf)
        usb.util.dispose_resources(dev)
    except Exception:
        pass
