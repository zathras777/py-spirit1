import unittest

from spirit1.enums import CarrierSenseMode, Spirit1ModulationType
from spirit1.radio import Radio
from spirit1.radio_config import ModulationConfig, RadioConfig
from spirit1.registers import Spirit1Registers


class RegisterDevice:
    def get_register_bit(self, register, bit):
        self.register = register
        self.bit = bit
        return True


class ReferenceDividerDevice:
    def __init__(self):
        self.writes = []

    def get_register_bit(self, register, bit):
        return False

    def set_register_bit(self, register, bit, value):
        self.writes.append((register, bit, value))


class CalibrationDevice:
    def write_registers(self, *args):
        pass

    def set_register_bit(self, *args):
        pass

    def refresh_status(self):
        return True

    def is_standby(self):
        return False

    def lock_tx(self):
        return True

    def lock_rx(self):
        return True

    def ready(self):
        return True

    def read_register(self, register):
        return 0x01


class InitDevice:
    def set_register_bit(self, *args):
        pass

    def write_registers(self, *args):
        pass


class FailedCalibrationDevice:
    def __init__(self):
        self.calls = []

    def write_registers(self, *args):
        self.calls.append(("write", args))

    def set_register_bit(self, *args):
        self.calls.append(("bit", args))

    def refresh_status(self):
        pass

    def is_standby(self):
        return False

    def lock_tx(self):
        return False


class RssiDevice:
    def __init__(self):
        self.registers = {
            Spirit1Registers.RSSI_TH: 0x24,
            Spirit1Registers.RSSI_FLT: 0xE3,
            Spirit1Registers.RSSI_LEVEL: 0x52,
        }

    def read_register(self, register):
        return self.registers[register]

    def write_registers(self, register, *values):
        for offset, value in enumerate(values):
            self.registers[register + offset] = value

    def update_register(self, register, mask, value):
        self.registers[register] = (self.registers[register] & mask) | value


class ModulationDevice:
    def __init__(self):
        self.registers = {
            Spirit1Registers.MOD0: 0x96,
            Spirit1Registers.MOD1: 0x00,
        }

    def read_register(self, register):
        return self.registers[register]

    def read_register_block(self, register, count):
        return bytearray(self.registers[register + offset] for offset in range(count))

    def write_registers(self, register, *values):
        for offset, value in enumerate(values):
            self.registers[register + offset] = value

    def update_register(self, register, mask, value):
        self.registers[register] = (self.registers[register] & mask) | value


