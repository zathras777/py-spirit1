import asyncio
import logging
import sys

from spirit1 import (
    PacketConfig,
    PacketSession,
    RadioConfig,
    dump_configuration,
    format_basic_packet,
    open_spidev,
)
from spirit1.basic_packet import BasicPacket, BasicPacketConfig, BasicPacketFilter
from spirit1.enums import CrcMode, Spirit1ModulationType
from spirit1.irq import IRQ, IRQConfig, SpiritIrq
from spirit1.qi import QI, QIConfig
from spirit1.radio import Radio
from spirit1.radio_config import ModulationConfig
from spirit1.timer import Timer, TimerConfig

logging.basicConfig(
    stream=sys.stdout,
    level=logging.DEBUG,
    format="%(asctime)s %(levelname)s %(module)s - %(funcName)s: %(message)s",
    datefmt="%H:%M:%S",
)


async def main():
    packet_count = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    spirit = open_spidev(bus=0, device=0, speed_hz=250_000, sdn=4)

    sdn_value = spirit.get_sdn_value()
    if sdn_value is True:
        raise RuntimeError("SPIRIT1 SDN is high; refusing to continue")

    try:
        if not spirit.reset():
            raise RuntimeError("Unable to reset SPIRIT1")
        radio = Radio(
            spirit,
            RadioConfig(
                xtal_frequency=50_000_000,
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

        packet = BasicPacket(
            spirit,
            BasicPacketConfig(
                packet=PacketConfig(
                    preamble_length=4,
                    sync_words=(0x5A, 0x47, 0x52, 0x50),
                    length_width=7,
                    crc_mode=CrcMode.CRC_MODE_864CBF,
                    fec=True,
                    data_whitening=True,
                ),
                control_length=3,
                address_field=False,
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
            raise RuntimeError("Unable to apply the QI configuration")
        if not Timer(
            spirit, TimerConfig(xtal_frequency=radio.config.xtal_frequency)
        ).apply():
            raise RuntimeError("Unable to apply the timer configuration")

        radio.set_rssi_threshold_dbm(-124)

        session = PacketSession(packet, irq)
        session.set_persistent_rx(True)

        print(dump_configuration(spirit))

        print(f"Trying to receive {packet_count} messages.")
        received = 0
        try:
            async for message in session.receive():
                print(format_basic_packet(message))
                received += 1
                if received >= packet_count:
                    break
        finally:
            await session.close()
    finally:
        spirit.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
