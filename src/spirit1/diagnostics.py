"""Read-only diagnostics for inspecting SPIRIT1 registers."""

from __future__ import annotations

from collections.abc import Mapping

from .device import Spirit1Device
from .registers import Spirit1Registers

_IRQ_STATUS_REGISTERS = {
    Spirit1Registers.IRQ_STATUS_3,
    Spirit1Registers.IRQ_STATUS_2,
    Spirit1Registers.IRQ_STATUS_1,
    Spirit1Registers.IRQ_STATUS_0,
}


def _context(register: Spirit1Registers, value: int) -> str:
    """Return a concise description and useful decoding for one register."""
    if register == Spirit1Registers.ANA_FUNC_CONF:
        return "analogue function configuration"
    if register.name.startswith("GPIO"):
        return "GPIO function configuration"
    if register in {
        Spirit1Registers.SYNT_3,
        Spirit1Registers.SYNT_2,
        Spirit1Registers.SYNT_1,
        Spirit1Registers.SYNT_0,
    }:
        return "frequency synthesizer word"
    if register == Spirit1Registers.CHANNEL_SPACE_FACTOR:
        return "channel spacing factor"
    if register in {Spirit1Registers.FC_OFFSET_HI, Spirit1Registers.FC_OFFSET_LO}:
        return "carrier frequency offset"
    if register.name.startswith("PA_POWER_"):
        if register == Spirit1Registers.PA_POWER_0:
            return (
                f"PA control: CWC={(value >> 6) & 0x03}, "
                f"ramp={'on' if value & 0x20 else 'off'}, "
                f"max index={value & 0x07}"
            )
        return "PA output-level slot"
    if register == Spirit1Registers.MOD0:
        return (
            f"modulation field={(value >> 4) & 0x03}, "
            f"BT={'0.5' if value & 0x40 else '1'}, "
            f"data-rate exponent={value & 0x0F}"
        )
    if register == Spirit1Registers.MOD1:
        return "data-rate mantissa"
    if register == Spirit1Registers.FDEV0:
        return (
            f"frequency-deviation exponent={(value >> 4) & 0x0F}, "
            f"mantissa={value & 0x07}"
        )
    if register == Spirit1Registers.CHFLT:
        return f"channel-filter mantissa={(value >> 4) & 0x0F}, exponent={value & 0x0F}"
    if register == Spirit1Registers.AFC_2:
        return (
            f"AFC={'on' if value & 0x40 else 'off'}, "
            f"freeze-on-sync={'on' if value & 0x80 else 'off'}, "
            f"leakage={value & 0x1F}"
        )
    if register == Spirit1Registers.AFC_1:
        return "AFC fast-period length in symbols"
    if register == Spirit1Registers.AFC_0:
        return f"AFC fast gain={(value >> 4) & 0x0F}, slow gain={value & 0x0F}"
    if register == Spirit1Registers.RSSI_FLT:
        modes = ("static", "dynamic +6 dB", "dynamic +12 dB", "dynamic +18 dB")
        return (
            f"RSSI filter gain={(value >> 4) & 0x0F}, "
            f"CS mode={modes[(value >> 2) & 0x03]}"
        )
    if register == Spirit1Registers.RSSI_TH:
        return f"carrier-sense threshold {value / 2 - 130:.1f} dBm"
    if register == Spirit1Registers.QI:
        return (
            f"SQI threshold={(value >> 6) & 0x03}, "
            f"PQI threshold={(value >> 2) & 0x0F}, "
            f"SQI={'on' if value & 0x02 else 'off'}, "
            f"PQI={'on' if value & 0x01 else 'off'}"
        )
    if register == Spirit1Registers.PKTCTRL_4:
        return f"address bytes={(value >> 3) & 0x03}, control bytes={value & 0x07}"
    if register == Spirit1Registers.PKTCTRL_3:
        return (
            f"packet format={(value >> 6) & 0x03}, "
            f"RX mode={(value >> 4) & 0x03}, length width={value & 0x0F}"
        )
    if register == Spirit1Registers.PKTCTRL_2:
        return (
            f"preamble bytes={((value >> 3) & 0x1F) + 1}, "
            f"sync bytes={((value >> 1) & 0x03) + 1}, "
            f"{'variable' if value & 0x01 else 'fixed'} length"
        )
    if register == Spirit1Registers.PKTCTRL_1:
        return (
            f"CRC mode={(value >> 5) & 0x07}, "
            f"whitening={'on' if value & 0x10 else 'off'}, "
            f"FEC={'on' if value & 0x01 else 'off'}"
        )
    if register.name.startswith("SYNC_"):
        return "sync-word byte"
    if register.name.startswith("PCKT_FLT_GOALS"):
        return "packet filtering goal byte"
    if register == Spirit1Registers.PCKT_FLT_OPTIONS:
        filters: list[str] = []
        if value & 0x20:
            filters.append("control")
        if value & 0x10:
            filters.append("source")
        if value & 0x08:
            filters.append("destination")
        if value & 0x04:
            filters.append("multicast")
        if value & 0x02:
            filters.append("broadcast")
        if value & 0x01:
            filters.append("CRC")
        return "packet-filter criteria: " + (", ".join(filters) or "none")
    if register == Spirit1Registers.PROTOCOL_1:
        return (
            f"automatic packet filtering={'on' if value & 0x01 else 'off'}, "
            f"auto ACK={'on' if value & 0x02 else 'off'}"
        )
    if register == Spirit1Registers.PROTOCOL_0:
        return f"persistent RX={'on' if value & 0x02 else 'off'}"
    if register == Spirit1Registers.PROTOCOL_2:
        return "packet/protocol engine options; VCO calibration=" + (
            "on" if value & 0x02 else "off"
        )
    if register.name.startswith("TIMERS_"):
        return "RX/LDC timer configuration"
    if register.name.startswith("CSMA_"):
        return "CSMA/CCA configuration"
    if register.name.startswith("TX_CTRL_"):
        return "TX packet control byte"
    if register.name.startswith("IRQ_MASK_"):
        return "IRQ enable mask byte"
    if register in {Spirit1Registers.SYNTH_CONFIG_HI, Spirit1Registers.SYNTH_CONFIG_LO}:
        return "synthesizer configuration"
    if register == Spirit1Registers.VCO_CONFIG:
        return "VCO configuration"
    if register.name.startswith("PM_CONFIG"):
        return "power-management configuration"
    if register in {Spirit1Registers.MC_STATE_1, Spirit1Registers.MC_STATE_0}:
        return "current state-machine status (runtime)"
    if register in {Spirit1Registers.TX_PCKT_INFO, Spirit1Registers.RX_PCKT_INFO}:
        return "TX/RX packet-engine status (runtime)"
    if register == Spirit1Registers.AFC_CORR:
        return "AFC correction of most recently received packet (runtime)"
    if register == Spirit1Registers.LINK_QUALIF_2:
        return "PQI of most recently received packet (runtime)"
    if register == Spirit1Registers.LINK_QUALIF_1:
        return (
            f"carrier sense={'on' if value & 0x80 else 'off'}, "
            f"SQI={value & 0x7F} (runtime)"
        )
    if register == Spirit1Registers.LINK_QUALIF_0:
        return f"AGC word={value & 0x0F} (runtime)"
    if register == Spirit1Registers.RSSI_LEVEL:
        return f"last packet RSSI: {value / 2 - 130:.1f} dBm (runtime)"
    if register.name.startswith(
        ("RX_PKT_LEN", "CRC_FIELD", "RX_CTRL_FIELD", "RX_ADDRESS")
    ):
        return "most recently received packet snapshot (runtime)"
    if register in {
        Spirit1Registers.RCO_VCO_CALIBR_OUT1,
        Spirit1Registers.RCO_VCO_CALIBR_OUT0,
    }:
        return "RCO/VCO calibration output (runtime)"
    if register.name.startswith("LINEAR_FIFO_STATUS"):
        return f"FIFO bytes={value & 0x7F} (runtime)"
    if register in _IRQ_STATUS_REGISTERS:
        return "IRQ status, read clears latched flags"
    return "configuration register"


