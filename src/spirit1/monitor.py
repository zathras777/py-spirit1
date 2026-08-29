"""Receive and display raw SPIRIT1 Basic-packet frames.

The monitor deliberately uses :class:`RawBasicPacket`: it configures the
SPIRIT1 packet engine to find the selected preamble, sync word, length, and
CRC, but leaves Basic address and control fields in the received payload.
That makes it useful for protocol discovery and for recording frames whose
application-level layout is not yet known.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, TextIO, TypedDict

from .enums import CrcMode, Spirit1ModulationType
from .irq import IRQ, IRQConfig, SpiritIrq
from .packet_config import PacketConfig
from .qi import QI, QIConfig
from .radio import Radio
from .radio_config import ModulationConfig, RadioConfig
from .raw_basic_packet import RawBasicPacket
from .receiver import ReceivedMessage
from .session import RadioSession
from .spidev import open_spidev
from .timer import Timer, TimerConfig

if TYPE_CHECKING:
    import curses

logger = logging.getLogger(__name__)

_CRC_MODES = {
    "off": CrcMode.CRC_MODE_OFF,
    "7": CrcMode.CRC_MODE_7,
    "8005": CrcMode.CRC_MODE_8005,
    "1021": CrcMode.CRC_MODE_1021,
    "864cbf": CrcMode.CRC_MODE_864CBF,
}


@dataclass
class MonitorArgs(argparse.Namespace):
    """Typed command-line settings for the raw packet monitor."""

    bus: int = 0
    device: int = 0
    speed: int = 250_000
    sdn: int = 4
    xtal_frequency: int = 50_000_000
    frequency: int = 868_200_000
    channel_space: int = 20_000
    channel: int = 0
    frequency_deviation: int = 20_000
    bandwidth: int = 100_000
    modulation: str = "gfsk"
    datarate: int | None = None
    datarate_mantissa: int = 0x06
    datarate_exponent: int = 0x0B
    bt_sel: bool = True
    cw: bool = False
    rssi_threshold: float = -124.0
    preamble_length: int = 4
    sync: tuple[int, ...] = (0x5A, 0x47, 0x52, 0x50)
    length_width: int = 7
    fixed_packet_length: int | None = None
    crc_mode: str = "864cbf"
    fec: bool = True
    whitening: bool = True
    sqi_threshold: int = 0
    pqi_threshold: int = 0
    count: int = 0
    include_invalid_crc: bool = False
    output: Path | None = None
    json: bool = False
    no_screen: bool = False
    poll_interval: float = 0.01
    verbose: bool = False


class PacketStatusRecord(TypedDict):
    """Packet-status registers captured alongside one raw frame."""

    destination_address: int | None
    source_address: int | None
    control_data: str
    crc: str


class CaptureRecord(TypedDict):
    """JSON-serializable raw receive snapshot."""

    captured_at: str
    payload: str
    crc_valid: bool | None
    rssi: int | None
    sqi: int | None
    pqi: int | None
    agc_word: int | None
    packet_status: PacketStatusRecord


def parse_sync_words(value: str) -> tuple[int, ...]:
    """Parse one to four sync bytes written as hexadecimal text."""
    compact = value.replace(" ", "").replace(":", "").replace("-", "")
    compact = compact.removeprefix("0x")
    if len(compact) % 2 or not 2 <= len(compact) <= 8:
        raise argparse.ArgumentTypeError(
            "sync word must contain one to four whole bytes, for example 5a475250"
        )
    try:
        return tuple(bytes.fromhex(compact))
    except ValueError as error:
        raise argparse.ArgumentTypeError("sync word must be hexadecimal") from error


def message_record(message: ReceivedMessage) -> CaptureRecord:
    """Return one JSON-serializable raw receive snapshot."""
    return {
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "payload": bytes(message.payload).hex(),
        "crc_valid": message.crc_valid,
        "rssi": message.rssi,
        "sqi": message.sqi,
        "pqi": message.pqi,
        "agc_word": message.agc_word,
        "packet_status": {
            "destination_address": message.destination_address,
            "source_address": message.source_address,
            "control_data": message.control_data.hex(),
            "crc": message.crc.hex(),
        },
    }


def format_message(record: CaptureRecord) -> str:
    """Return a compact one-line representation of a capture record."""
    time = record["captured_at"].split("T", maxsplit=1)[-1][:8]
    crc_status = (
        "crc_valid"
        if record["crc_valid"] is True
        else "*invalid crc*"
        if record["crc_valid"] is False
        else "crc_unknown"
    )
    return (
        f"{time} "
        f"payload={record['payload']} "
        f"{crc_status} "
        f"rssi={record['rssi']} sqi={record['sqi']} "
        f"pqi={record['pqi']} agc={record['agc_word']}"
    )


def configuration_lines(args: MonitorArgs) -> list[str]:
    """Return the radio and framing settings shown by the terminal monitor."""
    rate = (
        f"  target rate     : {args.datarate} bit/s"
        if args.datarate is not None
        else (
            f"  MOD1/MOD0      : 0x{args.datarate_mantissa:02x}/0x{args.datarate_exponent:02x}"
        )
    )
    length = (
        f"  fixed     : {args.fixed_packet_length} bytes"
        if args.fixed_packet_length is not None
        else f"  length width  : {args.length_width} bits"
    )
    mod_details = ""
    if args.modulation == "gfsk":
        mod_details = " (BT=1)" if not args.bt_sel else " (BT=0.5)"
    sqi_info = (
        " (must match exactly)"
        if args.sqi_threshold == 0
        else f" ({args.sqi_threshold} bit errors permitted)"
    )
    pqi_info = (
        " (no minimum quality)"
        if args.pqi_threshold == 0
        else f" (quality threshold: {args.pqi_threshold * 4})"
    )

    return [
        "SPIRIT1 Configuration",
        "---------------------",
        "",
        "Connection",
        f"  SPI     : {args.bus}.{args.device} at {args.speed} Hz",
        f"  SDN Pin : BCM GPIO {args.sdn}",
        "",
        "Radio",
        f"  crystal        : {args.xtal_frequency} Hz",
        f"  frequency      : {args.frequency} Hz",
        f"  channel        : {args.channel} ({args.channel_space} Hz)",
        f"  modulation     : {args.modulation.upper()} {mod_details}",
        rate,
        f"  deviation      : {args.frequency_deviation} Hz",
        f"  bandwidth      : {args.bandwidth} Hz",
        f"  RSSI threshold : {args.rssi_threshold:g} dBm",
        "",
        "Framing",
        f"  preamble      : {args.preamble_length} bytes",
        f"  sync          : {bytes(args.sync).hex(' ')}",
        length,
        f"  CRC           : {args.crc_mode}",
        f"  FEC           : {'on' if args.fec else 'off'}",
        f"  Whitening     : {'on' if args.whitening else 'off'}",
        f"  SQI threshold : {args.sqi_threshold} {sqi_info}",
        f"  PQI threshold : {args.pqi_threshold} {pqi_info}",
        "",
        "Raw Basic-packet capture.",
        "All address and header bytes will be shown in payload.",
        "Times shown for captures are UTC.",
        "",
        "q / Esc: quit",
        "Up/Down, PgUp/PgDn: scroll",
    ]


class TerminalMonitor:
    """A small curses display with a fixed configuration and scrollable frames."""

    _MAX_HISTORY: int = 1_000

    def __init__(self, screen: curses.window, args: MonitorArgs) -> None:
        import curses

        self._screen: curses.window = screen
        self._configuration: list[str] = configuration_lines(args)
        self._history: list[str] = []
        self._scroll_offset: int = 0
        self._exit_requested: bool = False
        self._toggle_pause_requested: bool = False
        self._paused: bool = False
        self._screen.nodelay(True)
        self._screen.keypad(True)
        try:
            _ = curses.curs_set(0)
        except curses.error:
            pass

    @property
    def exit_requested(self) -> bool:
        """Whether the operator pressed the exit key."""
        return self._exit_requested

    @property
    def toggle_pause_requested(self) -> bool:
        """Whether the operator requested an RX pause-state change."""
        return self._toggle_pause_requested

    def consume_pause_toggle(self) -> bool:
        """Return and clear a pending pause-state change request."""
        requested = self._toggle_pause_requested
        self._toggle_pause_requested = False
        return requested

    def set_paused(self, paused: bool) -> None:
        """Update the receive state presented in the footer."""
        self._paused = paused
        self.refresh()

    def add_record(self, record: CaptureRecord) -> None:
        """Append a received frame while preserving a scrolled-back view."""
        self._history.append(format_message(record))
        if len(self._history) > self._MAX_HISTORY:
            _ = self._history.pop(0)
        elif self._scroll_offset:
            self._scroll_offset += 1
        self._scroll_offset = min(self._scroll_offset, max(0, len(self._history) - 1))
        self.refresh()

    def refresh(self) -> None:
        """Poll keys and redraw the terminal without blocking packet reception."""
        import curses

        self._handle_keys()
        try:
            height, width = self._screen.getmaxyx()
            self._screen.erase()
            if height < 5 or width < 45:
                self._add(0, 0, "Terminal is too small for spirit1-monitor")
                self._add(1, 0, "Resize it, then press q or Esc to exit.")
                self._screen.refresh()
                return

            divider = min(max(28, width * 3 // 10), width - 20)
            self._draw_configuration(height, divider)
            self._draw_packets(height, divider, width)
            self._draw_footer(height, width)
            self._screen.refresh()
        except curses.error:
            # A terminal resize may race curses drawing. The next refresh
            # redraws the complete screen with the new dimensions.
            return

    def _handle_keys(self) -> None:
        import curses

        while True:
            key = self._screen.getch()
            if key == -1:
                return
            if key in (ord("q"), ord("Q"), 27):
                self._exit_requested = True
                continue
            if key in (ord("p"), ord("P")):
                self._toggle_pause_requested = True
                continue
            if key in (curses.KEY_UP, ord("k")):
                self._scroll_offset = min(
                    self._scroll_offset + 1, max(0, len(self._history) - 1)
                )
            elif key in (curses.KEY_DOWN, ord("j")):
                self._scroll_offset = max(0, self._scroll_offset - 1)
            elif key == curses.KEY_PPAGE:
                self._scroll_offset = min(
                    self._scroll_offset + 10, max(0, len(self._history) - 1)
                )
            elif key == curses.KEY_NPAGE:
                self._scroll_offset = max(0, self._scroll_offset - 10)
            elif key == curses.KEY_HOME:
                self._scroll_offset = max(0, len(self._history) - 1)
            elif key == curses.KEY_END:
                self._scroll_offset = 0

    def _draw_configuration(self, height: int, divider: int) -> None:
        self._add(0, 0, " ", divider - 1)
        for row, line in enumerate(self._configuration, start=1):
            if row >= height - 1:
                break
            self._add(row, 0, line, divider - 1)
        for row in range(height - 1):
            self._add(row, divider, "|")

    def _draw_packets(self, height: int, divider: int, width: int) -> None:
        start_column = divider + 2
        available_rows = height - 2
        newest = len(self._history) - self._scroll_offset
        oldest = max(0, newest - available_rows)
        position = "latest" if self._scroll_offset == 0 else f"-{self._scroll_offset}"
        self._add(
            0,
            start_column,
            f" Packets: {len(self._history)} ({position}) ",
            width - start_column,
        )
        for row, line in enumerate(self._history[oldest:newest], start=1):
            self._add(row, start_column, line, width - start_column)

    def _draw_footer(self, height: int, width: int) -> None:
        pause_action = "resume" if self._paused else "pause"
        self._add(
            height - 1,
            0,
            (
                f"RX: {'paused' if self._paused else 'running'}  |  "
                f"p {pause_action}  |  q/Esc quit  |  "
                "Up/Down or j/k scroll  |  PgUp/PgDn jump  |  End latest"
            ),
            width,
        )

    def _add(self, row: int, column: int, text: str, width: int | None = None) -> None:
        if width is not None:
            text = text[: max(0, width - 1)]
        if text:
            self._screen.addstr(row, column, text)


async def _refresh_terminal(monitor: TerminalMonitor) -> None:
    """Keep key handling responsive while the receiver awaits a packet."""
    while not monitor.exit_requested and not monitor.toggle_pause_requested:
        monitor.refresh()
        await asyncio.sleep(0.05)


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser used by :func:`main`."""
    parser = argparse.ArgumentParser(description=__doc__)
    hardware = parser.add_argument_group("hardware")
    _ = hardware.add_argument("--bus", type=int, default=0, help="SPI bus (default: 0)")
    _ = hardware.add_argument(
        "--device", type=int, default=0, help="SPI chip-select device (default: 0)"
    )
    _ = hardware.add_argument(
        "--speed", type=int, default=250_000, help="SPI speed in Hz (default: 250000)"
    )
    _ = hardware.add_argument(
        "--sdn", type=int, default=4, help="SDN BCM GPIO (default: 4)"
    )

    radio = parser.add_argument_group("radio")
    _ = radio.add_argument(
        "--xtal-frequency", type=int, default=50_000_000, help="crystal frequency in Hz"
    )
    _ = radio.add_argument(
        "--frequency", type=int, default=868_200_000, help="base frequency in Hz"
    )
    _ = radio.add_argument(
        "--channel-space", type=int, default=20_000, help="channel spacing in Hz"
    )
    _ = radio.add_argument("--channel", type=int, default=0, help="channel number")
    _ = radio.add_argument(
        "--frequency-deviation",
        type=int,
        default=20_000,
        help="frequency deviation in Hz",
    )
    _ = radio.add_argument(
        "--bandwidth", type=int, default=100_000, help="channel filter bandwidth in Hz"
    )
    _ = radio.add_argument(
        "--modulation",
        choices=tuple(item.name.lower() for item in Spirit1ModulationType),
        default="gfsk",
        help="modulation type (default: gfsk)",
    )
    rate = radio.add_mutually_exclusive_group()
    _ = rate.add_argument(
        "--datarate", type=int, help="target data rate in bit/s; calculates MOD0/MOD1"
    )
    _ = rate.add_argument(
        "--datarate-mantissa",
        type=lambda value: int(value, 0),
        default=0x06,
        help="exact MOD1 mantissa (default: 0x06)",
    )
    _ = radio.add_argument(
        "--datarate-exponent",
        type=lambda value: int(value, 0),
        default=0x0B,
        help="exact MOD0 exponent (default: 0x0b)",
    )
    _ = radio.add_argument(
        "--bt-sel",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="enable the GFSK BT selection bit (default: enabled)",
    )
    _ = radio.add_argument(
        "--cw", action="store_true", help="enable continuous-wave TX"
    )
    _ = radio.add_argument(
        "--rssi-threshold",
        type=float,
        default=-124,
        help="RSSI threshold in dBm (default: -124)",
    )

    packet = parser.add_argument_group("packet framing")
    _ = packet.add_argument(
        "--preamble-length", type=int, default=4, help="preamble bytes (default: 4)"
    )
    _ = packet.add_argument(
        "--sync",
        type=parse_sync_words,
        default=(0x5A, 0x47, 0x52, 0x50),
        help="one to four sync bytes in on-air order (default: 5a475250)",
    )
    _ = packet.add_argument(
        "--length-width",
        type=int,
        default=7,
        help="variable-length field width in bits",
    )
    _ = packet.add_argument(
        "--fixed-packet-length",
        type=int,
        help="use fixed-length mode with this payload size",
    )
    _ = packet.add_argument(
        "--crc-mode", choices=tuple(_CRC_MODES), default="864cbf", help="CRC polynomial"
    )
    _ = packet.add_argument(
        "--fec", action=argparse.BooleanOptionalAction, default=True, help="enable FEC"
    )
    _ = packet.add_argument(
        "--whitening",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="enable data whitening",
    )
    _ = packet.add_argument(
        "--sqi-threshold",
        type=int,
        default=0,
        help="SQI threshold from 0 to 3 (default: 0)",
    )
    _ = packet.add_argument(
        "--pqi-threshold",
        type=int,
        default=0,
        help="PQI threshold from 0 to 15 (default: 0)",
    )

    capture = parser.add_argument_group("capture")
    _ = capture.add_argument(
        "--count",
        type=int,
        default=0,
        help="stop after this many frames; 0 runs until interrupted",
    )
    _ = capture.add_argument(
        "--include-invalid-crc", action="store_true", help="retain CRC-failed frames"
    )
    _ = capture.add_argument(
        "--output", type=Path, help="also append raw JSONL records to this file"
    )
    _ = capture.add_argument(
        "--json",
        action="store_true",
        help="write JSONL records to stdout instead of using the terminal display",
    )
    _ = capture.add_argument(
        "--no-screen",
        action="store_true",
        help="write one-line text records to stdout instead of using the terminal display",
    )
    _ = capture.add_argument(
        "--poll-interval",
        type=float,
        default=0.01,
        help="IRQ polling interval in seconds",
    )
    _ = capture.add_argument(
        "--verbose", action="store_true", help="enable diagnostic logging"
    )
    return parser


