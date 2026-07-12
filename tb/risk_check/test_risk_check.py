"""cocotb testbench for rtl/risk_check.sv (Step 7 sim subset: risk gate).

The DUT is built with the tight LIMITS below (runtest.py passes them as RTL
parameters) so every boundary is reachable in a few beats. All tests
scoreboard against tb/common/models.py:RiskModel — including the stateful
back-to-back case where order N+1 must be judged against post-order-N state.

Run:  python tb/risk_check/runtest.py    (repo root, with .venv active)
"""

import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ReadOnly, RisingEdge

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tb/
from common.models import (  # noqa: E402
    RJ_BAND, RJ_NOTIONAL, RJ_POS, RJ_SIZE, RiskModel,
)

LIMITS = {
    "max_order_qty": 100,
    "px_min": 50,
    "px_max": 200,
    "pos_limit": 300,
    "notional_limit": 100_000,
}
POSW = 24


def new_model():
    return RiskModel(**LIMITS)


def order(side, px, qty):
    return {"req": 1, "side": side, "px": px, "qty": qty}


def no_order(px=0, qty=0):
    return {"req": 0, "side": 0, "px": px, "qty": qty}


BUY, SELL = 1, 0


def to_signed(v, bits):
    return v - (1 << bits) if v >= (1 << (bits - 1)) else v


def sample_outputs(dut):
    return {
        "checked": int(dut.checked.value),
        "accept": int(dut.accept.value),
        "reject_reasons": int(dut.reject_reasons.value),
        "position": to_signed(int(dut.position.value), POSW),
        "notional_used": int(dut.notional_used.value),
    }


async def reset_dut(dut):
    dut.rst.value = 1
    dut.s_valid.value = 0
    dut.m_ready.value = 1
    dut.order_req.value = 0
    dut.order_side.value = 0
    dut.order_px.value = 0
    dut.order_qty.value = 0
    for _ in range(3):
        await RisingEdge(dut.clk)
    dut.rst.value = 0
    await RisingEdge(dut.clk)


async def input_driver(dut, beats):
    for b in beats:
        dut.order_req.value = b["req"]
        dut.order_side.value = b["side"]
        dut.order_px.value = b["px"]
        dut.order_qty.value = b["qty"]
        dut.s_valid.value = 1
        while True:
            await ReadOnly()
            sr = dut.s_ready.value
            accepted = sr.is_resolvable and int(sr) == 1
            await RisingEdge(dut.clk)
            if accepted:
                break
    dut.s_valid.value = 0


async def output_monitor(dut, sink):
    while True:
        await ReadOnly()
        mv, mr = dut.m_valid.value, dut.m_ready.value
        if mv.is_resolvable and mr.is_resolvable and int(mv) == 1 and int(mr) == 1:
            sink.append(sample_outputs(dut))
        await RisingEdge(dut.clk)


async def ready_driver(dut, p_ready):
    while True:
        dut.m_ready.value = 1 if random.random() < p_ready else 0
        await RisingEdge(dut.clk)


async def collect(dut, sink, n, budget):
    for _ in range(budget):
        if len(sink) >= n:
            return
        await RisingEdge(dut.clk)


async def run_scoreboard(dut, beats, budget_per_msg=3, name=""):
    model = new_model()
    exp = [model.check(b["req"], b["side"], b["px"], b["qty"]) for b in beats]
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))
    await input_driver(dut, beats)
    await collect(dut, sink, len(beats), budget=len(beats) * budget_per_msg + 50)
    assert len(sink) >= len(beats), f"{name}: got {len(sink)}/{len(beats)} beats"
    for i, (e, g) in enumerate(zip(exp, sink)):
        assert g == e, f"{name} beat {i} ({beats[i]}): expected {e}, got {g}"
    return sink


# --- tests ---------------------------------------------------------------------
@cocotb.test()
async def test_reset_idle(dut):
    """After reset: no beat, flat position, zero notional."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    await ReadOnly()
    assert int(dut.m_valid.value) == 0
    assert int(dut.position.value) == 0
    assert int(dut.notional_used.value) == 0


@cocotb.test()
async def test_accept_and_state(dut):
    """Clean orders accepted; position signed both ways; notional accumulates."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    sink = await run_scoreboard(dut, [
        order(BUY, 100, 10),      # pos +10, notional 1000
        order(SELL, 60, 4),       # pos +6,  notional 1240
        order(SELL, 100, 30),     # pos -24 (short), notional 4240
    ], name="accept")
    assert sink[-1]["position"] == -24 and sink[-1]["notional_used"] == 4240
    assert all(b["accept"] == 1 for b in sink)


