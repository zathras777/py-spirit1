"""Local repeated VCO-calibration diagnostic; intentionally not part of the package.

Run on a Raspberry Pi checkout with ``PYTHONPATH=src``::

    PYTHONPATH=src python vco_calibration_test.py
"""

from __future__ import annotations

import argparse
import time

from spirit1 import Radio, RadioConfig, open_spidev
from spirit1.enums import Spirit1Modulation
from spirit1.registers import Spirit1Registers


def create_radio(spirit) -> Radio:
    return Radio(
        spirit,
        RadioConfig(
            xtal_frequency=50_000_000,
            datarate=50_000,
            modulation=Spirit1Modulation.GFSK_BT05,
            base_frequency=868_200_000,
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bus", type=int, default=0)
    parser.add_argument("--device", type=int, default=0)
    parser.add_argument("--speed", type=int, default=250_000)
    parser.add_argument("--sdn", type=int, default=4, help="SDN BCM GPIO (default: 4)")
    parser.add_argument("--attempts", type=int, default=10)
    parser.add_argument("--interval", type=float, default=0.1)
    args = parser.parse_args()
    if args.attempts < 1:
        parser.error("--attempts must be at least one")
    if args.interval < 0:
        parser.error("--interval must not be negative")

    spirit = open_spidev(args.bus, args.device, args.speed, sdn=args.sdn)
    try:
        if not spirit.reset():
            raise RuntimeError("Unable to reset SPIRIT1")
        radio = create_radio(spirit)
        if not radio.init_device():
            raise RuntimeError("Unable to initialise the radio")

        print("attempt  result  TX cal  RX cal  state  lock-error")
        for attempt in range(1, args.attempts + 1):
            result = radio.vco_calibration()
            calibration = spirit.read_register_block(
                Spirit1Registers.RCO_VCO_CALIBR_IN1, 2
            )
            spirit.refresh_status()
            print(
                f"{attempt:>7}  {'OK' if result else 'FAIL':<6}  "
                f"0x{calibration[0]:02X}    0x{calibration[1]:02X}    "
                f"{spirit.status.state.name:<6} {spirit.status.error_lock}",
                flush=True,
            )
            if args.interval:
                time.sleep(args.interval)
    finally:
        spirit.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
