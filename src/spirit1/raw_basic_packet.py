"""Receive-only permissive framing for SPIRIT1 Basic packets."""

from __future__ import annotations

from collections.abc import AsyncIterator

from .basic_packet import BasicPacket, BasicPacketConfig, BasicPacketFilter
from .device import Spirit1Device
from .packet_config import PacketConfig
from .receiver import ReceivedMessage, ReceivedMessageSource


class RawBasicPacket:
    """Capture Basic-packet body bytes without interpreting its header fields.

    The SPIRIT1 packet engine still detects the configured preamble and sync,
    handles the length and CRC fields, and reports packet-quality metadata.
    Address and control fields are disabled in the receive configuration, so
    bytes sent in those positions are retained at the start of
    :attr:`ReceivedMessage.payload`.

    This class is deliberately receive-only. It has no :meth:`transmit`
    method because its payload has no declared address/control layout.
    """

    def __init__(
        self, spirit: Spirit1Device, packet_config: PacketConfig | None = None
    ) -> None:
        self.spirit = spirit
        self.packet_config = packet_config or PacketConfig()

    def apply(self) -> bool:
        """Apply permissive Basic framing with no address or control fields."""
        return BasicPacket(
            self.spirit,
            BasicPacketConfig(
                packet=self.packet_config,
                address_field=False,
                control_length=0,
                packet_filter=BasicPacketFilter(enabled=False),
            ),
        ).apply()

    def decode(self, raw_message: ReceivedMessage) -> ReceivedMessage:
        """Return the captured packet-engine snapshot unchanged."""
        return raw_message

    async def receive(
        self, receiver: ReceivedMessageSource
    ) -> AsyncIterator[ReceivedMessage]:
        """Yield receive snapshots without Basic-packet field decoding."""
        async for raw_message in receiver.receive():
            yield self.decode(raw_message)
