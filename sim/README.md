# Simulation

Fast "edit RTL → test in seconds" loop using **cocotb** (Python testbenches) with
**Icarus Verilog** + **GTKWave** — all native Windows, no WSL, no license.
Quartus is only needed for synthesis and flashing the real board.

## One-time setup (native Windows)

1. Simulator + waveform viewer — run once in an **Administrator** terminal:

   ```powershell
   choco install iverilog gtkwave -y
   ```

2. Python deps (no admin needed):

   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r sim\requirements.txt
   ```

## Run the smoke test (verifies the toolchain)

```powershell
.\.venv\Scripts\Activate.ps1
python sim\smoke\runtest.py
```

A green `** TEST ... PASS **` means SystemVerilog → Icarus → cocotb is wired up correctly.
Once confirmed, delete `sim/smoke/` and we start Step 1 (the market-data parser).

## Waveforms

```powershell
$env:WAVES = 1; python sim\smoke\runtest.py    # writes sim_build\dump.fst
gtkwave sim\smoke\sim_build\dump.fst
```

## Upgrade path (only if needed)

Icarus 11 covers a solid SystemVerilog-2012 subset — plenty for this project. The cocotb
testbenches don't change if we ever switch simulators:

- **Verilator (fastest)** — for large regressions; smoothest under WSL2 (`SIM=verilator`).
- **Questa-Altera** — vendor-accurate 4-state sim, bundled with Quartus (free node-locked
  license).

## Layout convention

- `rtl/`  — synthesizable SystemVerilog
- `tb/`   — cocotb testbenches for real modules (one folder per DUT)
- `sim/`  — run scripts; `sim/smoke/` is the throwaway environment check
