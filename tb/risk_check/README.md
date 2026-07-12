# Risk check testbench (Step 7, sim subset)

cocotb testbench for [`rtl/risk_check.sv`](../../rtl/risk_check.sv) — the stateful
pre-trade risk gate. Built with tight limits (parameters passed by `runtest.py`,
mirrored in `LIMITS`) so every boundary is a few beats away. Scoreboarded against
`RiskModel` in [`tb/common/models.py`](../common/models.py).

## Contract

Four parallel checks per order beat, decision + state registered in 1 cycle:

| Check | Rule | reject_reasons bit |
|-------|------|--------------------|
| SIZE     | `0 < qty ≤ MAX_ORDER_QTY` | 0 |
| BAND     | `PX_MIN ≤ px ≤ PX_MAX`    | 1 |
| POSITION | `\|position ± qty\| ≤ POS_LIMIT` (signed, shorts too) | 2 |
| NOTIONAL | `notional_used + px·qty ≤ NOTIONAL_LIMIT` | 3 |

- State (`position`, `notional_used`) moves **only on accepted orders**, at the
  decision edge — order N+1 is judged against post-N state at 1 order/cycle.
- All failing reasons report simultaneously (parallel guards, not a priority chain).
- `order_req=0` beats pass through (`checked=0`), keeping 1 beat/message end-to-end.
- Limits at exactly the boundary are legal (`==` accepts everywhere).

## Run

```powershell
.\.venv\Scripts\Activate.ps1
python tb\risk_check\runtest.py
```

## Tests (12/12 green as of 2026-07-12)

| Test | Checks |
|------|--------|
| `test_reset_idle`           | flat position, zero notional, no beat |
| `test_accept_and_state`     | buys/sells move signed position, notional accumulates |
| `test_size_reject`          | qty 0 and MAX+1 reject; qty == MAX accepts |
| `test_band_reject`          | px MIN−1 / MAX+1 reject; boundaries accept |
| `test_position_limit`       | +limit exact, +limit+1 rejects, sells free room, −limit symmetric |
| `test_notional_limit`       | budget to exactly the cap; rejects don't burn budget |
| `test_multi_reason`         | worst-case order reports all 4 reasons at once |
| `test_non_req_passthrough`  | garbage no-order beats touch nothing |
| `test_random_scoreboard`    | 500 boundary-heavy beats vs model |
| `test_backpressure_scoreboard` | random stalls, state still exact |
| `test_latency`              | accept → decision exactly 1 cycle |
| `test_sustained_throughput` | 100 orders/101 cycles, stateful, no stale-state hazard |

**Measured:** latency 1 cycle · ≈ 0.99 order/cycle sustained (1/cycle steady state).
