"""SPIRIT1 basic-packet configuration, decoding, and streaming."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from .device import Spirit1Device
from .enums import CrcMode, Spirit1Commands
from .irq import IRQ, SpiritIrq
from .packet_config import PacketConfig
from .receiver import ReceivedMessage, ReceivedMessageSource
from .registers import Spirit1Registers


@dataclass
class BasicPacketFilter:
    """Hardware acceptance rules for received Basic packets.

    Filtering is disabled by default.  When enabled, only explicitly selected
    criteria are applied. ``destination`` is this receiver's address, while
    ``control`` is an exact match for all configured control bytes.
    """

    enabled: bool = False
    crc: bool = True
    destination: int | None = None
    control: bytes | None = None


@dataclass
class BasicPacketConfig:
    """Basic-specific packet settings around shared :class:`PacketConfig`."""

    packet: PacketConfig = field(default_factory=PacketConfig)
    control_length: int = 0
    address_field: bool = False
    packet_filter: BasicPacketFilter = field(default_factory=BasicPacketFilter)

    def validate(self) -> list[str]:
        errors: list[str] = []
        errors = self.packet.validate()
        if not 0 <= self.control_length <= 4:
            errors.append("Control length must be between 0 and 4 bytes")
        packet_filter = self.packet_filter
        if (
            packet_filter.enabled
            and packet_filter.crc
            and self.packet.crc_mode == CrcMode.CRC_MODE_OFF
        ):
            errors.append("CRC filtering requires a CRC mode")
        if packet_filter.destination is not None:
            if not self.address_field:
                errors.append("Destination filtering requires address_field=True")
            elif not 0 <= packet_filter.destination <= 0xFF:
                errors.append("Destination filter address must be between 0 and 255")
        if packet_filter.control is not None:
            if not self.control_length:
                errors.append(
                    "Control filtering requires control_length greater than zero"
                )
            elif len(packet_filter.control) != self.control_length:
                errors.append(
                    "Control filter must contain exactly control_length bytes"
                )
        return errors


@dataclass
class BasicPacketMessage:
    """A decoded Basic packet, or a message prepared for transmission.

    The SPIRIT1 Basic format contains one optional address field: the
    destination address.  Use :class:`StackPacketMessage` when both source
    and destination addresses are required.
    """

    payload: bytes
    destination_address: int | None = None
    control_data: bytes = b""
    crc: bytes | None = None
    raw: ReceivedMessage | None = None

    @property
    def rssi(self) -> int | None:
        return self.raw.rssi if self.raw else None

    @property
    def crc_valid(self) -> bool | None:
        """Whether SPIRIT1 accepted this received packet's CRC, if known."""
        return self.raw.crc_valid if self.raw else None

    @property
    def sqi(self) -> int | None:
        return self.raw.sqi if self.raw else None

    @property
    def pqi(self) -> int | None:
        return self.raw.pqi if self.raw else None

    @property
    def agc_word(self) -> int | None:
        return self.raw.agc_word if self.raw else None