def parse_monitor_args(
    parser: argparse.ArgumentParser, values: Sequence[str] | None = None
) -> MonitorArgs:
    """Parse monitor settings into a statically typed namespace."""
    args = MonitorArgs()
    _ = parser.parse_args(values, namespace=args)
    return args


def validate_args(parser: argparse.ArgumentParser, args: MonitorArgs) -> None:
    """Report invalid command-line combinations before opening hardware."""
    for option, value in (
        ("bus", args.bus),
        ("device", args.device),
        ("speed", args.speed),
        ("channel", args.channel),
        ("count", args.count),
    ):
        if value < 0:
            parser.error(f"--{option} must not be negative")
    if args.poll_interval < 0:
        parser.error("--poll-interval must not be negative")
    if args.fixed_packet_length is not None and args.fixed_packet_length < 1:
        parser.error("--fixed-packet-length must be at least one")
    if not 0 <= args.datarate_mantissa <= 0xFF:
        parser.error("--datarate-mantissa must be an 8-bit value")
    if not 0 <= args.datarate_exponent <= 0x0F:
        parser.error("--datarate-exponent must be between 0 and 15")
    if not 0 <= args.sqi_threshold <= 3:
        parser.error("--sqi-threshold must be between 0 and 3")
    if not 0 <= args.pqi_threshold <= 15:
        parser.error("--pqi-threshold must be between 0 and 15")


