"""cocotb testbench for rtl/signal_engine.sv (Steps 2+4: price calc + signal).

Drives raw book-snapshot beats and scoreboards every output field against
tb/common/models.py:SignalModel, including exact fixed-point (Q15.1 half-tick
midprice) and signed (spread, imbalance) arithmetic and threshold boundaries.

Run:  python tb/signal_engine/runtest.py    (repo root, with .venv active)
"""

import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ReadOnly, RisingEdge

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tb/
from common.models import SIG_BUY, SIG_HOLD, SIG_SELL, SignalModel  # noqa: E402

PW, QW = 16, 12
THRESH = 64                                 # must match RTL default IMB_THRESH
IN_KEYS = ["best_bid_valid", "best_bid_px", "best_bid_qty",
           "best_ask_valid", "best_ask_px", "best_ask_qty", "crossed"]


def snap(bb=None, ba=None, crossed=None):
    """Build a book-snapshot beat. bb/ba = (px, qty) or None for one-sided."""
    s = {
        "best_bid_valid": int(bb is not None),
        "best_bid_px": bb[0] if bb else 0,
        "best_bid_qty": bb[1] if bb else 0,
        "best_ask_valid": int(ba is not None),
        "best_ask_px": ba[0] if ba else 0,
        "best_ask_qty": ba[1] if ba else 0,
    }
    # crossed is consistent with prices unless explicitly overridden
    s["crossed"] = (int(bb is not None and ba is not None and bb[0] >= ba[0])
                    if crossed is None else crossed)
    return s


def to_signed(v, bits):
    return v - (1 << bits) if v >= (1 << (bits - 1)) else v


def sample_outputs(dut):
    return {
        "sig": int(dut.sig.value),
        "mid_px_x2": int(dut.mid_px_x2.value),
        "spread": to_signed(int(dut.spread.value), PW + 1),
        "imbalance": to_signed(int(dut.imbalance.value), QW + 1),
        "book_ok": int(dut.book_ok.value),
        "fwd_bid_px": int(dut.fwd_bid_px.value),
        "fwd_ask_px": int(dut.fwd_ask_px.value),
    }


async def reset_dut(dut):
    dut.rst.value = 1
    dut.s_valid.value = 0
    dut.m_ready.value = 1
    for k in IN_KEYS:
        getattr(dut, k).value = 0
    for _ in range(3):
        await RisingEdge(dut.clk)
    dut.rst.value = 0
    await RisingEdge(dut.clk)


async def input_driver(dut, snaps):
    for s in snaps:
        for k in IN_KEYS:
            getattr(dut, k).value = s[k]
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


async def run_scoreboard(dut, snaps, budget_per_msg=3, name=""):
    model = SignalModel(imb_thresh=THRESH)
    exp = [model.evaluate(s) for s in snaps]
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))
    await input_driver(dut, snaps)
    await collect(dut, sink, len(snaps), budget=len(snaps) * budget_per_msg + 50)
    assert len(sink) >= len(snaps), f"{name}: got {len(sink)}/{len(snaps)} beats"
    for i, (e, g) in enumerate(zip(exp, sink)):
        assert g == e, f"{name} beat {i} ({snaps[i]}): expected {e}, got {g}"
    return sink


# --- tests ---------------------------------------------------------------------
@cocotb.test()
async def test_reset_idle(dut):
    """After reset with no input: no beat, sig=HOLD, book_ok low."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    await ReadOnly()
    assert int(dut.m_valid.value) == 0
    assert int(dut.sig.value) == SIG_HOLD
    assert int(dut.book_ok.value) == 0


@cocotb.test()
async def test_threshold_boundaries(dut):
    """imbalance must EXCEED +/-THRESH: +T/-T hold, +T+1 buys, -T-1 sells."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    snaps = [
        snap(bb=(100, 500 + THRESH),     ba=(101, 500)),  # imb = +T   -> HOLD
        snap(bb=(100, 500 + THRESH + 1), ba=(101, 500)),  # imb = +T+1 -> BUY
        snap(bb=(100, 500),  ba=(101, 500 + THRESH)),     # imb = -T   -> HOLD
        snap(bb=(100, 500),  ba=(101, 500 + THRESH + 1)), # imb = -T-1 -> SELL
        snap(bb=(100, 500),  ba=(101, 500)),              # imb = 0    -> HOLD
    ]
    sink = await run_scoreboard(dut, snaps, name="thresholds")
    assert [b["sig"] for b in sink] == \
        [SIG_HOLD, SIG_BUY, SIG_HOLD, SIG_SELL, SIG_HOLD]


