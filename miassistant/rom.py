import hashlib
import os

from rich.markup import escape

from miassistant.adb import get_info, get_transport
from miassistant.sideload import start_sideload
from miassistant.updates import extract_roms, get_account_auth, matching_pkg_rom
from miassistant.ui import DIM, ORANGE, WHITE, console, error, fail, heading, message, prompt
from miassistant.updates import server_error, validate_request


def _choose(title, options, default=1):
    if title:
        heading(title)
    for number, option in enumerate(options, 1):
        console.print(f" [{ORANGE}]{number}[/]  {escape(option)}")
    while True:
        try:
            console.print()
            value = prompt("Choice", default).strip()
        except EOFError:
            return default
        if not value:
            return default
        if value.isdigit() and 1 <= int(value) <= len(options):
            return int(value)
        error(f"Enter a number from 1 to {len(options)}.")


def confirm(text):
    heading(text)
    console.print(f" [{DIM}]This cannot be undone.[/]\n")
    if prompt("Type YES to continue").strip() != "YES":
        message("Operation cancelled.")
        return False
    return True


def file_info():
    heading("Flash Official Recovery ROM")
    while True:
        try:
            raw = prompt("Enter .zip file path")
        except EOFError:
            fail("No input available (stdin closed).")
        file_path = os.path.expanduser(raw.strip().strip("\"'"))
        if os.path.isfile(file_path) and file_path.lower().endswith(".zip"):
            break
        error("Invalid path or file is not a .zip. Try again.")

    console.print(f"\n[{DIM}]Calculating MD5 ...[/]")

    md5_hash = hashlib.md5()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            md5_hash.update(chunk)
    md5_hex = md5_hash.hexdigest()

    console.print(f"\n[{DIM}]MD5[/]\n\n[{WHITE}]{md5_hex}[/]")
    console.print()

    return file_path, md5_hex


def flash_rom():
    path, md5 = file_info()
    info = get_info()
    data = validate_request(info, pkg=md5)
    pkg = matching_pkg_rom(data, md5)
    auth = None

    if not pkg:
        code, desc = server_error(data)
        if code == 2002:
            message("This ROM needs a Xiaomi account accepted for Beta testing.")
            console.print()
            if _choose(None, ["Log in and try again", "Cancel"], default=1) == 1:
                auth = get_account_auth(info["device"])
                if auth:
                    data = validate_request(info, pkg=md5, auth=auth)
                    pkg = matching_pkg_rom(data, md5)
                    code, desc = server_error(data)

        if not pkg:
            if code == 2002 and auth:
                error("This Xiaomi account is not accepted for this Beta ROM.")
            elif desc and str(desc).lower() != "success":
                error(f"Server rejected this ROM: {desc}")
            else:
                error("The server did not approve this ROM for this device.")
            return check_rom(auth=auth, ask_login=code != 2002)

    if str(pkg.get("Erase")) == "1" and not confirm("NOTICE: Data will be erased during flashing."):
        return
    start_sideload(get_transport(), path, pkg["Validate"])


def check_rom(roms=None, auth=None, ask_login=True):
    if roms is None:
        info = get_info()
        if auth is None and ask_login and _choose(
            "ROM check:",
            [
                "Stable ROMs only (no account)",
                "Stable + Beta ROMs (Xiaomi account)",
            ],
            default=1,
        ) == 2:
            auth = get_account_auth(info["device"])
        roms = extract_roms(validate_request(info, auth=auth))

    valid = {}
    for rom in roms:
        entry = valid.setdefault(
            rom["md5"],
            {"version": rom.get("version"), "isBeta": rom.get("isBeta"), "links": []},
        )
        if str(rom.get("isBeta")) == "1":
            entry["isBeta"] = 1
        if not entry["version"]:
            entry["version"] = rom.get("version")

        filename = rom.get("filename")
        hosts = [host for host in rom.get("mirrors", []) if host.startswith("https://")] or rom.get("mirrors", [])
        if rom.get("version") and filename and hosts and not entry["links"]:
            entry["links"] = [f"{host}/{rom['version']}/{filename}" for host in hosts]

    if valid:
        heading("ROMs that can be flashed on this device")
        for md5v, rom in valid.items():
            kind = "Beta" if str(rom.get("isBeta")) == "1" else "Stable"
            version = escape(str(rom.get("version") or "Unknown version"))
            console.print(f"\n[{ORANGE}]▌[/] [{WHITE}]{version}[/] [{DIM}]({kind})[/]")
            console.print(f"\n [{DIM}]MD5[/]")
            console.print(f"\n {md5v}")
            if rom["links"]:
                for i, link in enumerate(rom["links"]):
                    label = "Download" if i == 0 else "Mirror"
                    console.print(f"\n [{DIM}]{label}[/]")
                    console.print(f"\n {escape(link)}", soft_wrap=True)
            else:
                console.print(
                    f"\n [{DIM}]The server did not provide a download link for this ROM.[/]"
                )
            console.print()
        if auth and not any(str(rom.get("isBeta")) == "1" for rom in valid.values()):
            message("No Beta ROM is available for this device and account.")
            console.print()
    else:
        error("No ROM can be installed on this device.")
        if auth:
            message("No Beta ROM is available for this device and account.")
            console.print()
