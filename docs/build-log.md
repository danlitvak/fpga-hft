# Build Log

Chronological engineering log. One entry per work session / milestone.
Record measurements as each pipeline version lands.

## Measurements table

| Module        | Latency  | Throughput  | fmax | LEs used | Notes |
|---------------|----------|-------------|------|----------|-------|
| Parser        | 1 cycle (sim-measured) | 1 msg/cycle sustained (100 msgs in 101 cyc) | TBD (Quartus, Sept) | TBD (Quartus, Sept) | 9/9 cocotb tests |
| Book update   | 2 cycles (sim-measured) | 1 msg/cycle sustained (100 msgs in 102 cyc) | TBD (Quartus, Sept) | TBD (Quartus, Sept) | 12/12 cocotb tests, 8 levels/side |
| Signal engine | 1 cycle (sim-measured) | 1 msg/cycle sustained (100 beats in 101 cyc) | TBD (Quartus, Sept) | TBD (Quartus, Sept) | 9/9 cocotb tests |
| Risk check    | 1 cycle (sim-measured) | 1 order/cycle sustained (100 orders in 101 cyc) | TBD (Quartus, Sept) | TBD (Quartus, Sept) | 12/12 cocotb tests, stateful |
| Full pipeline | —        | —           | —    | —        |       |

Target reference: parser 1 cyc / 1 msg-per-cyc, book 2 cyc, signal 1 cyc, risk 1 cyc,
full pipeline ~5 cyc latency at 1 msg/cycle.

## Open items

- [ ] Confirm exact DE10-Lite device / LE count against the Terasic spec before quoting
      (`10M50DAF484C7G`, commonly cited as ~50k LEs).
- [ ] Confirm installed Quartus Prime Lite version and ModelSim availability.

---

## Log

### 2026-06-25 — Project scaffolded
- Created repo structure (rtl / tb / sim / quartus / sw / docs).
- Knowledge/plan remains in vault: `second-brain/04 Projects/Future Projects.md`.
- Next: Step 1 — binary market-data parser + testbench.

### 2026-06-25 — PC environment bring-up
- New machine (Windows 11). Found: Python 3.12.6, Git, Chocolatey. No FPGA tools yet.
- Toolchain decision (native Windows — no WSL, reconsidered after first pass):
  - **Synthesis / board:** Quartus Prime Lite **25.1** (free, no license).
  - **Sim loop:** cocotb 2.0 + **Icarus Verilog** + GTKWave — all native Windows, no license.
    Verilator (faster, via WSL2) and Questa-Altera (vendor-accurate, bundled w/ Quartus)
    kept as optional upgrades; the cocotb testbenches are simulator-agnostic.
- Installed `cocotb 2.0.1` + `pytest` into `.venv`. Note cocotb 2.0 API: runner moved to
  `cocotb_tools.runner`, `Clock(unit=...)` is singular.
- Scaffolded `sim/smoke/` (registered adder + cocotb test + `runtest.py` no-make runner).
- Pending (user steps): `choco install iverilog gtkwave -y` (admin) → then run the smoke
  test; download/install Quartus Lite 25.1; install USB-Blaster driver for the DE10-Lite.

### 2026-07-12 — Step 1 DONE: parser implemented + testbench hardened (9/9 green)
- Implemented `rtl/parser.sv`: single registered output stage, pass-through ready
  (`s_ready = !m_valid || m_ready`). All 5 original contract tests green.
- **Measured (Icarus sim):** latency **1 cycle** (input-accept → output-valid);
  sustained throughput **100 msgs in 101 cycles ≈ 0.99 msg/cycle** (the +1 is
  pipeline fill — steady state is 1 msg/cycle); zero loss under random backpressure.
- Hardened the suite (5 → 9 tests): idle-gap streams (exact beat count — catches
  duplicate-beat bugs), synchronous reset mid-stream with a parked output beat,
  sustained-throughput measurement, malformed-message policy (`valid=0` frames
  pass through with `msg_valid_flag=0` — the *book* drops them, the parser never
  loses framing).
