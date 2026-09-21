import unittest

from spirit1.diagnostics import dump_configuration, format_configuration
from spirit1.registers import Spirit1Registers


class ConfigurationDevice:
    def read_register(self, register):
        return register.value


class DiagnosticsTests(unittest.TestCase):
    def test_configuration_dump_lists_known_registers_with_context(self):
        output = dump_configuration(ConfigurationDevice())

        self.assertTrue(output.startswith("SPIRIT1 register dump:"))
        self.assertIn("0x01 ANA_FUNC_CONF", output)
        self.assertIn("0xB4 XO_RCO_TEST", output)
        self.assertIn("0xC8 RSSI_LEVEL", output)
        self.assertIn("last packet RSSI", output)
        self.assertIn("automatic packet filtering=on", output)
        self.assertIn("IRQ status not read", output)

    def test_configuration_dump_can_include_read_clear_irq_status(self):
        output = dump_configuration(ConfigurationDevice(), include_irq_status=True)

        self.assertIn("0xFA IRQ_STATUS_3", output)
        self.assertNotIn("IRQ status not read", output)

    def test_format_configuration_uses_supplied_values_without_a_device(self):
        output = format_configuration(
            {
                Spirit1Registers.RSSI_TH: 0x0C,
                0x36: 0x5A,
                0xFE: 0x12,
            }
        )

        self.assertIn("Values were supplied by the caller", output)
        self.assertIn("0x22 RSSI_TH", output)
        self.assertIn("carrier-sense threshold -124.0 dBm", output)
        self.assertIn("0x36 SYNC_4", output)
        self.assertIn("0xFE UNKNOWN", output)

    def test_format_configuration_rejects_invalid_register_values(self):
        with self.assertRaises(ValueError):
            format_configuration({0x22: 0x100})

    def test_format_configuration_decodes_zero_based_preamble_length(self):
        output = format_configuration({Spirit1Registers.PKTCTRL_2: 0x23})

        self.assertIn("preamble bytes=5", output)
        self.assertIn("sync bytes=2", output)
        self.assertIn("variable length", output)
