# FPGA Market Data Processor (DE10-Lite)

[![sim](https://github.com/danlitvak/fpga-hft/actions/workflows/sim.yml/badge.svg)](https://github.com/danlitvak/fpga-hft/actions/workflows/sim.yml)

A SystemVerilog streaming pipeline on the Intel MAX 10 (DE10-Lite) that models the
real low-latency trading hot path — **feed handler → order book → signal → risk check**
— in hardware pipelines instead of sequential software loops.

This is a learning platform for deterministic, latency-sensitive design. It is **not**
a real trading deployment.

> Concept, target roles, and rationale live in the knowledge vault:
> `second-brain/04 Projects/Future Projects.md` → *Low-Latency FPGA Market Data Processor*.
> This repo holds the code and build artifacts.

## Toolchain

- **Board:** Terasic DE10-Lite — Intel MAX 10 (`10M50DAF484C7G`, ~50k LEs)
- **Synthesis:** Quartus Prime Lite
- **Simulation:** ModelSim/Questa (or Verilator for unit tests)
- **Host tools:** Python (fake exchange feed over UART)

## Repository layout

```
rtl/        SystemVerilog source modules
tb/         Testbenches
sim/        Simulation scripts, do-files, captured waveforms
quartus/    Quartus project files (.qpf/.qsf), pin assignments
sw/         Python host tools (fake exchange feed, UART driver)
docs/       Engineering build log + per-step measurements
```

## Build sequence

Each step adds to the pipeline. Check off as completed.

- [x] **1. Binary market-data parser** — bit slicing, field extraction, valid/ready handshakes, testbench verification *(sim ✅ 2026-07-12: 1-cycle latency, 1 msg/cycle, 9 cocotb tests)*
- [x] **2. Fixed-point price calculator** — midprice / spread / imbalance; overflow, signed vs unsigned, combinational vs pipelined *(sim ✅ 2026-07-12: folded into `signal_engine.sv`, Q15.1 half-tick midprice)*
- [x] **3. Mini order book** — best bid/ask + qty tracker, 8 → 16/32 levels; register files, priority encoders, comparators *(sim ✅ 2026-07-12: 2-cycle latency, 1 msg/cycle, 12 cocotb tests)*
- [x] **4. Imbalance signal engine** — `bid_qty − ask_qty` → BUY/SELL/HOLD on LEDs *(sim ✅ 2026-07-12: 1-cycle stage, 9 cocotb tests; LED mapping = board work, Sept)*
- [x] **5. Latency counter** — cycles from input-valid to output-valid, on HEX *(sim ✅ 2026-07-12: on-die counter reads 5 cycles, matches tb; HEX wiring = board work, Sept)*
- [x] **6. Pipelined feed handler** — pipeline registers, backpressure, hazards, timing closure (target 1 msg/cycle after fill) *(sim ✅ 2026-07-12: `pipeline_top.sv` 5-stage, 1 msg/cycle sustained, 5-cycle latency; timing closure needs Quartus, Sept)*
- [x] **7. Hardware risk-check module** — max order size, price band, max position, daily loss → accept/reject *(sim ✅ 2026-07-12: 1-cycle stateful gate, 12 cocotb tests; notional cap stands in for daily-loss P&L)*
- [ ] **8. Python → FPGA fake exchange feed** — Python generates updates/bursts → UART → FPGA → out *(host half ✅ 2026-07-12: `sw/feedgen.py` drives the integration sim; UART link = board work, Sept)*
- [ ] **9. Mini matching engine** *(optional, hardest)* — match when `buy_price >= sell_price`; FIFO, state machines, price-time priority

## First concrete build

A 32-bit parser + latency counter driven by switches, then graduate to a testbench with
hundreds of packets.

```
Inputs:  SW[9:8]=msg type, SW[7:4]=symbol id, SW[3:0]=price, KEY[1]=submit, KEY[0]=reset
Outputs: HEX0=price, HEX1=symbol, LEDR[1:0]=msg type, LEDR[9]=valid received
```

## Message format (parser)

```
[message_type: 2 bits]
[symbol_id:    6 bits]
[price:       16 bits]
[quantity:    12 bits]
[side:         1 bit]
[valid:        1 bit]
```

## Measurements to record per version

Clock frequency · cycles input→output · messages/cycle · max price levels · FPGA resource
usage · critical path · sim test coverage. See `docs/build-log.md`.