- Fixed a real harness gap: `runtest.py` exited 0 even with failing tests
  (cocotb 2.0 runner doesn't raise). Runners now propagate `get_results()` →
  proper exit code, so CI can't show green on red.
- fmax / LE usage: needs Quartus (September, in person). Sim covers function +
  cycle counts only.

### 2026-07-12 — Step 3 DONE: mini order book (12/12 green)
- `rtl/order_book.sv`: 8 price levels/side in a **register file** (all entries
  visible in one cycle for match + best-of; BRAM would serialize), CAM-style
  price match, priority encoders for hit/free-slot, comparator best-of tree.
- Semantics: ADD (merge saturating at 4095 / allocate / drop-on-full),
  MODIFY (qty=0 deletes; miss drops), DELETE (miss drops), RSVD + malformed
  (`msg_valid_flag=0`) drop. One snapshot beat out per message with
  best bid/ask px+qty+valid, `crossed`, `dropped`.
- Microarchitecture: regfile written at the accept edge (match is combinational
  on the input — the likely critical path for Quartus later), best-of tree
  registered the following edge → **2-cycle latency**, matches the plan target.
  Whole-pipeline stall on `m_valid && !m_ready`, so backpressure loses nothing.
- **Measured (Icarus sim):** latency **2 cycles** (asserted exactly, not just
  logged); **100 msgs in 102 cycles ≈ 0.98 msg/cycle** (1/cycle steady state).
- Verification: golden `BookModel` (tb/common/models.py) scoreboards *every*
  output beat field-for-field; 600-op weighted-random soak + directed edge
  cases: empty-book ops, full depth (9th price drops, merge-on-full works),
  crossed books (flag raise/clear incl. the == boundary), qty saturation,
  malformed frames, backpressure with full scoreboard.

### 2026-07-12 — Steps 2+4 DONE: fixed-point price calc + imbalance signal (9/9 green)
- `rtl/signal_engine.sv` folds the plan's step 2 (price calculator) and step 4
  (imbalance signal) into one registered stage consuming book snapshots:
  - **midprice** kept as `mid_px_x2 = bid+ask` — Q15.1 fixed point (half-tick
    units). Avoids the `>>1` truncation error AND overflow (16b+16b fits 17b
    exactly). The half tick is real: mid(100,101) = 100.5 = 201 half-ticks.
  - **spread** signed 17-bit (`ask − bid`; negative ⇔ crossed book).
  - **imbalance** signed 13-bit (`bid_qty − ask_qty` at best).
  - **sig** = BUY/SELL only when `book_ok` (two-sided, uncrossed) and
    |imbalance| strictly exceeds `IMB_THRESH` (param, default 64); else HOLD.
    One-sided books output zeroed quantities (two-sided math is undefined).
  - Best prices forwarded (registered) for downstream order pricing.
- **Measured (Icarus sim):** latency **1 cycle** (asserted exact); **100 beats
  in 101 cycles ≈ 0.99/cycle** (1/cycle steady state).
- Verification: threshold boundary pinned on both sides (±T holds, ±(T+1)
  fires), fixed-point exactness (odd sums, 0xFFFF+0xFFFF), one-sided/empty
  books, crossed + touching (==) books never fire, 500-snapshot random
  scoreboard, backpressure. On-board LED mapping of sig happens in September.

### 2026-07-12 — Step 7 (sim subset) DONE: hardware risk gate (12/12 green)
- `rtl/risk_check.sv`: four **parallel** pre-trade checks — order size, price
  band, signed position limit (longs *and* shorts), cumulative-notional cap
  (the sim-feasible stand-in for the plan's daily-loss limit; a true P&L gate
  needs marked-to-market state — noted as future work). `reject_reasons`
  reports *every* failing check, which is free in hardware (parallel guards,
  not a software priority chain).
- The interesting property: state updates on accepted orders at the same edge
  the decision registers, so back-to-back orders at 1/cycle are each judged
  against post-previous-order state — no stale-state hazard. Pinned by
  `test_sustained_throughput` (100 stateful orders, 101 cycles, exact model).
- **Measured (Icarus sim):** latency **1 cycle** (asserted exact); **100
  orders in 101 cycles ≈ 0.99/cycle**.
- Verification: golden `RiskModel`; every limit tested at boundary−1 /
  boundary / boundary+1 (`==` accepts everywhere); rejects proven not to move
  position or burn notional budget; multi-reason rejects; `order_req=0`
  pass-through beats; 500-beat boundary-heavy random scoreboard; backpressure.
- Testbench builds the DUT with tight limits via RTL parameter overrides
  (cocotb `parameters=`) — boundaries reachable in a handful of beats.

### 2026-06-26 — Sim environment validated
- Installed Icarus Verilog 11.0.0 + GTKWave 3.3.100 (Chocolatey, admin shell).
- Smoke test **PASS** (`sim/smoke/runtest.py`): SystemVerilog → Icarus → cocotb 2.0.1
  loop confirmed working, native Windows, ~120k ns/s. Fixed cocotb 2.0 `sources=` API.
- Sim/test toolchain is DONE. Remaining setup: Quartus Lite 25.1 + USB-Blaster driver
  (synthesis + flashing the real board). Next design work: Step 1 — market-data parser.
