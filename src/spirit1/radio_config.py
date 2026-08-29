"""Declarative configuration for a SPIRIT1 radio."""

from __future__ import annotations

from dataclasses import dataclass, field

from .enums import Spirit1ModulationType
from .frequency import Frequency


@dataclass(frozen=True)
class ModulationConfig:
    """The writable bit fields of the ``MOD0`` and ``MOD1`` registers.

    MOD1
    Bits 7--0 - ``datarate_mantissa`` - mantissa value of the data-rate equation
    MOD0
    Bit 7     - ``cw``         - enable the CW transmit mode
    Bit 6     - ``bt_sel``     - select BT mode for GFSK
    Bits 5--4 - ``modulation_type`` - type as a Spirit1ModulationType value
    Bits 3--0 - ``datarate_e`` - exponent value used with MOD1

    For normal use prefer :class:`RadioConfig`: :class:`~spirit1.radio.Radio`
    derives the exponent and matching ``MOD1`` mantissa from ``datarate``.
    This value type is for inspecting or applying an exact low-level
    modulation setting.
    """

    modulation_type: Spirit1ModulationType = Spirit1ModulationType.GFSK
    datarate_exponent: int = 0
    datarate_mantissa: int = 0x83
    cw: bool = False
    bt_sel: bool = False

    def validate(self) -> list[str]:
        """Return bit-field validation errors."""
        errors: list[str] = []
        if not 0 <= self.datarate_exponent <= 0x0F:
            errors.append("Data-rate exponent must be between 0 and 15")
        if not 0 <= self.datarate_mantissa <= 0xFF:
            errors.append("Data-rate mantissa must be between 0 and 255")
        return errors

    @property
    def mod0_value(self) -> int:
        """Return the complete MOD0 register value."""
        errors = self.validate()
        if errors:
            raise ValueError("; ".join(errors))
        return (
            (int(self.cw) << 7)
            | (int(self.bt_sel) << 6)
            | (int(self.modulation_type) << 4)
            | self.datarate_exponent
        )

    @property
    def mod1_value(self) -> int:
        """Return the MOD1 register value."""
        errors = self.validate()
        if errors:
            raise ValueError("; ".join(errors))
        return self.datarate_mantissa

    @classmethod
    def from_registers(cls, mod0_value: int, mod1_value: int) -> ModulationConfig:
        """Decode the MOD0 and MOD1 register pair."""
        if not 0 <= mod0_value <= 0xFF or not 0 <= mod1_value <= 0xFF:
            raise ValueError("MOD0 and MOD1 register values must be 8-bit integers")
        try:
            modulation_type = Spirit1ModulationType((mod0_value >> 4) & 0x03)
        except ValueError as error:
            raise ValueError(
                f"Unsupported MOD0 modulation field: {(mod0_value >> 4) & 0x03:#04x}"
            ) from error
        return cls(
            modulation_type=modulation_type,
            datarate_exponent=mod0_value & 0x0F,
            datarate_mantissa=mod1_value,
            cw=bool(mod0_value & 0x80),
            bt_sel=bool(mod0_value & 0x40),
        )


@dataclass
class RadioConfig:
    """Settings that can be validated before they are applied to hardware."""

    xtal_frequency: int = 26_000_000
    base_frequency: int = 868_000_000
    channel_space: int = 20_000
    channel_number: int = 0
    # An integer requests a calculated MOD1/MOD0 data-rate pair. ``None``
    # preserves the exact exponent and mantissa in ``modulation``.
    datarate: int | None = None
    freq_deviation: int = 20_000
    bandwidth: int = 100_000
    frequency_offset: int = 0
    modulation_config: ModulationConfig = field(default_factory=ModulationConfig)
    # None preserves the divider configured in the device. Set a boolean to
    # explicitly override it during Radio.init_device().
    reference_divider: bool | None = None
    digital_divider: bool = False

    @property
    def frequency_base(self) -> Frequency:
        """Return the configured base frequency as a calculation value object."""
        return Frequency(self.base_frequency)

    @frequency_base.setter
    def frequency_base(self, frequency: Frequency) -> None:
        self.base_frequency = frequency.frequency

    def validate(self) -> list[str]:
        """Return validation errors without touching the radio hardware."""
        errors: list[str] = []
        if self.xtal_frequency <= 0:
            errors.append("XTAL frequency must be greater than zero")
        if self.datarate is not None and not 100 < self.datarate < 510_000:
            errors.append("Datarate must be between 100 and 510000")
        if not self.frequency_base.is_possible():
            errors.append("Base frequency is outside the permitted bands")
        if not 0 <= self.channel_number <= 0xFF:
            errors.append("Channel number must be between 0 and 255")
        if self.channel_space < 0:
            errors.append("Channel space must not be negative")
        if self.freq_deviation < 0:
            errors.append("Frequency deviation must not be negative")
        if self.bandwidth <= 0:
            errors.append("Bandwidth must be greater than zero")
        errors.extend(self.modulation_config.validate())
        return errors

    def as_dict(self) -> dict[str, int | None | dict[str, int | bool]]:
        """Return a serializable snapshot of user-facing radio settings."""
        return {
            "xtal_frequency": self.xtal_frequency,
            "base_frequency": self.base_frequency,
            "channel_space": self.channel_space,
            "channel_number": self.channel_number,
            "datarate": self.datarate,
            "freq_deviation": self.freq_deviation,
            "bandwidth": self.bandwidth,
            "frequency_offset": self.frequency_offset,
            "modulation_config": {
                "mod1_value": self.modulation_config.mod1_value,
                "mod0_value": self.modulation_config.mod0_value,
                "cw": self.modulation_config.cw,
                "bt_sel": self.modulation_config.bt_sel,
                "modulation_type": int(self.modulation_config.modulation_type),
                "datarate_mantissa": self.modulation_config.datarate_mantissa,
                "datarate_exponent": self.modulation_config.datarate_exponent,
            },
        }
