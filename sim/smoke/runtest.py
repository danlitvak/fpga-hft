"""Native (no-make) cocotb runner for the environment smoke test.

Uses cocotb's Python runner (cocotb 2.0: `cocotb_tools.runner`) so you don't need
`make` on Windows.

    python runtest.py                       # run with Icarus Verilog
    $env:WAVES=1; python runtest.py         # also dump a waveform to sim_build/dump.fst
    $env:SIM="verilator"; python runtest.py # use a different simulator (e.g. under WSL2)
"""

import os
from pathlib import Path

from cocotb_tools.runner import get_runner

PROJ = Path(__file__).parent
SIM = os.getenv("SIM", "icarus")
WAVES = os.getenv("WAVES") == "1"
TIMESCALE = ("1ns", "1ps")


def main():
    runner = get_runner(SIM)
    runner.build(
        sources=[PROJ / "adder.sv"],
        hdl_toplevel="adder",
        timescale=TIMESCALE,
        waves=WAVES,
    )
    runner.test(
        hdl_toplevel="adder",
        test_module="test_adder",
        test_dir=PROJ,
        timescale=TIMESCALE,
        waves=WAVES,
    )


if __name__ == "__main__":
    main()
