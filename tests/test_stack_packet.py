import asyncio
import unittest

from spirit1.enums import CrcMode
from spirit1.irq import SpiritIrq
from spirit1.packet_config import PacketConfig
from spirit1.receiver import ReceivedMessage
from spirit1.stack_packet import (
    ExperimentalStackPacketWarning,
    StackPacket,
    StackPacketConfig,
)


class StackDevice:
    def __init__(self):
        self.calls = []

    def set_register_bit(self, *values):
        self.calls.append(("bit", values))

    def read_register(self, register):
        return 0

    def write_registers(self, register, *values):
        self.calls.append(("write", register, values))

    def update_register(self, register, mask, value):
        self.calls.append(("update", register, mask, value))

    def send_command(self, command):
        self.calls.append(("command", command))

    def flush_tx_fifo(self):
        self.calls.append(("flush_tx_fifo",))
        return True

    def write_linear_fifo(self, payload):
        self.calls.append(("write_linear_fifo", bytes(payload)))

    def start_tx(self):
        self.calls.append(("start_tx",))
        return True

    def linear_fifo_tx_size(self):
        return 0


class RawSource:
    async def receive(self):
        yield ReceivedMessage(bytearray([0x01]))


class SuccessfulIrq:
    def get_status(self):
        return SpiritIrq.TX_DATA_SENT.value


class StackPacketTests(unittest.TestCase):
    def test_apply_selects_stack_format_and_warns(self):
        device = StackDevice()
        packet = StackPacket(
            device,
            StackPacketConfig(
                packet=PacketConfig(
                    preamble_length=5,
                    sync_words=(0x5A, 0x47),
                    length_width=8,
                    crc_mode=CrcMode.CRC_MODE_1021,
                ),
                control_length=2,
                no_ack=True,
            ),
        )

        with self.assertWarns(ExperimentalStackPacketWarning):
            self.assertTrue(packet.apply())

        self.assertEqual(device.calls[2][2], (0x12, 0xC7, 0x23, 0x60))
        self.assertEqual(device.calls[-2], ("bit", (0x50, 3, True)))
        self.assertEqual(device.calls[-1], ("bit", (0x50, 2, False)))

    def test_apply_configures_fixed_length_retries_and_sequence(self):
        device = StackDevice()
        packet = StackPacket(
            device,
            StackPacketConfig(
                packet=PacketConfig(fixed_length=True, fixed_packet_length=10),
                control_length=2,
                max_retransmissions=3,
                sequence_number=2,
            ),
        )

        with self.assertWarns(ExperimentalStackPacketWarning):
            self.assertTrue(packet.apply())

        self.assertIn(
            ("write", 0x34, (0x00, 0x0E)),
            device.calls,
        )
        self.assertIn(("update", 0x50, 0xFC, 2), device.calls)
        self.assertIn(("update", 0x52, 0x0F, 0x30), device.calls)

    def test_reset_sequence_reloads_the_configured_value(self):
        device = StackDevice()
        packet = StackPacket(device)

        packet.reset_sequence(3)

        self.assertIn(("update", 0x50, 0xFC, 3), device.calls)
        self.assertEqual(device.calls[-1][0], "command")

    def test_transmit_writes_both_addresses_and_waits_for_ack_irq(self):
        device = StackDevice()
        packet = StackPacket(device, StackPacketConfig(control_length=2))
        message = packet.decode(
            ReceivedMessage(
                payload=bytearray([0x10]),
                source_address=0x24,
                destination_address=0x42,
                control_data=b"\x00\x00\xa1\xb2",
            )
        )

        self.assertTrue(packet.transmit(message, irq=SuccessfulIrq()))

        self.assertIn(("write", 0x4B, (0x42,)), device.calls)
        self.assertIn(("write", 0x4E, (0x24,)), device.calls)
        self.assertIn(("write", 0x6A, (0xB2, 0xA1)), device.calls)
        self.assertIn(("write", 0x34, (0x00, 0x05)), device.calls)
        self.assertIn(("write_linear_fifo", b"\x10"), device.calls)

    def test_receive_converts_a_raw_stream_to_stack_messages(self):
        packet = StackPacket(None)

        async def collect_payloads():
            return [message.payload async for message in packet.receive(RawSource())]

        self.assertEqual(asyncio.run(collect_payloads()), [b"\x01"])

    def test_decode_uses_the_received_snapshot(self):
        raw = ReceivedMessage(
            payload=bytearray([0x10]),
            source_address=0x24,
            destination_address=0x42,
            control_data=b"\x00\x00\xa1\xb2",
            crc=b"\x34\x12\x00",
        )
        packet = StackPacket(
            None,
            StackPacketConfig(
                control_length=2,
                packet=PacketConfig(crc_mode=CrcMode.CRC_MODE_1021),
            ),
        )

        message = packet.decode(raw)

        self.assertEqual(message.source_address, 0x24)
        self.assertEqual(message.destination_address, 0x42)
        self.assertEqual(message.control_data, b"\xa1\xb2")
        self.assertEqual(message.crc, b"\x34\x12")