@cocotb.test()
async def test_fixed_point_exactness(dut):
    """Q15.1 midprice is exact (odd sums keep the half tick); no overflow."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    snaps = [
        snap(bb=(100, 10), ba=(101, 10)),        # mid 100.5 -> mid_x2 = 201
        snap(bb=(0xFFFF, 1), ba=(0xFFFF, 1)),    # max sum: 131070, 17 bits, crossed
        snap(bb=(0, 4095), ba=(0xFFFF, 4095)),   # widest spread: 65535
        snap(bb=(7, 1), ba=(8, 4095)),           # imbalance most negative: -4094
    ]
    sink = await run_scoreboard(dut, snaps, name="fixed-point")
    assert sink[0]["mid_px_x2"] == 201, "half-tick midprice must be exact"
    assert sink[1]["mid_px_x2"] == 131070, "16b+16b must not overflow 17b"
    assert sink[2]["spread"] == 65535
    assert sink[3]["imbalance"] == 1 - 4095


@cocotb.test()
async def test_one_sided_book(dut):
    """Bid-only / ask-only / empty books: book_ok=0, HOLD, zeroed quantities."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    snaps = [
        snap(bb=(100, 4095)),                     # huge imbalance but one-sided
        snap(ba=(101, 4095)),
        snap(),                                   # empty book
    ]
    sink = await run_scoreboard(dut, snaps, name="one-sided")
    for b in sink:
        assert b["sig"] == SIG_HOLD and b["book_ok"] == 0
        assert b["mid_px_x2"] == 0 and b["spread"] == 0 and b["imbalance"] == 0


@cocotb.test()
async def test_crossed_holds(dut):
    """Crossed book: quantities still computed, but never a BUY/SELL."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    snaps = [
        snap(bb=(105, 4000), ba=(100, 1)),        # crossed + huge +imbalance
        snap(bb=(100, 1), ba=(100, 4000)),        # touching (==) counts crossed
    ]
    sink = await run_scoreboard(dut, snaps, name="crossed")
    for b in sink:
        assert b["sig"] == SIG_HOLD and b["book_ok"] == 0
    assert sink[0]["spread"] == -5, "crossed spread must go negative"
    assert sink[1]["spread"] == 0


def rand_snaps(n, seed):
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        r = rng.random()
        bb = (rng.randint(95, 110), rng.randint(0, 4095)) if r < 0.8 else None
        ba = (rng.randint(95, 110), rng.randint(0, 4095)) if rng.random() < 0.8 else None
        # qty near the threshold band often, to exercise the decision boundary
        if bb and ba and rng.random() < 0.5:
            base = rng.randint(0, 4000)
            bb = (bb[0], min(4095, base + rng.randint(0, 2 * THRESH)))
            ba = (ba[0], base)
        out.append(snap(bb=bb, ba=ba))
    return out


@cocotb.test()
async def test_random_scoreboard(dut):
    """500 random snapshots (one-sided, crossed, boundary imbalances) vs model."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    await run_scoreboard(dut, rand_snaps(500, seed=11), name="random")


@cocotb.test()
async def test_backpressure_scoreboard(dut):
    """Random m_ready stalls: no beat lost or corrupted."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    cocotb.start_soon(ready_driver(dut, p_ready=0.5))
    await run_scoreboard(dut, rand_snaps(250, seed=12), budget_per_msg=8,
                         name="backpressure")


@cocotb.test()
async def test_latency(dut):
    """Accept -> output-valid must be exactly 1 cycle."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)

    s = snap(bb=(100, 1000), ba=(101, 100))
    for k in IN_KEYS:
        getattr(dut, k).value = s[k]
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

    assert cycles == 1, f"signal latency {cycles} cycles, expected 1"
    dut._log.info(f"Signal engine latency = {cycles} cycle (accept -> valid)")


@cocotb.test()
async def test_sustained_throughput(dut):
    """n back-to-back snapshots in ~n cycles (1 beat/cycle)."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)

    n = 100
    snaps = rand_snaps(n, seed=13)
    model = SignalModel(imb_thresh=THRESH)
    exp = [model.evaluate(s) for s in snaps]
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))

    cycles = 0
    drv = cocotb.start_soon(input_driver(dut, snaps))
    while len(sink) < n:
        await RisingEdge(dut.clk)
        cycles += 1
        assert cycles < n + 20, f"throughput: {len(sink)}/{n} after {cycles} cycles"
    await drv

    assert cycles <= n + 2, f"sustained: {n} beats took {cycles} cycles"
    for i, (e, g) in enumerate(zip(exp, sink)):
        assert g == e, f"throughput beat {i}: expected {e}, got {g}"
    dut._log.info(f"Signal engine throughput: {n} beats in {cycles} cycles "
                  f"= {n/cycles:.3f}/cycle sustained")
