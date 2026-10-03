import asyncio
import unittest
from unittest.mock import MagicMock, patch

from spirit1.basic_packet import (
    BasicPacket,
    BasicPacketConfig,
    BasicPacketFilter,
    BasicPacketMessage,
)
from spirit1.enums import CrcMode, Spirit1Commands
from spirit1.formatting import (
    basic_packet_to_dict,
    format_basic_packet,
    format_basic_packet_one_line,
    to_dict,
)
from spirit1.irq import SpiritIrq
from spirit1.packet_config import PacketConfig
from spirit1.raw_basic_packet import RawBasicPacket
from spirit1.receiver import ReceivedMessage
from spirit1.registers import Spirit1Registers


class PacketDevice:
    def __init__(self):
        self.writes = []

    def set_register_bit(self, *values):
        self.writes.append(("bit", values))

    def read_register(self, register):
        return 0x00

    def read_register_block(self, register, length):
        values = {
            Spirit1Registers.RX_ADDRESS_1: bytearray([0x24, 0x42]),
            Spirit1Registers.RX_CTRL_FIELD_1: bytearray([0xA1, 0xB2]),
            Spirit1Registers.CRC_FIELD_1: bytearray([0x12, 0x34]),
        }
        return values.get(register, bytearray(length))

    def write_registers(self, register, *values):
        self.writes.append(("write", register, values))

    def flush_tx_fifo(self):
        self.writes.append(("flush_tx_fifo",))
        return True

    def write_linear_fifo(self, payload):
        self.writes.append(("write_linear_fifo", bytes(payload)))

    def start_tx(self):
        self.writes.append(("start_tx",))
        return True

    def send_command(self, command):
        self.writes.append(("command", command))

    def sabort(self):
        self.writes.append(("abort",))
        return True

    def linear_fifo_tx_size(self):
        return 0


class TransmitIrq:
    def __init__(self):
        self.status_reads = 0

    def get_status(self):
        self.status_reads += 1
        return 0 if self.status_reads == 1 else 1 << 2


class RawSource:
    async def receive(self):
        yield ReceivedMessage(bytearray([0x01, 0x02]))


