"""cocotb runner for the order book testbench.

    python tb/order_book/runtest.py                  # Icarus
    $env:WAVES=1; python tb/order_book/runtest.py    # + waveform (sim_build/dump.fst)
"""

import os
import sys
from pathlib import Path

from cocotb_tools.runner import get_results, get_runner

HERE = Path(__file__).parent
ROOT = HERE.parents[1]                 # repo root
SIM = os.getenv("SIM", "icarus")
WAVES = os.getenv("WAVES") == "1"
TIMESCALE = ("1ns", "1ps")


def main():
    build_args = ["-g2012"] if SIM == "icarus" else []
    runner = get_runner(SIM)
    runner.build(
        build_dir=HERE / "sim_build",   # per-suite dir: suites must not share builds
        always=True,                    # param/toplevel changes are invisible to the timestamp cache
        sources=[ROOT / "rtl" / "order_book.sv"],
        hdl_toplevel="order_book",
        build_args=build_args,
        timescale=TIMESCALE,
        waves=WAVES,
    )
    results = runner.test(
        hdl_toplevel="order_book",
        test_module="test_order_book",
        test_dir=HERE,
        timescale=TIMESCALE,
        waves=WAVES,
    )
    _, failed = get_results(results)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
