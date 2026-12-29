from contextlib import ExitStack
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from miassistant import adb, rom, sideload
from miassistant.usb_device import DeviceTimeout


class SideloadTests(unittest.TestCase):
    def test_adb_packet_limit_does_not_override_sideload_chunk_size(self):
        transport = {"next_id": 1}
        banner_maxdata = 1024 * 1024

        with ExitStack() as stack:
            stack.enter_context(patch.object(adb, "_transport", None))
            stack.enter_context(patch.object(adb, "connect", return_value=transport))
            stack.enter_context(patch.object(adb.atexit, "register"))
            stack.enter_context(patch.object(adb, "send_packet"))
            stack.enter_context(
                patch.object(
                    adb,
                    "read_packet",
                    return_value=(
                        adb.ADB_CNXN,
                        adb.ADB_VERSION,
                        banner_maxdata,
                        b"sideload::",
                    ),
                )
            )
            result = adb.get_transport()

        self.assertNotIn("chunk_size", result)

        with tempfile.TemporaryDirectory() as temp_dir:
            rom_path = Path(temp_dir) / "rom.zip"
            rom_path.write_bytes(b"rom")

            with ExitStack() as stack:
                send = stack.enter_context(patch.object(sideload, "send_packet"))
                stack.enter_context(
                    patch.object(
                        sideload,
                        "read_packet",
                        return_value=(
                            sideload.ADB_CLSE,
                            0,
                            1,
                            b"Installation complete.",
                        ),
                    )
                )
                stack.enter_context(patch.object(sideload, "heading"))
                stack.enter_context(patch.object(sideload, "progress"))
                stack.enter_context(patch.object(sideload.console, "print"))
                sideload.start_sideload(result, str(rom_path), "signature")

        service = send.call_args_list[0].args[4]
        self.assertIn(f":{sideload.DEFAULT_CHUNK_SIZE}:".encode(), service)

    def test_flash_connects_before_hashing_rom(self):
        events = []

        with ExitStack() as stack:
            stack.enter_context(
                patch.object(rom, "get_info", side_effect=lambda: events.append("device") or {})
            )
            stack.enter_context(
                patch.object(
                    rom,
                    "file_info",
                    side_effect=lambda: events.append("file") or ("rom.zip", "md5"),
                )
            )
            stack.enter_context(patch.object(rom, "validate_request", return_value={}))
            stack.enter_context(
                patch.object(
                    rom,
                    "matching_pkg_rom",
                    return_value={"Validate": "signature", "Erase": "0"},
                )
            )
            stack.enter_context(patch.object(rom, "get_transport", return_value={}))
            stack.enter_context(patch.object(rom, "start_sideload"))

            rom.flash_rom()

        self.assertEqual(events, ["device", "file"])

    def test_sideload_fails_for_aborted_or_missing_completion_status(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            rom_path = Path(temp_dir) / "rom.zip"
            rom_path.write_bytes(b"rom")

            for response in (b"Installation_aborted.", b""):
                with self.subTest(response=response):
                    with ExitStack() as stack:
                        stack.enter_context(patch.object(sideload, "send_packet"))
                        stack.enter_context(
                            patch.object(
                                sideload,
                                "read_packet",
                                return_value=(sideload.ADB_CLSE, 0, 1, response),
                            )
                        )
                        stack.enter_context(patch.object(sideload, "heading"))
                        stack.enter_context(patch.object(sideload, "progress"))
                        stack.enter_context(patch.object(sideload.console, "print"))
                        fail = stack.enter_context(
                            patch.object(sideload, "fail", side_effect=SystemExit(1))
                        )

                        with self.assertRaises(SystemExit):
                            sideload.start_sideload({}, str(rom_path), "signature")

                    message = fail.call_args.args[0]
                    self.assertIn("Flash did not complete successfully", message)
                    if response:
                        self.assertIn("Installation_aborted.", message)
                    else:
                        self.assertIn("no completion status", message)

    def test_sideload_timeout_reports_phase_and_progress(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            rom_path = Path(temp_dir) / "rom.zip"
            rom_path.write_bytes(b"rom")

            with ExitStack() as stack:
                stack.enter_context(patch.object(sideload, "send_packet"))
                stack.enter_context(
                    patch.object(sideload, "read_packet", side_effect=DeviceTimeout())
                )
                stack.enter_context(patch.object(sideload, "heading"))
                fail = stack.enter_context(
                    patch.object(sideload, "fail", side_effect=SystemExit(1))
                )
                stack.enter_context(patch.object(sideload, "SIDELOAD_IDLE_LIMIT", -1))

                with self.assertRaises(SystemExit):
                    sideload.start_sideload({}, str(rom_path), "signature")

            self.assertIn("during transfer (0% host progress)", fail.call_args.args[0])
            self.assertIn("completion was not confirmed", fail.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
