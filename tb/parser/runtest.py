"""cocotb runner for the parser testbench.

    python tb/parser/runtest.py                      # Icarus
    $env:WAVES=1; python tb/parser/runtest.py        # + waveform (sim_build/dump.fst)
    $env:SIM="verilator"; python tb/parser/runtest.py
"""

import os
from pathlib import Path

from cocotb_tools.runner import get_runner

HERE = Path(__file__).parent
ROOT = HERE.parents[1]                 # repo root
SIM = os.getenv("SIM", "icarus")
WAVES = os.getenv("WAVES") == "1"
TIMESCALE = ("1ns", "1ps")


def main():
    build_args = ["-g2012"] if SIM == "icarus" else []
    runner = get_runner(SIM)
    runner.build(
        sources=[ROOT / "rtl" / "parser.sv"],
        hdl_toplevel="parser",
        build_args=build_args,
        timescale=TIMESCALE,
        waves=WAVES,
    )
    runner.test(
        hdl_toplevel="parser",
        test_module="test_parser",
        test_dir=HERE,
        timescale=TIMESCALE,
        waves=WAVES,
    )


if __name__ == "__main__":
    main()
