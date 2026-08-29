"""Optional convenience support for Linux's :mod:`spidev` package."""

from __future__ import annotations

import time

from .device import Spirit1Device
from .gpio import ShutdownPin, open_gpiozero_sdn


def open_spidev(
    bus: int = 0,
    device: int = 0,
    speed_hz: int = 250_000,
    mode: int = 0b00,
    sdn: ShutdownPin | int | None = None,
) -> Spirit1Device:
    """Open a Linux SPI device and return a configured :class:`Spirit1Device`.

    ``spidev`` is imported only when this helper is called, so applications
    using another SPI adapter do not need the optional hardware dependency.
    Pass a :class:`ShutdownPin` for a portable SDN adapter. Passing an integer
    is a Raspberry Pi convenience: it opens that BCM GPIO with ``gpiozero``
    and drives the active-high SDN signal low for normal operation. The GPIO
    resource is closed with the returned device.
    """
    if bus < 0 or device < 0:
        raise ValueError("SPI bus and device numbers must not be negative")
    if speed_hz <= 0:
        raise ValueError("SPI speed must be greater than zero")
    if not 0 <= mode <= 0b11:
        raise ValueError("SPI mode must be between 0 and 3")
    if isinstance(sdn, bool) or (isinstance(sdn, int) and sdn < 0):
        raise ValueError("SDN GPIO numbers must not be negative")
    try:
        import spidev
    except ImportError as error:
        raise RuntimeError(
            "open_spidev() requires the optional 'spidev' dependency; "
            + "install spirit1[hardware]"
        ) from error

    owned_sdn = (
        open_gpiozero_sdn(sdn, initial_value=False) if isinstance(sdn, int) else sdn
    )

    if isinstance(sdn, int):
        time.sleep(0.001)  # allow SPIRIT1 to start after SDN goes low

    spi = spidev.SpiDev()
    try:
        spi.open(bus, device)
        spi.max_speed_hz = speed_hz
        spi.mode = mode
        return Spirit1Device(spi, sdn=owned_sdn, owns_sdn=isinstance(sdn, int))
    except FileNotFoundError as error:
        spi.close()
        if isinstance(sdn, int):
            close_sdn = getattr(owned_sdn, "close", None)
            if callable(close_sdn):
                _ = close_sdn()
        raise RuntimeError(
            f"SPI device /dev/spidev{bus}.{device} was not found. "
            + "Enable SPI in Raspberry Pi configuration (raspi-config or "
            + "dtparam=spi=on in /boot/firmware/config.txt), then reboot."
        ) from error
    except BaseException:
        spi.close()
        if isinstance(sdn, int):
            close_sdn = getattr(owned_sdn, "close", None)
            if callable(close_sdn):
                _ = close_sdn()
        raise
