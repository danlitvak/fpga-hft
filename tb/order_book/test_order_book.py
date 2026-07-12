"""cocotb testbench for rtl/order_book.sv (Step 3: mini order book).

Every test scoreboards the DUT against tb/common/models.py:BookModel — the
golden model applies the same message stream and every output beat must match
field-for-field (best bid/ask px+qty+valid, crossed, dropped).

Run:  python tb/order_book/runtest.py    (repo root, with .venv active)
"""

import random
import sys
from pathlib import Path

import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ReadOnly, RisingEdge

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # tb/
from common.models import (  # noqa: E402
    OP_ADD, OP_DEL, OP_MOD, OP_RSVD, SIDE_ASK, SIDE_BID, BookModel,
)

DEPTH = 8
SNAP_KEYS = ["best_bid_valid", "best_bid_px", "best_bid_qty",
             "best_ask_valid", "best_ask_px", "best_ask_qty", "crossed"]


def msg(op, px, qty, side, valid=1):
    return {"msg_type": op, "price": px, "quantity": qty,
            "side": side, "valid": valid}


def expected_beats(msgs, depth=DEPTH):
    """Run the golden model over msgs -> one expected output beat per msg."""
    model, exp = BookModel(depth=depth), []
    for m in msgs:
        dropped = model.apply(m)
        beat = model.snapshot()
        beat["dropped"] = int(dropped)
        exp.append(beat)
    return exp


# --- drivers / monitors --------------------------------------------------------
def sample_outputs(dut):
    out = {k: int(getattr(dut, k).value) for k in SNAP_KEYS}
    out["dropped"] = int(dut.dropped.value)
    return out


async def reset_dut(dut):
    dut.rst.value = 1
    dut.s_valid.value = 0
    dut.m_ready.value = 1
    dut.msg_type.value = 0
    dut.price.value = 0
    dut.quantity.value = 0
    dut.side.value = 0
    dut.msg_valid_flag.value = 0
    for _ in range(3):
        await RisingEdge(dut.clk)
    dut.rst.value = 0
    await RisingEdge(dut.clk)


async def input_driver(dut, msgs):
    for m in msgs:
        dut.msg_type.value = m["msg_type"]
        dut.price.value = m["price"]
        dut.quantity.value = m["quantity"]
        dut.side.value = m["side"]
        dut.msg_valid_flag.value = m["valid"]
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


async def run_scoreboard(dut, msgs, budget_per_msg=3, name=""):
    """Drive msgs, collect one beat per msg, compare all fields vs the model."""
    exp = expected_beats(msgs)
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))
    await input_driver(dut, msgs)
    await collect(dut, sink, len(msgs), budget=len(msgs) * budget_per_msg + 50)
    assert len(sink) >= len(msgs), f"{name}: got {len(sink)}/{len(msgs)} beats"
    for i, (e, g) in enumerate(zip(exp, sink)):
        assert g == e, f"{name} msg {i} ({msgs[i]}): expected {e}, got {g}"
    return sink


# --- tests ---------------------------------------------------------------------
@cocotb.test()
async def test_reset_idle(dut):
    """After reset: no output beat, both sides of the book invalid."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    await ReadOnly()
    assert int(dut.m_valid.value) == 0, "m_valid must be low after reset"
    assert int(dut.best_bid_valid.value) == 0, "empty book: best bid invalid"
    assert int(dut.best_ask_valid.value) == 0, "empty book: best ask invalid"


@cocotb.test()
async def test_empty_book_ops(dut):
    """MODIFY/DELETE against an empty book are dropped, book stays empty."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    msgs = [
        msg(OP_MOD, 100, 5, SIDE_BID),
        msg(OP_DEL, 100, 0, SIDE_BID),
        msg(OP_MOD, 200, 9, SIDE_ASK),
        msg(OP_DEL, 200, 0, SIDE_ASK),
        msg(OP_RSVD, 123, 7, SIDE_BID),
    ]
    sink = await run_scoreboard(dut, msgs, name="empty-book")
    assert all(b["dropped"] == 1 for b in sink), "all empty-book ops must drop"


