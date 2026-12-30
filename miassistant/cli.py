from functools import partial
import json
import os
import shutil
import subprocess
import sys
import time

from rich.markup import escape

from miassistant.ui import DIM, ORANGE, RED, WHITE, console, error, fail, field, heading, message, prompt, success, warning

USB_FD_ENV = "TERMUX_USB_FD"
CHOICE_ENV = "MIASSISTANT_CHOICE"

LIST_TIMEOUT = 15
PERMISSION_TIMEOUT = 90
MAX_PERMISSION_ATTEMPTS = 5

_header_shown = CHOICE_ENV in os.environ


def running_in_termux_usb_callback():
    return USB_FD_ENV in os.environ


def attach_terminal():
    if not running_in_termux_usb_callback():
        return

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.flush()
        except (OSError, ValueError):
            pass

    try:
        tty_fd = os.open("/dev/tty", os.O_RDWR | getattr(os, "O_NOCTTY", 0))
    except OSError as error:
        os.write(
            2,
            (
                f"miasst: cannot open /dev/tty ({error}).\n"
                "Run it from an interactive Termux session "
                "(not from a background job or a non-tty SSH command).\n"
            ).encode(),
        )
        raise SystemExit(1)

    try:
        for target in (0, 1, 2):
            os.dup2(tty_fd, target)
    finally:
        if tty_fd > 2:
            os.close(tty_fd)

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(line_buffering=True)
        except (AttributeError, ValueError):
            pass


def print_header():
    global _header_shown
    if _header_shown:
        return False
    _header_shown = True

    try:
        from importlib.metadata import version

        app_version = f" [{DIM}]v{version('miasst')}[/]"
    except Exception:
        app_version = ""

    console.print()
    console.print(
        f"[{ORANGE}]▌[/] [{WHITE}]Mi[/][{ORANGE}]AssistantTool[/]{app_version}"
    )
    console.print(f"  [{DIM}]github.com/MiForge/MiAssistantTool[/]\n")
    return True


def prompt_choice(handlers):
    if not print_header():
        console.print()

    console.print(f"[{ORANGE}]▌[/] [{WHITE}]Operations[/]\n")
    for number, (label, _) in handlers.items():
        if number == 0:
            console.print()
        console.print(f" [{ORANGE}]{number:>2}[/]  {label}")
    console.print()

    while True:
        value = console.input(
            f"[{ORANGE}]▌[/] [{WHITE}]Choice[/] [{DIM}]›[/] "
        ).strip()
        if value.isdigit() and int(value) in handlers:
            return int(value)
        console.print(f"[{RED}]✗[/] Invalid choice: {escape(value)}\n")


