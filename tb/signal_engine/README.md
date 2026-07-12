# Signal engine testbench (Steps 2+4)

cocotb testbench for [`rtl/signal_engine.sv`](../../rtl/signal_engine.sv) — the
fixed-point price calculator + imbalance signal, one registered pipeline stage.
Scoreboarded against `SignalModel` in [`tb/common/models.py`](../common/models.py).

## Contract

- Input: book snapshot beats (`order_book.sv` output fields), valid/ready.
- Outputs per beat: `mid_px_x2` (Q15.1 — midprice in half-ticks; 17-bit sum, exact
  and overflow-free), signed `spread` (negative ⇔ crossed), signed `imbalance`
  (`bid_qty − ask_qty` at best), `sig` (00 HOLD / 01 BUY / 10 SELL), `book_ok`,
  forwarded best prices for downstream order pricing.
- Decision: fires only when `book_ok` (two-sided, uncrossed) and |imbalance|
  **exceeds** `IMB_THRESH` (default 64). One-sided books read zeros + HOLD.
- **1-cycle** registered latency, **1 beat/cycle**, no loss on backpressure.

## Run

```powershell
.\.venv\Scripts\Activate.ps1
python tb\signal_engine\runtest.py
$env:WAVES = 1; python tb\signal_engine\runtest.py   # + waveform
```

## Tests (9/9 green as of 2026-07-12)

| Test | Checks |
|------|--------|
| `test_reset_idle`            | HOLD, `book_ok`=0, no beat after reset |
| `test_threshold_boundaries`  | ±T holds, ±(T+1) fires — strict inequality pinned |
| `test_fixed_point_exactness` | odd-sum half tick exact; 0xFFFF+0xFFFF no overflow |
| `test_one_sided_book`        | bid-only/ask-only/empty → zeros, HOLD |
| `test_crossed_holds`         | crossed + touching books never fire; spread < 0 |
| `test_random_scoreboard`     | 500 random snapshots vs model, every field |
| `test_backpressure_scoreboard` | random `m_ready` stalls, no loss |
| `test_latency`               | accept → valid exactly 1 cycle |
| `test_sustained_throughput`  | 100 beats ≤ 102 cycles |

**Measured:** latency 1 cycle · ≈ 0.99 beat/cycle sustained (1/cycle steady state).