class RadioTests(unittest.TestCase):
    def test_modulation_config_can_be_read_and_applied(self):
        device = ModulationDevice()
        radio = Radio(device, RadioConfig(xtal_frequency=26_000_000))

        self.assertEqual(
            radio.get_modulation_config(),
            ModulationConfig(
                Spirit1ModulationType.GFSK,
                datarate_exponent=6,
                datarate_mantissa=0,
                cw=True,
            ),
        )
        radio.set_modulation_config(
            ModulationConfig(
                Spirit1ModulationType.MSK,
                datarate_exponent=3,
                datarate_mantissa=0x7F,
                cw=True,
                bt_sel=True,
            )
        )

        self.assertEqual(device.registers[Spirit1Registers.MOD0], 0xF3)
        self.assertEqual(device.registers[Spirit1Registers.MOD1], 0x7F)
        self.assertEqual(radio.modulation_type, Spirit1ModulationType.MSK)

    def test_set_datarate_updates_both_modulation_registers(self):
        device = ModulationDevice()
        radio = Radio(device, RadioConfig(xtal_frequency=26_000_000))

        actual_rate = radio.set_datarate(50_000)

        self.assertLess(abs(actual_rate - 50_000), 100)
        self.assertEqual(radio.datarate, 50_000)
        self.assertEqual(
            radio.config.modulation_config,
            radio.get_modulation_config(),
        )

    def test_exact_modulation_config_selects_exact_datarate_mode(self):
        device = ModulationDevice()
        radio = Radio(device, RadioConfig(xtal_frequency=26_000_000))
        config = ModulationConfig(
            modulation_type=Spirit1ModulationType.FSK,
            datarate_exponent=3,
            datarate_mantissa=0x83,
        )

        actual_rate = radio.set_modulation_config(config)

        self.assertEqual(radio.datarate, None)
        self.assertEqual(radio.config.modulation_config, config)
        self.assertEqual(actual_rate, radio.get_datarate())

    def test_get_agc_uses_the_public_device_register_method(self):
        device = RegisterDevice()
        radio = Radio(device)

        self.assertTrue(radio.get_agc())
        self.assertEqual(device.bit, 7)

    def test_vco_calibration_does_not_reenter_itself_while_restoring_divider(self):
        radio = Radio(
            CalibrationDevice(),
            RadioConfig(xtal_frequency=50_000_000, reference_divider=False),
        )
        writes = []
        radio.write_frequency_base = lambda do_calibration=True: writes.append(
            do_calibration
        )

        self.assertTrue(radio.vco_calibration())

        self.assertEqual(writes, [False, False])

    def test_unspecified_reference_divider_is_read_from_the_device(self):
        device = ReferenceDividerDevice()
        radio = Radio(device, RadioConfig())

        radio._configure_reference_divider()

        self.assertTrue(radio.reference_divider)
        self.assertEqual(device.writes, [])

    def test_init_stops_when_frequency_calibration_fails(self):
        radio = Radio(InitDevice())
        calls = []
        radio.validate = lambda: True
        radio._configure_reference_divider = lambda: calls.append("divider")
        radio.set_xtal_frequency = lambda value: calls.append("xtal")
        radio.write_if_offsets = lambda: calls.append("offsets")
        radio.write_frequency_offset = lambda: calls.append("frequency_offset")
        radio.write_channel_number = lambda: calls.append("channel")
        radio.write_channel_space = lambda: calls.append("space")
        radio.write_datarate_me = lambda: calls.append("datarate")
        radio.write_frequency_deviation_me = lambda: calls.append("deviation")
        radio.write_channel_bandwidth_me = lambda: calls.append("bandwidth")
        radio.write_modulation_type = lambda: calls.append("modulation")
        radio.write_frequency_base = lambda: False

        self.assertFalse(radio.init_device())
        self.assertNotIn("frequency", calls)

    def test_failed_vco_calibration_restores_normal_vco_configuration(self):
        device = FailedCalibrationDevice()
        radio = Radio(device)

        self.assertFalse(radio.vco_calibration())

        self.assertIn(("write", (0xA1, 0x19)), device.calls)
        self.assertIn(("write", (0xA1, 0x11)), device.calls)
        self.assertEqual(device.calls[-1], ("write", (0xA1, 0x11)))

    def test_rssi_threshold_has_raw_and_dbm_accessors(self):
        device = RssiDevice()
        radio = Radio(device)

        self.assertEqual(radio.get_rssi_threshold_dbm(), -112)
        radio.set_rssi_threshold_dbm(-120)

        self.assertEqual(radio.get_rssi_threshold(), 0x14)
        with self.assertRaises(ValueError):
            radio.set_rssi_threshold(0x100)

    def test_last_packet_rssi_has_raw_and_dbm_accessors(self):
        radio = Radio(RssiDevice())

        self.assertEqual(radio.get_last_packet_rssi(), 0x52)
        self.assertEqual(radio.get_last_packet_rssi_dbm(), -89)

    def test_pa_level_is_written_to_the_slot_selected_by_its_index(self):
        device = RssiDevice()
        radio = Radio(device)

        self.assertTrue(radio.set_pa_level_dbm(0, 11.6))
        self.assertEqual(device.registers[Spirit1Registers.PA_POWER_1], 0x01)
        self.assertNotIn(Spirit1Registers.PA_POWER_7, device.registers)

        self.assertTrue(radio.set_pa_level_dbm(7, 11.6))
        self.assertEqual(device.registers[Spirit1Registers.PA_POWER_8], 0x01)

    def test_carrier_sense_and_rssi_filter_settings_preserve_each_other(self):
        device = RssiDevice()
        radio = Radio(device)

        radio.set_carrier_sense_mode(CarrierSenseMode.DYNAMIC_12_DB)
        self.assertEqual(radio.get_carrier_sense_mode(), CarrierSenseMode.DYNAMIC_12_DB)
        self.assertEqual(radio.get_rssi_filter_gain(), 0xE)

        radio.set_rssi_filter_gain(0x4)
        self.assertEqual(radio.get_rssi_filter_gain(), 0x4)
        self.assertEqual(radio.get_carrier_sense_mode(), CarrierSenseMode.DYNAMIC_12_DB)