def get_usb_devices():
    try:
        result = subprocess.run(
            ["termux-usb", "-l"],
            capture_output=True,
            text=True,
            check=False,
            timeout=LIST_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        error(
            "termux-usb -l timed out. "
            "Is the Termux:API app installed and not frozen by Android?"
        )
        return []
    except FileNotFoundError:
        fail("termux-usb not found. Run: pkg install termux-api")

    if result.returncode != 0:
        message = (result.stderr or result.stdout).strip()
        error(f"termux-usb -l failed: {message or result.returncode}")
        return []

    try:
        devices = json.loads(result.stdout)
    except json.JSONDecodeError:
        return []
    return devices if isinstance(devices, list) else []


def request_usb_permission(device):
    try:
        result = subprocess.run(
            ["termux-usb", "-r", device],
            capture_output=True,
            text=True,
            check=False,
            timeout=PERMISSION_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return False

    output = (result.stdout + "\n" + result.stderr).lower()
    return result.returncode == 0 and "granted" in output


def wait_for_usb_device():
    denied = 0

    with console.status("Waiting for a USB device...", spinner="dots") as status:
        while True:
            devices = get_usb_devices()

            if devices:
                device = devices[0]
                status.update("Requesting USB permission...")

                if request_usb_permission(device):
                    return device

                denied += 1
                if denied >= MAX_PERMISSION_ATTEMPTS:
                    fail(f"USB permission was not granted after {denied} attempts.")
                error("USB permission not granted. Please allow access when prompted.")
                status.update("Waiting for a USB device...")
                time.sleep(1.0)
                continue

            time.sleep(0.5)


def build_callback_command():
    entry = shutil.which("miasst")
    if entry and not any(ch.isspace() for ch in entry):
        return entry
    if not any(ch.isspace() for ch in sys.executable):
        return f"{sys.executable} -m miassistant.cli"
    fail("Cannot build a termux-usb callback (path contains spaces).")


def relaunch_via_termux_usb(choice):
    device = wait_for_usb_device()

    environment = os.environ.copy()
    environment[CHOICE_ENV] = str(choice)

    command = ["termux-usb", "-r", "-E", "-e", build_callback_command(), device]

    console.print()
    sys.stdout.flush()
    sys.stderr.flush()
    try:
        os.execvpe(command[0], command, environment)
    except OSError as error:
        fail(f"Failed to start termux-usb: {error}")


def resolve_choice(handlers):
    preset = os.environ.get(CHOICE_ENV)
    if preset is None:
        return prompt_choice(handlers)
    try:
        choice = int(preset)
    except ValueError:
        fail(f"Invalid {CHOICE_ENV}={preset!r}")
    if choice not in handlers:
        fail(f"Unknown action {choice}")
    return choice


def set_wake_lock(enabled):
    command = "termux-wake-lock" if enabled else "termux-wake-unlock"
    if shutil.which(command) is None:
        return
    try:
        subprocess.run(
            [command],
            capture_output=True,
            check=False,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass


def print_response(response):
    if response:
        heading("Device Response")
        console.print(f" {escape(str(response))}", soft_wrap=True)
    else:
        success("Command completed.")


def run_action(command, warning_text=None):
    from miassistant.adb import adb_cmd, get_transport
    from miassistant.rom import confirm
    from miassistant.usb_device import DeviceTimeout, DeviceWriteError

    if warning_text and not confirm(warning_text):
        return
    try:
        print_response(adb_cmd(get_transport(), command))
    except (DeviceTimeout, DeviceWriteError) as e:
        if command.startswith(("reboot", "shutdown")):
            success(f"Command sent: {command} (connection closed as expected).")
        else:
            error(f"{command.split(':')[0]} failed: {e}")


def format_frp():
    from miassistant.adb import adb_cmd, get_transport
    from miassistant.usb_device import DeviceTimeout, DeviceWriteError

    transport = get_transport()
    heading("Format FRP")
    try:
        field("MiToken", adb_cmd(transport, "getmitoken:"))
        console.print()
        signed = prompt("signedMiToken").strip()
        print_response(adb_cmd(transport, f"format-frp:{signed}"))
    except (DeviceTimeout, DeviceWriteError) as e:
        error(f"Format FRP failed: {e}")


def wipe_efs():
    from miassistant.adb import adb_cmd, get_transport

    warning(
        "If you are a normal user and don't know what this means, DO NOT use this command!\n"
        " Wiping EFS will permanently break your phone's network and delete your IMEI."
    )
    console.print()
    if prompt("Type YES only if you are an expert and know exactly what you are doing").strip() != "YES":
        message("Operation cancelled.")
        return
    message("Wiping EFS partition...")
    from miassistant.usb_device import DeviceTimeout, DeviceWriteError

    try:
        print_response(adb_cmd(get_transport(), "wipe-efs:"))
    except (DeviceTimeout, DeviceWriteError) as e:
        error(f"Wipe EFS failed: {e}")


def exit_program():
    sys.exit(0)


def build_action_handlers():
    from miassistant import adb, rom, sync

    return {
        1: ("Read Info", adb.read_info),
        2: ("Flash Official Recovery ROM", rom.flash_rom),
        3: ("ROMs That Can Be Flashed", rom.check_rom),
        4: ("Format Data", partial(run_action, "format-data:", "This will erase all user data on the device.")),
        5: ("Format Cache", partial(run_action, "format-cache:")),
        6: ("Format Storage", partial(run_action, "format-storage:", "This will erase the internal storage (photos, files).")),
        7: ("Format Data + Storage", partial(run_action, "format-data-storage:", "This will erase user data AND internal storage.")),
        8: ("Format FRP", format_frp),
        9: ("Wipe Data Storage", partial(run_action, "wipe-data-storage:", "This will wipe user data and internal storage.")),
        10: ("Wipe EFS", wipe_efs),
        11: ("Reboot", partial(run_action, "reboot:")),
        12: ("Reboot to recovery", partial(run_action, "reboot:recovery")),
        13: ("Reboot to fastboot", partial(run_action, "reboot:fastboot")),
        14: ("Reboot to bootloader", partial(run_action, "reboot:bootloader")),
        15: ("Shutdown", partial(run_action, "shutdown:")),
        16: ("Get Minidump", partial(run_action, "getminidump:")),
        17: ("List Files", sync.sync_list_v2),
        18: ("Pull File", sync.sync_pull_v2),
        0: ("Exit", exit_program),
    }


def main():
    attach_terminal()

    from miassistant import deps, usb_device

    try:
        deps.ensure_libusb()
        handlers = build_action_handlers()
        choice = resolve_choice(handlers)

        while True:
            _, handler = handlers[choice]
            if choice == 0:
                return handler()

            if usb_device.is_nonroot_termux() and not running_in_termux_usb_callback():
                relaunch_via_termux_usb(choice)
                return

            set_wake_lock(True)
            try:
                handler()
            finally:
                set_wake_lock(False)
                from miassistant import adb

                adb.reset_transport()

            choice = prompt_choice(handlers)

    except KeyboardInterrupt:
        message("Interrupted.")
        raise SystemExit(130)
    except EOFError:
        message("Interrupted.")
        raise SystemExit(130)


if __name__ == "__main__":
    main()