class BasicPacketTests(unittest.TestCase):
    def test_message_formats_empty_payload_safely(self):
        message = BasicPacketMessage(payload=b"")

        self.assertEqual(
            repr(message),
            "BasicPacketMessage(payload=b'', destination_address=None, control_data=b'', "
            "crc=None, raw=None)",
        )
        self.assertIn("Payload: \n", format_basic_packet(message))
        self.assertEqual(format_basic_packet_one_line(message), "")

    def test_packet_dictionary_is_json_friendly(self):
        message = BasicPacketMessage(
            payload=b"\x01\x02",
            destination_address=0x42,
            control_data=b"\xa0",
            crc=b"\x10",
        )

        self.assertEqual(
            basic_packet_to_dict(message),
            {
                "destination_address": 0x42,
                "control_data": [0xA0],
                "payload": [0x01, 0x02],
                "crc": [0x10],
                "crc_valid": None,
                "rssi": None,
                "sqi": None,
                "pqi": None,
                "agc_word": None,
            },
        )
        self.assertEqual(to_dict(message)["payload"], [0x01, 0x02])

    def test_config_reports_invalid_values_without_device_access(self):
        config = BasicPacketConfig(
            packet=PacketConfig(preamble_length=0, sync_words=(), length_width=0),
            control_length=5,
        )

        self.assertEqual(len(config.validate()), 4)

    def test_apply_writes_the_configured_packet_registers(self):
        device = PacketDevice()
        config = BasicPacketConfig(
            packet=PacketConfig(
                preamble_length=5,
                sync_words=(0x5A, 0x47),
                crc_mode=CrcMode.CRC_MODE_1021,
            ),
            control_length=2,
            address_field=True,
        )

        self.assertTrue(BasicPacket(device, config).apply())

        self.assertEqual(device.writes[-2][2], (0x0A, 0x0F, 0x23, 0x60))
        self.assertEqual(device.writes[-1][2], (0x47, 0x5A))

    def test_apply_uses_length_width_for_variable_packets(self):
        device = PacketDevice()
        config = BasicPacketConfig(
            packet=PacketConfig(length_width=7, fixed_packet_length=100)
        )

        self.assertTrue(BasicPacket(device, config).apply())

        self.assertIn(
            ("write", Spirit1Registers.PKTCTRL_4, (0x00, 0x06, 0x01, 0x00)),
            device.writes,
        )
        self.assertNotIn(
            ("write", Spirit1Registers.PKTLEN_1, (0x00, 0x64)), device.writes
        )

    def test_fixed_packet_length_is_payload_length(self):
        device = PacketDevice()
        packet = BasicPacket(
            device,
            BasicPacketConfig(
                packet=PacketConfig(fixed_length=True, fixed_packet_length=3),
                address_field=True,
                control_length=2,
            ),
        )

        self.assertTrue(packet.apply())
        self.assertIn(("write", Spirit1Registers.PKTLEN_1, (0x00, 0x06)), device.writes)
        with self.assertRaisesRegex(ValueError, "must match fixed_packet_length"):
            packet.transmit(
                BasicPacketMessage(
                    b"too long",
                    destination_address=0x42,
                    control_data=b"\x00\x00",
                )
            )

    def test_apply_disables_automatic_filtering_by_default(self):
        device = PacketDevice()

        self.assertTrue(BasicPacket(device, BasicPacketConfig()).apply())

        self.assertIn(
            ("write", Spirit1Registers.PCKT_FLT_OPTIONS, (0x00,)), device.writes
        )
        self.assertIn(("bit", (Spirit1Registers.PROTOCOL_1, 0, False)), device.writes)

    def test_raw_basic_packet_preserves_basic_header_bytes_in_payload(self):
        device = PacketDevice()
        packet = RawBasicPacket(
            device,
            PacketConfig(
                preamble_length=5,
                sync_words=(0x5A, 0x47, 0x52, 0x50),
                length_width=7,
            ),
        )

        self.assertTrue(packet.apply())
        self.assertIn(
            ("write", Spirit1Registers.PKTCTRL_4, (0x00, 0x06, 0x27, 0x00)),
            device.writes,
        )
        self.assertFalse(hasattr(packet, "transmit"))

    def test_raw_basic_packet_yields_received_messages_unchanged(self):
        packet = RawBasicPacket(spirit=None)
        message = ReceivedMessage(bytearray(b"\x01\xbf\x00\x13\x00\x01"))

        class Source:
            async def receive(self):
                yield message

        async def collect():
            return [received async for received in packet.receive(Source())]

        self.assertEqual(asyncio.run(collect()), [message])

    def test_apply_programs_enabled_crc_and_destination_filtering(self):
        device = PacketDevice()
        config = BasicPacketConfig(
            packet=PacketConfig(crc_mode=CrcMode.CRC_MODE_1021),
            address_field=True,
            packet_filter=BasicPacketFilter(enabled=True, destination=0x42),
        )

        self.assertTrue(BasicPacket(device, config).apply())

        self.assertIn(
            ("write", Spirit1Registers.PCKT_FLT_GOALS_0, (0x42,)), device.writes
        )
        self.assertIn(
            ("write", Spirit1Registers.PCKT_FLT_OPTIONS, (0x09,)), device.writes
        )
        self.assertIn(("bit", (Spirit1Registers.PROTOCOL_1, 0, True)), device.writes)

    def test_apply_programs_exact_control_filtering(self):
        device = PacketDevice()
        config = BasicPacketConfig(
            control_length=2,
            packet_filter=BasicPacketFilter(
                enabled=True, crc=False, control=b"\xa1\xb2"
            ),
        )

        self.assertTrue(BasicPacket(device, config).apply())

        self.assertIn(("write", 0x44, (0xFF, 0xFF)), device.writes)
        self.assertIn(("write", 0x48, (0xA1, 0xB2)), device.writes)
        self.assertIn(
            ("write", Spirit1Registers.PCKT_FLT_OPTIONS, (0x20,)), device.writes
        )

    def test_filter_configuration_is_validated_against_packet_fields(self):
        config = BasicPacketConfig(
            packet_filter=BasicPacketFilter(enabled=True, destination=0x42)
        )

        self.assertFalse(BasicPacket(PacketDevice(), config).apply())

    def test_decode_returns_a_basic_packet_message_with_raw_metadata(self):
        device = PacketDevice()
        config = BasicPacketConfig(
            address_field=True,
            control_length=2,
            packet=PacketConfig(crc_mode=CrcMode.CRC_MODE_1021),
        )
        raw = ReceivedMessage(
            bytearray([0x10, 0x20]),
            crc_valid=True,
            rssi=99,
            sqi=10,
            pqi=4,
            agc_word=3,
            source_address=0x24,
            destination_address=0x42,
            control_data=b"\x00\x00\xa1\xb2",
            crc=b"\x34\x12\x00",
        )

        message = BasicPacket(device, config).decode(raw)

        self.assertEqual(message.payload, b"\x10\x20")
        self.assertEqual(message.destination_address, 0x42)
        self.assertEqual(message.control_data, b"\xa1\xb2")
        self.assertEqual(message.crc, b"\x34\x12")
        self.assertTrue(message.crc_valid)
        self.assertIs(message.raw, raw)
        self.assertEqual(message.rssi, 99)

    def test_receive_converts_a_raw_stream_to_basic_packet_messages(self):
        packet = BasicPacket(spirit=None)

        async def collect_payloads():
            return [message.payload async for message in packet.receive(RawSource())]

        self.assertEqual(asyncio.run(collect_payloads()), [b"\x01\x02"])

    def test_transmit_sets_total_packet_length_for_variable_packets(self):
        device = PacketDevice()
        packet = BasicPacket(
            device, BasicPacketConfig(address_field=True, control_length=4)
        )

        self.assertTrue(
            packet.transmit(
                BasicPacketMessage(
                    payload=b"\x04",
                    destination_address=0x00,
                    control_data=b"\xc6\x01\x00\x00",
                )
            )
        )

        self.assertIn(
            ("write", Spirit1Registers.PKTLEN_1, (0x00, 0x06)),
            device.writes,
        )
        self.assertIn(
            ("write", Spirit1Registers.PCKT_FLT_GOALS_3, (0x00,)),
            device.writes,
        )
        self.assertIn(
            ("write", Spirit1Registers.TX_CTRL_3, (0x00, 0x00, 0x01, 0xC6)),
            device.writes,
        )
        self.assertNotIn(
            ("write", Spirit1Registers.PCKT_FLT_GOALS_0, (0x00,)),
            device.writes,
        )

    def test_transmit_can_wait_for_the_tx_data_sent_irq(self):
        device = PacketDevice()
        irq = TransmitIrq()
        packet = BasicPacket(device, BasicPacketConfig())

        self.assertTrue(packet.transmit(BasicPacketMessage(payload=b"test"), irq=irq))
        self.assertEqual(irq.status_reads, 2)


