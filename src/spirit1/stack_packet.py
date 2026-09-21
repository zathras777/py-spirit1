"""Experimental support for SPIRIT1 STack packets.

STack's automatic acknowledgement, retransmission, and sequence-number
behaviour has not been verified against hardware in this project.  Treat this
module as experimental until it has been exercised with compatible devices.
"""

from __future__ import annotations

import time
import warnings
from collections.abc import AsyncIterator
from dataclasses import dataclass, field

from .device import Spirit1Device
from .enums import CrcMode, Spirit1Commands
from .irq import IRQ, SpiritIrq
from .packet_config import PacketConfig
from .receiver import ReceivedMessage, ReceivedMessageSource
from .registers import Spirit1Registers


class ExperimentalStackPacketWarning(UserWarning):
    """STack packet functionality has not yet been validated on hardware."""


@dataclass
class StackPacketConfig:
    """Configuration for the experimental STack packet format.

    STack always transmits one destination and one source address byte.  The
    ``no_ack`` and ``auto_ack`` settings control SPIRIT1's protocol engine;
    their end-to-end behaviour remains unverified.
    """

    packet: PacketConfig = field(default_factory=PacketConfig)
    control_length: int = 0
    max_retransmissions: int = 0
    sequence_number: int = 0
    no_ack: bool = False
    auto_ack: bool = False

    def validate(self) -> list[str]:
        errors = self.packet.validate()
        if not 0 <= self.control_length <= 4:
            errors.append("Control length must be between 0 and 4 bytes")
        if not 0 <= self.max_retransmissions <= 15:
            errors.append("Maximum retransmissions must be between 0 and 15")
        if not 0 <= self.sequence_number <= 3:
            errors.append("Sequence number must be between 0 and 3")
        return errors


@dataclass
class StackPacketMessage:
    """A decoded STack packet, or a message prepared for transmission."""

    payload: bytes
    source_address: int | None
    destination_address: int | None
    control_data: bytes = b""
    crc: bytes | None = None
    raw: ReceivedMessage | None = None

    @property
    def crc_valid(self) -> bool | None:
        return self.raw.crc_valid if self.raw else None


