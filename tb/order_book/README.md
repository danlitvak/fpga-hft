# Order book testbench (Step 3)

cocotb testbench for [`rtl/order_book.sv`](../../rtl/order_book.sv) — mini order book,
one symbol, 8 price levels/side in a register file, comparator best-of tree.
Every test scoreboards the DUT against the golden `BookModel` in
[`tb/common/models.py`](../common/models.py), field-for-field on every output beat.

## Contract

- Input: parsed message stream (`parser.sv` output fields), valid/ready.
- Output: one post-update snapshot beat per message — best bid/ask (px, qty, valid),
  `crossed` (best_bid ≥ best_ask), `dropped` (message made no book change).
- Ops: `00`=ADD (merge saturating / allocate; full or qty=0 → drop), `01`=MODIFY
  (qty=0 deletes; miss → drop), `10`=DELETE (miss → drop), `11`=RSVD (drop).
  `msg_valid_flag=0` (malformed) → drop. Side: 1=bid, 0=ask.
- **2-cycle** registered latency, **1 msg/cycle**, whole-pipeline stall on backpressure.

## Run

```powershell
.\.venv\Scripts\Activate.ps1
python tb\order_book\runtest.py                  # run the suite
$env:WAVES = 1; python tb\order_book\runtest.py  # + waveform -> sim_build\dump.fst
```

## Tests (12/12 green as of 2026-07-12)

| Test | Checks |
|------|--------|
| `test_reset_idle`               | no beat, both sides invalid after reset |
| `test_empty_book_ops`           | MOD/DEL/RSVD on empty book → dropped |
| `test_adds_and_best_tracking`   | best bid = max px, best ask = min px, merge qty |
| `test_modify_delete_promotion`  | delete/zero best level → next-best promotes |
| `test_full_depth`               | 9th price drops; merge-on-full works; DEL frees a slot |
| `test_crossed_book`             | bid ≥ ask raises `crossed`, clears on uncross |
| `test_qty_saturation`           | merged qty saturates at 4095, no wraparound |
| `test_malformed_dropped`        | `valid=0` frames never touch the book |
| `test_random_scoreboard`        | 600 weighted-random ops vs golden model |
| `test_backpressure_scoreboard`  | random `m_ready` stalls, model still matches |
| `test_latency`                  | accept → snapshot exactly 2 cycles |
| `test_sustained_throughput`     | 100 msgs ≤ 103 cycles (measures msg/cycle) |

**Measured:** latency 2 cycles · 100 msgs in 102 cycles ≈ 0.98 msg/cycle
(1/cycle steady state). fmax / LEs pending Quartus (September).
