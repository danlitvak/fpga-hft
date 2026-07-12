"""cocotb runner for the full-pipeline integration testbench.

    python tb/integration/runtest.py                  # Icarus
    $env:WAVES=1; python tb/integration/runtest.py    # + waveform

Builds all five RTL modules with the tightened decision/limit parameters in
test_pipeline.PARAMS so signals, accepts and every reject reason are reachable
within a few thousand fake-feed messages.
"""

import os
import sys
from pathlib import Path

from cocotb_tools.runner import get_results, get_runner

from test_pipeline import PARAMS  # script dir is sys.path[0] when run directly

HERE = Path(__file__).parent
ROOT = HERE.parents[1]                 # repo root
SIM = os.getenv("SIM", "icarus")
WAVES = os.getenv("WAVES") == "1"
TIMESCALE = ("1ns", "1ps")

RTL = [ROOT / "rtl" / f for f in (
    "parser.sv", "order_book.sv", "signal_engine.sv", "risk_check.sv",
    "latency_counter.sv", "pipeline_top.sv",
)]


def main():
    build_args = ["-g2012"] if SIM == "icarus" else []
    runner = get_runner(SIM)
    runner.build(
        build_dir=HERE / "sim_build",   # per-suite dir: suites must not share builds
        always=True,                    # param/toplevel changes are invisible to the timestamp cache
        sources=RTL,
        hdl_toplevel="pipeline_top",
        build_args=build_args,
        parameters={
            "DEPTH": PARAMS["depth"],
            "IMB_THRESH": PARAMS["imb_thresh"],
            "ORDER_QTY": PARAMS["order_qty"],
            "MAX_ORDER_QTY": PARAMS["max_order_qty"],
            "PX_MIN": PARAMS["px_min"],
            "PX_MAX": PARAMS["px_max"],
            "POS_LIMIT": PARAMS["pos_limit"],
            "NOTIONAL_LIMIT": PARAMS["notional_limit"],
        },
        timescale=TIMESCALE,
        waves=WAVES,
    )
    results = runner.test(
        hdl_toplevel="pipeline_top",
        test_module="test_pipeline",
        test_dir=HERE,
        timescale=TIMESCALE,
        waves=WAVES,
    )
    _, failed = get_results(results)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
