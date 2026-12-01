"""Coordinated half-duplex SPIRIT1 receive and transmit sessions."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncGenerator
from typing import Callable, Generic, Protocol, TypeVar, overload

from .basic_packet import BasicPacket, BasicPacketMessage
from .device import Spirit1Device
from .irq import IRQ
from .receiver import ReceivedMessage, Receiver
from .stack_packet import StackPacket, StackPacketMessage

logger = logging.getLogger(__name__)


MessageT = TypeVar("MessageT")


class PacketCodec(Protocol[MessageT]):
    """Packet-format operations required by :class:`PacketSession`."""

    spirit: Spirit1Device

    def decode(self, raw_message: ReceivedMessage) -> MessageT:
        """Decode one protocol-neutral received frame."""
        ...

    def transmit(self, message: MessageT, timeout: float, irq: IRQ) -> bool:
        """Synchronously transmit one encoded message."""
        ...


class RadioSession:
    """Own a single SPIRIT1's half-duplex RX/TX lifecycle.

    Frames received by ``receiver`` are collected by one background task and
    exposed through :meth:`receive`.  :meth:`transmit` pauses that task,
    performs the transmission, then restores RX.  This prevents a receiver
    and a transmitter from concurrently reading IRQ status or changing radio
    state.

    The frame queue is deliberately bounded.  ``dropped_frames`` records
    frames discarded because an application did not consume them quickly
    enough; silently accumulating an unbounded list would eventually exhaust
    memory and conceal that backpressure problem.
    """

    def __init__(
        self,
        spirit: Spirit1Device,
        irq: IRQ,
        *,
        poll_interval: float = 0.01,
        ignore_invalid_crc: bool = True,
        max_pending_frames: int = 100,
        receiver: Receiver | None = None,
    ) -> None:
        if max_pending_frames < 1:
            raise ValueError("max_pending_frames must be at least one")
        self.spirit: Spirit1Device = spirit
        self.irq: IRQ = irq
        self.receiver: Receiver = receiver or Receiver(
            spirit,
            irq,
            poll_interval=poll_interval,
            ignore_invalid_crc=ignore_invalid_crc,
        )
        self._frames: asyncio.Queue[ReceivedMessage] = asyncio.Queue(
            maxsize=max_pending_frames
        )
        self._state_lock: asyncio.Lock = asyncio.Lock()
        self._receiver_task: asyncio.Task[None] | None = None
        self._paused: bool = False
        self._closed: bool = False
        self._closed_event: asyncio.Event = asyncio.Event()
        self.dropped_frames: int = 0
        self.receiver_error: BaseException | None = None

    @property
    def pending_frames(self) -> int:
        """Number of complete raw frames waiting for the application."""
        return self._frames.qsize()

    @property
    def is_paused(self) -> bool:
        """Whether reception has been deliberately paused by the application."""
        return self._paused

    def set_persistent_rx(self, enabled: bool) -> None:
        """Configure whether SPIRIT1 automatically remains in RX after a frame.

        Set this before :meth:`start`; it is forwarded to the underlying raw
        receiver because it is a radio receive-mode setting, not a packet
        format setting.
        """
        self.receiver.set_persistent_rx(enabled)

    async def start(self) -> None:
        """Start the background receiver if it is not already running."""
        async with self._state_lock:
            self._ensure_open()
            if self._paused:
                return
            self._start_receiver()
            # Let the receiver perform its synchronous FIFO flush and RX
            # command before callers send a packet which expects a reply.
            await asyncio.sleep(0)

    async def pause(self) -> None:
        """Pause reception while retaining queued frames and configuration."""
        async with self._state_lock:
            self._ensure_open()
            self._paused = True
            await self._pause_receiver()

    async def resume(self) -> None:
        """Resume a paused receiver using its existing radio configuration."""
        async with self._state_lock:
            self._ensure_open()
            if not self._paused:
                return
            self._paused = False
            self._start_receiver()
            await asyncio.sleep(0)

    async def close(self) -> None:
        """Stop RX and permanently close this session.

        Any already queued frames remain available to a consumer which was
        already iterating :meth:`receive`; no new frames are accepted.
        """
        async with self._state_lock:
            if self._closed:
                return
            self._closed = True
            self._paused = True
            self._closed_event.set()
            await self._pause_receiver()

    async def receive(self) -> AsyncGenerator[ReceivedMessage, None]:
        """Yield protocol-neutral frames captured by the session.

        A session has one shared frame stream.  Multiple concurrent consumers
        divide frames between themselves, so applications should normally use
        a single consumer and fan out decoded messages if required.
        """
        await self.start()
        while True:
            frame = await self._next_frame()
            if frame is None:
                return
            yield frame

    @overload
    async def transmit(
        self,
        packet: BasicPacket,
        message: BasicPacketMessage,
        *,
        timeout: float = 1.0,
    ) -> bool: ...

    @overload
    async def transmit(
        self,
        packet: StackPacket,
        message: StackPacketMessage,
        *,
        timeout: float = 1.0,
    ) -> bool: ...

    async def transmit(
        self,
        packet: BasicPacket | StackPacket,
        message: BasicPacketMessage | StackPacketMessage,
        *,
        timeout: float = 1.0,
    ) -> bool:
        """Send a configured packet and restore RX before returning.

        ``packet`` must have been applied to this session's device.  The
        session IRQ should include the appropriate TX completion/error flags
        for the selected packet type.
        """
        if isinstance(packet, BasicPacket):
            if not isinstance(message, BasicPacketMessage):
                raise TypeError("BasicPacket requires a BasicPacketMessage")
            return await self.transmit_with(packet.transmit, message, timeout=timeout)
        if not isinstance(message, StackPacketMessage):
            raise TypeError("StackPacket requires a StackPacketMessage")
        return await self.transmit_with(packet.transmit, message, timeout=timeout)

    async def transmit_with(
        self,
        transmit: Callable[[MessageT, float, IRQ], bool],
        message: MessageT,
        *,
        timeout: float = 1.0,
    ) -> bool:
        """Run a synchronous packet transmitter while atomically pausing RX.

        This advanced form is useful to packet-codec adapters such as
        :class:`PacketSession`. Most applications should use the bound
        :meth:`PacketSession.transmit` method instead.
        """
        async with self._state_lock:
            self._ensure_open()
            if self._receiver_task is not None:
                await self._pause_receiver()
            try:
                # Packet transmitters are synchronous for compatibility with
                # the original API.  RX is paused before moving this work off
                # the event-loop thread, so no receiver SPI access can race it.
                return await self._transmit(transmit, message, timeout)
            finally:
                if not self._closed and not self._paused:
                    # A session is a half-duplex RX/TX owner.  Ensure RX is
                    # live even when this was its first operation, rather
                    # than leaving a caller to race a reply against a later
                    # call to receive().
                    self._start_receiver()
                    await asyncio.sleep(0)

    async def _transmit(
        self,
        transmit: Callable[[MessageT, float, IRQ], bool],
        message: MessageT,
        timeout: float,
    ) -> bool:
        """Run a synchronous packet transmitter while RX is paused."""
        def send_and_restore_rx() -> bool:
            sent = transmit(message, timeout, self.irq)
            if sent and isinstance(self.receiver, Receiver) and not self._paused:
                self.receiver.arm_after_transmit()
            return sent

        return await asyncio.to_thread(send_and_restore_rx)

    def _start_receiver(self) -> None:
        if self._receiver_task is None or self._receiver_task.done():
            self.receiver_error = None
            self._receiver_task = asyncio.create_task(self._pump_receiver())

    async def _pause_receiver(self) -> None:
        task = self._receiver_task
        if task is None:
            return
        self._receiver_task = None
        self.receiver.stop()
        _ = task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass

    async def _pump_receiver(self) -> None:
        try:
            async for frame in self.receiver.receive():
                try:
                    self._frames.put_nowait(frame)
                except asyncio.QueueFull:
                    self.dropped_frames += 1
                    logger.warning(
                        "Dropping received frame because the session queue is full"
                    )
        except asyncio.CancelledError:
            raise
        except Exception as error:
            self.receiver_error = error
            logger.exception("Radio session receiver stopped unexpectedly")

    async def _next_frame(self) -> ReceivedMessage | None:
        """Wait for a frame, while allowing :meth:`close` to wake consumers."""
        if self._closed and self._frames.empty():
            return None
        get_frame = asyncio.create_task(self._frames.get())
        wait_for_close = asyncio.create_task(self._closed_event.wait())
        tasks = (get_frame, wait_for_close)
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            if get_frame in done:
                return get_frame.result()
            # ``close`` may race a frame queued just before RX was paused.
            # Preserve the documented drain-before-close behaviour instead of
            # letting the close event win that race.
            if not self._frames.empty():
                return self._frames.get_nowait()
            return None
        finally:
            for task in tasks:
                if not task.done():
                    _ = task.cancel()
            _ = await asyncio.gather(*tasks, return_exceptions=True)

    def _ensure_open(self) -> None:
        if self._closed:
            raise RuntimeError("Radio session is closed")


class PacketSession(Generic[MessageT]):
    """A :class:`RadioSession` bound to one configured packet codec.

    This is the normal application-facing API: receive yields decoded packet
    messages and transmit accepts only a message.  ``raw_session`` remains
    available for capture and diagnostics which need :class:`ReceivedMessage`
    snapshots rather than decoded protocol messages.
    """

    def __init__(
        self,
        packet: PacketCodec[MessageT],
        irq: IRQ,
        *,
        poll_interval: float = 0.01,
        ignore_invalid_crc: bool = True,
        max_pending_frames: int = 100,
        receiver: Receiver | None = None,
    ) -> None:
        self.packet = packet
        self.raw_session = RadioSession(
            packet.spirit,
            irq,
            poll_interval=poll_interval,
            ignore_invalid_crc=ignore_invalid_crc,
            max_pending_frames=max_pending_frames,
            receiver=receiver,
        )

    @property
    def dropped_frames(self) -> int:
        """Number of raw frames dropped because the queue was full."""
        return self.raw_session.dropped_frames

    @property
    def receiver_error(self) -> BaseException | None:
        """Unexpected error which stopped the background raw receiver, if any."""
        return self.raw_session.receiver_error

    @property
    def is_paused(self) -> bool:
        """Whether the underlying raw receiver is deliberately paused."""
        return self.raw_session.is_paused

    def set_persistent_rx(self, enabled: bool) -> None:
        """Configure persistent RX before starting the session."""
        self.raw_session.set_persistent_rx(enabled)

    async def start(self) -> None:
        """Start receiving decoded messages."""
        await self.raw_session.start()

    async def pause(self) -> None:
        """Pause the underlying raw receiver."""
        await self.raw_session.pause()

    async def resume(self) -> None:
        """Resume the underlying raw receiver."""
        await self.raw_session.resume()

    async def close(self) -> None:
        """Stop the underlying radio session."""
        await self.raw_session.close()

    async def receive(self) -> AsyncGenerator[MessageT, None]:
        """Yield messages decoded using this session's configured packet codec."""
        async for raw_message in self.raw_session.receive():
            yield self.packet.decode(raw_message)

    async def transmit(self, message: MessageT, *, timeout: float = 1.0) -> bool:
        """Transmit a message and restore reception afterwards."""
        return await self.raw_session.transmit_with(
            self.packet.transmit, message, timeout=timeout
        )
