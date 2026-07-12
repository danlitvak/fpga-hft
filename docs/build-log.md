# Build Log

Chronological engineering log. One entry per work session / milestone.
Record measurements as each pipeline version lands.

## Measurements table

| Module        | Latency  | Throughput  | fmax | LEs used | Notes |
|---------------|----------|-------------|------|----------|-------|
| Parser        | —        | —           | —    | —        |       |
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

### 2026-06-26 — Sim environment validated
- Installed Icarus Verilog 11.0.0 + GTKWave 3.3.100 (Chocolatey, admin shell).
- Smoke test **PASS** (`sim/smoke/runtest.py`): SystemVerilog → Icarus → cocotb 2.0.1
  loop confirmed working, native Windows, ~120k ns/s. Fixed cocotb 2.0 `sources=` API.
- Sim/test toolchain is DONE. Remaining setup: Quartus Lite 25.1 + USB-Blaster driver
  (synthesis + flashing the real board). Next design work: Step 1 — market-data parser.
