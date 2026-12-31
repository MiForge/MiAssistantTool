import hashlib
import json
import os
import re
import shutil
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

import requests
from rich.markup import escape

from miassistant.adb import get_info, get_transport
from miassistant.sideload import start_sideload
from miassistant.sync import pull_file_bytes
from miassistant.updates import extract_roms, get_account_auth, matching_pkg_rom
from miassistant.ui import DIM, ORANGE, WHITE, console, download_progress, error, fail, field, heading, message, prompt, success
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


def _package_timestamp(path):
    try:
        with zipfile.ZipFile(path) as archive:
            metadata = archive.read("META-INF/com/android/metadata").decode(errors="ignore")
    except Exception:
        return None
    values = dict(
        line.split("=", 1) for line in metadata.splitlines() if "=" in line
    )
    if values.get("ota-downgrade") == "yes" and values.get("pre-build"):
        return None
    timestamp = values.get("post-timestamp", "")
    return int(timestamp) if timestamp.isdigit() else None


def _device_build_timestamp():
    try:
        log = pull_file_bytes(
            "/tmp/recovery.log",
            stop_pattern=rb"(?<![\w.])ro\.build\.date\.utc=\d+\D",
        ).decode(errors="ignore")
    except Exception:
        return None
    match = re.search(r"(?<![\w.])ro\.build\.date\.utc=(\d+)", log)
    return int(match.group(1)) if match else None


def _is_downgrade(package_timestamp, device_timestamp):
    return (
        package_timestamp is not None
        and device_timestamp is not None
        and package_timestamp < device_timestamp
    )


def flash_rom():
    path, md5 = file_info()
    info = get_info()
    if _is_downgrade(_package_timestamp(path), _device_build_timestamp()):
        error(
            "This ROM is older than the current build. "
            "Recovery will reject it as a downgrade, so flashing was not started."
        )
        return check_rom()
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


MIRROR_HOSTS = (
    "bkt-sgp-miui-ota-update-alisgp.oss-ap-southeast-1.aliyuncs.com",
    "ultimateota.d.miui.com",
    "superota.d.miui.com",
    "cdnorg.d.miui.com",
    "bn.d.miui.com",
)
UNSIGNED_HOSTS = {
    "bkt-sgp-miui-ota-update-alisgp.oss-ap-southeast-1.aliyuncs.com",
    "cdnorg.d.miui.com",
    "bn.d.miui.com",
}


def _download_links(rom):
    links = list(dict.fromkeys(rom["links"]))
    if not links:
        return links
    parsed = urlparse(links[0])
    signed_query = next((urlparse(link).query for link in links if urlparse(link).query), "")
    links = [
        link for link in links
        if urlparse(link).hostname in UNSIGNED_HOSTS or urlparse(link).query
    ]
    for host in MIRROR_HOSTS:
        if host not in UNSIGNED_HOSTS and not signed_query:
            continue
        query = "" if host in UNSIGNED_HOSTS else f"?{signed_query}"
        link = f"https://{host}{parsed.path}{query}"
        if link not in links:
            links.append(link)
    return sorted(
        links,
        key=lambda link: MIRROR_HOSTS.index(urlparse(link).hostname)
        if urlparse(link).hostname in MIRROR_HOSTS else len(MIRROR_HOSTS),
    )


def _probe_host(link, offset):
    started = time.monotonic()
    received = 0
    try:
        with requests.get(
            link,
            headers={"Range": f"bytes={offset}-{offset + 2097151}"},
            stream=True,
            timeout=(5, 10),
        ) as response:
            if response.status_code not in (200, 206):
                return 0
            for chunk in response.iter_content(262144):
                received += len(chunk)
                if received >= 2097152:
                    break
    except requests.RequestException:
        return 0
    return received / max(time.monotonic() - started, 0.001) if received else 0


