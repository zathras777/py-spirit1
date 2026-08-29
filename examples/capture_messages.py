"""Capture raw SPIRIT1 receiver messages as newline-delimited JSON.

The output is suitable for saving as a fixture.  It includes the raw RX FIFO
payload and the packet fields SPIRIT1 exposes through receive-status registers.
The radio and packet settings closely match ``example.py``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import datetime, timezone
from typing import cast

from spirit1 import (
    BasicPacket,
    BasicPacketConfig,
    BasicPacketFilter,
    BasicPacketMessage,
    PacketConfig,
    RadioConfig,
    RadioSession,
    ReceivedMessage,
    open_spidev,
)
from spirit1.enums import CrcMode, Spirit1ModulationType
from spirit1.irq import IRQ, IRQConfig, SpiritIrq
from spirit1.qi import QI, QIConfig
from spirit1.radio import Radio
from spirit1.radio_config import ModulationConfig
from spirit1.timer import Timer, TimerConfig


def message_record(
    raw_message: ReceivedMessage, packet_message: BasicPacketMessage
) -> dict[str, str | int | bool | None]:
    """Return raw FIFO bytes and packet-status fields as a JSON record."""
    return {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "payload": bytes(raw_message.payload).hex(),
        "crc_valid": raw_message.crc_valid,
        "rssi": raw_message.rssi,
        "sqi": raw_message.sqi,
        "pqi": raw_message.pqi,
        "agc_word": raw_message.agc_word,
        "destination_address": packet_message.destination_address,
        "control_data": packet_message.control_data.hex(),
        "crc": packet_message.crc.hex() if packet_message.crc is not None else None,
    }


async def capture(args: argparse.Namespace) -> None:
    bus = cast(int, args.bus)
    device = cast(int, args.device)
    speed = cast(int, args.speed)
    sdn = cast(int, args.sdn)
    count = cast(int, args.count)
    include_invalid_crc = cast(bool, args.include_invalid_crc)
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
                    modulation_type=Spirit1ModulationType.GFSK, bt_sel=True
                ),
            ),
        )
        if not radio.init_device():
            raise RuntimeError("Unable to initialise the radio")

        # This config must match the transmitter whose messages are captured.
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
                # Capture software decides whether to retain invalid CRCs.
                packet_filter=BasicPacketFilter(enabled=False),
            ),
        )
        if not packet.apply():
            raise RuntimeError("Unable to apply Basic-packet configuration")
        irq = IRQ(
            spirit,
            IRQConfig(
                {SpiritIrq.RX_DATA_READY, SpiritIrq.CRC_ERROR, SpiritIrq.RX_TIMEOUT}
            ),
        )
        irq.apply()
        if not QI(spirit, QIConfig(sqi_enabled=True, pqi_enabled=True)).apply():
            raise RuntimeError("Unable to apply QI configuration")
        if not Timer(
            spirit, TimerConfig(xtal_frequency=radio.config.xtal_frequency)
        ).apply():
            raise RuntimeError("Unable to apply the timer configuration")

        session = RadioSession(spirit, irq, ignore_invalid_crc=not include_invalid_crc)
        session.set_persistent_rx(True)
        captured = 0
        try:
            async for message in session.receive():
                # The destination address, control bytes, and CRC are status registers, so
                # read them before the receiver restarts RX for the next frame.
                print(
                    json.dumps(message_record(message, packet.decode(message))),
                    flush=True,
                )
                captured += 1
                if count and captured >= count:
                    break
        finally:
            await session.close()
    finally:
        spirit.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "--bus", type=int, default=0, help="SPI bus number (default: 0)"
    )
    _ = parser.add_argument(
        "--device", type=int, default=0, help="SPI device number (default: 0)"
    )
    _ = parser.add_argument(
        "--speed", type=int, default=250_000, help="SPI speed in Hz"
    )
    _ = parser.add_argument(
        "--sdn", type=int, default=4, help="SDN BCM GPIO (default: 4)"
    )
    _ = parser.add_argument(
        "--count",
        type=int,
        default=0,
        help="Stop after this many messages; 0 captures until interrupted (default: 0)",
    )
    _ = parser.add_argument(
        "--include-invalid-crc",
        action="store_true",
        help="Record messages for which SPIRIT1 reports CRC_ERROR",
    )
    args = parser.parse_args()
    if cast(int, args.count) < 0:
        parser.error("--count must not be negative")
    asyncio.run(capture(args))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