def radio_config(args: MonitorArgs) -> RadioConfig:
    """Build the radio configuration selected by the command line."""
    modulation = Spirit1ModulationType[args.modulation.upper()]
    return RadioConfig(
        xtal_frequency=args.xtal_frequency,
        base_frequency=args.frequency,
        channel_space=args.channel_space,
        channel_number=args.channel,
        datarate=args.datarate,
        freq_deviation=args.frequency_deviation,
        bandwidth=args.bandwidth,
        modulation_config=ModulationConfig(
            modulation_type=modulation,
            datarate_exponent=args.datarate_exponent,
            datarate_mantissa=args.datarate_mantissa,
            cw=args.cw,
            bt_sel=args.bt_sel,
        ),
    )


def packet_config(args: MonitorArgs) -> PacketConfig:
    """Build permissive raw-capture framing from the command line."""
    return PacketConfig(
        preamble_length=args.preamble_length,
        sync_words=args.sync,
        fixed_length=args.fixed_packet_length is not None,
        length_width=args.length_width,
        fixed_packet_length=args.fixed_packet_length or 0,
        crc_mode=_CRC_MODES[args.crc_mode],
        fec=args.fec,
        data_whitening=args.whitening,
    )


async def capture(
    args: MonitorArgs,
    output: TextIO | None = None,
    monitor: TerminalMonitor | None = None,
) -> int:
    """Configure the radio and print raw frames until stopped or counted."""
    spirit = open_spidev(
        args.bus,
        args.device,
        args.speed,
        sdn=args.sdn,
    )
    try:
        if not spirit.check_communication():
            raise RuntimeError("SPIRIT1 is not responding over SPI")
        if not spirit.reset():
            raise RuntimeError("Unable to reset SPIRIT1")

        radio = Radio(spirit, radio_config(args))
        if not radio.init_device():
            raise RuntimeError("Unable to initialise the radio")
        radio.set_rssi_threshold_dbm(args.rssi_threshold)

        packet = RawBasicPacket(spirit, packet_config(args))
        if not packet.apply():
            raise RuntimeError("Unable to apply raw Basic-packet configuration")

        irq = IRQ(
            spirit,
            IRQConfig(
                {
                    SpiritIrq.RX_DATA_READY,
                    SpiritIrq.CRC_ERROR,
                    SpiritIrq.RX_FIFO_ALMOST_FULL,
                    SpiritIrq.RX_FIFO_ERROR,
                    SpiritIrq.RX_TIMEOUT,
                }
            ),
        )
        irq.apply()
        if not QI(
            spirit,
            QIConfig(
                sqi_threshold=args.sqi_threshold,
                sqi_enabled=True,
                pqi_threshold=args.pqi_threshold,
                pqi_enabled=True,
            ),
        ).apply():
            raise RuntimeError("Unable to apply the QI configuration")
        if not Timer(
            spirit, TimerConfig(xtal_frequency=radio.config.xtal_frequency)
        ).apply():
            raise RuntimeError("Unable to apply the timer configuration")

        session = RadioSession(
            spirit,
            irq,
            poll_interval=args.poll_interval,
            ignore_invalid_crc=not args.include_invalid_crc,
        )
        session.set_persistent_rx(True)
        captured = 0
        refresh_task = (
            asyncio.create_task(_refresh_terminal(monitor))
            if monitor is not None
            else None
        )
        messages = session.receive()
        message_task = asyncio.create_task(messages.__anext__())
        try:
            while True:
                if refresh_task is None:
                    complete, _ = await asyncio.wait(
                        (message_task,), return_when=asyncio.FIRST_COMPLETED
                    )
                else:
                    complete, _ = await asyncio.wait(
                        (message_task, refresh_task),
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if refresh_task in complete:
                        if (
                            refresh_task.cancelled()
                            or monitor is None
                            or monitor.exit_requested
                        ):
                            break
                        if monitor.consume_pause_toggle():
                            if session.is_paused:
                                await session.resume()
                            else:
                                await session.pause()
                            monitor.set_paused(session.is_paused)
                            refresh_task = asyncio.create_task(
                                _refresh_terminal(monitor)
                            )
                            continue
                        raise RuntimeError("Terminal monitor stopped unexpectedly")
                if message_task not in complete:
                    continue
                try:
                    message = message_task.result()
                except StopAsyncIteration:
                    break
                record = message_record(message)
                encoded = json.dumps(record, separators=(",", ":"))
                if monitor is not None:
                    monitor.add_record(record)
                else:
                    print(encoded if args.json else format_message(record), flush=True)
                if output is not None:
                    print(encoded, file=output, flush=True)
                captured += 1
                if args.count and captured >= args.count:
                    break
                message_task = asyncio.create_task(messages.__anext__())
        finally:
            if not message_task.done():
                _ = message_task.cancel()
            _ = await asyncio.gather(message_task, return_exceptions=True)
            if refresh_task is not None:
                _ = refresh_task.cancel()
                _ = await asyncio.gather(refresh_task, return_exceptions=True)
            await session.close()
        if session.dropped_frames:
            logger.warning(
                "Dropped %d frames because the capture queue filled",
                session.dropped_frames,
            )
        return captured
    finally:
        spirit.close()


def main() -> None:
    """Run the installed ``spirit1-monitor`` command."""
    parser = build_parser()
    args = parse_monitor_args(parser)
    validate_args(parser, args)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO)
    use_screen = (
        not args.json
        and not args.no_screen
        and sys.stdin.isatty()
        and sys.stdout.isatty()
    )
    try:
        if args.output is None:
            _ = _run(args, None, use_screen)
        else:
            with args.output.open("a", encoding="utf-8") as output:
                _ = _run(args, output, use_screen)
    except KeyboardInterrupt:
        logger.info("Capture stopped")


def _run(args: MonitorArgs, output: TextIO | None, use_screen: bool) -> int:
    """Run capture in either curses or line-oriented mode."""
    if not use_screen:
        return asyncio.run(capture(args, output))

    import curses

    def run_screen(screen: curses.window) -> int:
        monitor = TerminalMonitor(screen, args)
        return asyncio.run(capture(args, output, monitor))

    return curses.wrapper(run_screen)


if __name__ == "__main__":
    main()
