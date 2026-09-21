import unittest

from spirit1.monitor import (
    build_parser,
    configuration_lines,
    format_message,
    message_record,
    packet_config,
    parse_monitor_args,
    parse_sync_words,
    radio_config,
    validate_args,
)
from spirit1.receiver import ReceivedMessage


class MonitorTests(unittest.TestCase):
    def test_sync_parser_accepts_common_hex_separators(self):
        self.assertEqual(parse_sync_words("5a:47-52 50"), (0x5A, 0x47, 0x52, 0x50))

    def test_sync_parser_rejects_partial_or_too_long_words(self):
        with self.assertRaisesRegex(Exception, "whole bytes"):
            parse_sync_words("abc")
        with self.assertRaisesRegex(Exception, "one to four"):
            parse_sync_words("0102030405")

    def test_default_configuration_is_raw_capture_profile(self):
        parser = build_parser()
        args = parse_monitor_args(parser, [])
        validate_args(parser, args)

        radio = radio_config(args)
        packet = packet_config(args)

        self.assertEqual(radio.xtal_frequency, 50_000_000)
        self.assertEqual(radio.base_frequency, 868_200_000)
        self.assertIsNone(radio.datarate)
        self.assertEqual(radio.modulation_config.datarate_exponent, 0x0B)
        self.assertEqual(radio.modulation_config.datarate_mantissa, 0x06)
        self.assertTrue(radio.modulation_config.bt_sel)
        self.assertEqual(packet.sync_words, (0x5A, 0x47, 0x52, 0x50))
        self.assertEqual(packet.preamble_length, 4)
        self.assertFalse(packet.fixed_length)
        self.assertEqual(packet.length_width, 7)

    def test_fixed_packet_length_selects_fixed_mode(self):
        parser = build_parser()
        args = parse_monitor_args(parser, ["--fixed-packet-length", "12"])
        validate_args(parser, args)

        config = packet_config(args)
        self.assertTrue(config.fixed_length)
        self.assertEqual(config.fixed_packet_length, 12)

    def test_configuration_lines_describe_the_listened_for_profile(self):
        args = parse_monitor_args(
            build_parser(),
            [
                "--frequency",
                "869000000",
                "--no-fec",
                "--sqi-threshold",
                "2",
                "--pqi-threshold",
                "8",
            ],
        )

        lines = configuration_lines(args)

        self.assertTrue(
            any("frequency" in line and "869000000 Hz" in line for line in lines)
        )
        self.assertTrue(any("FEC" in line and "off" in line for line in lines))
        self.assertTrue(
            any("RSSI threshold" in line and "-124 dBm" in line for line in lines)
        )
        self.assertTrue(any("SQI threshold" in line and "2" in line for line in lines))
        self.assertTrue(any("PQI threshold" in line and "8" in line for line in lines))
        self.assertIn("q / Esc: quit", lines)

    def test_message_record_preserves_raw_payload_and_crc_only(self):
        message = ReceivedMessage(
            payload=bytearray(b"\x01\xbf\x00"),
            crc_valid=True,
            rssi=172,
            sqi=32,
            pqi=17,
            agc_word=7,
            destination_address=1,
            source_address=2,
            control_data=b"\x10\x20",
            crc=b"\xaa\xbb\xcc",
        )

        record = message_record(message)

        self.assertEqual(record["payload"], "01bf00")
        self.assertEqual(record["crc"], "aabbcc")
        self.assertNotIn("packet_status", record)
        self.assertIn("payload=01bf00", format_message(record))
        self.assertIn("crc_valid", format_message(record))

    def test_invalid_crc_is_prominent_in_the_compact_display(self):
        record = message_record(
            ReceivedMessage(payload=bytearray(b"\x01"), crc_valid=False)
        )

        self.assertIn("*invalid crc*", format_message(record))
