"""Transmit Basic packets using the spirit1 module without needing a peer.

This is a hardware/API smoke test. Configuration uses 868.2 MHz and 50 kbps
with the FSK modulation. Transmissions are configurable, including the number of
packets to be sent.

For example::

    python examples/example_tx.py --count 20 --interval 1
"""

from __future__ import annotations

import argparse
import time
from typing import cast

from spirit1 import (
    BasicPacket,
    BasicPacketConfig,
    BasicPacketMessage,
    ModulationConfig,
    PacketConfig,
    Radio,
    RadioConfig,
    open_spidev,
)
from spirit1.enums import CrcMode, Spirit1ModulationType
from spirit1.irq import IRQ, IRQConfig, SpiritIrq


def byte_value(value: str) -> int:
    """Parse a decimal or ``0x``-prefixed one-byte value."""
    parsed = int(value, 0)
    if not 0 <= parsed <= 0xFF:
        raise argparse.ArgumentTypeError("value must be between 0 and 255")
    return parsed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("--bus", type=int, default=0)
    _ = parser.add_argument("--device", type=int, default=0)
    _ = parser.add_argument("--speed", type=int, default=250_000)
    _ = parser.add_argument("--sdn", type=int, default=4, help="SDN BCM GPIO")
    _ = parser.add_argument("--count", type=int, default=10)
    _ = parser.add_argument("--interval", type=float, default=1.0)
    _ = parser.add_argument("--destination", type=byte_value, default=0xFF)
    _ = parser.add_argument("--payload", default="example tx")
    args = parser.parse_args()
    bus = cast(int, args.bus)
    device = cast(int, args.device)
    speed = cast(int, args.speed)
    sdn = cast(int, args.sdn)
    count = cast(int, args.count)
    interval = cast(float, args.interval)
    destination = cast(int, args.destination)
    payload_prefix = cast(str, args.payload)
    if count < 1:
        parser.error("--count must be at least one")
    if interval < 0:
        parser.error("--interval must not be negative")

    spirit = open_spidev(bus, device, speed, sdn=sdn)
    try:
        if not spirit.reset():
            raise RuntimeError("Unable to reset SPIRIT1")
        radio = Radio(
            spirit,
            RadioConfig(
                xtal_frequency=50_000_000,
                datarate=50_000,
                base_frequency=868_200_000,
                modulation_config=ModulationConfig(
                    modulation_type=Spirit1ModulationType.FSK
                ),
            ),
        )
        if not radio.init_device():
            raise RuntimeError("Unable to initialise the radio")

        packet = BasicPacket(
            spirit,
            BasicPacketConfig(
                packet=PacketConfig(
                    preamble_length=5,
                    sync_words=(0x5A, 0x47, 0x52, 0x50),
                    length_width=7,
                    crc_mode=CrcMode.CRC_MODE_864CBF,
                    fec=True,
                    data_whitening=True,
                ),
                control_length=4,
                address_field=True,
            ),
        )
        if not packet.apply():
            raise RuntimeError("Unable to apply Basic-packet configuration")
        irq = IRQ(
            spirit,
            IRQConfig({SpiritIrq.TX_DATA_SENT, SpiritIrq.TX_FIFO_ERROR}),
        )
        irq.apply()

        # PA level 1 is the SPIRIT1 maximum output-power code for FSK/GFSK.
        if not radio.set_pa_level_dbm(0, 11.6):
            raise RuntimeError("Unable to set transmit power")
        if not radio.set_pa_level_max_index(0):
            raise RuntimeError("Unable to select transmit power level")

        for sequence in range(count):
            payload = f"{payload_prefix} {sequence}".encode()
            message = BasicPacketMessage(
                payload=payload,
                destination_address=destination,
                control_data=b"\x00\x00\x00\x00",
            )
            if not packet.transmit(message, irq=irq):
                raise RuntimeError(f"Unable to transmit packet {sequence}")
            print(
                f"sent {sequence + 1}/{count}: {payload!r} " + f"to {destination:#04x}"
            )
            if sequence + 1 < count and interval:
                time.sleep(interval)
    finally:
        spirit.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
