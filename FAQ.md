# MiAssistantTool FAQ & Troubleshooting

## How to open Mi Assistant mode

Turn the phone off, then hold **Volume Up + Power** to enter stock Recovery. Select **Connect with MIAssistant**, connect the phone by USB, then run `miasst`.

---

## How to check, download, and flash a ROM

1. Select **3. ROMs That Can Be Flashed**.
2. Enter the number of a listed ROM to download it, or `0` to go back.
3. Select **2. Flash Official Recovery ROM** and enter the ZIP file path.
4. Keep the phone connected until installation finishes.
5. If the phone remains in Mi Assistant mode after completion, select **11. Reboot**.

Flash only a ROM listed for the connected device. A Fastboot ROM, an unofficial or modified package, or a package for another device or region will not be approved.

---

## A ROM download was interrupted

Select the same ROM again in **3. ROMs That Can Be Flashed**. The download resumes from where it stopped. If the ROM was already downloaded and its MD5 still matches, the existing file path is printed instead.

---

## An official update does not appear on the phone

Check **3. ROMs That Can Be Flashed**. It lists the ROMs approved for the connected device.

---

## Will flashing erase data?

Back up important data first. If erasing is required, MiAssistantTool warns and requires typing `YES` before flashing continues.

---

## Can an older ROM be installed?

Only if Xiaomi's server approves it for the connected device and current build.

---

## How to flash a Beta ROM

The Xiaomi account must be **Accepted** for the phone's Beta program; logging in alone does not grant Beta access. Stable ROMs do not require an account.

Apply for a global Beta program in the Xiaomi Community app (**ME → Beta testing → Recruiting test**) or with `mibeta`:

```bash
pip install micommunity
mibeta
```

Select the Beta program for the phone, complete the questionnaire when requested (score higher than 60), and wait for approval. A Stable Tester program is not a Beta program. If no Beta program is listed for the phone, no application can be submitted. China ROM Beta testing is a separate system and is not handled by `mibeta`.

---

## The phone stays at 4.99%

It can remain at 4.99% during **Step 1/2 Transferring** and start moving in **Step 2/2 Installing**. Follow the terminal percentage, and do not disconnect or reboot while it is advancing.

---

## Installation stops or shows `Installation aborted.`

Use **18. Pull File** to save the Recovery log:

- Phone still in Mi Assistant mode: pull `/tmp/recovery.log` before rebooting.
- Phone rebooted by itself: enter Mi Assistant mode again and pull `/cache/recovery/log`.

Copy from the **last** line containing `E:Install package is scaning` to the end of the file. If that line is absent, the failed attempt is not in that log.

---

## Xiaomi's server rejects the selected ROM

Use a ROM listed by **3. ROMs That Can Be Flashed** for the exact device and region, with the ZIP complete and unmodified.

---

## Windows says `miasst` is not recognized

```powershell
py -m miassistant.cli
```

---

## What is **8. Format FRP**?

It displays the device `MiToken` and asks for a `signedMiToken`. MiAssistantTool does not create or provide the signed token. Do not post either value in an issue.

---

## What to include in an issue

- Device model and codename
- Current build version
- Exact ROM filename
- MiAssistantTool version
- Operating system or Termux
- Failure stage, terminal percentage, and whether the transfer reached 100%
- Exact error message
- The failed attempt section of the Recovery log, with serial numbers, CPU IDs, `Validate` values, account details, and login tokens removed
