# Build Log

Chronological engineering log. One entry per work session / milestone.
Record measurements as each pipeline version lands.

## Measurements table

| Module        | Latency  | Throughput  | fmax | LEs used | Notes |
|---------------|----------|-------------|------|----------|-------|
| Parser        | 1 cycle (sim-measured) | 1 msg/cycle sustained (100 msgs in 101 cyc) | TBD (Quartus, Sept) | TBD (Quartus, Sept) | 9/9 cocotb tests |
| Book update   | —        | —           | —    | —        |       |
| Signal engine | —        | —           | —    | —        |       |
| Risk check    | —        | —           | —    | —        |       |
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

### 2026-06-26 — Sim environment validated
- Installed Icarus Verilog 11.0.0 + GTKWave 3.3.100 (Chocolatey, admin shell).
- Smoke test **PASS** (`sim/smoke/runtest.py`): SystemVerilog → Icarus → cocotb 2.0.1
  loop confirmed working, native Windows, ~120k ns/s. Fixed cocotb 2.0 `sources=` API.
- Sim/test toolchain is DONE. Remaining setup: Quartus Lite 25.1 + USB-Blaster driver
  (synthesis + flashing the real board). Next design work: Step 1 — market-data parser.