@cocotb.test()
async def test_size_reject(dut):
    """qty > MAX and qty == 0 reject with SIZE; qty == MAX accepts (boundary)."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    q = LIMITS["max_order_qty"]
    sink = await run_scoreboard(dut, [
        order(BUY, 100, q + 1),
        order(BUY, 100, 0),
        order(BUY, 100, q),
    ], name="size")
    assert sink[0]["reject_reasons"] & RJ_SIZE
    assert sink[1]["reject_reasons"] & RJ_SIZE
    assert sink[2]["accept"] == 1
    assert sink[1]["position"] == 0, "rejected orders must not move state"


@cocotb.test()
async def test_band_reject(dut):
    """px outside [PX_MIN, PX_MAX] rejects with BAND; boundaries accept."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    lo, hi = LIMITS["px_min"], LIMITS["px_max"]
    sink = await run_scoreboard(dut, [
        order(BUY, lo - 1, 5),
        order(BUY, hi + 1, 5),
        order(BUY, lo, 5),
        order(BUY, hi, 5),
    ], name="band")
    assert sink[0]["reject_reasons"] & RJ_BAND
    assert sink[1]["reject_reasons"] & RJ_BAND
    assert sink[2]["accept"] == 1 and sink[3]["accept"] == 1


@cocotb.test()
async def test_position_limit(dut):
    """Longs to exactly +limit accept; one more share rejects; sells free room;
    shorts hit the symmetric -limit."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    q, lim = LIMITS["max_order_qty"], LIMITS["pos_limit"]
    n_fill = lim // q                       # 3 buys of 100 -> pos = 300 = limit
    beats = [order(BUY, 50, q) for _ in range(n_fill)]
    beats += [order(BUY, 50, 1)]            # 301 -> POS reject
    beats += [order(SELL, 50, q)]           # frees room
    beats += [order(BUY, 50, q)]            # fits again
    # drive to the short limit: from +300 -> -300 is 6 sells of 100
    beats += [order(SELL, 50, q) for _ in range(2 * n_fill)]
    beats += [order(SELL, 50, 1)]           # -301 -> POS reject
    sink = await run_scoreboard(dut, beats, name="position")
    assert sink[n_fill - 1]["accept"] == 1 and sink[n_fill - 1]["position"] == lim
    assert sink[n_fill]["reject_reasons"] & RJ_POS
    assert sink[n_fill + 1]["accept"] == 1
    assert sink[-2]["position"] == -lim
    assert sink[-1]["reject_reasons"] & RJ_POS


@cocotb.test()
async def test_notional_limit(dut):
    """Cumulative notional to exactly the limit accepts; the next order
    rejects with NOTIONAL and rejections stop burning budget."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    # alternate buy/sell (keeps |pos| <= 100) at 5000 notional per order:
    # 20 orders -> exactly 100_000 = limit; 21st must reject.
    beats = [order(BUY if i % 2 == 0 else SELL, 50, 100) for i in range(20)]
    beats += [order(BUY, 50, 1), order(SELL, 50, 1)]
    sink = await run_scoreboard(dut, beats, name="notional")
    assert sink[19]["accept"] == 1, "hitting the limit exactly is still legal"
    assert sink[19]["notional_used"] == LIMITS["notional_limit"]
    assert sink[20]["reject_reasons"] & RJ_NOTIONAL
    assert sink[21]["reject_reasons"] & RJ_NOTIONAL
    assert sink[21]["notional_used"] == LIMITS["notional_limit"], \
        "rejected orders must not consume notional budget"