class StackPacket:
    """Apply and decode the experimental STack packet format.

    Transmission, automatic ACK/retry, and sequence-number handling should not
    be relied upon until verified with real STack devices.
    """

    def __init__(self, spirit: Spirit1Device, config: StackPacketConfig | None = None):
        self.spirit: Spirit1Device = spirit
        self.config: StackPacketConfig = config or StackPacketConfig()

    def apply(self) -> bool:
        """Apply STack framing settings, warning that hardware validation is pending."""
        if self.config.validate():
            return False
        warnings.warn(
            "STack packet support is experimental and unverified on hardware",
            ExperimentalStackPacketWarning,
            stacklevel=2,
        )
        self.spirit.set_register_bit(Spirit1Registers.PROTOCOL_1, 0, True)
        filter_options = (
            self.spirit.read_register(Spirit1Registers.PCKT_FLT_OPTIONS) & 0xCE
        )
        framing = self.config.packet
        if framing.crc_mode != CrcMode.CRC_MODE_OFF:
            filter_options |= 0x01
        _ = self.spirit.write_registers(
            Spirit1Registers.PCKT_FLT_OPTIONS, filter_options
        )
        _ = self.spirit.write_registers(
            Spirit1Registers.PKTCTRL_4,
            0x10 | self.config.control_length,  # ADDRESS_LEN = 2 for STack.
            0xC0 | (framing.length_width - 1),  # PCKT_FRMT = STack.
            ((framing.preamble_length - 1) << 3)
            | ((framing.sync_length - 1) << 1)
            | int(not framing.fixed_length),
            (int(framing.crc_mode) << 5)
            | (int(framing.data_whitening) << 4)
            | int(framing.fec),
        )
        _ = self.spirit.write_registers(
            Spirit1Registers.SYNC_4, *reversed(framing.sync_words)
        )
        if framing.fixed_length:
            self._set_payload_length(framing.fixed_packet_length)
        self.spirit.update_register(
            Spirit1Registers.PROTOCOL_2,
            0xFC,
            self.config.sequence_number,
        )
        self.spirit.update_register(
            Spirit1Registers.PROTOCOL_0,
            0x0F,
            self.config.max_retransmissions << 4,
        )
        self.spirit.set_register_bit(Spirit1Registers.PROTOCOL_2, 3, self.config.no_ack)
        self.spirit.set_register_bit(
            Spirit1Registers.PROTOCOL_2, 2, self.config.auto_ack
        )
        return True

    def reset_sequence(self, sequence_number: int | None = None) -> None:
        """Reload the STack sequence counter, optionally with a new value."""
        if sequence_number is not None:
            if not 0 <= sequence_number <= 3:
                raise ValueError("Sequence number must be between 0 and 3")
            self.config.sequence_number = sequence_number
            self.spirit.update_register(
                Spirit1Registers.PROTOCOL_2,
                0xFC,
                sequence_number,
            )
        self.spirit.send_command(Spirit1Commands.SEQUENCE_UPDATE)

    async def receive(
        self, receiver: ReceivedMessageSource
    ) -> AsyncIterator[StackPacketMessage]:
        """Convert a raw receiver stream into a STack-packet stream."""
        async for raw_message in receiver.receive():
            yield self.decode(raw_message)

    def decode(self, raw_message: ReceivedMessage) -> StackPacketMessage:
        """Decode a captured receiver snapshot without reading hardware."""
        return StackPacketMessage(
            payload=bytes(raw_message.payload),
            source_address=raw_message.source_address,
            destination_address=raw_message.destination_address,
            control_data=raw_message.control_data[-self.config.control_length :]
            if self.config.control_length
            else b"",
            crc=self._decode_crc(raw_message),
            raw=raw_message,
        )

    def transmit(
        self,
        message: StackPacketMessage,
        timeout: float = 1.0,
        irq: IRQ | None = None,
    ) -> bool:
        """Transmit a STack packet and optionally wait for the IRQ result.

        When ``irq`` is supplied, ``TX_DATA_SENT`` is treated as success and
        retry exhaustion or RX timeout as failure. Without an IRQ object this
        only confirms that the TX FIFO was drained; it cannot confirm an ACK.
        """
        if timeout <= 0:
            raise ValueError("Timeout must be greater than zero")
        if (
            self.config.packet.fixed_length
            and len(message.payload) != self.config.packet.fixed_packet_length
        ):
            raise ValueError(
                "Fixed-length STack packets must match fixed_packet_length"
            )
        if message.source_address is None or message.destination_address is None:
            raise ValueError("STack packets require source and destination addresses")

        self.spirit.write_registers(
            Spirit1Registers.PCKT_FLT_GOALS_3, message.destination_address
        )
        self.spirit.write_registers(
            Spirit1Registers.PCKT_FLT_GOALS_0, message.source_address
        )
        self._write_control_data(message.control_data)
        self._set_payload_length(len(message.payload))
        _ = self.spirit.flush_tx_fifo()
        _ = self.spirit.write_linear_fifo(message.payload)
        if not self.spirit.start_tx():
            return False

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if irq is not None:
                status = irq.get_status()
                if IRQ.check_flag(status, SpiritIrq.MAX_RE_TX_REACH) or IRQ.check_flag(
                    status, SpiritIrq.RX_TIMEOUT
                ):
                    return False
                if IRQ.check_flag(status, SpiritIrq.TX_DATA_SENT):
                    return True
            elif not self.spirit.linear_fifo_tx_size():
                return True
            time.sleep(0.01)
        return False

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
        # TX_CTRL_0 is the first on-air control byte, but register addresses
        # run from TX_CTRL_3 to TX_CTRL_0.
        values = reversed(control_data[: self.config.control_length])
        register = Spirit1Registers.TX_CTRL_3 + (4 - self.config.control_length)
        _ = self.spirit.write_registers(register, *values)

    def _set_payload_length(self, payload_length: int) -> None:
        total_length = payload_length + self.config.control_length + 2
        if not 0 <= total_length <= 0xFFFF:
            raise ValueError("Payload plus packet overhead must fit in 65535 bytes")
        if (
            not self.config.packet.fixed_length
            and total_length >= 1 << self.config.packet.length_width
        ):
            raise ValueError(
                "Packet length does not fit in the configured length_width"
            )
        _ = self.spirit.write_registers(
            Spirit1Registers.PKTLEN_1,
            (total_length >> 8) & 0xFF,
            total_length & 0xFF,
        )
