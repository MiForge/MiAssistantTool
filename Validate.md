# Xiaomi `Validate` Token in MiAssistantTool

## What is `Validate`?

`Validate` is an encrypted approval token from Xiaomi's update server that lets MiAssistantTool flash an official Recovery ROM on a specific device with a locked bootloader, through Xiaomi Mi Assistant mode.

The Xiaomi update server issues the `Validate` token, MiAssistantTool retrieves it, and stock Recovery decrypts and verifies it. MiAssistantTool does not decrypt the token.

## How does MiAssistantTool retrieve `Validate`?

1. MiAssistantTool reads the device codename, current build version, serial number, and ROM zone in Mi Assistant mode.
2. It calculates the MD5 of the selected official Recovery ROM ZIP.
3. It sends the MD5 to the Xiaomi update server as `pkg`, the package identifier.
4. The returned `PkgRom` entry contains the `Validate` token. MiAssistantTool uses that entry only when its MD5 matches the selected ZIP.
5. It sends the ROM package and the `Validate` token to stock Recovery through `sideload-host`:

   ```text
   sideload-host:<file_size>:<chunk_size>:<Validate>:0
   ```

## How does Recovery verify `Validate`?

1. Stock Recovery decrypts the complete `Validate` value with Xiaomi's embedded public key.

   ```pem
   -----BEGIN PUBLIC KEY-----
   MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAs3X/eMU56OEc5buvfnXe
   D+9X4xKsImY7Q3Y+FY/xcdRIIvypKPjqxgqV548+Vf/H2VHeUXsMgiaeAqbmNAwP
   BU0He0p0YlUEOZ9Bkn6dKniuEe9G7PeL3tx6qjnf+Y5actf7IwJBTGJefa7wt+OZ
   4pNCBfgPHkTW+3VGlioP8rHbnLyZ98BdNxrvcLqJHCTblwomhVR64syqP1/eVOqE
   BKeHT+IkTXFZAzEVGha0FyKgBwcET/851zW93FiiC1HYpubLSiK1crbtDVK2ho4z
   NWzHCPfAfKQQn1VqXthiwxTZ25i4FYbuySwZ7xfXhqJwcLKuxN9uRCHBG8KV9V5T
   7wIDAQAB
   -----END PUBLIC KEY-----
   ```

   DER SHA-256 fingerprint: `ecf9558d48fa93be58ffd624e61ad172e6a308d84020c9ca4237fd6c1445c557`

2. Recovery checks the decrypted fields:
   - `SN`, the device serial number, must match the serial number Recovery reads from `/proc/serial_num`, with `ro.boot.cpuid` as the fallback. The Mi Assistant `getsn:` command returns the same value.
   - `Version`, the current build version (not the target ROM version), must match `ro.build.version.incremental`.
   - `Zone`, the ROM zone, must match `ro.rom.zone`.
   - `SHA1`, the approved ROM package fingerprint, must match the package SHA1 that Recovery calculates from the file received through `sideload-host`.
   - `Result` is the server approval result, and `0` indicates approval. The `SN`, `Version`, `Zone`, package SHA1, and OTA package signature checks still apply when `Result` is `0`.
3. Recovery separately verifies the official OTA package signature with Xiaomi's OTA signing certificate.

These checks bind each `Validate` token to one device serial number, one current build version, one ROM package, and one ROM zone.

## What happens after verification?

If verification succeeds, Recovery proceeds with installing the official ROM package.

If verification fails, Recovery rejects the installation and the ROM package is not installed.
