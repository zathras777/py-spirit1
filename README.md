# py-spirit1

Python library to support using the SPIRIT1 RF chip. The datasheet for this chip can be found on the STMicro Website.

https://www.st.com/resource/en/datasheet/spirit1.pdf

For development, the IDS01A4 board was used attached to a RaspberryPi using SPI. https://www.st.com/resource/en/data_brief/x-nucleo-ids01a4.pdf

## Install

Install from a checkout:

```shell
python -m pip install .
```

On a Raspberry Pi, install both the optional SPI and GPIO dependencies:

```shell
python -m pip install '.[raspberry-pi]'
```

## Usage

```python
from spirit1 import Radio, RadioConfig, open_spidev

spirit = open_spidev(
    bus=0,
    device=0,
    speed_hz=250_000,
    sdn=4,  # BCM GPIO4, physical header pin 7
)
try:
    if not spirit.check_communication():
        raise RuntimeError("SPIRIT1 is not responding")

    config = RadioConfig(base_frequency=868_200_000, datarate=50_000)
    radio = Radio(spirit, config)
    if not radio.init_device():
        raise RuntimeError("Unable to initialise the radio")

    # Configure and use the radio as required.
finally:
    spirit.close()

```

Passing an integer to `sdn` is the Raspberry Pi convenience path: it is a BCM
GPIO number, is driven low before SPIRIT1 is contacted, and is closed with the
device. On other platforms, pass a `ShutdownPin` adapter instead.

There is a small script that dumps all known configuration and runtime registers, with
decoded context for common RF and packet settings. IRQ status is not read by default,
because reading it clears its latched flags; add `--include-irq-status` when required.

```shell
$ PYTHONPATH=src python examples/dump_config.py --bus 0 --device 0

SPIRIT1 register dump:
  Runtime values are snapshots and may change while the dump is read.
  0x01 ANA_FUNC_CONF            0xC0  analogue function configuration
  0x07 IF_OFFSET_ANA            0x36  configuration register
  0x08 SYNT_3                   0x2D  frequency synthesizer word
  ...
```

The values naturally depend on the configuration currently stored in your
radio.

To simply view messages via the device, the example script does that using a radio configuration that works for me. It may not find any messages for you and may well need adjusting.

```shell
$ PYTHONPATH=src python examples/example.py 10
01:59:01 DEBUG selector_events - __init__: Using selector: EpollSelector
Trying to receive 10 messages.
Message: 
  Destination Address: 0xff
  Control Data: c6 00 07 06
  CRC Data:     d6 8e c1
  RSSI: 97  SQI: 32  PQI: 12  AGC_WORD: 8
  Payload: 05 ff 00 5c 03 e1 40 85 82 6b 80 3e fd 9b 6f 52 7d 28 38
...
```

For two-device development, `examples/ping_pong.py` exchanges Basic-packet
messages using explicit destination addresses. Run one host as each role with
the addresses reversed:

```shell
PYTHONPATH=src python examples/ping_pong.py ping --local-address 1 --peer-address 2
PYTHONPATH=src python examples/ping_pong.py pong --local-address 2 --peer-address 1
```

Basic packets do not carry a source address, so the peer address is supplied on
the command line. The example is also a useful smoke test for radio settings,
packet framing, RX/TX transitions, and CRC handling.

To send a configurable number of test packets without a peer, use the
module-based transmitter example:

```shell
PYTHONPATH=src python examples/example_tx.py --count 20 --interval 1
```

To inspect all frames accepted by the known Basic-packet framing—without
destination, control, or hardware CRC filtering—use:

```shell
PYTHONPATH=src python examples/capture_all_basic.py
```

It prints raw FIFO payload, all control-status bytes, address/CRC snapshots,
and RSSI/SQI/PQI values. It is useful for protocol discovery, but its
`PacketConfig` must still match the transmitter's on-air framing.

For an installable raw-capture tool, use `spirit1-monitor`. It uses
`RawBasicPacket`, so sender address and control bytes stay in the initial
payload bytes rather than being decoded as one particular Basic-packet layout.
Its defaults match the IDS01A4 profile used by the examples; use `--help` to
adjust the radio or framing parameters for another transmitter.

```shell
spirit1-monitor --count 10
spirit1-monitor --sync 5a475250 --preamble-length 4 --length-width 7 \
    --output captures.jsonl
```

In an interactive terminal it uses a split-screen display: the left 30% shows
the configuration being listened for, while the right side lists frames. Press
`p` to pause or resume reception, `q` or `Esc` to quit, and use the arrow keys
or Page Up/Page Down to inspect older frames. `--output` additionally appends a JSONL record per frame, suitable for
later tests or analysis. Use `--json` when stdout should be JSONL, or
`--no-screen` for readable one-line records, and `--include-invalid-crc` to
keep CRC-failed frames. `--sqi-threshold` (0--3) and `--pqi-threshold`
(0--15) configure the corresponding SPIRIT1 signal-quality thresholds.

