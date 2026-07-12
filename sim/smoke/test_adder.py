"""cocotb smoke test for the FPGA-HFT environment.

Proves the full loop works: SystemVerilog -> Verilator -> cocotb (Python) -> assertions.
Run from WSL2:

    cd /mnt/c/Users/danie/Dev/fpga-hft/sim/smoke
    make

A passing run means the simulation toolchain is correctly installed.
"""

import random

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import RisingEdge


@cocotb.test()
async def test_adder_registered(dut):
    """Drive random operands and check the registered sum one cycle later."""
    # 100 MHz clock on dut.clk. (cocotb 2.0 uses `unit=`, singular.)
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())

    prev = None  # (a, b) presented on the previous cycle
    for _ in range(200):
        a = random.randint(0, 255)
        b = random.randint(0, 255)
        dut.a.value = a
        dut.b.value = b

        await RisingEdge(dut.clk)

        # Output is registered, so it reflects the operands from the *previous* edge.
        if prev is not None:
            exp = prev[0] + prev[1]
            got = int(dut.sum.value)
            assert got == exp, f"sum mismatch: {prev[0]} + {prev[1]} = {exp}, got {got}"

        prev = (a, b)

    dut._log.info("Adder smoke test passed - Icarus + cocotb loop is working.")
