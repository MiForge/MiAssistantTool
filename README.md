<div align="center">

  <a href="https://github.com/MiForge/MiAssistantTool"><img src="https://img.shields.io/badge/MiAssistantTool-%230070FF?style=flat&logo=xiaomi&logoColor=%23FF6900" alt="MiAssistantTool" style="width: 200px; vertical-align: middle;" /></a><br>

  Windows, macOS, Linux, and Termux.

  **Developed to flash official Xiaomi ROMs in Mi Assistant mode using a server-issued `Validate` token.**

  [![Version](https://img.shields.io/pypi/v/miasst?label=Version&labelColor=black&color=brightgreen)](https://pypi.org/project/miasst/)
  [![Changelog](https://img.shields.io/badge/Changelog-blue?style=flat)](CHANGELOG.md)
  [![License](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](./LICENSE)
  ___

</div>

MiAssistantTool (`miasst`) is a cross-platform CLI for Xiaomi, Redmi, and POCO devices in Mi Assistant mode. It can check which official Stable or Beta ROMs Xiaomi's server offers for a device and flash a server-approved Recovery ROM without unlocking the bootloader.

Use it when an official update does not appear on the phone, when manually installing an approved Stable ROM, or when an accepted Beta tester needs to install a Beta ROM. Stable ROMs do not require a Xiaomi account; Beta ROMs require an account accepted for that Beta program.

In Mi Assistant mode, without unlocking the bootloader:

- Read Info
- Flash Official Recovery ROM
- ROMs that can be flashed
- Format Data / Cache / Storage / Data + Storage / FRP
- Wipe Data Storage / EFS
- Reboot / Reboot to recovery / fastboot / bootloader
- Shutdown
- Get Minidump
- List Files
- Pull File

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

Beta ROMs need a Xiaomi account accepted for that Beta program. `miasst` asks before logging in; stable ROMs can still be checked and flashed without an account.

On Termux (without root) you'll need the [Termux:API](https://github.com/termux/termux-api/releases/latest) app installed.

### Quick Installation (for Termux):

```sh
curl -sS https://raw.githubusercontent.com/MiForge/MiAssistantTool/main/install.sh | bash
```