### Coordinating receive and transmit

`PacketSession` is the preferred owner of a radio used for both receiving and
transmitting. Bind it to the configured packet format once; it keeps a bounded
queue of raw frames, pauses RX for a transmission, and restores RX afterwards.
This avoids a receiver and transmitter concurrently clearing IRQ status or
changing state.

```python
from spirit1 import PacketSession

session = PacketSession(packet, irq, max_pending_frames=100)
await session.start()
try:
    async for message in session.receive():
        # Process a decoded BasicPacketMessage or StackPacketMessage.
        ...
finally:
    await session.close()
```

`dropped_frames` reports an application that cannot consume frames quickly
enough. Use `session.raw_session` for raw capture or diagnostics; a single
session stream should normally have one consumer.

### Basic-packet filtering

Basic-packet hardware filtering is opt-in. This avoids unexpectedly dropping
packets while discovering a protocol. Enable only the criteria your receiver
should enforce:

```python
from spirit1 import BasicPacketConfig, BasicPacketFilter, PacketConfig
from spirit1.enums import CrcMode

config = BasicPacketConfig(
    packet=PacketConfig(
        preamble_length=4,
        sync_words=(0x5A, 0x47, 0x52, 0x50),
        crc_mode=CrcMode.CRC_MODE_1021,
    ),
    address_field=True,
    control_length=2,
    packet_filter=BasicPacketFilter(
        enabled=True,
        destination=0x02,  # This receiver's address
        control=b"\xA1\xB2",
    ),
)
```

With filtering enabled, CRC checking is selected by default when a CRC mode is
configured. A packet is delivered only when every selected criterion passes.
Set `enabled=False` to inspect all packets in software instead.

### Raw Basic-packet capture

`RawBasicPacket` applies Basic framing with address and control fields disabled.
Those bytes are consequently retained at the start of each received payload,
which is useful when compatible senders use different header layouts. It is
receive-only and should be used with `RadioSession`:

```python
from spirit1 import PacketConfig, RadioSession, RawBasicPacket

raw_basic = RawBasicPacket(spirit, PacketConfig(sync_words=(0x5A, 0x47, 0x52, 0x50)))
raw_basic.apply()

session = RadioSession(spirit, irq)
session.set_persistent_rx(True)
async for frame in session.receive():
    # frame.payload includes any sender address and control bytes.
    print(frame.payload)
```

### Configuration layers

`RadioConfig` contains RF/PHY settings such as frequency, data rate,
modulation, bandwidth, and AFC. `PacketConfig` contains framing shared by the
SPIRIT1 hardware packet formats: preamble, sync words, length mode, CRC, FEC,
and whitening. `BasicPacketConfig` and `StackPacketConfig` compose a
`PacketConfig` and add only their format-specific fields.

`RadioConfig.datarate` selects how MOD1/MOD0's rate fields are applied. An
integer requests the closest representable rate; `None` writes the exact
mantissa and exponent supplied in `ModulationConfig`. `get_datarate()` always
returns the actual rate represented by the device registers.

For variable-length packets (`fixed_length=False`), set `length_width` to the
number of bits in the on-air length field; every peer must use the same value.
`fixed_packet_length` is used only with `fixed_length=True` and is the payload
length in bytes (format-specific address and control fields are added by the
packet implementation).

## Background

While trying to figure out the RF communication protocol for a small remote I discovered that it used the Spirit1 RF chip. To delve further into the protocol and to simplify collection while also permitting me to have transmit ability to replace the remote entirely, I got an X-NUCLEO-IDS01A4 development board.

- https://www.st.com/en/ecosystems/x-nucleo-ids01a4.html

After attaching this to a RaspberryPi, I was able to control the chip and retrieve messages using this library.

## Inspecting Configuration

To print the device's stable configuration registers without changing its state, run:

```shell
$ PYTHONPATH=src python examples/dump_config.py --bus 0 --device 0
```

## Limitations
Presently only a fraction of the full functionality is implemented.

- Basic-packet receive and transmit support is implemented. Basic packets have
  one optional destination-address field; use the experimental STack support
  for source-and-destination addressing.
- STack packet configuration and decoding are experimental; automatic ACK/retry and sequence-number behavior need hardware validation.
- Wireless M-Bus packets are not implemented.
- GPIO interrupt support is not implemented; `RadioSession` is designed to
  use it when an optional SPIRIT1 nIRQ adapter is added.

## Status
The library has been rewritten to be more robust and provide a simpler interface.

Improvements are welcome!
