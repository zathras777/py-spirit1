import asyncio
import threading
import unittest

from spirit1.basic_packet import BasicPacket, BasicPacketMessage
from spirit1.receiver import ReceivedMessage, Receiver
from spirit1.session import PacketSession, RadioSession


class SessionReceiver:
    def __init__(self):
        self.started = asyncio.Event()
        self.stopped = asyncio.Event()
        self.allow_frame = asyncio.Event()
        self.should_run = False
        self.stop_calls = 0

    def stop(self):
        self.stop_calls += 1
        self.should_run = False

    async def receive(self):
        self.should_run = True
        self.started.set()
        try:
            while self.should_run:
                await self.allow_frame.wait()
                self.allow_frame.clear()
                if self.should_run:
                    yield ReceivedMessage(bytearray([0x42]))
        finally:
            self.stopped.set()


class SessionPacket(BasicPacket):
    def __init__(self, receiver):
        super().__init__(None)
        self.receiver = receiver
        self.calls = []

    def transmit(self, message, timeout, irq):
        self.calls.append((message, timeout, irq, self.receiver.stop_calls))
        return True


class RadioSessionTests(unittest.TestCase):
    def test_transmit_arms_rx_in_worker_before_returning(self):
        class TrackingReceiver(Receiver):
            def __init__(self):
                self.should_run = True
                self.arm_thread = None

            def arm_after_transmit(self):
                self.arm_thread = threading.get_ident()

            def stop(self):
                self.should_run = False

            async def receive(self):
                self.should_run = True
                while self.should_run:
                    await asyncio.sleep(0.01)
                    if False:
                        yield ReceivedMessage()

        async def run():
            receiver = TrackingReceiver()
            session = RadioSession(None, object(), receiver=receiver)
            loop_thread = threading.get_ident()
            self.assertTrue(await session.transmit_with(
                lambda message, timeout, irq: True, object()))
            arm_thread = receiver.arm_thread
            await session.close()
            return arm_thread, loop_thread

        arm_thread, loop_thread = asyncio.run(run())
        self.assertIsNotNone(arm_thread)
        self.assertNotEqual(arm_thread, loop_thread)

    def test_receive_buffers_raw_frames(self):
        async def run():
            receiver = SessionReceiver()
            session = RadioSession(None, object(), receiver=receiver)
            await session.start()
            await receiver.started.wait()
            receiver.allow_frame.set()
            stream = session.receive()
            frame = await stream.__anext__()
            await stream.aclose()
            await session.close()
            return frame

        frame = asyncio.run(run())
        self.assertEqual(frame.payload, bytearray([0x42]))

    def test_transmit_pauses_and_restarts_receiver(self):
        async def run():
            receiver = SessionReceiver()
            irq = object()
            session = RadioSession(None, irq, receiver=receiver)
            await session.start()
            await receiver.started.wait()
            packet = SessionPacket(receiver)
            self.assertTrue(
                await session.transmit(packet, BasicPacketMessage(b""), timeout=0.2)
            )
            await asyncio.sleep(0)
            running_again = receiver.should_run
            await session.close()
            return packet.calls, running_again, irq

        calls, running_again, irq = asyncio.run(run())
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][1], 0.2)
        self.assertIs(calls[0][2], irq)
        self.assertEqual(calls[0][3], 1)
        self.assertTrue(running_again)

    def test_transmit_starts_receiver_when_it_was_not_already_running(self):
        async def run():
            receiver = SessionReceiver()
            packet = SessionPacket(receiver)
            session = RadioSession(None, object(), receiver=receiver)
            self.assertTrue(
                await session.transmit(packet, BasicPacketMessage(b""), timeout=0.2)
            )
            running = receiver.should_run
            await session.close()
            return packet.calls, running

        calls, running = asyncio.run(run())
        self.assertEqual(calls[0][3], 0)
        self.assertTrue(running)

    def test_pause_and_resume_control_the_receiver(self):
        async def run():
            receiver = SessionReceiver()
            session = RadioSession(None, object(), receiver=receiver)
            await session.start()
            await receiver.started.wait()
            await session.pause()
            await receiver.stopped.wait()
            paused = session.is_paused, receiver.should_run
            await session.resume()
            await asyncio.sleep(0)
            resumed = session.is_paused, receiver.should_run
            await session.close()
            return paused, resumed

        paused, resumed = asyncio.run(run())
        self.assertEqual(paused, (True, False))
        self.assertEqual(resumed, (False, True))

    def test_transmit_does_not_resume_a_deliberately_paused_session(self):
        async def run():
            receiver = SessionReceiver()
            packet = SessionPacket(receiver)
            session = RadioSession(None, object(), receiver=receiver)
            await session.start()
            await receiver.started.wait()
            await session.pause()
            self.assertTrue(await session.transmit(packet, BasicPacketMessage(b"")))
            result = session.is_paused, receiver.should_run
            await session.close()
            return result

        self.assertEqual(asyncio.run(run()), (True, False))

    def test_packet_session_binds_decode_and_transmit_to_one_packet_type(self):
        async def run():
            receiver = SessionReceiver()
            packet = SessionPacket(receiver)
            session = PacketSession(packet, object(), receiver=receiver)
            await session.start()
            await receiver.started.wait()
            receiver.allow_frame.set()
            stream = session.receive()
            message = await stream.__anext__()
            self.assertTrue(await session.transmit(BasicPacketMessage(b"reply")))
            await stream.aclose()
            await session.close()
            return message, packet.calls

        message, calls = asyncio.run(run())
        self.assertEqual(message.payload, b"B")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0][0].payload, b"reply")

    def test_rejects_an_unbounded_queue(self):
        with self.assertRaises(ValueError):
            RadioSession(None, object(), max_pending_frames=0)

    def test_close_wakes_a_consumer_waiting_for_a_frame(self):
        async def run():
            receiver = SessionReceiver()
            session = RadioSession(None, object(), receiver=receiver)
            stream = session.receive()
            waiting_for_frame = asyncio.create_task(stream.__anext__())
            await receiver.started.wait()
            await session.close()
            with self.assertRaises(StopAsyncIteration):
                await waiting_for_frame

        asyncio.run(run())
