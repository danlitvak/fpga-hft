# Parser testbench (Step 1)

cocotb testbench for [`rtl/parser.sv`](../../rtl/parser.sv) — the binary market-data parser.
Test-driven: the suite is **red against the stub** and goes **green** as you implement the module.

## Interface contract (what the tests assume)

Input stream `s_*`, output stream `m_*`, valid/ready handshake on both sides.
Packed 38-bit message in `s_data`, MSB-first:

| Field            | Width | Bits      |
|------------------|-------|-----------|
| `msg_type`       | 2     | `[37:36]` |
| `symbol_id`      | 6     | `[35:30]` |
| `price`          | 16    | `[29:14]` |
| `quantity`       | 12    | `[13:2]`  |
| `side`           | 1     | `[1]`     |
| `valid`          | 1     | `[0]` → `msg_valid_flag` |

- Transfer occurs on `s_valid && s_ready` (in) / `m_valid && m_ready` (out).
- Outputs **registered**: parsed fields + `m_valid` appear 1 cycle after accept.
- **1 message/cycle** throughput; **no data loss** under output backpressure.
- `rst` synchronous, active-high.

## Run

```powershell
.\.venv\Scripts\Activate.ps1
python tb\parser\runtest.py                  # run the suite
$env:WAVES = 1; python tb\parser\runtest.py  # + waveform -> open tb\parser\sim_build\dump.fst in GTKWave
```

## Tests (9/9 green as of 2026-07-12)

| Test | Checks |
|------|--------|
| `test_reset_idle`                 | `m_valid` low after reset |
| `test_directed`                   | 3 known messages, exact fields |
| `test_random_throughput`          | 200 random msgs, 1/cycle, scoreboard |
| `test_backpressure`               | random `m_ready` stalls, no loss |
| `test_idle_gaps`                  | idle cycles between msgs → exact beat count (no dups) |
| `test_reset_midstream`            | sync reset with a parked output beat → clean restart |
| `test_sustained_throughput`       | 100 msgs ≤ 102 cycles (measures msg/cycle) |
| `test_malformed_flag_passthrough` | `valid=0` frames pass with flag low, in order |
| `test_latency`                    | accept→valid = 1 cycle |

**Measured:** latency 1 cycle · sustained ≈ 0.99 msg/cycle (1/cycle steady state).
Recorded in `docs/build-log.md`; fmax / LEs pending Quartus (September).