class BasicPacket:
    """Applies :class:`BasicPacketConfig` and streams decoded basic packets."""

    def __init__(self, spirit: Spirit1Device, config: BasicPacketConfig | None = None):
        self.spirit: Spirit1Device = spirit
        self.config: BasicPacketConfig = config or BasicPacketConfig()

    def apply(self) -> bool:
        if self.config.validate():
            return False

        self._apply_packet_filter()

        framing = self.config.packet
        packet_control = [
            (int(self.config.address_field) << 3) | self.config.control_length,
            framing.length_width - 1,
            ((framing.preamble_length - 1) << 3)
            | ((framing.sync_length - 1) << 1)
            | int(not framing.fixed_length),
            (int(framing.crc_mode) << 5)
            | (int(framing.data_whitening) << 4)
            | int(framing.fec),
        ]
        self.spirit.write_registers(Spirit1Registers.PKTCTRL_4, *packet_control)
        self.spirit.write_registers(
            Spirit1Registers.SYNC_4, *reversed(framing.sync_words)
        )
        if framing.fixed_length:
            self._set_payload_length(framing.fixed_packet_length)
        return True

    def _apply_packet_filter(self) -> None:
        """Program Basic-packet hardware filtering from ``packet_filter``."""
        packet_filter = self.config.packet_filter
        # Preserve only the reserved and RX-timeout OR-select bits.  Criteria
        # from a previous packet configuration must not leak into this one.
        filter_options = (
            self.spirit.read_register(Spirit1Registers.PCKT_FLT_OPTIONS) & 0xC0
        )

        if packet_filter.enabled:
            if packet_filter.crc:
                filter_options |= 0x01
            if packet_filter.destination is not None:
                filter_options |= 0x08
                self.spirit.write_registers(
                    Spirit1Registers.PCKT_FLT_GOALS_0, packet_filter.destination
                )
            if packet_filter.control is not None:
                filter_options |= 0x20
                offset = 4 - self.config.control_length
                self.spirit.write_registers(
                    Spirit1Registers.PCKT_FLT_GOALS_12 + offset,
                    *([0xFF] * self.config.control_length),
                )
                self.spirit.write_registers(
                    Spirit1Registers.PCKT_FLT_GOALS_8 + offset,
                    *packet_filter.control,
                )

        self.spirit.write_registers(Spirit1Registers.PCKT_FLT_OPTIONS, filter_options)
        self.spirit.set_register_bit(
            Spirit1Registers.PROTOCOL_1, 0, packet_filter.enabled
        )

    async def receive(
        self, receiver: ReceivedMessageSource
    ) -> AsyncIterator[BasicPacketMessage]:
        """Convert a raw receiver stream into a basic-packet stream."""
        async for raw_message in receiver.receive():
            yield self.decode(raw_message)

    def decode(self, raw_message: ReceivedMessage) -> BasicPacketMessage:
        """Convert an immutable received-message snapshot into a basic packet."""
        return BasicPacketMessage(
            payload=bytes(raw_message.payload),
            destination_address=raw_message.destination_address
            if self.config.address_field
            else None,
            control_data=raw_message.control_data[-self.config.control_length :]
            if self.config.control_length
            else b"",
            crc=self._decode_crc(raw_message),
            raw=raw_message,
        )

    def transmit(
        self,
        message: BasicPacketMessage,
        timeout: float = 1.0,
        irq: IRQ | None = None,
    ) -> bool:
        """Transmit a Basic packet and optionally wait for ``TX_DATA_SENT``.

        Supplying an :class:`~spirit1.irq.IRQ` configured with
        :attr:`~spirit1.irq.SpiritIrq.TX_DATA_SENT` confirms that transmission
        completed. Without one, success means only that the TX FIFO drained.
        """
        if timeout <= 0:
            raise ValueError("Timeout must be greater than zero")
        if (
            self.config.packet.fixed_length
            and len(message.payload) != self.config.packet.fixed_packet_length
        ):
            raise ValueError(
                "Fixed-length Basic packets must match fixed_packet_length"
            )
        if self.config.address_field:
            if message.destination_address is None:
                raise ValueError(
                    "Basic packet address field is enabled, but no destination was supplied"
                )
            self.spirit.write_registers(
                Spirit1Registers.PCKT_FLT_GOALS_3, message.destination_address
            )
        elif message.destination_address is not None:
            raise ValueError(
                "Basic packet destination addresses require address_field=True"
            )
        self._write_control_data(message.control_data)
        self._set_payload_length(len(message.payload))

        _ = self.spirit.flush_tx_fifo()
        _ = self.spirit.write_linear_fifo(message.payload)
        if irq is not None:
            # IRQ status is read-clear; discard configuration or prior-TX
            # events before starting the transmission being observed.
            _ = irq.get_status()
        deadline = time.monotonic() + timeout
        if irq is not None:
            # TX may finish before a status poll ever observes the TX state.
            # Strobe once and use the latched completion/error IRQs instead.
            self.spirit.send_command(Spirit1Commands.TX)
        elif not self.spirit.start_tx():
            self.spirit.sabort()
            return False

        while True:
            if irq is not None:
                status = irq.get_status()
                if IRQ.check_flag(status, SpiritIrq.TX_FIFO_ERROR):
                    self.spirit.sabort()
                    return False
                if IRQ.check_flag(status, SpiritIrq.TX_DATA_SENT):
                    return True
            elif not self.spirit.linear_fifo_tx_size():
                return True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                # Completion is unconfirmed; stop any ongoing TX before RX
                # is restored by the session or the caller attempts a retry.
                self.spirit.sabort()
                return False
            time.sleep(min(0.001, remaining))

    def _decode_crc(self, raw_message: ReceivedMessage) -> bytes | None:
        if self.config.packet.crc_mode == CrcMode.CRC_MODE_OFF:
            return None
        length = 3
        if self.config.packet.crc_mode == CrcMode.CRC_MODE_7:
            length = 1
        elif self.config.packet.crc_mode in (
            CrcMode.CRC_MODE_1021,
            CrcMode.CRC_MODE_8005,
        ):
            length = 2
        return raw_message.crc[:length]

    def _write_control_data(self, control_data: bytes) -> None:
        if not self.config.control_length:
            return
        if len(control_data) < self.config.control_length:
            raise ValueError(
                "Not enough control-data bytes for the configured packet format"
            )
        # SPIRIT1 transmits TX_CTRL_0 first, while its register block is
        # addressed from TX_CTRL_3 to TX_CTRL_0. Keep the public bytes in
        # on-air order and reverse only for this register layout.
        values = reversed(control_data[: self.config.control_length])
        register = Spirit1Registers.TX_CTRL_3 + (4 - self.config.control_length)
        self.spirit.write_registers(register, *values)

    def _set_payload_length(self, payload_length: int) -> None:
        total_length = (
            payload_length + self.config.control_length + int(self.config.address_field)
        )
        if not 0 <= total_length <= 0xFFFF:
            raise ValueError("Payload plus packet overhead must fit in 65535 bytes")
        if (
            not self.config.packet.fixed_length
            and total_length >= 1 << self.config.packet.length_width
        ):
            raise ValueError(
                "Packet length does not fit in the configured length_width"
            )
        self.spirit.write_registers(
            Spirit1Registers.PKTLEN_1,
            (total_length >> 8) & 0xFF,
            total_length & 0xFF,
        )
