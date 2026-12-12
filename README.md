<div align="center">

  <a href="https://github.com/MiForge/MiAssistantTool"><img src="https://img.shields.io/badge/MiAssistantTool-%230070FF?style=flat&logo=xiaomi&logoColor=%23FF6900" alt="MiAssistantTool" style="width: 200px; vertical-align: middle;" /></a><br>

  Windows, macOS, Linux, and Termux.

  [![Version](https://img.shields.io/pypi/v/miasst?label=Version&labelColor=black&color=brightgreen)](https://pypi.org/project/miasst/)
  [![Changelog](https://img.shields.io/badge/Changelog-blue?style=flat)](CHANGELOG.md)
  [![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](./LICENSE)
  ___

</div>

In Mi Assistant mode, without unlocking the bootloader:

- Read Info
- Flash Official Recovery ROM
- ROMs that can be flashed
- Format Data / Cache / Storage / Data + Storage / FRP
- Wipe Data Storage / EFS
- Reboot / Reboot to recovery / fastboot / bootloader
- Shutdown

___

### Requirements

Python >=3.9

___

### Install

```bash
pip install miasst
```

### Usage

```bash
miasst
```

## Notes

On Termux (without root) you'll need the [Termux:API](https://github.com/termux/termux-api/releases/latest) app installed.

### Quick Installation (for Termux):

```sh
curl -sS https://raw.githubusercontent.com/MiForge/MiAssistantTool/main/install.sh | bash
```

## ROM flashing troubleshooting

Note which stage failed: device detection, USB permission, transfer, or Recovery installation. A failure before transfer completes points to the local USB/transfer path; check that the phone is in Mi Assistant mode, the connection is stable, and the OS permissions and USB backend are available. Include the exact miasst error and transfer progress when reporting it.

If transfer completes and Recovery shows `Installation_aborted`, that message alone does not identify the cause. Recovery may reject or stop an installation for different reasons, so include the exact ROM package, device codename and region, current build, Recovery version, and a short redacted Recovery log excerpt if available.

For a possible ROM eligibility or package mismatch, compare the selected package's stated device and region support with the phone's codename, region, current build, and Recovery version. Do not assume one cause from the error text, and do not wipe or format data as a troubleshooting step; those actions can erase user data.