@cocotb.test()
async def test_adds_and_best_tracking(dut):
    """Directed adds on both sides; best bid=max px, best ask=min px."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    msgs = [
        msg(OP_ADD, 100, 10, SIDE_BID),   # best bid 100
        msg(OP_ADD, 101, 20, SIDE_BID),   # best bid 101
        msg(OP_ADD,  99, 30, SIDE_BID),   # best bid still 101
        msg(OP_ADD, 105, 11, SIDE_ASK),   # best ask 105
        msg(OP_ADD, 103, 22, SIDE_ASK),   # best ask 103
        msg(OP_ADD, 107, 33, SIDE_ASK),   # best ask still 103
        msg(OP_ADD, 101,  5, SIDE_BID),   # merge at best bid: qty 20+5
    ]
    sink = await run_scoreboard(dut, msgs, name="adds")
    last = sink[-1]
    assert last["best_bid_px"] == 101 and last["best_bid_qty"] == 25
    assert last["best_ask_px"] == 103 and last["best_ask_qty"] == 22
    assert last["crossed"] == 0


@cocotb.test()
async def test_modify_delete_promotion(dut):
    """Deleting/zeroing the best level must promote the next-best level."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    msgs = [
        msg(OP_ADD, 100, 10, SIDE_BID),
        msg(OP_ADD, 101, 20, SIDE_BID),
        msg(OP_ADD, 102, 30, SIDE_BID),
        msg(OP_DEL, 102,  0, SIDE_BID),   # best 102 deleted -> 101 promotes
        msg(OP_MOD, 101,  7, SIDE_BID),   # qty rewrite at best
        msg(OP_MOD, 101,  0, SIDE_BID),   # modify-to-zero deletes -> 100 promotes
        msg(OP_ADD, 200,  9, SIDE_ASK),
        msg(OP_ADD, 190,  8, SIDE_ASK),
        msg(OP_DEL, 190,  0, SIDE_ASK),   # best ask deleted -> 200 promotes
    ]
    sink = await run_scoreboard(dut, msgs, name="promotion")
    assert sink[3]["best_bid_px"] == 101 and sink[3]["best_bid_qty"] == 20
    assert sink[4]["best_bid_qty"] == 7
    assert sink[5]["best_bid_px"] == 100 and sink[5]["best_bid_qty"] == 10
    assert sink[8]["best_ask_px"] == 200


@cocotb.test()
async def test_full_depth(dut):
    """DEPTH levels filled: new-price ADD drops, merge still works, DEL frees."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    fill = [msg(OP_ADD, 100 + i, 10 + i, SIDE_BID) for i in range(DEPTH)]
    msgs = fill + [
        msg(OP_ADD, 90, 5, SIDE_BID),     # 9th price level -> dropped
        msg(OP_ADD, 100 + DEPTH - 1, 1, SIDE_BID),  # merge at existing: ok
        msg(OP_DEL, 100, 0, SIDE_BID),    # free one slot
        msg(OP_ADD, 90, 5, SIDE_BID),     # now it fits
    ]
    sink = await run_scoreboard(dut, msgs, name="full-depth")
    assert sink[DEPTH]["dropped"] == 1, "ADD past full depth must drop"
    assert sink[DEPTH + 1]["dropped"] == 0, "merge on a full book must work"
    assert sink[-1]["dropped"] == 0, "ADD after DELETE freed a slot must work"
    assert sink[-1]["best_bid_px"] == 100 + DEPTH - 1


@cocotb.test()
async def test_crossed_book(dut):
    """bid px >= ask px must raise `crossed` until the offending side clears."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    msgs = [
        msg(OP_ADD, 100, 10, SIDE_ASK),
        msg(OP_ADD,  99, 10, SIDE_BID),   # normal: 99 < 100
        msg(OP_ADD, 105, 10, SIDE_BID),   # crossed: bid 105 >= ask 100
        msg(OP_ADD, 100,  1, SIDE_BID),   # still crossed (105 best)
        msg(OP_DEL, 105,  0, SIDE_BID),   # best bid now 100 -> still crossed (==)
        msg(OP_DEL, 100,  0, SIDE_BID),   # best bid 99 -> uncrossed
    ]
    sink = await run_scoreboard(dut, msgs, name="crossed")
    assert [b["crossed"] for b in sink] == [0, 0, 1, 1, 1, 0]


