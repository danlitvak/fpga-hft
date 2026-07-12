# Full-pipeline integration testbench

End-to-end cocotb testbench for [`rtl/pipeline_top.sv`](../../rtl/pipeline_top.sv):

```
sw/feedgen.py ─► parser ─► order_book ─► signal_engine ─► risk_check ─► scoreboard
 (fake feed)     1 cyc       2 cyc          1 cyc           1 cyc
```

Stimulus comes from the **fake exchange feed generator** ([`sw/feedgen.py`](../../sw/feedgen.py),
seeded/deterministic — the same tool that will drive the real board over UART in
September). Every output beat is checked field-for-field (10 fields: signal +
decision quantities + risk decision + risk state) against the composed golden
models in [`tb/common/models.py`](../common/models.py).

The DUT is built with tightened limits (`test_pipeline.PARAMS`) so 2000 messages
genuinely exercise BUY/SELL signals, accepted orders, and BAND / POSITION /
NOTIONAL rejects end-to-end.

## Run

```powershell
.\.venv\Scripts\Activate.ps1
python tb\integration\runtest.py
$env:WAVES = 1; python tb\integration\runtest.py   # + waveform -> sim_build\dump.fst
```

## Tests (5/5 green as of 2026-07-12)

| Test | Checks |
|------|--------|
| `test_e2e_feedgen_scoreboard`     | 2000 gap-paced feed msgs, 10 fields/beat vs model + coverage floor (BUY+SELL, accepts, BAND/POS/NOTIONAL rejects, crossed episodes) |
| `test_e2e_latency`                | wire-to-decision = **5 cycles**, tb count AND on-die `latency_counter` agree |
| `test_e2e_sustained_throughput`   | 300 back-to-back msgs in ≤ n+7 cycles → **1 msg/cycle** |
| `test_e2e_backpressure`           | 600 msgs vs randomly stalling consumer: zero loss/corruption |
| `test_e2e_latency_counter_rearms` | on-die probe re-arms after a burst; only empty-pipe entries measured |

**Measured (Icarus sim, seed 42):** latency **5 cycles** (1+2+1+1) · **300 msgs in
305 cycles ≈ 0.98 msg/cycle** · coverage: 584 BUY / 620 SELL signals, 15 accepted
orders, 1189 rejects across 3 reasons, 517 one-sided/crossed beats.
fmax / LEs / ns-per-message pending Quartus (September).
