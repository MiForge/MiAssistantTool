# Changelog

## 1.6.5
- Fixed "No ROM can be installed on this device" on older devices that report a short device name such as `toco` instead of `toco_global` (#46)
- Improved USB handling: avoid resetting an already active USB configuration, keep partial reads across timeouts, and stop with a clear message on an unexpected device acknowledgement (#46)

## 1.6.4
- Flashing now checks before transfer whether the ROM is older than the current build and stops with a clear message instead of failing after the transfer with a downgrade error (#45)

## 1.6.3
- Added ROM download from the Check ROM list, with the fastest server for your location, resume after interruptions, and MD5 verification (#43)
- Fixed Download and Mirror links sometimes missing their signature, which made them fail (#43)
- Fixed commands failing with Errno 5 after a cancelled or failed flash; the USB connection is now reset after each operation (#43)

## 1.6.2
- Improved ROM transfer reliability with automatic block sizing, packet checksums, and waiting for the device to accept each piece (#42)
- Fixed incomplete USB writes and invalid device block requests being treated as successful transfers (#42)
- Fixed List Files crashing with the default `/cache/` path and Pull File failing on larger files (#42)
- Improvements (#42)

## 1.6.1
- Fixed flashing and Pull File progress filling the screen instead of updating on one line (#39)

## 1.6.0
- Added optional Xiaomi account login so accepted Beta testers can check and flash Beta ROMs (#37)
- Flashing no longer calculates SHA1 or decrypts Validate locally, so it starts sooner (#37)
- Fixed device-in-use failures when an ADB server held the USB device; the tool now stops the local ADB server and retries automatically (#37)
- Improvements (#37)
- Fixed Errno 16 when the requested USB configuration was already active (#35)
- The menu now returns after each action and includes Exit (#36)

## 1.5.3
- Fixed "No ROM can be installed on this device!" / "The server did not return a flashable package for this file", details in #34

## 1.5.2
- Fixed Windows crash when adb held the device, and sideload banner error on repeated runs #33
- Fixed ROM download links returning 403 Forbidden

## 1.5.1
- Use the device's maximum block size when transferring the ROM
- improvements

## 1.5.0
- Added Get Minidump, List Files, and Pull File
- Improved flashing progress
- Fixes and improvements

## 1.4.8
- Minor fixes and improvements

## 1.4.7
- Minor fixes and improvements

## 1.4.6
- Termux: fix "Flash Official Recovery ROM" looking stuck, keep the phone awake while flashing
- Flashing now stops with a clear error instead of hanging when the device disconnects
- Ask to type `YES` before anything that erases data
- Read Info shows the device model, codename and product name
- Fixes and improvements

## 1.4.5
- Fix #13 silent exit when flashing the currently installed ROM

## 1.4.4
- On Termux: auto-enable `allow-external-apps = true` and verify that the `com.termux.api` app is installed

## 1.4.3
- Auto-install missing dependencies on first run: `libusb` (apt/dnf/yum/pacman/zypper on Linux, brew on macOS, pkg on Termux) and `termux-api` (pkg, non-root Termux)
- Writes udev rules for Xiaomi/Qualcomm/Google USB vendor IDs on desktop Linux so device access works without root
- Windows now bundles `libusb` via the `libusb_package` pip dependency instead of relying on a system-provided DLL
- Requires Python >=3.9 (was >=3.8), needed for `libusb_package`

## 1.4.2
- Fixed garbled USB detection output

## 1.4.1
- improvements

## 1.4.0
- Complete rewrite in Python, now available as a PyPI CLI package
- Added new commands (`format-cache`, `format-storage`, `format-data-storage`, `format-frp`, `wipe-data-storage`, `wipe-efs`)
- Added reading for new device details (`Mi Token`, `Carrier`, `Recovery Version`)
- General improvements and bug fixes

## 1.3.0
- Fixed Windows crashes and data corruption when flashing large ROMs (#7, PR #10, thanks @MaChInEgUn3)
- Windows release is now a zip with the .exe and its required DLLs, instead of a bare .exe (#5)
- Dropped the 32-bit Windows build

## 1.1.0
- Added the option to flash other suggested ROM versions, not just the currently installed one, via "ROMs that can be flashed"
- Minor fixes and improvements