class TransmitCompletionTests(unittest.TestCase):
    def setUp(self):
        self.device = PacketDevice()
        self.device.start_tx = MagicMock(side_effect=AssertionError("must not poll TX state"))
        self.packet = BasicPacket(self.device, BasicPacketConfig())
        self.message = BasicPacketMessage(payload=b"\x03")

    def test_short_packet_succeeds_without_observing_tx_state(self):
        irq = MagicMock()
        irq.get_status.side_effect = [0, SpiritIrq.TX_DATA_SENT.value]
        self.assertTrue(self.packet.transmit(self.message, irq=irq))
        self.assertIn(("command", Spirit1Commands.TX), self.device.writes)
        self.assertNotIn(("abort",), self.device.writes)

    def test_stale_completion_is_not_success_and_timeout_aborts(self):
        irq = MagicMock()
        irq.get_status.side_effect = [SpiritIrq.TX_DATA_SENT.value, 0]
        with patch("spirit1.basic_packet.time.monotonic", side_effect=[0, 1]):
            self.assertFalse(self.packet.transmit(self.message, irq=irq))
        self.assertIn(("abort",), self.device.writes)

    def test_fifo_error_aborts_even_if_completion_is_also_set(self):
        irq = MagicMock()
        irq.get_status.side_effect = [0, SpiritIrq.TX_FIFO_ERROR.value | SpiritIrq.TX_DATA_SENT.value]
        self.assertFalse(self.packet.transmit(self.message, irq=irq))
        self.assertIn(("abort",), self.device.writes)

    def test_completion_at_deadline_is_checked_before_timeout(self):
        irq = MagicMock()
        irq.get_status.side_effect = [0, 0, SpiritIrq.TX_DATA_SENT.value]
        with patch("spirit1.basic_packet.time.monotonic", side_effect=[0, 0.995]), \
                patch("spirit1.basic_packet.time.sleep"):
            self.assertTrue(self.packet.transmit(self.message, irq=irq))
