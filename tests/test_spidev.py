import sys
import types
import unittest
from unittest.mock import patch

from spirit1.spidev import open_spidev


class FakeSpi:
    def __init__(self):
        self.opened = None
        self.closed = False
        self.max_speed_hz = None
        self.mode = None

    def open(self, bus, device):
        self.opened = (bus, device)

    def close(self):
        self.closed = True

    def xfer2(self, values):
        return [0, 0, *values[2:]]


class MissingSpi(FakeSpi):
    def open(self, bus, device):
        raise FileNotFoundError(2, "No such file or directory")


class FakeShutdownPin:
    def __init__(self):
        self.value = False
        self.closed = False

    def get_value(self):
        return self.value

    def set_value(self, value):
        self.value = value

    def close(self):
        self.closed = True


class SpidevTests(unittest.TestCase):
    def test_open_spidev_configures_and_closes_the_transport(self):
        spi = FakeSpi()
        fake_module = types.SimpleNamespace(SpiDev=lambda: spi)

        with patch.dict(sys.modules, {"spidev": fake_module}):
            spirit = open_spidev(bus=1, device=2, speed_hz=500_000, mode=3)

        self.assertEqual(spi.opened, (1, 2))
        self.assertEqual(spi.max_speed_hz, 500_000)
        self.assertEqual(spi.mode, 3)
        spirit.close()
        self.assertTrue(spi.closed)

    def test_open_spidev_validates_arguments_before_importing_spidev(self):
        with self.assertRaises(ValueError):
            open_spidev(bus=-1)

    def test_open_spidev_explains_when_the_device_node_is_missing(self):
        spi = MissingSpi()
        fake_module = types.SimpleNamespace(SpiDev=lambda: spi)
        sdn = FakeShutdownPin()

        with (
            patch.dict(sys.modules, {"spidev": fake_module}),
            patch("spirit1.spidev.open_gpiozero_sdn", return_value=sdn),
            self.assertRaisesRegex(
                RuntimeError, r"/dev/spidev0\.1.*Enable SPI"
            ) as error,
        ):
            open_spidev(bus=0, device=1, sdn=4)

        self.assertIsInstance(error.exception.__cause__, FileNotFoundError)
        self.assertTrue(spi.closed)
        self.assertTrue(sdn.closed)

    def test_open_spidev_can_create_and_own_a_raspberry_pi_shutdown_pin(self):
        spi = FakeSpi()
        sdn = FakeShutdownPin()
        fake_module = types.SimpleNamespace(SpiDev=lambda: spi)

        with (
            patch.dict(sys.modules, {"spidev": fake_module}),
            patch("spirit1.spidev.open_gpiozero_sdn", return_value=sdn) as open_sdn,
        ):
            spirit = open_spidev(sdn=4)

        open_sdn.assert_called_once_with(4, initial_value=False)
        spirit.close()
        self.assertTrue(sdn.closed)

    def test_open_spidev_does_not_close_a_caller_owned_shutdown_pin(self):
        spi = FakeSpi()
        sdn = FakeShutdownPin()
        fake_module = types.SimpleNamespace(SpiDev=lambda: spi)

        with patch.dict(sys.modules, {"spidev": fake_module}):
            spirit = open_spidev(sdn=sdn)

        spirit.close()
        self.assertFalse(sdn.closed)