def _fastest_links(links, part_path):
    if len(links) < 2:
        return links
    offset = os.path.getsize(part_path) if os.path.isfile(part_path) else 0
    message("Checking the fastest download server for your current location...")
    speeds = []
    for link in links:
        speed = _probe_host(link, offset)
        speeds.append(speed)
        console.print(
            f" [{DIM}]{escape(urlparse(link).hostname)}[/] "
            f"[{WHITE}]{speed / 1024 / 1024:.2f} MB/s[/]"
        )
    ranked = [
        link for _, link in sorted(
            ((speed, link) for link, speed in zip(links, speeds) if speed),
            key=lambda item: item[0],
            reverse=True,
        )
    ]
    if not ranked:
        message("No server answered the speed check. Trying them in order.")
        return links
    console.print()
    field("Selected server", urlparse(ranked[0]).hostname)
    excluded = [urlparse(link).hostname for link, speed in zip(links, speeds) if not speed]
    if excluded:
        field("Unavailable", ", ".join(excluded))
    return ranked


def _file_md5(path):
    md5_hash = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            md5_hash.update(chunk)
    return md5_hash.hexdigest()


def _download_from(link, part_path, expected_md5):
    existing = os.path.getsize(part_path) if os.path.isfile(part_path) else 0
    headers = {"Range": f"bytes={existing}-"} if existing else {}
    with requests.get(link, headers=headers, stream=True, timeout=(10, 30)) as response:
        if existing and response.status_code == 416:
            return _file_md5(part_path).lower() == expected_md5.lower()
        response.raise_for_status()

        append = bool(existing and response.status_code == 206)
        if append and not response.headers.get("Content-Range", "").startswith(f"bytes {existing}-"):
            raise OSError("the server returned an invalid resume range")
        downloaded = existing if append else 0
        content_length = response.headers.get("Content-Length")
        total = downloaded + int(content_length) if content_length and content_length.isdigit() else None
        if total and total - downloaded > shutil.disk_usage(os.path.dirname(part_path) or ".").free:
            raise OSError("not enough free space for this ROM")

        md5_hash = hashlib.md5()
        if append:
            with open(part_path, "rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    md5_hash.update(chunk)

        started = time.monotonic()
        session_downloaded = 0
        last_shown = 0
        with open(part_path, "ab" if append else "wb") as out:
            for chunk in response.iter_content(1024 * 1024):
                if not chunk:
                    continue
                out.write(chunk)
                md5_hash.update(chunk)
                downloaded += len(chunk)
                session_downloaded += len(chunk)
                now = time.monotonic()
                if now - last_shown >= 0.2 and downloaded != total:
                    elapsed = max(now - started, 0.001)
                    download_progress(downloaded, total, session_downloaded / elapsed)
                    last_shown = now
        elapsed = max(time.monotonic() - started, 0.001)
        download_progress(downloaded, total, session_downloaded / elapsed, final=True)
        return md5_hash.hexdigest().lower() == expected_md5.lower()


def _downloaded_paths(download_folder, expected_md5):
    registry = os.path.join(download_folder, "downloaded.json")
    try:
        with open(registry, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return []
    paths = data.get(expected_md5.lower(), []) if isinstance(data, dict) else []
    return [path for path in paths if isinstance(path, str)]


def _remember_downloaded(download_folder, expected_md5, path):
    registry = os.path.join(download_folder, "downloaded.json")
    try:
        with open(registry, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {}
    except (OSError, ValueError):
        data = {}
    paths = data.get(expected_md5.lower(), [])
    if not isinstance(paths, list):
        paths = []
    absolute = os.path.abspath(path)
    if absolute not in paths:
        paths.append(absolute)
    data[expected_md5.lower()] = paths
    try:
        with open(registry, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except OSError:
        pass


def download_rom(rom, expected_md5):
    filename = os.path.basename((rom.get("filename") or "").split("?", 1)[0])
    if not filename or not rom["links"]:
        error("The server did not provide a download link for this ROM.")
        return

    try:
        raw_folder = prompt("Save folder", ".").strip().strip("\"'")
    except EOFError:
        message("Download cancelled.")
        return
    folder = os.path.expanduser(raw_folder or ".")
    try:
        os.makedirs(folder, exist_ok=True)
    except OSError as e:
        error(f"Could not use that folder: {e}")
        return
    if not os.path.isdir(folder):
        error("That save path is not a folder.")
        return

    final_path = os.path.join(folder, filename)
    download_folder = os.path.join(os.path.expanduser("~"), ".miasst", "downloads")
    try:
        os.makedirs(download_folder, exist_ok=True)
    except OSError as e:
        error(f"Could not use the download folder: {e}")
        return
    part_path = os.path.join(download_folder, filename + ".part")
    if os.path.isfile(final_path):
        if _file_md5(final_path).lower() == expected_md5.lower():
            _remember_downloaded(download_folder, expected_md5, final_path)
            success(f"Already downloaded and MD5 verified: {final_path}")
            return
        if _choose(
            "A different file with this name already exists:",
            ["Replace it", "Cancel"],
            default=2,
        ) == 2:
            message("Download cancelled.")
            return

    for known_path in _downloaded_paths(download_folder, expected_md5):
        if os.path.isfile(known_path) and _file_md5(known_path).lower() == expected_md5.lower():
            success(f"Already downloaded and MD5 verified: {known_path}")
            return

    heading(f"Downloading {rom.get('version') or filename}")
    links = _fastest_links(_download_links(rom), part_path)
    while links:
        link = links[0]
        message(f"Downloading from: {urlparse(link).hostname}")
        try:
            verified = _download_from(link, part_path, expected_md5)
        except KeyboardInterrupt:
            console.print()
            message("Download paused. Run again to resume from where it stopped.")
            return
        except requests.HTTPError:
            links.remove(link)
            error(f"Unavailable server: {urlparse(link).hostname} (rejected the download). Trying the next server.")
            continue
        except (requests.RequestException, OSError):
            size = os.path.getsize(part_path) / 1024 / 1024 if os.path.isfile(part_path) else 0
            message(f"Connection lost. The download will resume automatically from {size:.1f} MB...")
            time.sleep(5)
            continue
        if verified:
            shutil.move(part_path, final_path)
            _remember_downloaded(download_folder, expected_md5, final_path)
            success(f"Download complete. MD5 verified and saved to: {final_path}")
            return
        error("The downloaded file MD5 does not match. Trying the next server from the start.")
        links.remove(link)
        try:
            os.remove(part_path)
        except OSError:
            pass
    error("Could not download this ROM. The links above can be used manually.")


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
            {"version": rom.get("version"), "isBeta": rom.get("isBeta"), "filename": rom.get("filename"), "links": []},
        )
        if str(rom.get("isBeta")) == "1":
            entry["isBeta"] = 1
        if not entry["version"]:
            entry["version"] = rom.get("version")
        if not entry["filename"]:
            entry["filename"] = rom.get("filename")

        filename = rom.get("filename")
        hosts = [host for host in rom.get("mirrors", []) if host.startswith("https://")] or rom.get("mirrors", [])
        if rom.get("version") and filename and hosts:
            signed = "?" in filename
            if not entry["links"] or (signed and "?" not in entry["links"][0]):
                entry["links"] = [f"{host}/{rom['version']}/{filename}" for host in hosts]
                entry["filename"] = filename.split("?", 1)[0]

    if valid:
        heading("ROMs that can be flashed on this device")
        for number, (md5v, rom) in enumerate(valid.items(), 1):
            kind = "Beta" if str(rom.get("isBeta")) == "1" else "Stable"
            version = escape(str(rom.get("version") or "Unknown version"))
            console.print(f"\n[{ORANGE}]▌ {number}[/]  [{WHITE}]{version}[/] [{DIM}]({kind})[/]")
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
        entries = list(valid.items())
        if any(rom["links"] for _, rom in entries):
            while True:
                try:
                    value = prompt("Enter a ROM number to download, or 0 to go back", "0").strip()
                except EOFError:
                    break
                if not value or value == "0":
                    break
                if value.isdigit() and 1 <= int(value) <= len(entries):
                    md5v, rom = entries[int(value) - 1]
                    download_rom(rom, md5v)
                    break
                error(f"Enter a number from 0 to {len(entries)}.")
    else:
        error("No ROM can be installed on this device.")
        if auth:
            message("No Beta ROM is available for this device and account.")
            console.print()
