"""Shared SPIRIT1 packet-engine framing configuration."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from .enums import CrcMode


@dataclass
class PacketConfig:
    """Framing settings shared by SPIRIT1 hardware packet formats.

    This config describes the on-air framing handled by the SPIRIT1 packet
    engine.  Protocol classes such as :class:`BasicPacket` and
    :class:`StackPacket` add their format-specific address, control, filtering,
    and acknowledgement settings around it.
    """

    preamble_length: int = 1
    sync_words: Sequence[int] = field(default_factory=lambda: (0x01,))
    fixed_length: bool = False
    fixed_packet_length: int = 0
    crc_mode: CrcMode = CrcMode.CRC_MODE_OFF
    fec: bool = False
    data_whitening: bool = False

    @property
    def sync_length(self) -> int:
        """Number of configured sync-word bytes."""
        return len(self.sync_words)

    def validate(self) -> list[str]:
        """Return framing validation errors without accessing hardware."""
        errors: list[str] = []
        if not 1 <= self.preamble_length <= 32:
            errors.append("Preamble length must be between 1 and 32 bytes")
        if not 1 <= self.sync_length <= 4:
            errors.append("Supply between 1 and 4 sync words")
        if self.fixed_length and not 1 <= self.fixed_packet_length <= 0xFFFF:
            errors.append("Fixed packet length must be between 1 and 65535 bytes")
        return errors
