"""cocotb runner for the risk check testbench.

    python tb/risk_check/runtest.py                  # Icarus
    $env:WAVES=1; python tb/risk_check/runtest.py    # + waveform

The DUT is built with tight limit parameters (see test_risk_check.LIMITS) so
directed tests can hit every boundary quickly.
"""

import os
import sys
from pathlib import Path

from cocotb_tools.runner import get_results, get_runner

from test_risk_check import LIMITS  # script dir is sys.path[0] when run directly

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
        sources=[ROOT / "rtl" / "risk_check.sv"],
        hdl_toplevel="risk_check",
        build_args=build_args,
        parameters={
            "MAX_ORDER_QTY": LIMITS["max_order_qty"],
            "PX_MIN": LIMITS["px_min"],
            "PX_MAX": LIMITS["px_max"],
            "POS_LIMIT": LIMITS["pos_limit"],
            "NOTIONAL_LIMIT": LIMITS["notional_limit"],
        },
        timescale=TIMESCALE,
        waves=WAVES,
    )
    results = runner.test(
        hdl_toplevel="risk_check",
        test_module="test_risk_check",
        test_dir=HERE,
        timescale=TIMESCALE,
        waves=WAVES,
    )
    _, failed = get_results(results)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
