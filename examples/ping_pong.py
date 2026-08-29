"""Exchange Basic-packet ping/pong messages between two SPIRIT1 devices.

Run this on two hosts with matching radio settings and swapped addresses::

    python examples/ping_pong.py ping --local-address 1 --peer-address 2
    python examples/ping_pong.py pong --local-address 2 --peer-address 1

Basic packets carry only a destination address, so both addresses are supplied
explicitly. This example deliberately uses Basic mode; use STack only after
validating its experimental ACK/retry behaviour with your hardware.
"""

from __future__ import annotations

import argparse
import asyncio
from typing import cast

from spirit1 import (
    BasicPacket,
    BasicPacketConfig,
    BasicPacketMessage,
    ModulationConfig,
    PacketConfig,
    PacketSession,
    Radio,
    RadioConfig,
    open_spidev,
)
from spirit1.enums import CrcMode, Spirit1ModulationType
from spirit1.irq import IRQ, IRQConfig, SpiritIrq
from spirit1.qi import QI, QIConfig
from spirit1.timer import Timer, TimerConfig


def packet_config() -> BasicPacketConfig:
    """Return the shared on-air packet settings for both peers."""
    return BasicPacketConfig(
        packet=PacketConfig(
            preamble_length=5,
            sync_words=(0x5A, 0x47, 0x52, 0x50),
            # Variable-length packets use a 7-bit on-air length field.
            # This must agree at both ends of the link.
            length_width=7,
            crc_mode=CrcMode.CRC_MODE_864CBF,
            fec=True,
            data_whitening=True,
        ),
        address_field=True,
        control_length=4,
        # ``receive_for_address`` performs the destination check below. Keep
        # hardware filtering off so this example also exposes incorrectly
        # addressed packets while diagnosing a link.
    )


async def receive_one(
    session: PacketSession[BasicPacketMessage], timeout: float
) -> BasicPacketMessage:
    """Receive one Basic packet from the shared packet session."""
    stream = session.receive()
    try:
        return await asyncio.wait_for(stream.__anext__(), timeout)
    finally:
        await stream.aclose()


async def receive_for_address(
    session: PacketSession[BasicPacketMessage],
    address: int,
    timeout: float,
) -> BasicPacketMessage:
    """Receive until a packet for ``address`` arrives or the timeout expires."""
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise TimeoutError(f"No packet for address {address:#04x} received")
        message = await receive_one(session, remaining)
        if message.destination_address == address:
            return message


async def run(args: argparse.Namespace) -> None:
    bus = cast(int, args.bus)
    device = cast(int, args.device)
    speed = cast(int, args.speed)
    sdn = cast(int, args.sdn)
    role = cast(str, args.role)
    local_address = cast(int, args.local_address)
    peer_address = cast(int, args.peer_address)
    count = cast(int, args.count)
    timeout = cast(float, args.timeout)
    spirit = open_spidev(
        bus=bus,
        device=device,
        speed_hz=speed,
        sdn=sdn,
    )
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
                    modulation_type=Spirit1ModulationType.FSK,
                ),
            ),
        )
        if not radio.init_device():
            raise RuntimeError("Unable to initialise the radio")

        packet = BasicPacket(spirit, packet_config())
        if not packet.apply():
            raise RuntimeError("Unable to apply Basic-packet configuration")
        irq = IRQ(
            spirit,
            IRQConfig(
                {
                    SpiritIrq.RX_DATA_READY,
                    SpiritIrq.CRC_ERROR,
                    SpiritIrq.RX_TIMEOUT,
                    SpiritIrq.TX_DATA_SENT,
                    SpiritIrq.TX_FIFO_ERROR,
                }
            ),
        )
        irq.apply()
        if not QI(spirit, QIConfig(sqi_enabled=True, pqi_enabled=True)).apply():
            raise RuntimeError("Unable to apply the QI configuration")
        if not Timer(
            spirit, TimerConfig(xtal_frequency=radio.config.xtal_frequency)
        ).apply():
            raise RuntimeError("Unable to apply the timer configuration")

        # Match the known-working receive example's transmit power setup.
        if not radio.set_pa_level_dbm(0, 11.6) or not radio.set_pa_level_max_index(0):
            print("Unable to set the TX power level as requested. Continuing...")

        session = PacketSession(packet, irq)
        session.set_persistent_rx(True)
        try:
            # Put the radio into RX before either peer begins its exchange.
            await session.start()
            if role == "ping":
                for sequence in range(count):
                    payload = f"ping {sequence}".encode()
                    if not await session.transmit(
                        BasicPacketMessage(
                            payload,
                            destination_address=peer_address,
                            control_data=b"\x00\x01\x02\x03",
                        )
                    ):
                        raise RuntimeError("Unable to transmit ping")
                    reply = await receive_for_address(session, local_address, timeout)
                    print(f"received {reply.payload!r}")
            else:
                for _ in range(count):
                    ping = await receive_for_address(session, local_address, timeout)
                    print(f"received {ping.payload!r}")
                    if not await session.transmit(
                        BasicPacketMessage(
                            b"pong",
                            destination_address=peer_address,
                            control_data=b"\x00\x01\x02\x03",
                        )
                    ):
                        raise RuntimeError("Unable to transmit pong")
        except TimeoutError:
            receiver_error = session.receiver_error
            if receiver_error is not None:
                raise RuntimeError(
                    "The background receiver stopped unexpectedly"
                ) from receiver_error
            raise
        finally:
            await session.close()
    finally:
        spirit.close()


def address(value: str) -> int:
    """Parse a decimal or ``0x``-prefixed one-byte address."""
    parsed = int(value, 0)
    if not 0 <= parsed <= 0xFF:
        raise argparse.ArgumentTypeError("addresses must be between 0 and 255")
    return parsed


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument("role", choices=("ping", "pong"))
    _ = parser.add_argument("--local-address", required=True, type=address)
    _ = parser.add_argument("--peer-address", required=True, type=address)
    _ = parser.add_argument("--count", type=int, default=10)
    _ = parser.add_argument("--timeout", type=float, default=2.0)
    _ = parser.add_argument("--bus", type=int, default=0)
    _ = parser.add_argument("--device", type=int, default=0)
    _ = parser.add_argument("--speed", type=int, default=250_000)
    _ = parser.add_argument(
        "--sdn", type=int, default=4, help="SDN BCM GPIO (default: 4)"
    )
    args = parser.parse_args()
    if cast(int, args.count) < 1:
        parser.error("--count must be at least one")
    if cast(float, args.timeout) <= 0:
        parser.error("--timeout must be greater than zero")
    asyncio.run(run(args))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except TimeoutError as error:
        raise SystemExit(f"Ping/pong timed out: {error}") from None
