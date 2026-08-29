from __future__ import annotations

import logging
import math
from dataclasses import replace

from .device import Spirit1Device
from .enums import CarrierSenseMode, Spirit1ModulationType
from .frequency import Frequency
from .radio_config import ModulationConfig, RadioConfig
from .registers import Spirit1Registers

logger = logging.getLogger(__name__)


PPM_FACTOR = 1_000_000
FBASE_DIVIDER = 262_144  # 2^18
CHSPACE_DIVIDER = 32_768  # 2^15
DOUBLE_XTAL_THR = 30_000_000


class Radio:
    """Applies a :class:`RadioConfig` to a SPIRIT1 device."""

    def __init__(self, spirit: Spirit1Device, config: RadioConfig | None = None):
        self.spirit: Spirit1Device = spirit
        self.config: RadioConfig = config or RadioConfig()

    @property
    def xtal_frequency(self) -> int:
        return self.config.xtal_frequency

    @xtal_frequency.setter
    def xtal_frequency(self, value: int) -> None:
        self.config.xtal_frequency = value

    @property
    def channel_space(self) -> int:
        return self.config.channel_space

    @channel_space.setter
    def channel_space(self, value: int) -> None:
        self.config.channel_space = value

    @property
    def channel_number(self) -> int:
        return self.config.channel_number

    @channel_number.setter
    def channel_number(self, value: int) -> None:
        self.config.channel_number = value

    @property
    def modulation_type(self) -> Spirit1ModulationType:
        """Return the MOD0 modulation-type field."""
        return self.config.modulation_config.modulation_type

    @modulation_type.setter
    def modulation_type(self, value: Spirit1ModulationType) -> None:
        self.config.modulation_config = replace(
            self.config.modulation_config,
            modulation_type=value,
        )

    @property
    def datarate(self) -> int | None:
        return self.config.datarate

    @datarate.setter
    def datarate(self, value: int | None) -> None:
        self.config.datarate = value

    @property
    def freq_deviation(self) -> int:
        return self.config.freq_deviation

    @freq_deviation.setter
    def freq_deviation(self, value: int) -> None:
        self.config.freq_deviation = value

    @property
    def bandwidth(self) -> int:
        return self.config.bandwidth

    @bandwidth.setter
    def bandwidth(self, value: int) -> None:
        self.config.bandwidth = value

    @property
    def frequency_offset(self) -> int:
        return self.config.frequency_offset

    @frequency_offset.setter
    def frequency_offset(self, value: int) -> None:
        self.config.frequency_offset = value

    @property
    def reference_divider(self) -> bool:
        if self.config.reference_divider is None:
            raise RuntimeError(
                "Reference divider has not been resolved from the device"
            )
        return self.config.reference_divider

    @reference_divider.setter
    def reference_divider(self, value: bool) -> None:
        self.config.reference_divider = value

    @property
    def digital_divider(self) -> bool:
        return self.config.digital_divider

    @digital_divider.setter
    def digital_divider(self, value: bool) -> None:
        self.config.digital_divider = value

    @property
    def frequency_base(self) -> Frequency:
        return self.config.frequency_base

    @frequency_base.setter
    def frequency_base(self, value: Frequency) -> None:
        self.config.frequency_base = value

    def get_settings(self) -> dict[str, int | None | dict[str, int | bool]]:
        return self.config.as_dict()

    def validate(self) -> bool:
        errors = self.config.validate()
        for error in errors:
            logger.error("Invalid radio configuration: %s", error)
        return not errors

    def update_from_device(self) -> None:
        """Read radio configuration values from the device."""
        self.config.modulation_config = self.get_modulation_config()
        self.datarate = None
        self.get_reference_divider()
        self.get_channel_number()
        self.get_channel_space()
        self.get_frequency_base()
        self.get_frequency_offset()
        self.datarate = self.get_datarate()

    def init_device(self) -> bool:
        """Validate and apply the current configuration to the device."""
        if not self.validate():
            return False
        self._configure_reference_divider()
        self.set_xtal_frequency(self.xtal_frequency)
        # Switch off external SMPS.
        self.spirit.set_register_bit(Spirit1Registers.PM_CONFIG_2, 5, False)
        # Set the higher SEL_TSPLIT time.
        self.spirit.set_register_bit(Spirit1Registers.SYNTH_CONFIG_LO, 7, True)
        # Enable DEM
        self.spirit.set_register_bit(Spirit1Registers.DEM_CONFIG, 1, False)

        self.write_if_offsets()
        self.write_frequency_offset()
        self.write_channel_number()
        self.write_channel_space()
        if self.datarate is None:
            _ = self.set_modulation_config(self.config.modulation_config)
        else:
            _ = self.set_datarate(self.datarate)
        self.write_frequency_deviation_me()
        self.write_channel_bandwidth_me()

        self.spirit.set_register_bit(Spirit1Registers.AFC_2, 7, True)
        # Set the IQC correction optimal values
        _ = self.spirit.write_registers(Spirit1Registers.IQC_1, 0x80, 0xE3)

        if not self.write_frequency_base():
            logger.error("Unable to initialise the radio frequency synthesizer")
            return False
        return True

    def _configure_reference_divider(self) -> None:
        """Preserve the device divider unless the configuration overrides it."""
        if self.config.reference_divider is None:
            self.get_reference_divider()
        else:
            self.set_reference_divider(self.config.reference_divider)

    def set_xtal_frequency(self, xtal: int) -> None:
        """Set the XTAL frequency and the corresponding divider state."""
        self.xtal_frequency = int(xtal)
        _ = self.set_digital_divider(self.xtal_frequency > DOUBLE_XTAL_THR)
        analog_xtal = self.xtal_frequency
        if analog_xtal > DOUBLE_XTAL_THR:
            analog_xtal /= 2
        self.spirit.set_register_bit(
            Spirit1Registers.ANA_FUNC_CONF, 6, analog_xtal >= 25e6
        )

    def get_reference_divider(self) -> None:
        self.reference_divider = not self.spirit.get_register_bit(
            Spirit1Registers.XO_RCO_TEST, 3
        )

    def set_reference_divider(self, onoff: bool) -> None:
        self.spirit.set_register_bit(Spirit1Registers.XO_RCO_TEST, 3, not onoff)
        self.reference_divider = onoff

    def get_digital_divider(self) -> None:
        """Get the current setting of the digital dividers."""
        self.digital_divider = self.spirit.get_register_bit(
            Spirit1Registers.SYNTH_CONFIG_HI, 7
        )

    def set_digital_divider(self, onoff: bool) -> bool:
        """Enable or disable the digital dividers."""
        if not self.spirit.standby():
            logger.warning(
                "Unable to change to standby to set the digital divider flag"
            )
            return False
        self.spirit.set_register_bit(Spirit1Registers.SYNTH_CONFIG_HI, 7, onoff)
        _ = self.spirit.ready()
        self.digital_divider = onoff
        return True

    def get_channel_number(self):
        self.channel_number = (
            self.spirit.read_register(Spirit1Registers.CHANNEL_NUMBER) & 0xFF
        )

    def set_channel_number(self, chan: int):
        self.channel_number = chan
        self.write_channel_number()

    def write_channel_number(self):
        _ = self.spirit.write_registers(
            Spirit1Registers.CHANNEL_NUMBER, self.channel_number
        )

    def get_channel_space(self):
        ch_space_factor = self.spirit.read_register(
            Spirit1Registers.CHANNEL_SPACE_FACTOR
        )
        self.channel_space = int(
            (ch_space_factor * self.xtal_frequency) / CHSPACE_DIVIDER
        )

    def set_channel_space(self, space: int):
        self.channel_space = space
        self.write_channel_space()

    def write_channel_space(self):
        ch_space_factor = (
            math.floor((self.channel_space * CHSPACE_DIVIDER) / self.xtal_frequency) + 1
        )
        _ = self.spirit.write_registers(
            Spirit1Registers.CHANNEL_SPACE_FACTOR, ch_space_factor
        )

    def get_frequency_offset(self):
        vals = self.spirit.read_register_block(Spirit1Registers.FC_OFFSET_HI, 2)
        self.frequency_offset = int(
            ((((vals[0] & 0x0F) << 8) + vals[1]) * self.xtal_frequency) / FBASE_DIVIDER
        )

    def set_frequency_offset(self, offset: int):
        self.frequency_offset = offset
        self.write_frequency_offset()

    def write_frequency_offset(self):
        factor = int(
            (
                ((self.frequency_offset * self.frequency_base.frequency) / PPM_FACTOR)
                * FBASE_DIVIDER
            )
            / self.xtal_frequency
        )
        self.spirit.update_register(
            Spirit1Registers.FC_OFFSET_HI, 0xF0, (factor >> 8) & 0x0F
        )
        _ = self.spirit.write_registers(Spirit1Registers.FC_OFFSET_LO, factor & 0xFF)

    def get_synth_word(self) -> int:
        vals = self.spirit.read_register_block(Spirit1Registers.SYNT_3, 4)
        return (
            ((vals[0] & 0x1F) << 21)
            + (vals[1] << 13)
            + (vals[2] << 5)
            + ((vals[3] & 0xF8) >> 3)
        )

    def get_frequency_base(self):
        synth_word: int = self.get_synth_word()
        band: int = self._get_band()
        self.frequency_base = Frequency.calculate(
            synth_word, self.xtal_frequency, self.reference_divider, band
        )

    def set_frequency_base(self, freq: int) -> bool:
        poss = Frequency(freq)
        if not poss.is_possible():
            logger.warning(
                "Unable to set the new base frequency to %d as it's ouwith permitted bands",
                freq,
            )
            return False
        self.frequency_base = poss
        return self.write_frequency_base()

    def set_modulation_type(self, modulation_type: Spirit1ModulationType) -> None:
        """Set MOD0's modulation-type field without altering the data rate."""
        self.modulation_type = modulation_type
        self.write_modulation_type()

    def get_modulation_config(self) -> ModulationConfig:
        """Read and decode the paired ``MOD1`` and ``MOD0`` registers."""
        values = self.spirit.read_register_block(Spirit1Registers.MOD1, 2)
        return ModulationConfig.from_registers(
            mod0_value=values[1], mod1_value=values[0]
        )

    def set_modulation_config(self, config: ModulationConfig) -> int:
        """Apply an exact MOD1/MOD0 configuration and return its data rate."""
        errors = config.validate()
        if errors:
            raise ValueError("; ".join(errors))
        self.spirit.write_registers(
            Spirit1Registers.MOD1, config.mod1_value, config.mod0_value
        )
        self.config.modulation_config = config
        self.datarate = None
        return self._calculate_datarate(config)

    def write_modulation_type(self) -> None:
        """Apply MOD0's modulation fields while preserving its exponent."""
        value = self.config.modulation_config.mod0_value & 0xF0
        self.spirit.update_register(Spirit1Registers.MOD0, 0x0F, value)

    def write_if_offsets(self):
        if_off = (3.0 * 480140) / (self.xtal_frequency >> 12) - 64
        _ = self.spirit.write_registers(Spirit1Registers.IF_OFFSET_ANA, round(if_off))

        if self.xtal_frequency >= DOUBLE_XTAL_THR:
            if_off = (3.0 * 480140) / (self.xtal_frequency >> 13) - 64
        _ = self.spirit.write_registers(Spirit1Registers.IF_OFFSET_DIG, round(if_off))

    def write_frequency_base(self, do_calibration: bool = True) -> bool:
        """Sets the synth word and the band select registers according to the
        provided base frequency.
        """
        fc = self.frequency_base.offset(
            self.frequency_offset + self.channel_space * self.channel_number
        )
        self.spirit.update_register(
            Spirit1Registers.SYNTH_CONFIG_HI, 0xF9, fc.vco().value
        )
        _ = self.spirit.write_registers(
            Spirit1Registers.SYNT_3,
            *fc.synt_reg_values(self.reference_divider, self.xtal_frequency),
        )

        if do_calibration and not self.vco_calibration():
            logger.error("Unable to calibrate the base frequency %d", fc.frequency)
            return False
        return True

    def get_datarate(self) -> int:
        """Read and return the data rate currently represented by MOD1/MOD0."""
        modulation = self.get_modulation_config()
        self.config.modulation_config = modulation
        return self._calculate_datarate(modulation)

    def set_datarate(self, rate: int) -> int:
        """Configure the closest representable data rate and return it."""
        modulation = self.calculate_datarate_config(rate)
        self.spirit.write_registers(
            Spirit1Registers.MOD1, modulation.mod1_value, modulation.mod0_value
        )
        self.config.modulation_config = modulation
        actual_rate = self._calculate_datarate(modulation)
        self.datarate = rate
        return actual_rate

    def calculate_datarate_config(self, rate: int) -> ModulationConfig:
        """Return the closest MOD1/MOD0 representation of ``rate`` in bit/s."""
        if not 100 < rate < 510_000:
            raise ValueError("Datarate must be between 100 and 510000 bit/s")
        pce: int = -1
        factor: int = 20 + int(self.digital_divider)
        for i in range(15, -1, -1):
            if rate >= (self.xtal_frequency >> int(factor - i)):
                pce = i
                break

        if pce == -1:
            pce = 0

        factor = 5 + int(self.digital_divider)
        mantissa_base = (
            int(rate * ((1 << (23 - pce)) / (self.xtal_frequency >> factor))) - 256
        )
        candidates = [
            mantissa
            for mantissa in range(mantissa_base - 1, mantissa_base + 2)
            if 0 <= mantissa <= 0xFF
        ]
        if not candidates:
            raise ValueError(
                "Datarate cannot be represented by the current XTAL configuration"
            )
        pcm = min(
            candidates,
            key=lambda mantissa: abs(
                rate
                - (((256 + mantissa) * (self.xtal_frequency >> factor)) >> (23 - pce))
            ),
        )
        return replace(
            self.config.modulation_config,
            datarate_exponent=pce,
            datarate_mantissa=pcm,
        )

    def write_datarate_me(self) -> int:
        """Compatibility wrapper for :meth:`set_datarate`."""
        if self.datarate is None:
            raise RuntimeError("No calculated data rate is configured")
        return self.set_datarate(self.datarate)

    def _calculate_datarate(self, modulation: ModulationConfig) -> int:
        factor = 5 + int(self.digital_divider)
        return ((self.xtal_frequency >> factor) * (256 + modulation.mod1_value)) >> (
            23 - modulation.datarate_exponent
        )

    def write_frequency_deviation_me(self):
        xtal_div_tmp = self.xtal_frequency / (1 << 18)

        pce: int = 0
        for i in range(10):
            a = xtal_div_tmp * (7.5 * (1 << i))
            if self.freq_deviation < a:
                pce = i
                break
        self.spirit.update_register(Spirit1Registers.FDEV0, 0x0F, (pce << 4))

        b = 0.0
        bp = 0.0
        pcm = 0
        for i in range(8):
            bp = b
            b = xtal_div_tmp * ((8 + i) / 2 * (1 << pce))
            if self.freq_deviation < b:
                pcm = i
                break
        if self.freq_deviation - bp < b - self.freq_deviation:
            pcm -= 1
        self.spirit.update_register(Spirit1Registers.FDEV0, 0xF8, (pcm & 0x07))

    def set_bandwidth(self, bandwidth: int):
        self.bandwidth = bandwidth
        self.write_channel_bandwidth_me()

    def write_channel_bandwidth_me(self):
        dig_divider = 1 if self.digital_divider else 2
        chflt_factor = (self.xtal_frequency / dig_divider) / 100
        s_vectnBandwidth26M: list[int] = [
            8001,
            7951,
            7684,
            7368,
            7051,
            6709,
            6423,
            5867,
            5414,
            4509,
            4259,
            4032,
            3808,
            3621,
            3417,
            3254,
            2945,
            2703,
            2247,
            2124,
            2015,
            1900,
            1807,
            1706,
            1624,
            1471,
            1350,
            1123,
            1062,
            1005,
            950,
            903,
            853,
            812,
            735,
            675,
            561,
            530,
            502,
            474,
            451,
            426,
            406,
            367,
            337,
            280,
            265,
            251,
            237,
            226,
            213,
            203,
            184,
            169,
            140,
            133,
            126,
            119,
            113,
            106,
            101,
            92,
            84,
            70,
            66,
            63,
            59,
            56,
            53,
            51,
            46,
            42,
            35,
            33,
            31,
            30,
            28,
            27,
            25,
            23,
            21,
            18,
            17,
            16,
            15,
            14,
            13,
            13,
            12,
            11,
        ]

        me = 0
        for j in range(90):
            if self.bandwidth >= (s_vectnBandwidth26M[j] * chflt_factor) / 2600:
                me = j
                break

        if me != 0:
            me_tmp = me
            chfltCalculation: list[float] = [0.0, 0.0, 0.0]
            for j in range(3):
                if 0 <= (me_tmp + j - 1) <= 89:
                    chfltCalculation[j] = (
                        self.bandwidth
                        - (s_vectnBandwidth26M[me_tmp + j - 1] * chflt_factor) / 2600
                    )
                else:
                    chfltCalculation[j] = float("inf")

            chfltDelta = 0xFFFF
            for j in range(3):
                if abs(chfltCalculation[j]) < chfltDelta:
                    chfltDelta = abs(chfltCalculation[j])
                    me = me_tmp + j - 1
        val = ((int(me % 9) & 0x0F) << 4) + (int(me / 9) & 0x0F)
        self.spirit.write_registers(Spirit1Registers.CHFLT, val)

    # VCO
    def vco_calibration(self) -> bool:
        was_standby = False
        restore_reference_divider = False
        vco_tx: int | None = None
        vco_rx: int | None = None

        try:
            if self.xtal_frequency > DOUBLE_XTAL_THR and not self.reference_divider:
                restore_reference_divider = True
                self.set_reference_divider(True)
                _ = self.write_frequency_base(False)

            # Increase the VCO current while obtaining calibration words.
            self.spirit.write_registers(Spirit1Registers.VCO_CONFIG, 0x19)
            self.enable_vco_calibration(True)

            if not self.spirit.refresh_status():
                return False
            if self.spirit.is_standby():
                was_standby = True
                if not self.spirit.ready():
                    return False

            if not self.spirit.lock_tx():
                return False
            vco_tx = self.get_vco_calibration_data()

            if not self.spirit.ready():
                return False
            if not self.spirit.lock_rx():
                return False
            vco_rx = self.get_vco_calibration_data()

            if not self.spirit.ready():
                return False
        finally:
            # Do not leave the device in calibration mode after any failed
            # state transition. This previously made a later RX/TX failure
            # obscure the original calibration failure.
            self.enable_vco_calibration(False)
            _ = self.spirit.write_registers(Spirit1Registers.VCO_CONFIG, 0x11)
            if restore_reference_divider:
                self.set_reference_divider(False)
                # Restore the divider-specific synth value without recursing
                # into this calibration routine.
                _ = self.write_frequency_base(False)
            if was_standby:
                _ = self.spirit.standby()

        self.set_vco_calibration_data_tx(vco_tx)
        self.set_vco_calibration_data_rx(vco_rx)
        return True

    def enable_vco_calibration(self, onoff: bool):
        self.spirit.set_register_bit(Spirit1Registers.PROTOCOL_2, 1, onoff)

    def enable_rco_calibration(self, onoff: bool):
        self.spirit.set_register_bit(Spirit1Registers.PROTOCOL_2, 2, onoff)

    def get_vco_calibration_data(self) -> int:
        return self.spirit.read_register(Spirit1Registers.RCO_VCO_CALIBR_OUT0) & 0x7F

    def set_vco_calibration_data_tx(self, cal: int):
        self.spirit.write_registers(Spirit1Registers.RCO_VCO_CALIBR_IN1, cal)

    def set_vco_calibration_data_rx(self, cal: int):
        self.spirit.write_registers(Spirit1Registers.RCO_VCO_CALIBR_IN0, cal)

    def set_afc_freeze_on_sync(self, onoff: bool):
        self.spirit.set_register_bit(Spirit1Registers.AFC_2, 7, onoff)

    # Receiver signal and carrier-sense configuration
    def get_rssi_threshold(self) -> int:
        """Return the raw ``RSSI_TH`` threshold register value (0 to 255)."""
        return self.spirit.read_register(Spirit1Registers.RSSI_TH)

    def set_rssi_threshold(self, threshold: int) -> None:
        """Set the raw ``RSSI_TH`` threshold without changing other RX settings."""
        if not 0 <= threshold <= 0xFF:
            raise ValueError("RSSI threshold must be between 0 and 255")
        _ = self.spirit.write_registers(Spirit1Registers.RSSI_TH, threshold)

    def get_rssi_threshold_dbm(self) -> float:
        """Return the carrier-sense threshold in dBm, in 0.5 dB steps."""
        return self.get_rssi_threshold() / 2 - 130

    def set_rssi_threshold_dbm(self, threshold_dbm: float) -> None:
        """Set the closest representable carrier-sense threshold in dBm."""
        raw_threshold = round((threshold_dbm + 130) * 2)
        self.set_rssi_threshold(raw_threshold)

    def get_last_packet_rssi(self) -> int:
        """Return the raw RSSI value captured for the most recent packet."""
        return self.spirit.read_register(Spirit1Registers.RSSI_LEVEL)

    def get_last_packet_rssi_dbm(self) -> float:
        """Return the RSSI of the most recent packet in dBm."""
        return self.get_last_packet_rssi() / 2 - 130

    def get_carrier_sense_mode(self) -> CarrierSenseMode:
        """Return the static or dynamic carrier-sense mode."""
        return CarrierSenseMode(
            (self.spirit.read_register(Spirit1Registers.RSSI_FLT) >> 2) & 0x03
        )

    def set_carrier_sense_mode(self, mode: CarrierSenseMode) -> None:
        """Set carrier-sense mode without changing the RSSI filter gain."""
        try:
            mode = CarrierSenseMode(mode)
        except ValueError as error:
            raise ValueError("Invalid carrier-sense mode") from error
        self.spirit.update_register(Spirit1Registers.RSSI_FLT, 0xF3, mode.value << 2)

    def get_rssi_filter_gain(self) -> int:
        """Return the ``RSSI_FLT`` filter gain setting (0 to 15)."""
        return self.spirit.read_register(Spirit1Registers.RSSI_FLT) >> 4

    def set_rssi_filter_gain(self, gain: int) -> None:
        """Set the RSSI filter gain without changing carrier-sense mode."""
        if not 0 <= gain <= 0x0F:
            raise ValueError("RSSI filter gain must be between 0 and 15")
        self.spirit.update_register(Spirit1Registers.RSSI_FLT, 0x0F, gain << 4)

    def get_agc(self) -> bool:
        return self.spirit.get_register_bit(Spirit1Registers.AGCCTRL_0, 7)

    def set_agc(self, onoff: bool):
        self.spirit.set_register_bit(Spirit1Registers.AGCCTRL_0, 7, onoff)

    # Power management
    def set_pa_level_dbm(self, idx: int, pwr: float) -> bool:
        if not 0 <= idx <= 7:
            logger.warning(
                "Incorrect index for Power Level. Must be between 0 and 7 not %d", idx
            )
            return False
        paLevelValue = self.get_dbm_2_reg(pwr)
        try:
            # PA_POWER_1 contains PA_LEVEL_0 through PA_POWER_8 containing
            # PA_LEVEL_7.  PA_LEVEL_MAX_INDEX selects by that level index.
            register = Spirit1Registers[f"PA_POWER_{idx + 1}"]
        except KeyError:
            logger.warning("Unable to find a power register for level %d", idx)
            return False
        # address = 0x10 + 7 - idx
        self.spirit.write_registers(register, paLevelValue)
        return True

    def set_pa_level_max_index(self, idx: int) -> bool:
        """Sets a specific PA_LEVEL_MAX_INDEX."""
        if idx < 0 or idx > 7:
            logger.warning(
                "Invalid index for max power level index. Must be between 0 and 7."
            )
            return False
        self.spirit.update_register(Spirit1Registers.PA_POWER_0, 0xF8, idx)
        return True

    def get_dbm_2_reg(self, pwr: float) -> int:
        """Returns the PA register value that corresponds to the passed dBm power."""
        pwr_factors: list[float] = self.frequency_base.power_factors()

        if pwr > 0 and (13.0 / pwr_factors[2] - pwr_factors[3] / pwr_factors[2]) < pwr:
            reg = pwr_factors[0] * pwr + pwr_factors[1]
        elif (
            pwr <= 0 and (40.0 / pwr_factors[2] - pwr_factors[3] / pwr_factors[2]) > pwr
        ):
            reg = pwr_factors[4] * pwr + pwr_factors[5]
        else:
            reg = pwr_factors[2] * pwr + pwr_factors[3]

        if reg < 1:
            reg = 1
        elif reg > 90:
            reg = 90
        return round(reg)

    # Internal functions...
    def _get_band(self) -> int:
        return self.spirit.read_register(Spirit1Registers.SYNT_0) & 0x07

    def _get_synth_word(self) -> int:
        vals = self.spirit.read_register_block(Spirit1Registers.SYNT_3, 4)
        return (
            ((vals[0] & 0x1F) << 21)
            + (vals[1] << 13)
            + (vals[2] << 5)
            + ((vals[3] & 0xF8) >> 3)
        )