@cocotb.test()
async def test_qty_saturation(dut):
    """Merging ADDs beyond 2^QW-1 must saturate, not wrap."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    msgs = [
        msg(OP_ADD, 100, 3000, SIDE_BID),
        msg(OP_ADD, 100, 3000, SIDE_BID),  # 6000 -> saturate at 4095
        msg(OP_ADD, 100,    1, SIDE_BID),  # stays 4095
    ]
    sink = await run_scoreboard(dut, msgs, name="saturation")
    assert sink[1]["best_bid_qty"] == 4095, "qty must saturate at 2^QW-1"
    assert sink[2]["best_bid_qty"] == 4095


@cocotb.test()
async def test_malformed_dropped(dut):
    """valid=0 frames (parser msg_valid_flag low) never touch the book."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    msgs = [
        msg(OP_ADD, 100, 10, SIDE_BID),
        msg(OP_ADD, 101, 20, SIDE_BID, valid=0),   # malformed: ignored
        msg(OP_DEL, 100,  0, SIDE_BID, valid=0),   # malformed: ignored
    ]
    sink = await run_scoreboard(dut, msgs, name="malformed")
    assert sink[1]["dropped"] == 1 and sink[2]["dropped"] == 1
    assert sink[-1]["best_bid_px"] == 100 and sink[-1]["best_bid_qty"] == 10


def rand_msgs(n, seed):
    """Weighted random ops in a narrow price band: forces merges, misses,
    full-book drops, crossings, and zero-qty edge cases."""
    rng = random.Random(seed)
    out = []
    for _ in range(n):
        r = rng.random()
        op = OP_ADD if r < 0.45 else OP_MOD if r < 0.70 else \
            OP_DEL if r < 0.90 else OP_RSVD
        side = rng.choice([SIDE_BID, SIDE_ASK])
        base = 100 if side == SIDE_BID else 106
        px = base + rng.randint(-8, 8)
        qty = 0 if rng.random() < 0.05 else rng.randint(1, 4095)
        valid = 0 if rng.random() < 0.05 else 1
        out.append(msg(op, px, qty, side, valid))
    return out


@cocotb.test()
async def test_random_scoreboard(dut):
    """600 weighted-random ops vs the golden model, every field, every beat."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    await run_scoreboard(dut, rand_msgs(600, seed=1), name="random")


@cocotb.test()
async def test_backpressure_scoreboard(dut):
    """Random m_ready stalls: zero loss, zero corruption, model still matches."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)
    cocotb.start_soon(ready_driver(dut, p_ready=0.5))
    await run_scoreboard(dut, rand_msgs(300, seed=2), budget_per_msg=8,
                         name="backpressure")


@cocotb.test()
async def test_latency(dut):
    """Measure accept -> snapshot-valid latency (target: 2 cycles)."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)

    m = msg(OP_ADD, 100, 10, SIDE_BID)
    dut.msg_type.value = m["msg_type"]
    dut.price.value = m["price"]
    dut.quantity.value = m["quantity"]
    dut.side.value = m["side"]
    dut.msg_valid_flag.value = m["valid"]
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

    assert cycles == 2, f"book latency {cycles} cycles, expected 2"
    dut._log.info(f"Order book latency = {cycles} cycles (accept -> snapshot)")


@cocotb.test()
async def test_sustained_throughput(dut):
    """n back-to-back msgs must complete in ~n cycles (1 msg/cycle)."""
    cocotb.start_soon(Clock(dut.clk, 10, unit="ns").start())
    await reset_dut(dut)

    n = 100
    msgs = rand_msgs(n, seed=3)
    exp = expected_beats(msgs)
    sink = []
    cocotb.start_soon(output_monitor(dut, sink))

    cycles = 0
    drv = cocotb.start_soon(input_driver(dut, msgs))
    while len(sink) < n:
        await RisingEdge(dut.clk)
        cycles += 1
        assert cycles < n + 20, f"throughput: {len(sink)}/{n} after {cycles} cycles"
    await drv

    assert cycles <= n + 3, f"sustained: {n} msgs took {cycles} cycles (target {n}+2)"
    for i, (e, g) in enumerate(zip(exp, sink)):
        assert g == e, f"throughput msg {i}: expected {e}, got {g}"
    dut._log.info(f"Order book throughput: {n} msgs in {cycles} cycles "
                  f"= {n/cycles:.3f} msg/cycle sustained")
