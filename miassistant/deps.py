import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path
import usb.backend.libusb1

from miassistant import usb_device
from miassistant.ui import error, fail, message

_MARKER = os.path.expanduser("~/.miasst_deps_ok")

PKGS = {
    "apt-get": "libusb-1.0-0",
    "dnf": "libusb1",
    "yum": "libusb1",
    "pacman": "libusb",
    "zypper": "libusb-1_0-0",
}

UDEV_PATH = "/etc/udev/rules.d/51-miasst.rules"
UDEV_RULES = (
    'SUBSYSTEM=="usb", ATTR{idVendor}=="2717", MODE="0666", GROUP="plugdev"\n'
    'SUBSYSTEM=="usb", ATTR{idVendor}=="05c6", MODE="0666", GROUP="plugdev"\n'
    'SUBSYSTEM=="usb", ATTR{idVendor}=="18d1", MODE="0666", GROUP="plugdev"\n'
)


def _run(cmd):
    if not shutil.which(cmd[0]):
        return False
    message(f"Installing missing dependency: {' '.join(cmd)}")
    subprocess.run(cmd)
    return True

def check_termux():
    config_file = Path.home() / ".termux" / "termux.properties"
    config_file.parent.mkdir(parents=True, exist_ok=True)
    existing_content = config_file.read_text(encoding="utf-8") if config_file.exists() else ""
    if "allow-external-apps = true" not in existing_content:
        with open(config_file, "a", encoding="utf-8") as f:
            f.write("\nallow-external-apps = true\n")
        subprocess.run(["termux-reload-settings"], check=False)

    result = subprocess.run(
        ["cmd", "package", "list", "packages", "--user", "0", "com.termux.api"],
        capture_output=True,
        text=True,
    )
    if "package:com.termux.api" not in result.stdout:
        fail("com.termux.api is not installed.")

def _ensure_windows():
    if usb_device.BACKEND is not None:
        return True

    message("libusb backend unavailable, attempting to reinstall libusb_package...")
    subprocess.run([sys.executable, "-m", "pip", "install", "--force-reinstall", "-q", "libusb_package"])

    try:
        import libusb_package
        usb_device.BACKEND = usb.backend.libusb1.get_backend(find_library=libusb_package.find_library)
    except ImportError:
        usb_device.BACKEND = None

    if usb_device.BACKEND is None:
        error("Still unavailable. Try manually: pip install --force-reinstall libusb_package, then restart miasst.")
        return False
    return True


def _ensure_termux():
    check_termux()
    ok = True

    lib_path = f"{os.environ.get('PREFIX', '')}/lib/libusb-1.0.so"
    if not os.path.exists(lib_path):
        _run(["pkg", "install", "-y", "libusb"])
        if not os.path.exists(lib_path):
            error("Could not install libusb. Try manually: pkg install libusb")
            ok = False

    if usb_device.is_nonroot_termux() and not shutil.which("termux-usb"):
        _run(["pkg", "install", "-y", "termux-api"])
        if not shutil.which("termux-usb"):
            error("Could not install termux-api. Try manually: pkg install termux-api")
            ok = False

    return ok


def _install_libusb_unix():
    if platform.system() == "Darwin":
        if not shutil.which("brew"):
            error("Homebrew not found. Install libusb manually: brew install libusb")
            return False
        return _run(["brew", "install", "libusb"])

    for mgr, pkg in PKGS.items():
        if not shutil.which(mgr):
            continue
        cmd = [mgr, "-S", "--noconfirm", pkg] if mgr == "pacman" else [mgr, "install", "-y", pkg]
        if os.geteuid() != 0:
            if not shutil.which("sudo"):
                error(f"Need root to install {pkg}. Try manually: sudo {' '.join(cmd)}")
                return False
            cmd = ["sudo"] + cmd
        return _run(cmd)

    error("No supported package manager found. Install libusb manually for your distro.")
    return False


def _ensure_udev():
    if platform.system() != "Linux" or os.path.exists("/data/data/com.termux"):
        return
    if os.geteuid() != 0 and not shutil.which("sudo"):
        return

    try:
        if open(UDEV_PATH).read() == UDEV_RULES:
            return
    except OSError:
        pass

    prefix = [] if os.geteuid() == 0 else ["sudo"]
    message(f"Writing udev rules -> {UDEV_PATH}")
    p = subprocess.Popen(prefix + ["tee", UDEV_PATH], stdin=subprocess.PIPE, text=True, stdout=subprocess.DEVNULL)
    p.communicate(UDEV_RULES)
    subprocess.run(prefix + ["udevadm", "control", "--reload-rules"])
    subprocess.run(prefix + ["udevadm", "trigger"])


def _ensure_unix():
    if not usb.backend.libusb1.get_backend():
        if not _install_libusb_unix():
            return False
        if not usb.backend.libusb1.get_backend():
            error("Installed but still not detected. Try manually and rerun miasst.")
            return False

    _ensure_udev()
    return True


def ensure_libusb():
    if os.path.exists(_MARKER):
        return

    if platform.system() == "Windows":
        ok = _ensure_windows()
    elif os.path.exists("/data/data/com.termux"):
        ok = _ensure_termux()
    else:
        ok = _ensure_unix()

    if ok:
        open(_MARKER, "w").close()
