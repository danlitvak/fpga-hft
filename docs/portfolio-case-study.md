# Low-Latency FPGA Market-Data Processor — Engineering Case Study

> Portfolio writeup. Platform-agnostic Markdown — port to a blog post, a project page,
> or a README. Fill the `<<TODO: ...>>` placeholders with real numbers as each pipeline
> stage lands (numbers come from the cocotb sims and the Quartus timing/fit reports).

**One-liner:** A SystemVerilog streaming pipeline on an Intel MAX 10 (DE10-Lite) that
models the low-latency trading hot path — *feed handler → order book → signal → risk check*
— as hardware pipelines instead of sequential software loops.

**What it is / isn't:** A learning platform for deterministic, latency-sensitive hardware
design. Not a live trading system.

---

## 1. Why hardware for market data?
Frame the problem the way an HFT/FPGA interviewer thinks about it:

- **Latency & determinism** — a software loop's latency varies (cache, scheduler, branch
  misprediction); a pipelined FPGA datapath gives a *fixed* cycle count, every message.
- **Parallelism** — parse, book-update, signal, and risk can all advance on the same clock
  edge once the pipeline is full (target: **1 message/cycle**), vs one-at-a-time in software.
- **The metric that matters:** wire-to-decision latency, in nanoseconds and in clock cycles.

## 2. Architecture
![Pipeline architecture](./architecture.svg) <!-- export the diagram here -->

Five stages, valid/ready handshake between each, pipeline registers on stage boundaries:

| Stage | Role | Core hardware concept |
|-------|------|-----------------------|
| Parser / feed handler | Bit-slice the packet into typed fields | Bit slicing, valid/ready, field extraction |
| Price calc | Midprice / spread / imbalance | Fixed-point, signed/unsigned, overflow |
| Order book | Best bid/ask + qty, N levels | Register files, priority encoders, comparators |
| Signal engine | `bid_qty − ask_qty` → BUY/SELL/HOLD | Combinational decision logic |
| Risk check | Size / price-band / position / loss limits | Parallel guards, accept/reject |

Message format (parser input):
`[type:2][symbol:6][price:16][quantity:12][side:1][valid:1]`

## 3. Results (the headline)
> The single most important table in this document. Lead your portfolio page with it.

| Module        | Latency (cyc) | Latency (ns) | Throughput | fmax    | LEs used | Critical path |
|---------------|---------------|--------------|------------|---------|----------|---------------|
| Parser        | **1** (sim)   | `<<TODO: Quartus>>` | 1 msg/cycle sustained | `<<TODO: Quartus>>` | `<<TODO: Quartus>>` | `<<TODO: Quartus>>` |
| Book update   | **2** (sim)   | `<<TODO: Quartus>>` | 1 msg/cycle sustained | `<<TODO: Quartus>>` | `<<TODO: Quartus>>` | likely the input-match + regfile-write path |
| Signal engine | **1** (sim)   | `<<TODO: Quartus>>` | 1 msg/cycle sustained | `<<TODO: Quartus>>` | `<<TODO: Quartus>>` | `<<TODO: Quartus>>` |
| Risk check    | **1** (sim)   | `<<TODO: Quartus>>` | 1 order/cycle sustained (stateful) | `<<TODO: Quartus>>` | `<<TODO: Quartus>>` | likely the px×qty multiply + 49-bit compare |
| Full pipeline | **5** (sim: tb count == on-die counter) | `<<TODO: Quartus>>` | 1 msg/cycle (300 msgs / 305 cyc) | `<<TODO: Quartus>>` | `<<TODO: Quartus>>` | `<<TODO: Quartus>>` |

*Methodology note (write this — interviewers ask):* cycle latency measured two
independent ways in sim — the cocotb testbench counts accept→valid edges, and the
design's own `latency_counter` (which only arms on empty-pipe entries, so it never
times the wrong message) must agree; throughput = messages / total cycles for
back-to-back streams (the +5 is pipeline fill). fmax and resource usage come from
the Quartus fitter / STA (Slow 1200mV 85C model) on the `10M50DAF484C7G` — pending
the September board session.

## 4. Lessons learned (per stage)
> This section is what makes the project *yours*. For each stage, write the non-obvious
> thing you learned. Prompts:

- **Valid/ready backpressure** — what broke the first time you didn't handle `ready` low?
- **Fixed-point** — bit-width choice, rounding, the overflow case you hit.
- **Combinational vs pipelined** — where you added a register to close timing, and what it
  cost in latency.
- **Order book structure** — why register file vs BRAM at 8 vs 16/32 levels.
- **Timing closure** — the critical path you found, and how you broke it.
- **Verification** — a bug the testbench caught that you'd never have caught by eye.

## 5. Verification
- **Testbenches:** cocotb (Python) driving the RTL via Icarus Verilog — same Python that
  generates the fake exchange feed (`sw/feedgen.py`), reused for sim.
- **Coverage:** 47 self-checking tests across 5 suites (parser 9, order book 12,
  signal 9, risk 12, integration 5). Every random test scoreboards *every* output
  field against golden Python models; directed tests pin the edges: empty/full/crossed
  books, qty saturation, malformed frames, threshold boundaries on both sides, every
  risk limit at boundary−1/boundary/boundary+1, reset mid-stream, random backpressure
  on every stage. Integration: 2000 fake-feed messages, 10 fields per beat, plus
  coverage floors (BUY+SELL signals, accepts, BAND/POSITION/NOTIONAL rejects all
  reached end-to-end).
- **CI:** GitHub Actions runs all 6 cocotb suites on every push (Icarus in the cloud) →
  green badge = reproducible, working.

## 6. Reproduce
- Repo: https://github.com/danlitvak/fpga-hft
- Sim loop: `python tb/<suite>/runtest.py` for any of `parser`, `order_book`,
  `signal_engine`, `risk_check`, `integration` (see `sim/README.md` for setup).
- Synthesis: Quartus Prime Lite 25.1, target `10M50DAF484C7G` (September).

## 7. Demo
- Interactive (browser): `<<TODO: Verilator→WASM virtual board — flip switches, send packets>>`
- Hardware clip: `<<TODO: short video of LEDs/HEX responding to the Python feed>>`
