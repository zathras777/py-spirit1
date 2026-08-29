"""Print every frame accepted by a known Basic-packet radio framing.

This is a protocol-discovery aid, not an application decoder.  It disables
Basic-packet hardware filtering and retains CRC-failed frames, while preserving
the raw payload, control bytes, addresses, CRC, and radio quality snapshot.
The shared PacketConfig values must match the transmitter's on-air framing.
"""

from __future__ import annotations

import argparse
import asyncio
from typing import cast

from spirit1 import (
    BasicPacket,
    BasicPacketConfig,
    BasicPacketFilter,
    PacketConfig,
    Radio,
    RadioConfig,
    RadioSession,
    open_spidev,
)
from spirit1.enums import CrcMode, Spirit1ModulationType
from spirit1.irq import IRQ, IRQConfig, SpiritIrq
from spirit1.qi import QI, QIConfig
from spirit1.radio_config import ModulationConfig
from spirit1.timer import Timer, TimerConfig


def basic_config() -> BasicPacketConfig:
    """Return the known framing, with all Basic acceptance filters disabled."""
    return BasicPacketConfig(
        packet=PacketConfig(
            preamble_length=4,
            sync_words=(0x5A, 0x47, 0x52, 0x50),
            length_width=7,
            crc_mode=CrcMode.CRC_MODE_864CBF,
            fec=True,
            data_whitening=True,
        ),
        control_length=0,
        address_field=False,
        packet_filter=BasicPacketFilter(enabled=False),
    )


async def capture(args: argparse.Namespace) -> None:
    bus = cast(int, args.bus)
    device = cast(int, args.device)
    speed = cast(int, args.speed)
    sdn = cast(int, args.sdn)
    count = cast(int, args.count)
    spirit = open_spidev(
        bus,
        device,
        speed,
        sdn=sdn,
    )
    try:
        if not spirit.reset():
            raise RuntimeError("Unable to reset SPIRIT1")
        radio = Radio(
            spirit,
            RadioConfig(
                xtal_frequency=50_000_000,
                #                datarate=50_000,
                base_frequency=868_200_000,
                modulation_config=ModulationConfig(
                    modulation_type=Spirit1ModulationType.GFSK,
                    bt_sel=True,
                    datarate_exponent=0x0B,
                    datarate_mantissa=0x06,
                ),
            ),
        )
        if not radio.init_device():
            raise RuntimeError("Unable to initialise the radio")

        packet = BasicPacket(spirit, basic_config())
        if not packet.apply():
            raise RuntimeError("Unable to apply Basic-packet configuration")
        irq = IRQ(
            spirit,
            IRQConfig(
                {
                    SpiritIrq.RX_DATA_READY,
                    SpiritIrq.CRC_ERROR,
                    SpiritIrq.RX_FIFO_ALMOST_FULL,
                    SpiritIrq.RX_FIFO_ERROR,
                    SpiritIrq.RX_TIMEOUT,
                }
            ),
        )
        irq.apply()
        if not QI(spirit, QIConfig(sqi_enabled=True, pqi_enabled=True)).apply():
            raise RuntimeError("Unable to set the QI configuration")

        if not Timer(
            spirit, TimerConfig(xtal_frequency=radio.config.xtal_frequency)
        ).apply():
            raise RuntimeError("Unable to apply the timer configuration")

        session = RadioSession(spirit, irq, ignore_invalid_crc=False)
        session.set_persistent_rx(True)
        captured = 0
        try:
            async for raw in session.receive():
                print(
                    (
                        "payload={payload} control={control} "
                        "destination={destination} source={source} "
                        "crc={crc} crc_valid={crc_valid} "
                        "rssi={rssi} sqi={sqi} pqi={pqi} agc={agc}"
                    ).format(
                        payload=bytes(raw.payload).hex(" "),
                        control=raw.control_data.hex(" "),
                        destination=(
                            f"{raw.destination_address:#04x}"
                            if raw.destination_address is not None
                            else "-"
                        ),
                        source=(
                            f"{raw.source_address:#04x}"
                            if raw.source_address is not None
                            else "-"
                        ),
                        crc=raw.crc.hex(" "),
                        crc_valid=raw.crc_valid,
                        rssi=raw.rssi,
                        sqi=raw.sqi,
                        pqi=raw.pqi,
                        agc=raw.agc_word,
                    ),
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
    _ = parser.add_argument("--bus", type=int, default=0)
    _ = parser.add_argument("--device", type=int, default=0)
    _ = parser.add_argument("--speed", type=int, default=250_000)
    _ = parser.add_argument("--sdn", type=int, default=4, help="SDN BCM GPIO")
    _ = parser.add_argument(
        "--count", type=int, default=0, help="Stop after this many frames; 0 is endless"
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
