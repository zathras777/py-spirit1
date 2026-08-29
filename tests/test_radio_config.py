import unittest

from spirit1 import ModulationConfig, RadioConfig
from spirit1.enums import Spirit1ModulationType
from spirit1.radio import Radio


class RadioConfigTests(unittest.TestCase):
    def test_modulation_config_composes_and_decodes_its_registers(self):
        config = ModulationConfig(
            Spirit1ModulationType.GFSK,
            datarate_exponent=6,
            datarate_mantissa=0x83,
            cw=True,
            bt_sel=True,
        )

        self.assertEqual(config.mod0_value, 0xD6)
        self.assertEqual(config.mod1_value, 0x83)
        self.assertEqual(ModulationConfig.from_registers(0xD6, 0x83), config)
        with self.assertRaises(ValueError):
            _ = ModulationConfig(
                Spirit1ModulationType.FSK, datarate_exponent=16
            ).mod0_value

    def test_defaults_are_valid_and_serializable(self):
        config = RadioConfig()

        self.assertEqual(config.validate(), [])
        self.assertEqual(config.as_dict()["base_frequency"], 868_000_000)
        self.assertEqual(
            config.as_dict()["modulation_config"],
            {
                "mod1_value": 0x83,
                "mod0_value": 0x10,
                "cw": False,
                "bt_sel": False,
                "modulation_type": int(Spirit1ModulationType.GFSK),
                "datarate_mantissa": 0x83,
                "datarate_exponent": 0,
            },
        )

    def test_invalid_values_are_reported_before_hardware_access(self):
        config = RadioConfig(
            base_frequency=600_000_000,
            datarate=0,
            freq_deviation=-1,
            bandwidth=0,
        )

        self.assertEqual(len(config.validate()), 4)

    def test_none_datarate_selects_exact_modulation_mode(self):
        config = RadioConfig(datarate=None)

        self.assertEqual(config.validate(), [])
        self.assertIsNone(config.as_dict()["datarate"])

    def test_radio_uses_the_supplied_config_without_device_access(self):
        config = RadioConfig(
            base_frequency=433_920_000,
            datarate=38_400,
            modulation_config=ModulationConfig(
                modulation_type=Spirit1ModulationType.FSK
            ),
        )
        radio = Radio(spirit=None, config=config)

        self.assertIs(radio.config, config)
        self.assertEqual(radio.frequency_base.frequency, 433_920_000)
        self.assertEqual(radio.get_settings()["datarate"], 38_400)