def _format_register_value(register_address: int, value: int) -> str:
    """Format one supplied register value, including context when known."""
    if not 0 <= register_address <= 0xFF:
        raise ValueError("Register addresses must be between 0x00 and 0xFF")
    if not 0 <= value <= 0xFF:
        raise ValueError("Register values must be between 0x00 and 0xFF")

    try:
        register = Spirit1Registers(register_address)
    except ValueError:
        return f"  0x{register_address:02X} UNKNOWN                  0x{value:02X}  unknown register"
    return (
        f"  0x{register.value:02X} {register.name:<24} 0x{value:02X}  "
        f"{_context(register, value)}"
    )


def format_configuration(
    register_values: Mapping[int | Spirit1Registers, int],
) -> str:
    """Format supplied SPIRIT1 register values without accessing hardware.

    Keys may be raw register addresses or :class:`Spirit1Registers` members.
    This is useful for displaying values captured by another transport, a
    fixture, or a previous device read without issuing any SPI operations.
    """
    values = {int(register): value for register, value in register_values.items()}
    lines = [
        "SPIRIT1 register dump:",
        "  Values were supplied by the caller; no registers were read.",
    ]
    lines.extend(
        _format_register_value(register, value)
        for register, value in sorted(values.items())
    )
    return "\n".join(lines)


def dump_configuration(
    device: Spirit1Device, *, include_irq_status: bool = False
) -> str:
    """Return all known registers with configuration and runtime context.

    Runtime registers describe the last packet or current state and may change
    between reads. IRQ status is excluded unless explicitly requested because
    SPIRIT1 clears those latches when they are read.
    """
    lines = [
        "SPIRIT1 register dump:",
        "  Runtime values are snapshots and may change while the dump is read.",
    ]
    registers = sorted(Spirit1Registers, key=lambda register: register.value)
    for register in registers:
        if register in _IRQ_STATUS_REGISTERS and not include_irq_status:
            lines.append(
                f"  0x{register.value:02X} {register.name:<24} --    "
                + "IRQ status not read (read clears flags)"
            )
            continue
        value = device.read_register(register)
        lines.append(_format_register_value(register.value, value))
    return "\n".join(lines)
