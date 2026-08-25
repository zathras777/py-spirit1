"""Print SPIRIT1 configuration registers without changing the radio state."""

import argparse
from typing import cast

from spirit1 import open_spidev
from spirit1.diagnostics import dump_configuration


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    _ = parser.add_argument(
        "--bus", type=int, default=0, help="SPI bus number (default: 0)"
    )
    _ = parser.add_argument(
        "--device", type=int, default=0, help="SPI device number (default: 0)"
    )
    _ = parser.add_argument(
        "--speed", type=int, default=250_000, help="SPI speed in Hz"
    )
    _ = parser.add_argument(
        "--sdn", type=int, default=4, help="SDN BCM GPIO (default: 4)"
    )
    _ = parser.add_argument(
        "--include-irq-status",
        action="store_true",
        help="read IRQ status registers too (this clears their latched flags)",
    )
    args = parser.parse_args()
    bus = cast(int, args.bus)
    device = cast(int, args.device)
    speed = cast(int, args.speed)
    sdn = cast(int, args.sdn)
    include_irq_status = cast(bool, args.include_irq_status)

    spirit = open_spidev(bus, device, speed, sdn=sdn)
    try:
        print(dump_configuration(spirit, include_irq_status=include_irq_status))
    finally:
        spirit.close()


if __name__ == "__main__":
    main()