@cocotb.test()
async def test_multi_reason(dut):
    """A terrible order reports EVERY failing check, not just the first."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    sink = await run_scoreboard(dut, [
        order(BUY, 0, 0),                   # SIZE (0) + BAND (px<min)
        order(BUY, 4000, 4095),             # SIZE + BAND + POS + NOTIONAL
    ], name="multi-reason")
    assert sink[0]["reject_reasons"] == (RJ_SIZE | RJ_BAND)
    assert sink[1]["reject_reasons"] == (RJ_SIZE | RJ_BAND | RJ_POS | RJ_NOTIONAL)


@cocotb.test()
async def test_non_req_passthrough(dut):
    """order_req=0 beats flow through checked=0 and touch nothing."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    sink = await run_scoreboard(dut, [
        order(BUY, 100, 10),
        no_order(px=9999, qty=4095),        # garbage fields must be ignored
        no_order(),
        order(SELL, 100, 10),
    ], name="passthrough")
    assert sink[1]["checked"] == 0 and sink[1]["accept"] == 0
    assert sink[1]["position"] == 10 and sink[1]["notional_used"] == 1000
    assert sink[3]["position"] == 0


def rand_beats(n, seed):
    """Boundary-heavy random mix of orders and pass-through beats."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        if rng.random() < 0.3:
            out.append(no_order(px=rng.randint(0, 65535), qty=rng.randint(0, 4095)))
            continue
        px = rng.choice([
            rng.randint(30, 230),                       # around the band
            LIMITS["px_min"], LIMITS["px_max"],         # exact boundaries
            LIMITS["px_min"] - 1, LIMITS["px_max"] + 1,
        ])
        qty = rng.choice([
            rng.randint(0, 140),
            LIMITS["max_order_qty"], LIMITS["max_order_qty"] + 1, 0,
        ])
        out.append(order(rng.choice([BUY, SELL]), px, qty))
    return out


@cocotb.test()
async def test_random_scoreboard(dut):
    """500 boundary-heavy random beats vs the golden model, every field."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    await run_scoreboard(dut, rand_beats(500, seed=21), name="random")


@cocotb.test()
async def test_backpressure_scoreboard(dut):
    """Random m_ready stalls: decisions and state still exact."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    cocotb.start_soon(ready_driver(dut, p_ready=0.5))
    await run_scoreboard(dut, rand_beats(250, seed=22), budget_per_msg=8,
                         name="backpressure")


@cocotb.test()
async def test_latency(dut):
    """Accept -> decision-valid must be exactly 1 cycle."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)

    b = order(BUY, 100, 10)
    dut.order_req.value = b["req"]
    dut.order_side.value = b["side"]
    dut.order_px.value = b["px"]
    dut.order_qty.value = b["qty"]
    dut.s_valid.value = 1
    while True:
        await ReadOnly()
        accepted = dut.s_ready.value.is_resolvable and int(dut.s_ready.value) == 1
        await RisingEdge(dut.clk)
        if accepted:
            break
    dut.s_valid.value = 0

    cycles = 1
    while True:
        await ReadOnly()
        mv = dut.m_valid.value
        if mv.is_resolvable and int(mv) == 1:
            break
        await RisingEdge(dut.clk)
        cycles += 1
        assert cycles <= 64, "m_valid never asserted within 64 cycles"

    assert cycles == 1, f"risk latency {cycles} cycles, expected 1"
    dut._log.info(f"Risk check latency = {cycles} cycle (accept -> decision)")


@cocotb.test()
async def test_sustained_throughput(dut):
    """100 back-to-back orders at 1/cycle - each judged against post-previous
    state (the no-stale-state hazard check)."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)

    n = 100
    beats = [order(BUY if i % 2 == 0 else SELL, 50 + (i % 100), 1 + (i % 100))
             for i in range(n)]
    model = new_model()
    exp = [model.check(b["req"], b["side"], b["px"], b["qty"]) for b in beats]
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))

    cycles = 0
    drv = cocotb.start_soon(input_driver(dut, beats))
    while len(sink) < n:
        await RisingEdge(dut.clk)
        cycles += 1
        assert cycles < n + 20, f"throughput: {len(sink)}/{n} after {cycles} cycles"
    await drv

    assert cycles <= n + 2, f"sustained: {n} orders took {cycles} cycles"
    for i, (e, g) in enumerate(zip(exp, sink)):
        assert g == e, f"throughput beat {i}: expected {e}, got {g}"
    dut._log.info(f"Risk check throughput: {n} orders in {cycles} cycles "
                  f"= {n/cycles:.3f}/cycle sustained, stateful")
