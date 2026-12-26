import errno
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from miassistant import core


class ConnectionTest(unittest.TestCase):
    def test_active_configuration_is_not_reset(self):
        interface = SimpleNamespace(
            bInterfaceClass=0xff, bInterfaceSubClass=0x42,
            bInterfaceProtocol=1, bInterfaceNumber=2,
        )
        config = MagicMock(bConfigurationValue=1)
        config.__iter__.return_value = [interface]
        device = MagicMock()
        device.__iter__.return_value = [config]
        device.get_active_configuration.return_value = config
        device.is_kernel_driver_active.return_value = False
        device.set_configuration.side_effect = core.usb.core.USBError(
            "Resource busy", errno=errno.EBUSY
        )

        with patch("usb.core.find", return_value=[device]), \
             patch("usb.util.find_descriptor", return_value=object()), \
             patch("usb.util.claim_interface") as claim:
            core.connect_normal()

        claim.assert_called_once_with(device, 2)
